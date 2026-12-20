"""Check production imports without loading providers or requiring a Git checkout."""

import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

import podgen


def imports(path, module, modules):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    package = module if path.stem == "__init__" else module.rpartition(".")[0]
    outside_store = module.startswith("podgen.") and package_name(module) != "persistence"
    for node in ast.walk(tree):
        if outside_store and isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            match node.value:
                case ast.Name(id="repo" | "repository") | ast.Attribute(attr="repo" | "repository"):
                    raise AssertionError(f"{module}:{node.lineno} accesses repository.{node.attr}")
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            if outside_store and package_name(base) == "persistence" and base.startswith("podgen."):
                for alias in node.names:
                    assert not alias.name.startswith("_"), f"{module} imports private {base}.{alias.name}"
            targets = [
                f"{base}.{alias.name}" if f"{base}.{alias.name}" in modules else base for alias in node.names
            ]
        else:
            continue
        for target in targets:
            if target != module:
                yield target


def package_name(module):
    return module.partition(".")[2].partition(".")[0]


def add_package_edge(graph, modules, source, target):
    """Compare siblings at their first divergence, e.g. runtime.models and runtime.editorial."""

    def package(module):
        if modules[module].stem != "__init__":
            module = module.rpartition(".")[0]
        return module.split(".")

    left, right = package(source), package(target)
    for depth, (a, b) in enumerate(zip(left, right, strict=False), 1):
        if a != b:
            graph.add(".".join(left[:depth]), ".".join(right[:depth]))
            break


def module_paths(root):
    return {
        ".".join(path.relative_to(root.parent).with_suffix("").parts).removesuffix(".__init__"): path
        for path in root.rglob("*.py")
    }


def test_production_dependency_boundaries():
    """Deferred, conditional and type-only imports count as dependencies too."""
    modules = module_paths(Path(podgen.__file__).parent)
    graph = TopologicalSorter()
    dependencies = {module: set() for module in modules}
    packages = TopologicalSorter()
    for module, path in modules.items():
        owner = package_name(module)
        for target in imports(path, module, modules):
            edge = f"{module} imports {target}"
            assert target.split(".")[0] not in {"evals", "benchmarks", "tests"}, edge
            if target not in modules:
                continue
            dependencies[module].add(target)
            dependency = package_name(target)
            add_package_edge(packages, modules, module, target)
            if owner == "persistence":
                assert dependency in (owner, "domain"), edge
            if owner == "domain":
                assert dependency == owner, edge
            if owner == "audio":
                assert dependency in (owner, "domain"), edge
            if dependency == "web":
                assert owner == dependency or module.endswith("_cli"), edge
            if module.startswith("podgen.runtime.editorial."):
                assert target != "podgen.runtime.editorial.service", edge
            graph.add(module, target)
    # Track indirect imports too. The operator CLI may preview requests and export
    # runs, while every API and worker entry point must stay independent.
    uses_storage, uses_lab = set(), set()
    for module in graph.static_order():
        direct = dependencies[module]
        if package_name(module) == "persistence" or direct & uses_storage:
            uses_storage.add(module)
        if module.startswith(("podgen.runtime.evaluation", "podgen.runtime.exports")) or direct & uses_lab:
            uses_lab.add(module)
        if module.startswith("podgen.runtime.requests."):
            assert module not in uses_storage, (module, direct & uses_storage)
        if module.startswith(
            (
                "podgen.web.",
                "podgen.runtime.editorial.",
                "podgen.runtime.recording.",
                "podgen.runtime.requests.",
            )
        ) or (module == "podgen.episodes.production.service"):
            assert module not in uses_lab, (module, direct & uses_lab)
    packages.prepare()


def test_support_does_not_depend_on_collected_tests():
    modules = module_paths(Path(__file__).parent)
    graph = TopologicalSorter()
    for module, path in modules.items():
        for target in imports(path, module, modules):
            if target in modules:
                assert not modules[target].name.startswith("test_"), f"{module} imports {target}"
                graph.add(module, target)
    graph.prepare()
