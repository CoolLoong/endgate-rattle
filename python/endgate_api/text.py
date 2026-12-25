from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re


class Color(Enum):
    BLACK = "0"
    DARK_BLUE = "1"
    DARK_GREEN = "2"
    DARK_AQUA = "3"
    DARK_RED = "4"
    DARK_PURPLE = "5"
    GOLD = "6"
    GRAY = "7"
    DARK_GRAY = "8"
    BLUE = "9"
    GREEN = "a"
    AQUA = "b"
    RED = "c"
    LIGHT_PURPLE = "d"
    YELLOW = "e"
    WHITE = "f"
    MINECOIN_GOLD = "g"


@dataclass(frozen=True, slots=True)
class Style:
    color: Color | None = None
    bold: bool = False
    italic: bool = False
    obfuscated: bool = False


_LEGACY_CODE_RE = re.compile(r"§[0-9a-gk-orA-GK-OR]")


@dataclass(slots=True)
class TextComponent:
    content: str = ""
    style: Style = field(default_factory=Style)
    children: list[TextComponent] = field(default_factory=list)

    @classmethod
    def text(
        cls,
        content: str,
        color: Color | None = None,
        *,
        bold: bool = False,
        italic: bool = False,
        obfuscated: bool = False,
    ) -> TextComponent:
        return cls(
            content=content,
            style=Style(color=color, bold=bold, italic=italic, obfuscated=obfuscated),
        )

    @classmethod
    def styled(cls, content: str, style: Style) -> TextComponent:
        return cls(content=content, style=style)

    @classmethod
    def empty(cls) -> TextComponent:
        return cls()

    def append(self, child: TextComponent | str) -> TextComponent:
        next_children = list(self.children)
        if isinstance(child, str):
            next_children.append(TextComponent.text(child))
        else:
            next_children.append(child)
        return TextComponent(content=self.content, style=self.style, children=next_children)

    def to_legacy(self) -> str:
        parts: list[str] = []
        prefix = ""
        if self.style.color is not None:
            prefix += f"§{self.style.color.value}"
        if self.style.bold:
            prefix += "§l"
        if self.style.italic:
            prefix += "§o"
        if self.style.obfuscated:
            prefix += "§k"
        if prefix:
            parts.append(prefix)
        if self.content:
            parts.append(self.content)
        for child in self.children:
            parts.append(child.to_legacy())
        if prefix and not self.children:
            parts.append("§r")
        return "".join(parts)

    def to_plain(self) -> str:
        raw = self.content + "".join(c.to_plain() for c in self.children)
        return _LEGACY_CODE_RE.sub("", raw)

    def __str__(self) -> str:
        return self.to_legacy()


def coerce_text(value: TextComponent | str) -> str:
    if isinstance(value, TextComponent):
        return value.to_legacy()
    return str(value)
