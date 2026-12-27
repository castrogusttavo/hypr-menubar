#!/usr/bin/env python3
"""Picks the colour of the bar's text from the wallpaper behind it: the bar has no background.

Writes wall.css next to this script's link, from the average of the wallpaper's top strip.
"""
import os
import re
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402

CONFIG = Path.home() / ".config"
FALLBACK = (22, 22, 24)
LIGHT_FROM = 0.18  # above this, dark text contrasts more than white
TEXT_LUMINANCE = 0.015


def wallpaper():
    found = re.search(r"^\s*path\s*=\s*(.+?)\s*$", (CONFIG / "hypr/hyprpaper.conf").read_text(), re.M)
    return os.path.expanduser(found.group(1))


def average(path):
    """Mean colour of the top twentieth of the picture, where the bar sits."""
    picture = GdkPixbuf.Pixbuf.new_from_file_at_size(path, 320, 320)
    strip = picture.new_subpixbuf(0, 0, picture.get_width(), max(1, picture.get_height() // 20))
    pixels, step, row = strip.get_pixels(), strip.get_n_channels(), strip.get_rowstride()
    total, count = [0, 0, 0], strip.get_width() * strip.get_height()
    for y in range(strip.get_height()):
        for x in range(strip.get_width()):
            for channel in range(3):
                total[channel] += pixels[y * row + x * step + channel]
    return tuple(value // count for value in total)


def luminance(colour):
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (v / 255 for v in colour)]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def text_colours(colour):
    """A very dark shade of the wallpaper over a light one, white over a dark one."""
    if luminance(colour) < LIGHT_FROM:
        return {"fg": "#ffffff"}
    shade = colour
    while luminance(shade) > TEXT_LUMINANCE:
        shade = tuple(int(v * 0.95) for v in shade)
    return {"fg": "#%02x%02x%02x" % shade, "peach": "#8a3b00", "red": "#9c0f2a"}


def css(colour):
    return "".join(f"@define-color {name} {value};\n" for name, value in text_colours(colour).items())


def main():
    try:
        colour = average(wallpaper())
    except Exception as error:  # the bar must start with or without a wallpaper
        print(f"wallcolor: {error}")
        colour = FALLBACK
    (CONFIG / "waybar/wall.css").write_text(css(colour))


if __name__ == "__main__":
    main()
