from functools import reduce
from typing import Any

from settingslib.merge import deep_merge


def load_layers(*layers: dict[str, Any]) -> dict[str, Any]:
    return reduce(deep_merge, layers, {})
