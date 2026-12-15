"""Shared prompt resources test inputs and helpers."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def installed_package(tmp_path_factory):
    directory = tmp_path_factory.mktemp("installed-podgen")
    root = Path(__file__).resolve().parents[2]
    subprocess.run(
        ["uv", "build", "--wheel", "--offline", "--out-dir", str(directory / "dist"), str(root)],
        check=True,
        capture_output=True,
    )
    wheel = next((directory / "dist").glob("*.whl"))
    target = directory / "site-packages"
    subprocess.run(
        ["uv", "pip", "install", "--offline", "--no-deps", "--target", str(target), str(wheel)],
        check=True,
        capture_output=True,
    )
    return target


def deployed_python(target, script, *args):
    # Isolated import path, outside the checkout; a missing wheel resource cannot fall back to source.
    prefix = "import sys; from pathlib import Path; sys.path.insert(0, sys.argv.pop(1)); "
    prefix += "import podgen; assert Path(podgen.__file__).is_relative_to(sys.path[0]);\n"
    completed = subprocess.run(
        [sys.executable, "-I", "-c", prefix + script, str(target), *map(str, args)],
        cwd=target.parent,
        check=True,
        text=True,
        capture_output=True,
    )
    return json.loads(completed.stdout)
