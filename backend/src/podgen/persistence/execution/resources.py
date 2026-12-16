"""Derive flat conditions from a complete successful authorization, never permissions."""

from collections import defaultdict
from contextlib import ExitStack

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.artifact_policy import HIDDEN_KINDS
from podgen.persistence.database import query
from podgen.persistence.read_authorization import authorization_state, authorized_read
from podgen.persistence.scope import ScopeAccess


def resource_key(row):
    return row["purpose"], row["resource_kind"], row["owner_project_id"], row["identity"]


class Resources:
    def __init__(self, project, previous=None):
        self.project, self.previous = project, previous
        self.rows = previous.rows.copy() if previous else {}

    def add(self, purpose, kind, owner, identity, binding, *, read=True, privacy=True):
        key = purpose, kind, owner, str(identity)
        row = self.rows.get(key)
        if row is None:
            self.rows[key] = dict(
                purpose=purpose,
                resource_kind=kind,
                owner_project_id=owner,
                identity=str(identity),
                binding=binding,
                read_required=read,
                privacy_required=privacy,
            )
        elif (read and not row["read_required"]) or (privacy and not row["privacy_required"]):
            # Preserve the immutable predecessor and its canonical encoding.
            self.rows[key] = dict(
                row,
                read_required=row["read_required"] or read,
                privacy_required=row["privacy_required"] or privacy,
            )

    def member(self, purpose, owner, evaluator=False):
        requirement = "evaluator" if evaluator else "member"
        self.add(purpose, "membership", owner, requirement, {}, privacy=False)

    def blob(self, purpose, owner, ref, *, read, source=None):
        if read and source is not None:
            self.add(
                purpose,
                "binding",
                owner,
                digest(dict(ref=source.model_dump(mode="json"), blob=ref.model_dump(mode="json"))),
                dict(ref=source.model_dump(mode="json"), blob=ref.model_dump(mode="json")),
                privacy=False,
            )
        self.add(purpose, "blob", owner, ref.storage_key, ref.model_dump(mode="json"), read=read)

    def collect(self, reader, tx, purpose):
        facts = access_facts(reader, tx)
        self.member(purpose, self.project)
        for row in facts.artifacts.rows.values():
            ref = ArtifactRef(**{k: row[k] for k in ("artifact_id", "revision_id", "kind")})
            self.add(
                purpose,
                "artifact",
                row["project_id"],
                ref.revision_id,
                ref.model_dump(mode="json"),
                read=False,
            )
            for blob in facts.artifacts.bindings[row["revision_id"]]:
                self.blob(purpose, row["project_id"], blob, read=False)
        state = authorization_state(reader, tx)
        inherited = defaultdict(set)
        for key, row in tuple(state.completed.items()):
            if key[0] == "artifact":
                consumer = key[1]
                owner = row["project_id"]
                ref = ArtifactRef(**{k: row[k] for k in ("artifact_id", "revision_id", "kind")})
                self.add(purpose, "artifact", owner, ref.revision_id, ref.model_dump(mode="json"))
                if row["audience"] == "evaluator" or row["kind"] in HIDDEN_KINDS:
                    self.member(purpose, owner, evaluator=True)
                if owner != consumer:
                    publication = ScopeAccess(reader).publication(tx, consumer, row)
                    self.add(
                        purpose,
                        "catalog",
                        owner,
                        publication["publication_id"],
                        dict(
                            publication_id=str(publication["publication_id"]),
                            revision_id=str(row["revision_id"]),
                            consumer_project_id=str(consumer),
                        ),
                        privacy=False,
                    )
                for blob in facts.artifacts.bindings[row["revision_id"]]:
                    self.blob(purpose, owner, blob, read=True, source=ref)
            elif key[0] == "runtime":
                owner, kind, identity = key[1:]
                self.member(purpose, owner, evaluator=row["audience"] == "evaluator")
                ref = RuntimeRef(record_kind=kind, record_id=identity)
                self.add(purpose, "runtime", owner, identity, ref.model_dump(mode="json"))
                for linked in facts.runtimes.references.get((owner, identity), ()):
                    if isinstance(linked, BlobRef):
                        self.blob(purpose, owner, linked, read=True, source=ref)
            elif key[0] == "execution_inputs":
                inherited[key[1]].add(key[2])
        for owner, identities in inherited.items():
            self.inherit(tx, purpose, owner, sorted(identities))

    def inherit(self, tx, purpose, owner, identities):
        # The immediate predecessor already supplies its evaluation rows. A
        # generation root still has to import them with the stricter purpose.
        if self.previous and owner == self.project and purpose == "evaluation":
            identities = [identity for identity in identities if identity != self.previous.set_id]
        # Generations overlap. Import each distinct condition once per bounded page.
        for offset in range(0, len(identities), 64):
            rows = query(
                tx,
                """WITH parents AS (
                    SELECT run_id,series_id,max(ordinal) AS ordinal FROM execution_input_points
                    WHERE project_id=:p AND set_id=ANY(CAST(:sets AS uuid[])) AND active
                    GROUP BY run_id,series_id
                )
                SELECT DISTINCT resource_kind,owner_project_id,identity,binding,read_required,privacy_required
                FROM parents p JOIN execution_series_resources r USING(run_id,series_id)
                WHERE r.project_id=:p AND r.ordinal<=p.ordinal AND r.purpose='evaluation'""",
                p=owner,
                sets=identities[offset : offset + 64],
            )
            for resource in rows.mappings():
                self.add(
                    purpose,
                    resource["resource_kind"],
                    resource["owner_project_id"],
                    resource["identity"],
                    resource["binding"],
                    read=resource["read_required"],
                    privacy=resource["privacy_required"],
                )


class GenerationBatch(ExitStack):
    """Reuse facts only within one run's cumulative generations in a single snapshot."""

    def __init__(self, repo, tx, *, repair=True):
        super().__init__()
        self.repair = repair
        self.repo, self.tx = repo, tx
        self.readers, self.previous, self.versions = {}, {}, {}
        self.stored = None

    def reader(self, group, selected):
        # Collect walks every completed node. A narrower selection must never
        # inherit those nodes, even if a legacy manifest was malformed.
        current = {digest(value) for value in selected}
        if not self.previous.get(group, set()).issubset(current):
            raise AccessDenied()
        self.previous[group] = current
        if group not in self.readers:
            reader = self.repo.for_purpose("evaluation")
            self.enter_context(authorized_read(reader, self.tx))
            self.readers[group] = reader
        return self.readers[group]


def compile_resources(repo, tx, project, roots, *, batch=None, previous=None):
    collected = Resources(project, previous)
    if batch is not None:
        return _compile(batch, collected, roots, shared=not batch.repair)
    # For one generation, the writer's roots are a subset of the evaluator's.
    # Across generations, a later writer must never inherit evaluator-only facts.
    with GenerationBatch(repo, tx) as current:
        return _compile(current, collected, roots, shared=True)


def _compile(batch, collected, roots, *, shared):
    project = collected.project
    tx = batch.tx
    for purpose in ("generation", "evaluation"):
        selected = [root["ref"] for root in roots if purpose == "evaluation" or root["purpose"] == purpose]
        if not selected:
            continue
        # Expansion derives constraints, not permission to send data to a model.
        # An evaluator must be able to refresh a retained result even when a
        # source subsequently became evaluator-only. Generation admission checks
        # the emitted generation constraints separately, in the same transaction.
        reader = batch.reader("all" if shared else purpose, selected)
        facts = access_facts(reader, tx)
        artifacts, runtimes, blobs = [], [], []
        for value in selected:
            if "revision_id" in value:
                artifacts.append(ArtifactRef.model_validate(value))
            elif "record_id" in value:
                runtimes.append(RuntimeRef.model_validate(value))
            else:
                blobs.append(BlobRef.model_validate(value))
        facts.artifacts.expand([ref.revision_id for ref in artifacts])
        facts.runtimes.require(reader, project, runtimes)
        facts.prefetch_runtime_links()
        for ref in artifacts:
            reader._authorize_artifact(tx, project, ref)
        for ref in runtimes:
            reader._runtime(tx, project, ref)
        for ref in blobs:
            facts.blobs.check(project, ref)
            collected.blob(purpose, project, ref, read=True)
        collected.collect(reader, tx, purpose)
    owners = {project, *(row["owner_project_id"] for row in collected.rows.values())}
    versions = batch.versions
    missing = owners - versions.keys()
    if missing:
        for row in query(
            tx,
            "SELECT project_id,validity_version FROM projects WHERE project_id=ANY(CAST(:ids AS uuid[]))",
            ids=list(missing),
        ).mappings():
            versions[row["project_id"]] = row["validity_version"]
    if not owners.issubset(versions):
        raise AccessDenied()
    # The digest must be independent of which generation first reached a node.
    rows = [collected.rows[key] for key in sorted(collected.rows)]
    return rows, {str(owner): versions[owner] for owner in owners}
