from pathlib import Path

from backend.core import settings as settings_module


def test_default_data_dir_stays_outside_source_tree(monkeypatch, tmp_path):
    monkeypatch.delenv("CODEYUN_DATA_DIR", raising=False)
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_DATA_WORKSPACE_DIR", str(tmp_path / "workspace"))
    monkeypatch.setenv("CODEYUN_DATA_INSTANCE_NAME", "mf")
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.data_dir == (tmp_path / "workspace" / "codepc_mf").resolve()
        assert settings.data_workspace_dir == (tmp_path / "workspace").resolve()
        assert not settings.data_dir.is_relative_to(settings_module.ROOT_DIR)
    finally:
        settings_module.get_settings.cache_clear()


def test_default_data_dir_does_not_double_codepc_prefix(monkeypatch, tmp_path):
    monkeypatch.delenv("CODEYUN_DATA_DIR", raising=False)
    monkeypatch.delenv("CODEYUN_DATA_INSTANCE_NAME", raising=False)
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_DATA_WORKSPACE_DIR", str(tmp_path / "workspace"))
    monkeypatch.setattr(settings_module.socket, "gethostname", lambda: "codepc_mf")
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.data_dir == (tmp_path / "workspace" / "codepc_mf").resolve()
    finally:
        settings_module.get_settings.cache_clear()


def test_explicit_data_dir_is_still_respected(monkeypatch, tmp_path):
    custom_dir = tmp_path / "custom-data"
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_DATA_DIR", str(custom_dir))
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.data_dir == custom_dir.resolve()
    finally:
        settings_module.get_settings.cache_clear()


def test_backup_dir_can_live_on_an_independent_archive_root(monkeypatch, tmp_path):
    data_dir = tmp_path / "data" / "codepc_mf"
    archive_dir = tmp_path / "archive" / "backups"
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CODEYUN_BACKUP_DIR", str(archive_dir))
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.data_dir == data_dir.resolve()
        assert settings.backup_dir == archive_dir.resolve()
    finally:
        settings_module.get_settings.cache_clear()


def test_codeyun_home_derives_config_and_data_directories(monkeypatch, tmp_path):
    home = tmp_path / "codeyun-home"
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_HOME", str(home))
    monkeypatch.delenv("CODEYUN_DATA_DIR", raising=False)
    monkeypatch.delenv("CODEYUN_CONFIG_DIR", raising=False)
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.home_dir == home.resolve()
        assert settings.config_dir == (home / "config").resolve()
        assert settings.data_dir == (home / "data").resolve()
        assert settings.plugin_data_dir("user-auth") == (home / "data" / "plugins" / "user-auth").resolve()
        assert settings.plugin_config_dir("user-auth") == (home / "config" / "plugins" / "user-auth").resolve()
    finally:
        settings_module.get_settings.cache_clear()


def test_explicit_data_dir_overrides_home_data_but_keeps_home_config(monkeypatch, tmp_path):
    home = tmp_path / "codeyun-home"
    custom = tmp_path / "custom-data"
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_HOME", str(home))
    monkeypatch.setenv("CODEYUN_DATA_DIR", str(custom))
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.home_dir == home.resolve()
        assert settings.config_dir == (home / "config").resolve()
        assert settings.data_dir == custom.resolve()
    finally:
        settings_module.get_settings.cache_clear()


def test_plugin_directories_share_standard_home_without_explicit_codeyun_home(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.delenv("CODEYUN_HOME", raising=False)
    if settings_module.sys.platform == "win32":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        plugin_home = settings_module.default_plugin_home_dir()
        assert settings.plugin_data_dir("user-auth") == plugin_home / "data" / "plugins" / "user-auth"
        assert settings.plugin_config_dir("user-auth") == plugin_home / "config" / "plugins" / "user-auth"
    finally:
        settings_module.get_settings.cache_clear()


def test_ocr_model_stays_warm_long_enough_for_scheduled_work(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("CODEYUN_OCR_IDLE_TIMEOUT_SECONDS", raising=False)
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.ocr_idle_timeout_seconds == 30 * 60
    finally:
        settings_module.get_settings.cache_clear()


def test_ocr_idle_timeout_remains_configurable(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CODEYUN_OCR_IDLE_TIMEOUT_SECONDS", "600")
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
        assert settings.ocr_idle_timeout_seconds == 600
    finally:
        settings_module.get_settings.cache_clear()
