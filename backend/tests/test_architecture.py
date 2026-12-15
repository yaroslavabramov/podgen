"""Check production imports without loading providers or requiring a Git checkout."""

import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

import podgen


def imports(path, module, modules):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    package = module if path.stem == "__init__" else module.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            targets = [
                f"{base}.{alias.name}" if f"{base}.{alias.name}" in modules else base for alias in node.names
            ]
        else:
            continue
        for target in targets:
            if target != module:
                yield target, node in tree.body


def package_name(module):
    return module.partition(".")[2].partition(".")[0]


def test_production_dependency_boundaries():
    root = Path(podgen.__file__).parent
    modules = {
        ".".join(path.relative_to(root.parent).with_suffix("").parts).removesuffix(".__init__"): path
        for path in root.rglob("*.py")
    }
    graph = TopologicalSorter()
    for module, path in modules.items():
        owner = package_name(module)
        for target, direct in imports(path, module, modules):
            edge = f"{module} imports {target}"
            assert target.split(".")[0] not in {"evals", "benchmarks", "tests"}, edge
            if target not in modules:
                continue
            dependency = package_name(target)
            if owner == "domain":
                assert dependency == owner, edge
            if owner == "audio":
                assert dependency in (owner, "domain"), edge
            if dependency == "web":
                assert owner == dependency or module.endswith("_cli"), edge
            if module.startswith("podgen.runtime.evaluation."):
                assert target != "podgen.runtime.evaluation.service", edge
            if direct:
                graph.add(module, target)
    graph.prepare()
