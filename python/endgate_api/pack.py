from __future__ import annotations

from dataclasses import dataclass, replace
from uuid import UUID

from endgate_egcp.messages import PackEntryData


@dataclass(frozen=True, slots=True)
class ResourcePack:
    uuid: UUID
    version: str
    size: int
    cdn_url: str | None = None
    subpack: str = ""
    content_key: str = ""
    content_identity: str = ""
    raytracing: bool = False
    name: str = ""
    sha256: bytes | None = None
    subpacks: tuple[str, ...] = ()

    @property
    def local(self) -> bool:
        return self.sha256 is not None

    def with_subpack(self, subpack: str) -> ResourcePack:
        if subpack and self.subpacks and subpack not in self.subpacks:
            raise ValueError(f"pack {self.name or self.uuid!r} has no subpack {subpack!r}")
        return replace(self, subpack=subpack)

    def with_cdn_url(self, cdn_url: str | None) -> ResourcePack:
        return replace(self, cdn_url=cdn_url)

    @classmethod
    def from_wire(cls, data: PackEntryData) -> ResourcePack:
        return cls(
            uuid=data.uuid,
            version=data.version,
            size=data.size,
            cdn_url=data.cdn_url,
            subpack=data.subpack,
            content_key=data.content_key,
            content_identity=data.content_identity,
            raytracing=data.raytracing,
            name=data.name,
            sha256=data.sha256,
            subpacks=tuple(data.subpacks),
        )

    def to_wire(self) -> PackEntryData:
        return PackEntryData(
            uuid=self.uuid,
            version=self.version,
            size=self.size,
            cdn_url=self.cdn_url,
            subpack=self.subpack,
            content_key=self.content_key,
            content_identity=self.content_identity,
            raytracing=self.raytracing,
            name=self.name,
            sha256=self.sha256,
            subpacks=list(self.subpacks),
        )
