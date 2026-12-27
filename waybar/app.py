#!/usr/bin/env python3
"""Waybar module: the name of the focused app, updated from Hyprland's event socket."""
import configparser
import json
import os
import socket
import subprocess
from pathlib import Path

EVENTS = ("activewindow>>", "closewindow>>", "workspace>>", "focusedmon>>")


def data_dirs():
    home = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [Path(home), *(Path(entry) for entry in system.split(":") if entry)]


def app_names():
    """Window class (lowercased) to the name in its desktop entry; the user's entries win."""
    names = {}
    for directory in data_dirs():
        for path in sorted((directory / "applications").glob("*.desktop")):
            entry = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                entry.read(path, encoding="utf-8")
                section = entry["Desktop Entry"]
                name = section["name"]
            except (configparser.Error, KeyError, UnicodeDecodeError, OSError):
                continue
            for key in (section.get("startupwmclass"), path.stem, path.stem.rsplit(".", 1)[-1]):
                if key:
                    names.setdefault(key.lower(), name)
    return names


def focused(names):
    try:
        output = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True, timeout=2).stdout
        window = json.loads(output)
        window_class = window.get("class") or window.get("initialClass") or ""
    except (OSError, ValueError, subprocess.SubprocessError):
        window_class = ""
    if not window_class:
        return "Desktop"
    return names.get(window_class.lower(), window_class.rsplit(".", 1)[-1].title())


def emit(names):
    text = focused(names).replace("&", "&amp;").replace("<", "&lt;")
    print(json.dumps({"text": text}), flush=True)


def main():
    names = app_names()
    emit(names)
    runtime = os.environ["XDG_RUNTIME_DIR"]
    signature = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    with socket.socket(socket.AF_UNIX) as events:
        events.connect(f"{runtime}/hypr/{signature}/.socket2.sock")
        for line in events.makefile(encoding="utf-8", errors="replace"):
            if line.startswith(EVENTS):
                emit(names)


if __name__ == "__main__":
    main()
