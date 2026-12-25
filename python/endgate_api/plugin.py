from __future__ import annotations

from dataclasses import dataclass, field
from typing import TypeVar

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Dependency:
    id: str
    optional: bool = False


@dataclass(frozen=True, slots=True)
class PluginDescription:
    id: str
    name: str = ""
    version: str = "0.1.0"
    description: str = ""
    url: str = ""
    authors: tuple[str, ...] = ()
    dependencies: tuple[Dependency, ...] = ()


@dataclass(slots=True)
class PluginContainer:
    description: PluginDescription
    instance: object | None = None


def plugin(
    *,
    id: str,
    name: str = "",
    version: str = "0.1.0",
    description: str = "",
    url: str = "",
    authors: list[str] | tuple[str, ...] = (),
    dependencies: list[Dependency] | tuple[Dependency, ...] = (),
):
    desc = PluginDescription(
        id=id,
        name=name or id,
        version=version,
        description=description,
        url=url,
        authors=tuple(authors),
        dependencies=tuple(dependencies),
    )

    def _decorator(cls: type[T]) -> type[T]:
        setattr(cls, "__endgate_plugin__", desc)
        return cls

    return _decorator


class PluginManager:
    def __init__(self) -> None:
        self._by_id: dict[str, PluginContainer] = {}
        self._by_instance: dict[int, PluginContainer] = {}

    def register_container(self, container: PluginContainer) -> None:
        self._by_id[container.description.id] = container
        if container.instance is not None:
            self._by_instance[id(container.instance)] = container

    def unregister_plugin(self, plugin_id: str) -> None:
        c = self._by_id.pop(plugin_id, None)
        if c is not None and c.instance is not None:
            self._by_instance.pop(id(c.instance), None)

    def from_instance(self, instance: object) -> PluginContainer | None:
        if isinstance(instance, PluginContainer):
            return instance
        return self._by_instance.get(id(instance))

    def ensure_plugin_container(self, plugin_obj: object) -> PluginContainer:
        c = self.from_instance(plugin_obj)
        if c is None:
            raise ValueError(f"unknown plugin instance: {plugin_obj!r}")
        return c

    def get_plugin(self, plugin_id: str) -> PluginContainer | None:
        return self._by_id.get(plugin_id)

    def get_plugins(self) -> list[PluginContainer]:
        return list(self._by_id.values())

    def is_loaded(self, plugin_id: str) -> bool:
        return plugin_id in self._by_id
