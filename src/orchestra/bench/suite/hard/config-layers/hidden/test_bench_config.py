import pytest

from layercfg import ConfigError, load


def toml(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_environment_values_are_typed():
    config = load(
        env={
            "APP_SERVER__PORT": "9000",
            "APP_SERVER__DEBUG": "On",
            "APP_RATIO": "0.25",
            "APP_LOG__FILES": " a.log,  b.log ",
            "APP_LOG__LEVEL": " warn ",
        }
    )
    assert config.get("server.port") == 9000
    assert config.get("server.debug") is True
    assert config.get("ratio") == 0.25
    assert config.get("log.files") == ["a.log", "b.log"]
    assert config.get("log.level") == " warn "
    assert config.warnings == []


def test_empty_list_from_the_environment():
    assert load(env={"APP_LOG__FILES": ""}).get("log.files") == []


def test_invalid_environment_value_names_the_variable():
    with pytest.raises(ConfigError) as info:
        load(env={"APP_WORKERS": "lots"})
    assert "APP_WORKERS" in str(info.value)
    assert "workers" in str(info.value)
    with pytest.raises(ConfigError, match="APP_SERVER__DEBUG"):
        load(env={"APP_SERVER__DEBUG": "maybe"})


def test_unknown_variables_warn_and_are_ignored():
    config = load(
        env={
            "APP_SERVR__PORT": "1",
            "APP_COLOR": "red",
            "APP_WORKERS": "3",
            "PATH": "/bin",
            "app_workers": "9",
        }
    )
    assert config.warnings == [
        "unknown setting APP_COLOR (ignored)",
        "unknown setting APP_SERVR__PORT (ignored)",
    ]
    assert config.get("workers") == 3
    assert config.get("server.port") == 8000
    with pytest.raises(KeyError):
        config.get("color")


def test_origin_of_each_layer(tmp_path):
    user = toml(tmp_path, "user.toml", 'workers = 2\n[log]\nfiles = ["a"]\nlevel = "debug"\n')
    project = toml(tmp_path, "app.toml", '[log]\nfiles = ["b"]\n[server]\nhost = "0.0.0.0"\n')
    config = load(
        user=user,
        project=project,
        env={"APP_SERVER__PORT": "9000", "APP_RATIO": "2"},
        overrides=["ratio=3.5"],
    )
    assert config.origin("server.debug") == "default"
    assert config.origin("workers") == "user"  # same value as the default, still user
    assert config.origin("log.level") == "user"
    assert config.get("log.files") == ["b"]
    assert config.origin("log.files") == "project"
    assert config.origin("server.host") == "project"
    assert config.origin("server.port") == "env"
    assert config.get("ratio") == 3.5
    assert config.origin("ratio") == "cli"


def test_origin_rejects_tables_and_unknown_keys():
    config = load()
    for key in ("server", "log", "nope", "server.nope", ""):
        with pytest.raises(KeyError):
            config.origin(key)
