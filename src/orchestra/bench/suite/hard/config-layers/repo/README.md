# layercfg

Layered configuration for a small server.

```python
config = load(user="~/.app.toml", project="app.toml", env=os.environ, overrides=["workers=4"])
config.get("server.port")      # 8000
config.origin("server.port")   # "default"
```

## Layers

From lowest to highest: `default` (the schema), `user` (a TOML file), `project` (a TOML
file), `env` (environment variables) and `cli` (`--set key=value` overrides). A higher
layer wins. Tables are merged key by key; every other value, lists included, is replaced
as a whole.

## Settings

| key | type | default |
|---|---|---|
| `server.host` | str | `"127.0.0.1"` |
| `server.port` | int | `8000` |
| `server.debug` | bool | `false` |
| `workers` | int | `2` |
| `ratio` | float | `1.0` |
| `log.level` | str | `"info"` |
| `log.files` | list of str | `[]` |

Files must use these keys and types; anything else raises `ConfigError` naming the file
and the key.

## Text values

`--set` overrides and environment variables are text. Text is parsed by the setting's
type: `int` and `float` as Python literals of that type; `bool` from `true/false`,
`yes/no`, `on/off` or `1/0` in any case; a list from comma-separated items with
surrounding spaces removed (an empty text is an empty list); `str` as is. A value that
cannot be parsed raises `ConfigError` naming the key and the source (`--set` or the
variable's name).

## Environment

Variables starting with `APP_` are settings: the rest of the name, lowercased, with `__`
between table and key: `APP_SERVER__PORT` is `server.port`, `APP_WORKERS` is `workers`.
A variable with the prefix that names no setting is ignored and adds the warning
`unknown setting APP_X (ignored)` to `Config.warnings` (in sorted order of the names).

## Origin

`Config.origin(key)` returns the name of the layer that provided the current value of a
setting: the highest layer that set that key, even if it set the same value as a lower
layer. `origin` of a table, or of an unknown key, raises `KeyError`.
