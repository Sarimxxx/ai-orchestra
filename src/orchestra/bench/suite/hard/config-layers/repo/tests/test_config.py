import pytest

from layercfg import ConfigError, load


def test_defaults():
    config = load()
    assert config.get("server.port") == 8000
    assert config.get("log.files") == []
    with pytest.raises(KeyError):
        config.get("nope")


def test_files_and_overrides(tmp_path):
    user = tmp_path / "user.toml"
    user.write_text('workers = 3\n[log]\nfiles = ["a.log"]\n', encoding="utf-8")
    project = tmp_path / "app.toml"
    project.write_text('[log]\nlevel = "debug"\n', encoding="utf-8")
    config = load(user=user, project=project, overrides=["server.debug=yes", "workers=5"])
    assert config.get("workers") == 5
    assert config.get("log.files") == ["a.log"]
    assert config.get("log.level") == "debug"
    assert config.get("server.debug") is True


def test_bad_file_and_override(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('workers = "many"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="workers"):
        load(user=bad)
    with pytest.raises(ConfigError, match="--set"):
        load(overrides=["server.port=http"])
