"""Turns the Wi-Fi card into an access point through iwd, with no GTK in it.

DHCP, DNS and NAT come from systemd-networkd, set up once by hotspot-setup.sh.
"""
import json
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

CONFIG = Path.home() / ".config/waybar/hotspot.json"
NETWORK = Path("/etc/systemd/network/10-hotspot.network")
# no look-alike characters: the password gets typed by hand on a phone
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def run(*command, timeout=15):
    """(worked, output)."""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except (FileNotFoundError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    return done.returncode == 0, done.stdout + done.stderr


def device():
    return min((path.name for path in Path("/sys/class/net").glob("wl*")), default="wlan0")


def settings():
    """Name and password, created on first use and readable only by you."""
    try:
        found = json.loads(CONFIG.read_text())
        if found["ssid"] and len(found["password"]) >= 8:
            return found
    except (OSError, ValueError, KeyError, TypeError):
        pass
    made = {"ssid": socket.gethostname(), "password": "".join(secrets.choice(ALPHABET) for _ in range(12))}
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        json.dump(made, handle, indent=2)
    return made


def shared_from(routes):
    """The interface that has internet besides the card itself, or None."""
    return next((route["dev"] for route in routes if route.get("dev") != device()), None)


def status():
    wlan = device()
    active = "type AP" in run("iw", "dev", wlan, "info")[1]
    clients = run("iw", "dev", wlan, "station", "dump")[1].count("Station ") if active else 0
    try:
        routes = json.loads(run("ip", "-json", "route", "show", "default")[1])
    except ValueError:
        routes = []
    return {"active": active, "clients": clients, "upstream": shared_from(routes), "ready": NETWORK.exists()}


def stop():
    wlan = device()
    run("iwctl", "ap", wlan, "stop")
    worked, output = run("iwctl", "device", wlan, "set-property", "Mode", "station")
    return None if worked else last_line(output)


def last_line(output):
    lines = output.strip().splitlines()
    return lines[-1] if lines else "iwd refused"


def start():
    """Returns the error. A failure puts the card back to joining networks."""
    wlan, wanted = device(), settings()
    worked, output = run("iwctl", "device", wlan, "set-property", "Mode", "ap")
    if not worked:
        return last_line(output)
    for _ in range(5):
        time.sleep(0.6)  # the access point interface takes a moment to show up in iwd
        worked, output = run("iwctl", "ap", wlan, "start", wanted["ssid"], wanted["password"])
        if worked:
            return None
    stop()
    return last_line(output)
