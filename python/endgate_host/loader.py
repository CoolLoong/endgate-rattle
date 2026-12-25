from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import inspect
import logging
from pathlib import Path
import sys
from typing import Any

from endgate_api.plugin import PluginDescription


@dataclass(slots=True)
class LoadedPlugin:
    description: PluginDescription
    cls: type
    source_path: Path


def _load_module(name: str, file_path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load plugin module from {file_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def discover_plugins(plugins_dir: str | Path) -> list[LoadedPlugin]:
    root = Path(plugins_dir)
    if not root.exists():
        return []
    found: list[LoadedPlugin] = []
    seen_ids: set[str] = set()
    candidates: list[tuple[str, Path]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.name.startswith("_") or entry.name.startswith("."):
            continue
        if entry.is_file() and entry.suffix == ".py":
            candidates.append((f"_endgate_plugin_{entry.stem}", entry))
        elif entry.is_dir() and (entry / "__init__.py").is_file():
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            candidates.append((entry.name, entry / "__init__.py"))

    for mod_name, path in candidates:
        mod = _load_module(mod_name, path)
        for _, obj in inspect.getmembers(mod, inspect.isclass):
            desc = getattr(obj, "__endgate_plugin__", None)
            if not isinstance(desc, PluginDescription):
                continue
            if obj.__module__ != mod.__name__:
                continue
            if desc.id in seen_ids:
                raise ValueError(f"duplicate plugin id {desc.id!r}")
            seen_ids.add(desc.id)
            found.append(LoadedPlugin(description=desc, cls=obj, source_path=path))
    return found


def resolve_load_order(plugins: list[LoadedPlugin]) -> list[LoadedPlugin]:
    by_id = {p.description.id: p for p in plugins}
    for p in plugins:
        for dep in p.description.dependencies:
            if not dep.optional and dep.id not in by_id:
                raise RuntimeError(
                    f"plugin {p.description.id!r} requires missing dependency {dep.id!r}"
                )

    visiting: set[str] = set()
    visited: set[str] = set()
    ordered: list[LoadedPlugin] = []

    def _visit(pid: str) -> None:
        if pid in visited:
            return
        if pid in visiting:
            raise RuntimeError(f"cyclic plugin dependency involving {pid!r}")
        visiting.add(pid)
        p = by_id[pid]
        for dep in p.description.dependencies:
            if dep.id in by_id:
                _visit(dep.id)
        visiting.remove(pid)
        visited.add(pid)
        ordered.append(p)

    for p in plugins:
        _visit(p.description.id)
    return ordered


def instantiate_plugin(
    loaded: LoadedPlugin,
    server: Any,
    data_root: Path,
) -> Any:
    logger = logging.getLogger(f"endgate.plugin.{loaded.description.id}")
    data_dir = data_root / loaded.description.id
    data_dir.mkdir(parents=True, exist_ok=True)
    sig = inspect.signature(loaded.cls.__init__)
    params = [
        p
        for p in list(sig.parameters.values())[1:]
        if p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.POSITIONAL_ONLY)
    ]
    if len(params) == 0:
        return loaded.cls()
    if len(params) == 1:
        return loaded.cls(server)
    if len(params) == 2:
        return loaded.cls(server, logger)
    return loaded.cls(server, logger, data_dir)
