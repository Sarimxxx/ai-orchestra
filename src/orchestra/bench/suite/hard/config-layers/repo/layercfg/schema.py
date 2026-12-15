"""The settings and how text is parsed into them (README.md)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from layercfg.errors import ConfigError

_TRUE = {"true", "yes", "on", "1"}
_FALSE = {"false", "no", "off", "0"}


@dataclass(frozen=True)
class Setting:
    key: str
    type: str  # "str", "int", "float", "bool", "list"
    default: Any

    def check(self, value: Any, source: str) -> Any:
        """Validate a value read from a TOML file."""
        ok = {
            "str": isinstance(value, str),
            "int": isinstance(value, int) and not isinstance(value, bool),
            "float": isinstance(value, int | float) and not isinstance(value, bool),
            "bool": isinstance(value, bool),
            "list": isinstance(value, list) and all(isinstance(v, str) for v in value),
        }[self.type]
        if not ok:
            raise ConfigError(f"{source}: {self.key} must be {self.type}, got {value!r}")
        return float(value) if self.type == "float" else value

    def parse(self, text: str, source: str) -> Any:
        """Parse a text value (``--set`` or an environment variable)."""
        try:
            if self.type == "int":
                return int(text.strip())
            if self.type == "float":
                return float(text.strip())
            if self.type == "bool":
                lowered = text.strip().lower()
                if lowered in _TRUE:
                    return True
                if lowered in _FALSE:
                    return False
                raise ValueError(text)
            if self.type == "list":
                return [item.strip() for item in text.split(",")] if text.strip() else []
            return text
        except ValueError:
            raise ConfigError(f"{source}: {self.key} must be {self.type}, got {text!r}") from None


SCHEMA: dict[str, Setting] = {
    s.key: s
    for s in [
        Setting("server.host", "str", "127.0.0.1"),
        Setting("server.port", "int", 8000),
        Setting("server.debug", "bool", False),
        Setting("workers", "int", 2),
        Setting("ratio", "float", 1.0),
        Setting("log.level", "str", "info"),
        Setting("log.files", "list", []),
    ]
}
