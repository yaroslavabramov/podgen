import json
import os
import shutil
import subprocess
from functools import lru_cache

from podgen.domain.errors import ContractError

VERSION = "ffmpeg-lossless-comparison/1"


def run(args, *, stdout=subprocess.PIPE):
    result = subprocess.run(args, stdout=stdout, stderr=subprocess.PIPE, timeout=180)
    if result.returncode:
        raise ContractError("audio_processing_failed", result.stderr.decode(errors="replace")[-3000:])
    return result


def probe(path):
    result = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    streams = json.loads(result.stdout)["streams"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    if len(audio) != 1 or len(streams) != 1:
        raise ContractError("audio_expected_single_stream")
    return audio[0]


def measure(path, *, require_loudness=True):
    result = run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "info",
            "-i",
            str(path),
            "-af",
            "loudnorm=I=-20:TP=-1:LRA=50:print_format=json",
            "-f",
            "null",
            "-",
        ]
    )
    log = result.stderr.decode()
    metrics = json.JSONDecoder().raw_decode(log[log.rfind("{") :])[0]
    if require_loudness and metrics["input_i"] in ("-inf", "inf"):
        raise ContractError("audio_signal_silent")
    return metrics


@lru_cache(maxsize=2)
def _version(path, identity):
    """Only cache a successful banner for this specific executable."""
    return run([path, "-version"]).stdout.decode().splitlines()[0]


def tools():
    versions = {}
    for name in ("ffmpeg", "ffprobe"):
        path = shutil.which(name)
        if not path:
            raise ContractError("audio_ffmpeg_and_ffprobe_required")
        stat = os.stat(path)
        identity = stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size
        versions[name] = _version(path, identity)
    return versions
