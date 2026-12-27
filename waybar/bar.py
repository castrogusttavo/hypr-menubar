#!/usr/bin/env python3
"""Which items of the bar's right side stay visible; the rest sits behind the chevron.

bar.py pin NAME   keeps an item visible, or hides it again
bar.py apply      writes the layout without changing it
"""
import json
import subprocess
import sys
from pathlib import Path

# in the order they appear in the bar
ITEMS = ["tray", "custom/docker", "custom/ports", "custom/hotspot", "bluetooth", "network", "custom/cpu", "custom/night"]
# waybar's include cannot expand XDG_STATE_HOME, so the path is fixed on both sides
STATE = Path.home() / ".local/state/waybar"
PINNED = STATE / "pinned.json"
LAYOUT = STATE / "right.json"


def layout(pinned):
    hidden = [item for item in ITEMS if item not in pinned]
    right = []
    config = {}
    if hidden:
        right.append("group/hidden")
        config["group/hidden"] = {
            "orientation": "inherit",
            "drawer": {
                "click-to-reveal": True,
                "hide-leader-when-expanded": True,
                "transition-left-to-right": False,
                "transition-duration": 200,
            },
            # the first one opens the drawer; the last one, inside it, closes it
            "modules": ["custom/chevron", *hidden, "custom/chevron-close"],
        }
    right += [item for item in ITEMS if item in pinned]
    right += ["custom/control-center", "battery", "custom/clock"]
    return {"modules-right": right, **config}


def pinned():
    try:
        return [item for item in json.loads(PINNED.read_text()) if item in ITEMS]
    except (OSError, ValueError):
        return []


def write(path, data):
    temporary = path.with_suffix(".new")
    temporary.write_text(json.dumps(data, indent=2))
    temporary.replace(path)


def main(argv):
    items = pinned()
    if argv[:1] == ["pin"] and len(argv) == 2 and argv[1] in ITEMS:
        items = [i for i in items if i != argv[1]] if argv[1] in items else [*items, argv[1]]
    elif argv != ["apply"]:
        sys.exit(__doc__)
    STATE.mkdir(parents=True, exist_ok=True)
    write(PINNED, items)
    write(LAYOUT, layout(items))
    if argv[0] == "pin":
        subprocess.run(["pkill", "-SIGUSR2", "-x", "waybar"], check=False)


if __name__ == "__main__":
    main(sys.argv[1:])
