"""Export one research archive without replacing another run's files."""

import json
import os
import tempfile
from pathlib import Path

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.persistence.export_files import export_files
from podgen.research.hosted.contracts import EXA_AGENT, is_line_request
from podgen.research.hosted.receipt import exchanges, read_body
from podgen.research.hosted.service import manifest
from podgen.research.hosted.state import head, status


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def bind(path, binding):
    # A hard link publishes a complete file with create-if-absent semantics.
    # Stage outside the export directory so a crash cannot leave it falsely occupied.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(binding, stream)
            stream.flush()
            os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                if json.loads(path.read_text()) != binding:
                    raise Conflict("hosted_research_export_directory_mismatch") from None
        finally:
            temporary.unlink(missing_ok=True)


def export(journal, folder, *, owner=None):
    folder = Path(folder)
    value = manifest(journal)
    binding = dict(run_id=str(journal.run_id), manifest_hash=digest(value))
    path = folder / "binding.json"
    if path.exists():
        if json.loads(path.read_text()) != binding:
            raise Conflict("hosted_research_export_directory_mismatch")
    elif folder.exists() and any(folder.iterdir()):
        raise Conflict("hosted_research_export_directory_not_empty")
    else:
        folder.mkdir(parents=True, exist_ok=True)
        bind(path, binding)
    with export_files(folder, journal.repo, owner=owner) as (staged, files):
        remember = files.ledger(lambda keys: journal.authorize(*keys))
        return _write(journal, value, staged, remember)


def _write(journal, value, folder, remember):
    write_json(folder / "manifest.json", value)
    write_json(folder / "request.json", value["request"])
    from podgen.research.exa.contents import PLAN, batches, cost_summary

    records = journal.get_many(("approval", PLAN, "result"))
    remember(["manifest", *records])
    projection = head(journal)
    current = status(journal, projection=projection)
    write_json(folder / "approval.json", records.get("approval"))
    if value["request"].get("kind") == EXA_AGENT:
        (folder / "request.txt").write_text(value["request"]["body"]["query"])
    elif is_line_request(value["request"]):
        from podgen.research.line.export import turns

        (folder / "request.txt").write_text(
            value["request"]["instructions"]
            + "\n\nUser payload:\n"
            + json.dumps(value["request"]["payload"], ensure_ascii=False, indent=2)
            + "\n"
        )
        for key, record in turns(journal):
            remember([key])
            write_json(folder / "turns" / (key.replace(":", "-") + ".json"), record)
    else:
        (folder / "request.txt").write_text(value["request"]["body"]["input"])
    keys = (f"exchange:{index}" for index in range(1, projection["exchanges"] + 1))
    for key, intent, receipt in exchanges(journal, keys):
        _remember_exchange(remember, key, intent, receipt)
        directory = folder / key.replace(":", "-")
        write_json(directory / "intent.json", intent)
        if receipt:
            write_json(directory / "receipt.json", receipt)
            (directory / "response.bin").write_bytes(read_body(journal, key, receipt))
    if contents := records.get(PLAN):
        write_json(folder / "contents/selection.json", contents)
        pages = batches(journal, contents)
        write_json(folder / "contents/costs.json", cost_summary(pages))
        for key, intent, receipt in pages:
            _remember_exchange(remember, key, intent, receipt)
            directory = folder / "contents" / key.replace(":", "-")
            write_json(directory / "intent.json", intent)
            if receipt:
                write_json(directory / "receipt.json", receipt)
                (directory / "response.bin").write_bytes(read_body(journal, key, receipt))
    result = records.get("result")
    if result:
        write_json(folder / "result.json", result)
        (folder / "report.md").write_bytes(journal.bytes("result", result["report_text_blob"]))
        write_json(folder / "reported-sources.json", result["material"]["reported_sources"])
    write_json(folder / "status.json", current)
    return current


def _remember_exchange(remember, key, intent, receipt):
    remember(
        key + suffix for suffix, value in ((":intent", intent), (":receipt", receipt)) if value is not None
    )
