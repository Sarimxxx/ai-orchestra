from typing import Any


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = base
    for key, value in override.items():
        if key in result and isinstance(value, dict):
            result[key] = value
        else:
            result[key] = value
    return result
