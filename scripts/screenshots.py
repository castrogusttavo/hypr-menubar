#!/usr/bin/env python3
"""Redraws the menu screenshots in docs/img with invented data.

Run it from anywhere: it opens each menu in a headless Sway, so nothing appears on screen
and nothing of this machine's networks, devices or containers ends up in a picture.
Needs sway and grim.
"""
import builtins
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MENUS = ("control", "system", "docker", "ports", "wifi", "bluetooth", "battery", "calendar", "hotspot")
MICE = {"AA:01": ("AirPods Pro", "audio-headset", True, 82), "AA:02": ("MX Master 3S", "input-mouse", True, 45),
        "AA:03": ("Keychron K2", "input-keyboard", False, None)}
NEARBY = {"BB:01": "JBL Charge 5", "BB:02": "Galaxy Watch6"}


def containers():
    rows = [(f"shop-{n}", "running", "Up 3 hours", "shop", n) for n in ("db", "db-replica", "minio", "pgbouncer", "redis")]
    rows += [(f"blog-{n}", "exited", "Exited (0) 2 days ago", "blog", n) for n in ("db", "minio", "redis")]
    rows += [("a-very-long-loose-container-name", "running", "Up 5 minutes (unhealthy)", "", "")]
    return "".join("\t".join((f"id-{row[0]}", *row)) + "\n" for row in rows)


def answer(command):
    """What the system would print for a command, or None to really run it."""
    name, line = os.path.basename(command[0]), " ".join(command[1:])
    if name == "docker":
        return 'i\tshop-db\t0.0.0.0:5432->5432/tcp\n' if "Ports" in line else containers()
    if name == "ss":
        return ('LISTEN 0 5 0.0.0.0:3000 0.0.0.0:* users:(("node",pid=%d,fd=3))\n' % os.getpid()
                + "LISTEN 0 5 0.0.0.0:5432 0.0.0.0:*\nLISTEN 0 5 127.0.0.53%lo:53 0.0.0.0:*\n"
                + "LISTEN 0 5 127.0.0.1:631 0.0.0.0:*\n")
    if name == "iwctl":
        if line == "station list":
            return "  wlan0  connected\n"
        if line.endswith("known-networks list") or line == "known-networks list":
            return "  Office 5G    psk   x\n  Home    psk   x\n"
        if line.endswith("get-networks"):
            return ("  >  Office 5G              psk      ****\n     Home                   psk      ***\n"
                    "     Corner Cafe Guests     open     **\n     Neighbor_2G            psk      *\n")
        if line.startswith("device"):
            return "  Powered   on\n"
        return "  Connected network     Office 5G\n"
    if name == "iw":
        return "type managed\n"
    if name == "ip":
        return '[{"dev":"wlan0"}]' if "route" in line else '[{"addr_info":[{"local": "192.168.0.42"}]}]'
    if name == "bluetoothctl":
        if line == "show":
            return "Controller AA:00 laptop (public)\n\tPowered: yes\n"
        if line.startswith("devices"):
            names = {mac: d[0] for mac, d in MICE.items() if "Connected" not in line or d[2]}
            if line == "devices":
                names.update(NEARBY)
            return "".join(f"Device {mac} {n}\n" for mac, n in names.items())
        _, icon, connected, charge = MICE.get(command[-1], ("", "", False, None))
        level = f"Battery Percentage: 0x00 ({charge})\n" if charge else ""
        return f"Icon: {icon}\nConnected: {'yes' if connected else 'no'}\n{level}"
    if name == "wpctl":
        return "Volume: 0.40\n"
    if name == "brightnessctl":
        return "panel,backlight,62,62%,100\n"
    if name == "upower":
        return "  time to empty:  3.4 hours\n  capacity:  91%\n"
    if name == "powerprofilesctl":
        return "balanced\n" if line == "get" else "performance:\nbalanced:\npower-saver:\n"
    if name == "gsettings":
        return "'prefer-dark'\n"
    if name == "swaync-client":
        return "false\n"
    if name == "playerctl":
        return "Playing|||Night Drive|||Neon Harbor\n" if "-a" not in command else ""
    return None


def show(kind, scratch):
    """Opens one menu with every system answer faked."""
    real_run, real_open = subprocess.run, builtins.open

    def run(command, *args, **kwargs):
        text = answer([str(part) for part in command])
        if text is None:
            return real_run(command, *args, **kwargs)
        return subprocess.CompletedProcess(command, 0, text, "")

    def opened(path, *args, **kwargs):
        fake = {"/sys/class/power_supply/BAT0/capacity": "55\n", "/sys/class/power_supply/BAT0/status": "Discharging\n"}
        return io.StringIO(fake[path]) if path in fake else real_open(path, *args, **kwargs)

    subprocess.run, builtins.open = run, opened
    sys.path.insert(0, str(ROOT / "waybar"))
    sys.argv = ["popup.py", kind, "960"]
    import popup
    popup.hotspot.settings = lambda: {"ssid": "my-laptop", "password": "correct-horse"}
    popup.hotspot.NETWORK = Path(scratch)
    popup.main()


def crop(shot, target):
    """Keeps the card: the empty output around it is pure black, which becomes transparent."""
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    image = GdkPixbuf.Pixbuf.new_from_file(str(shot)).add_alpha(True, 0, 0, 0)
    pixels, stride = image.get_pixels(), image.get_rowstride()
    solid = [(x, y) for y in range(image.get_height()) for x in range(image.get_width()) if pixels[y * stride + x * 4 + 3]]
    left, right = min(x for x, _ in solid), max(x for x, _ in solid)
    top, bottom = min(y for _, y in solid), max(y for _, y in solid)
    image.new_subpixbuf(left, top, right - left + 1, bottom - top + 1).savev(str(target), "png", [], [])


def session(scratch):
    """Runs inside the headless compositor."""
    shot = Path(scratch).with_name("shot.png")
    for kind in MENUS:
        menu = subprocess.Popen([sys.executable, "-B", __file__, "--show", kind, scratch])
        time.sleep(3)
        subprocess.run(["grim", "-g", "790,28 340x800", str(shot)], check=True)
        crop(shot, ROOT / f"docs/img/menu-{kind}.png")
        if menu.poll() is not None:
            sys.exit(f"the {kind} menu closed by itself")
        menu.kill()
        menu.wait()


def main():
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        (base / "rt").mkdir(mode=0o700)
        (base / "sway.conf").write_text("output HEADLESS-1 resolution 1920x1080 bg #2e2a5c solid_color\ndefault_border none\n")
        inner = f"""
            sway -c '{base}/sway.conf' >'{base}/sway.log' 2>&1 & sway=$!
            sleep 1.5
            export WAYLAND_DISPLAY=$(ls '{base}/rt' | grep -E '^wayland-[0-9]+$' | head -1)
            '{sys.executable}' -B '{__file__}' --session '{base}/net'; status=$?
            kill $sway; wait $sway; exit $status
        """
        (base / "net").touch()
        # a home of its own, so the pictures show the font that ships here and no local theme
        home = base / "home"
        (home / ".local/share/fonts").mkdir(parents=True)
        shutil.copy(ROOT / "fonts/busca-icons.ttf", home / ".local/share/fonts")
        env = {k: v for k, v in os.environ.items()
               if k not in ("WAYLAND_DISPLAY", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "SWAYSOCK")}
        env.update(HOME=str(home), XDG_DATA_HOME=str(home / ".local/share"), XDG_CONFIG_HOME=str(home / ".config"),
                   XDG_CACHE_HOME=str(home / ".cache"), XDG_RUNTIME_DIR=str(base / "rt"), WLR_BACKENDS="headless", WLR_LIBINPUT_NO_DEVICES="1", LC_TIME="C")
        sys.exit(subprocess.run(["dbus-run-session", "sh", "-c", inner], env=env, timeout=150).returncode)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--show"]:
        show(*sys.argv[2:])
    elif sys.argv[1:2] == ["--session"]:
        session(sys.argv[2])
    else:
        main()
