"""Layered configuration. See README.md."""

from layercfg.config import Config, load
from layercfg.errors import ConfigError
from layercfg.schema import SCHEMA, Setting

__all__ = ["SCHEMA", "Config", "ConfigError", "Setting", "load"]
