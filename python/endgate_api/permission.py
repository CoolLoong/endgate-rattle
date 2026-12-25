from __future__ import annotations

from abc import ABC, abstractmethod
from enum import IntEnum
from typing import Callable


class Tristate(IntEnum):
    FALSE = -1
    UNDEFINED = 0
    TRUE = 1

    def as_bool(self) -> bool:
        return self == Tristate.TRUE

    @classmethod
    def from_bool(cls, value: bool) -> Tristate:
        return cls.TRUE if value else cls.FALSE

    @classmethod
    def from_nullable_bool(cls, value: bool | None) -> Tristate:
        if value is None:
            return cls.UNDEFINED
        return cls.TRUE if value else cls.FALSE


PermissionFunction = Callable[[str], Tristate]


class PermissionProvider(ABC):
    @abstractmethod
    def create_function(self, subject: PermissionSubject) -> PermissionFunction:
        raise NotImplementedError


class PermissionSubject(ABC):
    @abstractmethod
    def get_permission_value(self, permission: str) -> Tristate:
        raise NotImplementedError

    def has_permission(self, permission: str) -> bool:
        return self.get_permission_value(permission).as_bool()


class DictPermissionProvider(PermissionProvider):
    def __init__(self, permissions: dict[str, Tristate]) -> None:
        self._permissions = dict(permissions)

    def create_function(self, subject: PermissionSubject) -> PermissionFunction:
        perms = self._permissions
        return lambda perm: perms.get(perm, Tristate.UNDEFINED)
