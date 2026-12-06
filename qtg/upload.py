"""Opening the TikTok upload page in the right Brave profile.

Nothing is uploaded automatically: the browser opens on the upload page,
signed in as that account's profile, and Explorer shows the video so it can
be dragged onto the page.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .config import Account, ConfigError, UploadSettings

BRAVE_LOCATIONS = [
    r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe",
]
BRAVE_USER_DATA = r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data"


@dataclass(frozen=True)
class Profile:
    folder: str  # e.g. "Profile 1": what --profile-directory needs
    name: str  # e.g. "quran_2_listen": what Brave shows


def find_browser(setting: str) -> Path:
    if setting and setting.lower() != "auto":
        path = Path(os.path.expandvars(setting))
        if path.is_file():
            return path
        raise FileNotFoundError(f"Browser not found: {path} (check 'upload.browser' in settings.yaml)")
    for location in BRAVE_LOCATIONS:
        path = Path(os.path.expandvars(location))
        if path.is_file():
            return path
    found = shutil.which("brave")
    if found:
        return Path(found)
    raise FileNotFoundError("Brave was not found. Set 'upload.browser' in settings.yaml "
                            "to the full path of brave.exe.")


def user_data_dir(browser: Path) -> Path:
    # A portable/other Chromium browser keeps "User Data" next to its install;
    # for a normal Brave install it lives in LOCALAPPDATA.
    if "brave" in browser.name.lower():
        return Path(os.path.expandvars(BRAVE_USER_DATA))
    return browser.parent.parent / "User Data"


def list_profiles(browser: Path) -> list[Profile]:
    local_state = user_data_dir(browser) / "Local State"
    if not local_state.is_file():
        return []
    with open(local_state, encoding="utf-8") as file:
        cache = json.load(file).get("profile", {}).get("info_cache", {})
    return sorted((Profile(folder, info.get("name", folder)) for folder, info in cache.items()),
                  key=lambda p: p.folder)


def resolve_profile(account: Account, profiles: list[Profile]) -> Profile:
    """Find the account's profile by folder or display name (default: the account name)."""
    wanted = (account.browser_profile or account.name).strip().lower()
    for profile in profiles:
        if wanted in (profile.folder.lower(), profile.name.lower()):
            return profile
    known = ", ".join(f"'{p.name}' ({p.folder})" for p in profiles) or "none found"
    raise ConfigError(
        f"No Brave profile called '{account.browser_profile or account.name}' for account "
        f"'{account.name}'. Set 'browser_profile:' for this account in settings.yaml. "
        f"Profiles: {known}"
    )


def show_in_explorer(video: Path) -> None:
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(video)])
    else:
        subprocess.Popen(["xdg-open", str(video.parent)])


def play(video: Path) -> None:
    if sys.platform == "win32":
        os.startfile(video)  # noqa: S606 - opens the default video player
    else:
        subprocess.Popen(["xdg-open", str(video)])


def open_upload_page(settings: UploadSettings, account: Account, video: Optional[Path]) -> Profile:
    browser = find_browser(settings.browser)
    profile = resolve_profile(account, list_profiles(browser))
    subprocess.Popen([str(browser), f"--profile-directory={profile.folder}", settings.url])
    if video and settings.show_file:
        show_in_explorer(video)
    return profile


def copy_caption(settings: UploadSettings, video: Path) -> Optional[str]:
    """Copy the video's caption to the clipboard. Returns it (None when off)."""
    if not settings.copy_caption:
        return None
    from .caption import copy_to_clipboard, make_caption

    text = make_caption(video, settings.caption, settings.caption_without_reciter)
    copy_to_clipboard(text)
    return text


def latest_video(output_dir: Path) -> Optional[Path]:
    videos = [p for p in output_dir.glob("*/*.mp4") if ".temp-audio" not in p.name]
    return max(videos, key=lambda p: p.stat().st_mtime, default=None)
