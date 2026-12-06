"""The tests use their own settings (tests/settings.test.yaml), not yours.

Paths in a settings file are relative to the file, so a copy goes next to the
real settings.yaml for the session (ignored by git, removed afterwards). This
runs before any test imports qtg, so config.SETTINGS_FILE already points at it.
"""

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST_SETTINGS = ROOT / "settings.test-run.yaml"

shutil.copy(Path(__file__).with_name("settings.test.yaml"), TEST_SETTINGS)
os.environ["QTG_SETTINGS"] = str(TEST_SETTINGS)


def pytest_sessionfinish(session, exitstatus):
    TEST_SETTINGS.unlink(missing_ok=True)
    for backup in ROOT.glob("settings.test-run.yaml*"):
        backup.unlink(missing_ok=True)
