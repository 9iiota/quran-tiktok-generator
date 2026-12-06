"""The TikTok caption for a rendered video, and copying it to the clipboard.

The caption is built from the video's file name, so it also works for older
videos and for 'qtg upload <file>':

    Al-An'am (6.160-165) - Maher Al-Muaiqly - quran_2_listen en 2026-11-21 21.33.46.mp4
    -> Al-An'am (6:160-165) - Maher Al-Muaiqly
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Optional

from .library import HIDDEN_RECITER_NAMES

NAME = re.compile(r"^(?P<surah>.+?) \((?P<chapter>\d+)\.(?P<verses>\d+(?:-\d+)?)\) - (?P<rest>.+)$")
# What follows the reciter: " - account lang date time" (v2) or " account lang date time" (v1).
SUFFIX = re.compile(r"(?:\s+-)?\s+\S+\s+[a-z]{2,3}\s+[\d.\- ]+$")


def parse_video_name(video: Path) -> Optional[dict]:
    match = NAME.match(video.stem)
    if not match:
        return None
    reciter = SUFFIX.sub("", match.group("rest")).strip()
    return {
        "surah": match.group("surah"),
        "chapter": match.group("chapter"),
        "verses": match.group("verses"),
        "reciter": None if reciter.lower() in HIDDEN_RECITER_NAMES else reciter,
    }


def make_caption(video: Path, template: str, template_without_reciter: str) -> str:
    """Fill in the caption template; falls back to the file name."""
    info = parse_video_name(video)
    if info is None:
        return video.stem
    chosen = template if info["reciter"] else template_without_reciter
    return chosen.format(**{k: v or "" for k, v in info.items()}).strip()


def copy_to_clipboard(text: str) -> None:
    """Put text on the Windows clipboard (Unicode-safe, no extra packages)."""
    if sys.platform != "win32":
        raise OSError("Copying to the clipboard is only supported on Windows")
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]

    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    data = text.encode("utf-16-le") + b"\x00\x00"

    for _ in range(10):  # another program may hold the clipboard for a moment
        if user32.OpenClipboard(None):
            break
        import time
        time.sleep(0.05)
    else:
        raise OSError("The clipboard is in use by another program")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            raise OSError("Could not allocate clipboard memory")
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise OSError("Could not set the clipboard")
    finally:
        user32.CloseClipboard()
