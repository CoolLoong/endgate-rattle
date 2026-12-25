from __future__ import annotations

from dataclasses import dataclass

from ..permission import PermissionProvider, PermissionSubject


@dataclass(slots=True)
class PermissionsSetupEvent:
    subject: PermissionSubject
    provider: PermissionProvider | None = None
