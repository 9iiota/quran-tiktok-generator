"""Native Open / Save dialogs (the GUI's server runs on this computer)."""

from __future__ import annotations

from typing import Optional

YAML_TYPES = [("Settings", "*.yaml *.yml"), ("All files", "*.*")]


def _root():
    import tkinter

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    return root


def open_file(title: str, filetypes=YAML_TYPES) -> Optional[str]:
    from tkinter import filedialog

    root = _root()
    try:
        return filedialog.askopenfilename(title=title, filetypes=filetypes) or None
    finally:
        root.destroy()


def save_file(title: str, initial: str, filetypes=YAML_TYPES) -> Optional[str]:
    from tkinter import filedialog

    root = _root()
    try:
        return filedialog.asksaveasfilename(title=title, initialfile=initial, defaultextension=".yaml",
                                            filetypes=filetypes) or None
    finally:
        root.destroy()
