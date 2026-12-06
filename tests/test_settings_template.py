"""A fresh clone has no settings.yaml: it is made from settings.example.yaml."""

import shutil

from qtg import config

EXAMPLE = config.ROOT / config.EXAMPLE_NAME


def test_first_load_creates_settings_from_the_example(tmp_path):
    shutil.copy(EXAMPLE, tmp_path / config.EXAMPLE_NAME)
    settings_file = tmp_path / "settings.yaml"

    settings = config.load(settings_file)

    assert settings_file.read_bytes() == EXAMPLE.read_bytes()
    assert settings.default_account == "my_account"
    assert "my_account" in settings.accounts


def test_existing_settings_are_never_overwritten(tmp_path):
    shutil.copy(EXAMPLE, tmp_path / config.EXAMPLE_NAME)
    settings_file = tmp_path / "settings.yaml"
    settings_file.write_text("default_account: mine\n", encoding="utf-8")

    assert config.ensure_settings(settings_file) is False
    assert settings_file.read_text(encoding="utf-8") == "default_account: mine\n"


def test_example_has_no_personal_accounts():
    text = EXAMPLE.read_text(encoding="utf-8")
    for name in ("quran_2_listen", "heartfeltrecitations", "verses_in_the_wind",
                 "recite_2_reflect", "quranic_tiktoks"):
        assert name not in text
