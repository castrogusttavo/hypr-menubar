#!/usr/bin/env python3
"""Menus suspensos visuais da waybar: control | notch | docker | ports | hotspot | bluetooth | wifi | battery | calendar.

Uso: popup.py <kind>   (chamar de novo com o mesmo kind fecha o menu)
"""
import calendar
import datetime
import hashlib
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell, Pango, PangoCairo  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import containers  # noqa: E402
import hotspot  # noqa: E402
import markdown  # noqa: E402
import mediaart  # noqa: E402
import metrics  # noqa: E402
import ports  # noqa: E402

KIND = sys.argv[1] if len(sys.argv) > 1 else "control"
BAR_H = 30          # altura reservada da waybar
CARD_W = 320
NOTCH_W = 680
PIDFILE = f"/run/user/{os.getuid()}/waybar-popup{'-pip' if KIND == 'media-pip' else ''}.pid"

# "Busca Icons", built by design/icons.mjs: the codepoint is the position in bar-icons.json
def icon(position):
    return chr(0x100000 + position)


G = {
    "docker": icon(62),
    "stop": icon(63),
    "restart": icon(64),
    "logs": icon(65),
    "terminal": icon(66),
    "chevron_down": icon(67),
    "ports": icon(70),
    "open": icon(71),
    "copy": icon(72),
    "calendar": icon(68),
    "hotspot": icon(73),
    "camera": icon(60),
    "control": icon(57),
    "theme": icon(58),
    "dnd": icon(59),
    "bt_searching": icon(55),
    "bat_warning": icon(54),
    "bt": icon(0),
    "bt_off": icon(1),
    "bt_conn": icon(2),
    "scan": icon(3),
    "headset": icon(27),
    "speaker": icon(28),
    "kbd": icon(29),
    "mouse": icon(30),
    "phone": icon(31),
    "pad": icon(32),
    "monitor": icon(33),
    "watch": icon(34),
    "plus": icon(35),
    "wifi_off": icon(61),
    "lock": icon(36),
    "check": icon(37),
    "mute": icon(13),
    "mic": icon(14),
    "mic_off": icon(15),
    "sun": icon(39),
    "charge": icon(21),
    "plug": icon(22),
    "prev": icon(40),
    "next": icon(41),
    "play": icon(42),
    "pause": icon(43),
    "pin": icon(44),
    "close": icon(38),
    "mini": icon(45),
    "maxi": icon(46),
    "note": icon(47),
    "saver": icon(48),
    "balanced": icon(49),
    "performance": icon(50),
    "error": icon(38),
    "chevron_left": icon(51),
    "chevron_right": icon(52),
    "cpu": icon(23),
    "ram": icon(24),
    "disk": icon(25),
    "temp": icon(26),
    "wifi": [icon(i) for i in range(4, 8)],
    "vol": [icon(i) for i in range(10, 13)],
    "battery": [icon(i) for i in range(16, 21)],
}


# ---------------------------------------------------------------- utilidades
def sh(cmd, timeout=10):
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""


def spawn(cmd):
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def bg(fn, cb=None):
    def run():
        r = fn()
        if cb:
            GLib.idle_add(lambda: (cb(r), False)[1])
    threading.Thread(target=run, daemon=True).start()


def label(text, css=None, ellipsize=False, xalign=0.5):
    l = Gtk.Label(label=text)
    l.set_xalign(xalign)
    if css:
        l.get_style_context().add_class(css)
    if ellipsize:
        l.set_ellipsize(Pango.EllipsizeMode.END)
        l.set_max_width_chars(24)
    return l


def hbox(spacing=10):
    return Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)


def vbox(spacing=6):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def flat_button(child, css="row"):
    b = Gtk.Button()
    b.set_relief(Gtk.ReliefStyle.NONE)
    b.set_focus_on_click(False)
    b.add(child)
    b.get_style_context().add_class(css)
    return b


def make_scale(value_changed, lo=0, hi=100):
    s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 1)
    s.set_draw_value(False)
    s.set_hexpand(True)
    s.dragging = False
    s.updating = False

    def press(*_):
        s.dragging = True
        return False

    def release(*_):
        s.dragging = False
        return False

    s.connect("button-press-event", press)
    s.connect("button-release-event", release)
    s.connect("value-changed", lambda w: None if w.updating else value_changed(w.get_value()))
    return s


def set_scale(s, v):
    if s.dragging:
        return
    s.updating = True
    s.set_value(v)
    s.updating = False


def header(glyph, title, switch=None):
    h = hbox(12)
    h.pack_start(label(glyph, "big-glyph"), False, False, 0)
    h.pack_start(label(title, "title", xalign=0), True, True, 0)
    if switch is not None:
        switch.set_valign(Gtk.Align.CENTER)
        h.pack_end(switch, False, False, 0)
    return h


def scrolled(child, max_h=260):
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sw.set_propagate_natural_height(True)
    sw.set_max_content_height(max_h)
    sw.add(child)
    sw.max_h = max_h
    return sw


def fit(sw, n, row_h=44):
    sw.set_min_content_height(min(sw.max_h, max(1, n) * row_h))


def grow(sw, rows):
    """A ScrolledWindow inside a Gtk.Fixed does not grow with its content on its own."""
    sw.set_min_content_height(min(sw.max_h, rows.get_preferred_height_for_width(CARD_W - 36)[1]))


def clear(box):
    for c in box.get_children():
        box.remove(c)


def wifi_power(device, on):
    """Radio off goes through rfkill, which is what lets the bar tell it from no network."""
    if not on:
        return ["rfkill", "block", "wlan"]
    return ["sh", "-c", 'rfkill unblock wlan && iwctl device "$1" set-property Powered on', "sh", device]


def section(text):
    return label(text.upper(), "section", xalign=0)


def stats(*captions):
    """A row of cards, each with a caption over the value that matters."""
    row, values = hbox(8), []
    row.set_homogeneous(True)
    for caption in captions:
        card = vbox(2)
        card.get_style_context().add_class("notebox")
        card.pack_start(label(caption, "small"), False, False, 0)
        value = label("\u2013", "stat", True)
        value.set_max_width_chars(12)
        card.pack_start(value, False, False, 0)
        row.pack_start(card, True, True, 0)
        values.append(value)
    return row, values


def footer(panel):
    panel.pack_start(Gtk.Separator(), False, False, 0)
    line = label("", "small", xalign=0)
    panel.pack_start(line, False, False, 0)
    return line


# --------------------------------------------------------------------- SOM
def volume(target):
    out = sh(["wpctl", "get-volume", target])
    m = re.search(r"([\d.]+)", out)
    return (float(m.group(1)) * 100 if m else 0), "MUTED" in out


# --------------------------------------------------------------- BLUETOOTH
class BluetoothPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.sig = None
        self.busy = set()
        self.scanning = False
        self.powered = False
        self.switch = Gtk.Switch()
        self.switch.connect("state-set", self.on_switch)
        self.scan_btn = flat_button(label(G["scan"], "glyph"), "icon-btn")
        self.scan_btn.connect("clicked", self.scan)
        h = header(G["bt"], "Bluetooth", self.switch)
        self.state_icon = h.get_children()[0]
        h.pack_end(self.scan_btn, False, False, 6)
        self.pack_start(h, False, False, 0)
        row, (self.connected_value, self.paired_value) = stats("Connected", "Paired")
        self.pack_start(row, False, False, 0)
        self.list = vbox(2)
        self.sw = scrolled(self.list, 280)
        self.pack_start(self.sw, False, False, 0)
        self.refresh()

    def on_switch(self, sw, state):
        if state != self.powered:
            spawn(["bluetoothctl", "power", "on" if state else "off"])
            self.powered = state
            GLib.timeout_add(700, self.refresh_once)
        return False

    def scan(self, *_):
        if self.scanning or not self.powered:
            return
        self.scanning = True
        self.scan_btn.get_style_context().add_class("spin")
        self.state_icon.set_text(G["bt_searching"])
        def done(_):
            self.scanning = False
            self.scan_btn.get_style_context().remove_class("spin")
            self.refresh()
        bg(lambda: sh(["bluetoothctl", "--timeout", "8", "scan", "on"], 15), done)

    @staticmethod
    def glyph_for(icon):
        icon = icon or ""
        if "headset" in icon or "headphone" in icon:
            return G["headset"]
        if "audio" in icon:
            return G["speaker"]
        if "keyboard" in icon:
            return G["kbd"]
        if "mouse" in icon:
            return G["mouse"]
        if "phone" in icon:
            return G["phone"]
        if "gaming" in icon:
            return G["pad"]
        return G["bt"]

    def fetch(self):
        powered = "Powered: yes" in sh(["bluetoothctl", "show"])
        paired = {}
        for line in sh(["bluetoothctl", "devices", "Paired"]).splitlines():
            m = re.match(r"Device (\S+) (.+)", line)
            if m:
                paired[m.group(1)] = m.group(2)
        everything = {}
        if powered:
            for line in sh(["bluetoothctl", "devices"]).splitlines():
                m = re.match(r"Device (\S+) (.+)", line)
                if m and m.group(1) not in paired:
                    # ignora dispositivos sem nome (endereço como nome)
                    if m.group(2).replace("-", ":") != m.group(1):
                        everything[m.group(1)] = m.group(2)
        devs = []
        for mac, name in paired.items():
            info = sh(["bluetoothctl", "info", mac])
            icon = re.search(r"Icon: (\S+)", info)
            bat = re.search(r"Battery Percentage: 0x\w+ \((\d+)\)", info)
            devs.append((mac, name, self.glyph_for(icon.group(1) if icon else ""),
                         "Connected: yes" in info, int(bat.group(1)) if bat else None, True))
        devs.sort(key=lambda d: not d[3])
        for mac, name in everything.items():
            devs.append((mac, name, G["bt"], False, None, False))
        return powered, devs

    def apply(self, data):
        powered, devs = data
        self.powered = powered
        if self.switch.get_active() != powered:
            self.switch.handler_block_by_func(self.on_switch)
            self.switch.set_active(powered)
            self.switch.handler_unblock_by_func(self.on_switch)
        self.scan_btn.set_sensitive(powered)
        connected = any(device[3] for device in devs)
        names = [device[1] for device in devs if device[3]]
        self.connected_value.set_text(names[0] if len(names) == 1 else str(len(names)) if names else "None")
        self.paired_value.set_text(str(sum(1 for device in devs if device[5])))
        self.state_icon.set_text(G["bt_off"] if not powered else G["bt_searching"] if self.scanning else
                                 G["bt_conn"] if connected else G["bt"])
        sig = (powered, tuple(devs), tuple(sorted(self.busy)), self.scanning)
        if sig == self.sig:
            return
        self.sig = sig
        clear(self.list)
        fit(self.sw, len(devs) + 1 if powered and devs else 2)
        if not powered:
            self.list.pack_start(label(G["bt_off"], "empty-glyph"), False, False, 24)
        elif not devs:
            self.list.pack_start(label(G["bt_searching" if self.scanning else "scan"], "empty-glyph"), False, False, 24)
        group = None
        for mac, name, g, conn, bat, is_paired in devs:
            if is_paired != group:
                group = is_paired
                self.list.pack_start(section("My devices" if is_paired else "Nearby"), False, False, 4)
            row = hbox(12)
            row.pack_start(label(g, "glyph accent" if conn else "glyph"), False, False, 0)
            row.pack_start(label(name, None, True, 0), True, True, 0)
            if mac in self.busy:
                row.pack_end(label("…", "glyph"), False, False, 0)
            elif not is_paired:
                row.pack_end(label(G["plus"], "glyph dim"), False, False, 0)
            else:
                if bat is not None:
                    row.pack_end(label(f"{bat}%", "pill"), False, False, 0)
                if conn:
                    row.pack_end(label(G["check"], "glyph accent"), False, False, 0)
            b = flat_button(row)
            if conn:
                b.get_style_context().add_class("active")
            b.connect("clicked", lambda _b, m=mac, c=conn, p=is_paired: self.toggle(m, c, p))
            self.list.pack_start(b, False, False, 0)
        self.list.show_all()

    def toggle(self, mac, conn, is_paired):
        if mac in self.busy:
            return
        self.busy.add(mac)
        self.refresh()

        def work():
            if conn:
                sh(["bluetoothctl", "disconnect", mac], 15)
            else:
                if not is_paired:
                    sh(["bluetoothctl", "pair", mac], 25)
                    sh(["bluetoothctl", "trust", mac])
                sh(["bluetoothctl", "connect", mac], 20)

        def done(_):
            self.busy.discard(mac)
            self.refresh()
        bg(work, done)

    def refresh_once(self):
        self.refresh()
        return False

    def refresh(self):
        bg(self.fetch, self.apply)
        return True


# -------------------------------------------------------------------- WI-FI
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class WifiPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.sig = None
        self.busy = None
        self.failed = None
        self.dev = "wlan0"
        self.powered = True
        self.switch = Gtk.Switch()
        self.switch.connect("state-set", self.on_switch)
        self.pack_start(header(G["wifi"][3], "Wi-Fi", self.switch), False, False, 0)
        row, (self.network_value, self.signal_value) = stats("Network", "Signal")
        self.pack_start(row, False, False, 0)
        self.pack_start(section("Networks"), False, False, 0)
        self.list = vbox(2)
        self.sw = scrolled(self.list, 300)
        self.pack_start(self.sw, False, False, 0)

        self.pass_box = hbox(8)
        self.pass_box.pack_start(label(G["lock"], "glyph"), False, False, 0)
        self.entry = Gtk.Entry()
        self.entry.set_visibility(False)
        self.entry.set_hexpand(True)
        self.entry.connect("activate", lambda *_: self.submit_pass())
        self.pass_box.pack_start(self.entry, True, True, 0)
        go = flat_button(label(G["check"], "glyph accent"), "icon-btn")
        go.connect("clicked", lambda *_: self.submit_pass())
        self.pass_box.pack_start(go, False, False, 0)
        self.pass_ssid = None
        self.pack_start(self.pass_box, False, False, 0)
        self.address = footer(self)

        bg(lambda: sh(["iwctl", "station", "list"]), self.found_dev)
        GLib.timeout_add(300, lambda: (spawn(["iwctl", "station", self.dev, "scan"]), False)[1])
        self.refresh()

    def found_dev(self, out):
        m = re.search(r"(wl\w+)", ANSI.sub("", out))
        if m:
            self.dev = m.group(1)

    def show_pass(self, ssid):
        self.pass_ssid = ssid
        self.entry.set_text("")
        self.entry.set_placeholder_text(ssid)
        self.pass_box.show_all()
        self.entry.grab_focus()

    def on_switch(self, sw, state):
        if state != self.powered:
            spawn(wifi_power(self.dev, state))
            self.powered = state
            GLib.timeout_add(1500, self.refresh_once)
        return False

    def submit_pass(self):
        pw, ssid = self.entry.get_text(), self.pass_ssid
        if not pw or not ssid:
            return
        self.pass_box.hide()
        self.connect_to(ssid, pw)

    def connect_to(self, ssid, pw=None):
        self.busy, self.failed = ssid, None
        self.refresh()

        def work():
            cmd = ["iwctl"] + ([f"--passphrase={pw}"] if pw else []) + ["station", self.dev, "connect", ssid]
            return sh(cmd, 30).strip() == "" and "connected" in ANSI.sub("", sh(["iwctl", "station", self.dev, "show"]))

        def done(ok):
            self.busy = None
            self.failed = None if ok else ssid
            self.refresh()
        bg(work, done)

    def fetch(self):
        show = ANSI.sub("", sh(["iwctl", "station", self.dev, "show"]))
        dev = ANSI.sub("", sh(["iwctl", "device", self.dev, "show"]))
        powered = bool(re.search(r"Powered\s+on", dev))
        known = set()
        for line in ANSI.sub("", sh(["iwctl", "known-networks", "list"])).splitlines():
            m = re.match(r"^\s{2}(.+?)\s{2,}(psk|open|8021x|wep)\b", line)
            if m:
                known.add(m.group(1).strip())
        nets = []
        if powered:
            for line in ANSI.sub("", sh(["iwctl", "station", self.dev, "get-networks"])).splitlines():
                m = re.match(r"^\s*(>)?\s*(.+?)\s{2,}(psk|open|8021x|wep)\s+(\*+)", line)
                if m:
                    nets.append((m.group(2).strip(), m.group(3), len(m.group(4)), bool(m.group(1))))
        return powered, nets, known

    def apply(self, data):
        powered, nets, known = data
        self.powered = powered
        if self.switch.get_active() != powered:
            self.switch.handler_block_by_func(self.on_switch)
            self.switch.set_active(powered)
            self.switch.handler_unblock_by_func(self.on_switch)
        current = next((n for n in nets if n[3]), None)
        self.network_value.set_text(current[0] if current else "Off" if not powered else "None")
        self.signal_value.set_text(("Weak", "Fair", "Good", "Strong")[max(0, min(3, current[2] - 1))] if current else "\u2013")
        found = re.search(r'"local":\s*"([\d.]+)"', sh(["ip", "-json", "-4", "address", "show", self.dev]))
        self.address.set_text(f"IP {found.group(1)}" if found else "Not connected")
        sig = (powered, tuple(nets), self.busy, self.failed)
        if sig == self.sig:
            return
        self.sig = sig
        clear(self.list)
        fit(self.sw, len(nets) if powered and nets else 2)
        if not powered:
            self.list.pack_start(label(G["wifi_off"], "empty-glyph"), False, False, 24)
        for ssid, sec, sig_n, conn in nets:
            row = hbox(12)
            row.pack_start(label(G["wifi"][max(0, min(3, sig_n - 1))], "glyph accent" if conn else "glyph"), False, False, 0)
            row.pack_start(label(ssid, None, True, 0), True, True, 0)
            if self.busy == ssid:
                row.pack_end(label("…", "glyph"), False, False, 0)
            elif self.failed == ssid:
                row.pack_end(label(G["error"], "glyph err"), False, False, 0)
            elif conn:
                row.pack_end(label(G["check"], "glyph accent"), False, False, 0)
            elif sec != "open" and ssid not in known:
                row.pack_end(label(G["lock"], "glyph dim"), False, False, 0)
            b = flat_button(row)
            if conn:
                b.get_style_context().add_class("active")
            b.connect("clicked", lambda _b, s=ssid, c=conn, sc=sec, k=(ssid in known): self.click(s, c, sc, k))
            self.list.pack_start(b, False, False, 0)
        self.list.show_all()

    def click(self, ssid, conn, sec, is_known):
        self.pass_box.hide()
        if conn:
            spawn(["iwctl", "station", self.dev, "disconnect"])
            GLib.timeout_add(1200, self.refresh_once)
        elif sec == "open" or is_known:
            self.connect_to(ssid)
        else:
            self.show_pass(ssid)

    def refresh_once(self):
        self.refresh()
        return False

    def refresh(self):
        bg(self.fetch, self.apply)
        return True


# ------------------------------------------------------------------ BATERIA
class BatteryPanel(Gtk.Box):
    PROFILES = {"power-saver": ("saver", "Saver"), "balanced": ("balanced", "Balanced"),
                "performance": ("performance", "Performance")}

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        top = header(G["battery"][4], "Battery")
        self.state_l = label("", "pill")
        self.state_l.set_valign(Gtk.Align.CENTER)
        top.pack_end(self.state_l, False, False, 0)
        self.pack_start(top, False, False, 0)
        row, (self.pct_l, self.time_l) = stats("Charge", "Time left")
        self.time_caption = row.get_children()[1].get_children()[0]
        self.pack_start(row, False, False, 0)
        self.level = Gtk.LevelBar()
        self.level.get_style_context().add_class("battery")
        self.pack_start(self.level, False, False, 0)

        self.pack_start(section("Power mode"), False, False, 0)
        self.prof_btns = {}
        modes = hbox(8)
        modes.set_homogeneous(True)
        have = sh(["powerprofilesctl", "list"])
        for name, (glyph, text) in self.PROFILES.items():
            if name not in have:
                continue
            content = vbox(2)
            content.pack_start(label(G[glyph], "profile-glyph"), False, False, 0)
            content.pack_start(label(text, "small"), False, False, 0)
            b = flat_button(content, "profile")
            b.connect("clicked", lambda _b, n=name: (spawn(["powerprofilesctl", "set", n]), GLib.timeout_add(300, self.refresh_once)))
            self.prof_btns[name] = b
            modes.pack_start(b, True, True, 0)
        self.pack_start(modes, False, False, 0)

        self.pack_start(section("Display"), False, False, 0)
        self.b_scale = make_scale(lambda v: spawn(["brightnessctl", "set", f"{max(5, int(v))}%"]))
        br = hbox(10)
        br.pack_start(label(G["sun"], "glyph"), False, False, 0)
        br.pack_start(self.b_scale, True, True, 0)
        self.pack_start(br, False, False, 0)
        self.health = footer(self)
        self.refresh()

    def fetch(self):
        base = "/sys/class/power_supply/BAT0/"
        try:
            pct = int(open(base + "capacity").read())
            status = open(base + "status").read().strip()
        except Exception:
            pct, status = 0, "Unknown"
        info = sh(["upower", "-i", "/org/freedesktop/UPower/devices/battery_BAT0"])
        m = re.search(r"time to (?:empty|full):\s+([\d.,]+)\s+(\w+)", info)
        t = ""
        if m:
            unit = {"hours": "h", "minutes": "min", "seconds": "s"}.get(m.group(2), m.group(2))
            t = f"{m.group(1).replace(',', '.')} {unit}"
        health = re.search(r"capacity:\s+([\d.,]+)%", info)
        prof = sh(["powerprofilesctl", "get"]).strip()
        bm = sh(["brightnessctl", "-m"]).split(",")
        br = int(bm[3].strip("%")) if len(bm) > 3 else 100
        return pct, status, t, prof, br, health.group(1).replace(",", ".") if health else None

    def apply(self, data):
        pct, status, t, prof, br, health = data
        self.pct_l.set_text(f"{pct}%")
        self.time_l.set_text(t or "\u2013")
        self.time_caption.set_text("Time to full" if status == "Charging" else "Time left")
        self.level.set_value(pct / 100)
        self.state_l.set_text({"Charging": "Charging", "Discharging": "On battery"}.get(status, "Plugged in"))
        context = self.state_l.get_style_context()
        (context.add_class if status == "Discharging" and pct <= 20 else context.remove_class)("warn")
        self.health.set_text(f"Battery health {float(health):.0f}%" if health else "")
        for name, b in self.prof_btns.items():
            context = b.get_style_context()
            (context.add_class if name == prof else context.remove_class)("active")
        set_scale(self.b_scale, br)

    def refresh_once(self):
        self.refresh()
        return False

    def refresh(self):
        bg(self.fetch, self.apply)
        return True


# ------------------------------------------------------------------ AGENDA


# spelled out: the interface is in English while the locale is not
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")


class CalendarPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.today = datetime.date.today()
        self.year, self.month = self.today.year, self.today.month

        top = header(G["calendar"], "Calendar")
        top.pack_end(label(DAYS[self.today.weekday()], "small"), False, False, 0)
        self.pack_start(top, False, False, 0)
        row, (day, week) = stats("Today", "Week")
        day.set_text(f"{MONTHS[self.today.month - 1][:3]} {self.today.day}")
        week.set_text(str(self.today.isocalendar()[1]))
        self.pack_start(row, False, False, 0)

        nav = hbox(4)
        prev = flat_button(label(G["chevron_left"], "glyph"), "icon-btn")
        nxt = flat_button(label(G["chevron_right"], "glyph"), "icon-btn") 
        prev.connect("clicked", lambda *_: self.shift(-1))
        nxt.connect("clicked", lambda *_: self.shift(1))
        self.title = label("", "title")
        tb = flat_button(self.title, "icon-btn")
        tb.set_hexpand(True)
        tb.connect("clicked", lambda *_: self.goto_today())
        nav.pack_start(prev, False, False, 0)
        nav.pack_start(tb, True, True, 0)
        nav.pack_start(nxt, False, False, 0)
        self.pack_start(nav, False, False, 0)

        self.grid = Gtk.Grid()
        self.grid.set_column_homogeneous(True)
        self.grid.set_row_spacing(2)
        self.pack_start(self.grid, False, False, 0)
        left = (datetime.date(self.today.year, 12, 31) - self.today).days
        footer(self).set_text(f"{left} days left in {self.today.year}")
        self.build()

    def shift(self, d):
        m = self.month - 1 + d
        self.year += m // 12
        self.month = m % 12 + 1
        self.build()

    def goto_today(self):
        self.year, self.month = self.today.year, self.today.month
        self.build()

    def build(self):
        for c in self.grid.get_children():
            self.grid.remove(c)
        self.title.set_text(f"{MONTHS[self.month - 1]} {self.year}")
        self.grid.attach(label("", "wk"), 0, 0, 1, 1)
        for i, d in enumerate(["S", "M", "T", "W", "T", "F", "S"]):
            self.grid.attach(label(d, "dow"), i + 1, 0, 1, 1)
        cal = calendar.Calendar(firstweekday=6)
        for r, week in enumerate(cal.monthdatescalendar(self.year, self.month), start=1):
            self.grid.attach(label(str(week[0].isocalendar()[1] if False else week[3].isocalendar()[1]), "wk"), 0, r, 1, 1)
            for c, day in enumerate(week):
                l = label(str(day.day), "day")
                ctx = l.get_style_context()
                if day.month != self.month:
                    ctx.add_class("dim")
                if day == self.today:
                    ctx.add_class("today")
                if c == 0 or c == 6:
                    ctx.add_class("weekend")
                self.grid.attach(l, c + 1, r, 1, 1)
        self.grid.show_all()

    def refresh(self):
        return True


# ------------------------------------------------------------------ SISTEMA
def level_rgb(p, base=(0.49, 0.77, 0.89)):
    if p >= 90:
        return (0.93, 0.53, 0.59)
    if p >= 75:
        return (0.96, 0.66, 0.50)
    return base


class Graph(Gtk.DrawingArea):
    """The last minutes of a percentage."""

    def __init__(self, rgb):
        super().__init__()
        self.rgb, self.values = rgb, []
        self.set_size_request(-1, 34)
        self.connect("draw", self.draw)

    def draw(self, _, cr):
        width, height = self.get_allocated_width(), self.get_allocated_height()
        cr.set_source_rgba(1, 1, 1, 0.14)
        cr.set_line_width(1)
        cr.set_dash([2, 3])
        cr.move_to(0, 1.5)
        cr.line_to(width, 1.5)
        cr.stroke()
        cr.set_dash([])
        if len(self.values) < 2:
            return
        step = width / (metrics.KEPT - 1)
        start = width - step * (len(self.values) - 1)
        for index, value in enumerate(self.values):
            cr.line_to(start + index * step, height - 2 - (height - 5) * min(100, value) / 100)
        cr.set_source_rgb(*self.rgb)
        cr.set_line_width(1.5)
        cr.stroke()


class SystemPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.history = []  # fills while the panel is open
        self.before = metrics.counters()

        self.pack_start(header(G["cpu"], "System"), False, False, 0)
        temps = hbox(8)
        temps.set_homogeneous(True)
        self.temps = {}
        for sensor, name in (("coretemp", "CPU"), ("nvme", "SSD")):
            card = vbox(2)
            card.get_style_context().add_class("notebox")
            card.pack_start(label(name, "small"), False, False, 0)
            self.temps[sensor] = label("", "title")
            card.pack_start(self.temps[sensor], False, False, 0)
            temps.pack_start(card, True, True, 0)
        self.pack_start(temps, False, False, 0)

        self.rows = {}
        for key, name, rgb in (("cpu", "CPU", (0.98, 0.80, 0.25)), ("gpu", "GPU", (0.45, 0.82, 0.90))):
            top = hbox(10)
            title = label(name, "title", xalign=0)
            title.set_width_chars(4)
            top.pack_start(title, False, False, 0)
            level = Gtk.LevelBar()
            level.set_valign(Gtk.Align.CENTER)
            level.get_style_context().add_class(key)
            top.pack_start(level, True, True, 0)
            value = label("", "title", xalign=1)
            value.set_width_chars(4)
            top.pack_start(value, False, False, 0)
            graph = Graph(rgb)
            self.pack_start(top, False, False, 0)
            self.pack_start(graph, False, False, 0)
            self.rows[key] = (level, value, graph)

        self.pack_start(Gtk.Separator(), False, False, 0)
        memory = Gtk.Grid(row_spacing=4, column_spacing=10)
        self.memory = {}
        for index, (key, name) in enumerate((("used", "Memory"), ("cached", "Cached files"), ("swap", "Swap used"))):
            memory.attach(label(name, "title" if key == "used" else "small", xalign=0), 0, index, 1, 1)
            value = label("", "title" if key == "used" else "small", xalign=1)
            value.set_hexpand(True)
            memory.attach(value, 2, index, 1, 1)
            self.memory[key] = value
        self.pressure = label("", "pill")
        memory.attach(self.pressure, 1, 0, 1, 1)
        self.pack_start(memory, False, False, 0)
        self.ram = Graph((0.35, 0.85, 0.75))
        self.pack_start(self.ram, False, False, 0)
        self.pack_start(Gtk.Separator(), False, False, 0)
        self.uptime = label("", "small", xalign=0)
        self.pack_start(self.uptime, False, False, 0)
        self.refresh()

    def refresh(self):
        now = metrics.counters()
        cpu, gpu = metrics.usage(self.before, now)
        ram = metrics.memory()
        # the first reading has nothing to compare with yet
        if now["clock"] - self.before["clock"] > 0.5:
            self.before = now
            self.history = [*self.history, {"cpu": cpu, "gpu": gpu or 0,
                                            "ram": 100 * ram["used"] / ram["total"]}][-metrics.KEPT:]
        last = self.history[-1] if self.history else {"cpu": 0, "gpu": 0}
        for key, (level, value, graph) in self.rows.items():
            level.set_value(min(1, last[key] / 100))
            value.set_text(f"{last[key]:.0f}%")
            graph.values = [point[key] for point in self.history]
            graph.queue_draw()
        for sensor, value in self.temps.items():
            degrees = metrics.temperature(sensor)
            value.set_text("\u2013" if degrees is None else f"{degrees:.0f} \u00b0C")
        self.memory["used"].set_text(f"{ram['used']:.1f} / {ram['total']:.1f} GB")
        self.memory["cached"].set_text(f"{ram['cached']:.1f} GB")
        self.memory["swap"].set_text(f"{ram['swap']:.1f} GB")
        self.pressure.set_text(ram["pressure"])
        context = self.pressure.get_style_context()
        (context.remove_class if ram["pressure"] == "Normal" else context.add_class)("warn")
        self.ram.values = [point["ram"] for point in self.history]
        self.ram.queue_draw()
        self.uptime.set_text(f"Up for {metrics.uptime()}")
        return True


# ------------------------------------------------------- CENTRAL DE CONTROLE
class Tile(Gtk.Box):
    """An on/off block: the icon toggles, the text opens the detailed menu."""

    def __init__(self, title, toggle, details=None):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.get_style_context().add_class("tile")
        self.glyph = label("", "glyph")
        switch = flat_button(self.glyph, "tile-toggle")
        switch.connect("clicked", lambda *_: toggle())
        text = vbox(0)
        text.pack_start(label(title, "tile-title", True, 0), False, False, 0)
        self.state = label("", "small", True, 0)
        self.state.set_max_width_chars(12)
        text.pack_start(self.state, False, False, 0)
        body = flat_button(text, "tile-body")
        body.connect("clicked", lambda *_: (details or toggle)())
        self.pack_start(switch, False, False, 0)
        self.pack_start(body, True, True, 0)

    def show(self, glyph, state, active):
        self.glyph.set_text(glyph)
        self.state.set_text(state)
        context = self.get_style_context()
        (context.add_class if active else context.remove_class)("active")


def read_battery():
    try:
        with open("/sys/class/power_supply/BAT0/capacity") as capacity:
            return capacity.read().strip()
    except OSError:
        return "\u2013"


class ControlPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.data, self.pending, self.failed = None, {}, {}
        self.pack_start(header(G["control"], "Control Center"), False, False, 0)
        self.pack_start(section("Connections and modes"), False, False, 0)
        grid = Gtk.Grid(row_spacing=8, column_spacing=8)
        grid.set_column_homogeneous(True)
        self.tiles = {
            "wifi": Tile("Wi-Fi", lambda: self.flip("wifi"), lambda: self.open("wifi")),
            "bt": Tile("Bluetooth", lambda: self.flip("bt"), lambda: self.open("bluetooth")),
            "dark": Tile("Dark mode", lambda: self.flip("dark")),
            "dnd": Tile("Focus", lambda: self.flip("dnd")),
        }
        for index, tile in enumerate(self.tiles.values()):
            grid.attach(tile, index % 2, index // 2, 1, 1)
        self.pack_start(grid, False, False, 0)

        self.volume_glyph = label(G["vol"][2], "glyph")
        mute = flat_button(self.volume_glyph, "icon-btn")
        mute.connect("clicked", lambda *_: (spawn(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]), self.later()))
        self.volume = make_scale(lambda v: spawn(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{int(v)}%"]))
        self.pack_start(section("Sound"), False, False, 0)
        row = self.slider(mute, self.volume)
        self.volume_value = label("", "title", xalign=1)
        self.volume_value.set_width_chars(4)
        row.pack_start(self.volume_value, False, False, 0)
        self.pack_start(row, False, False, 0)
        self.pack_start(section("Display"), False, False, 0)

        self.brightness = make_scale(lambda v: spawn(["brightnessctl", "set", f"{max(5, int(v))}%"]))
        sun = flat_button(label(G["sun"], "glyph"), "icon-btn")
        self.brightness_row = self.slider(sun, self.brightness)
        self.brightness_value = label("", "title", xalign=1)
        self.brightness_value.set_width_chars(4)
        self.brightness_row.pack_start(self.brightness_value, False, False, 0)
        self.pack_start(self.brightness_row, False, False, 0)

        self.media = hbox(6)
        self.media.get_style_context().add_class("notebox")
        names = vbox(0)
        self.track = label("", "tile-title", True, 0)
        self.artist = label("", "small", True, 0)
        for line in (self.track, self.artist):
            line.set_max_width_chars(18)
            names.pack_start(line, False, False, 0)
        self.media.pack_start(names, True, True, 6)
        self.play_glyph = label(G["play"], "glyph")
        for glyph, command in ((label(G["prev"], "glyph"), "previous"), (self.play_glyph, "play-pause"),
                               (label(G["next"], "glyph"), "next")):
            button = flat_button(glyph, "icon-btn")
            button.connect("clicked", lambda _b, c=command: (spawn(["playerctl", c]), self.later()))
            self.media.pack_start(button, False, False, 0)
        self.media.show_all()
        self.media.set_no_show_all(True)
        self.media.hide()
        self.pack_start(self.media, False, False, 0)
        self.status = footer(self)
        self.refresh()

    @staticmethod
    def slider(button, scale):
        row = hbox(10)
        row.pack_start(button, False, False, 0)
        row.pack_start(scale, True, True, 0)
        return row

    def open(self, kind):
        spawn([sys.executable, os.path.abspath(__file__), kind])

    def later(self, delay=250):
        GLib.timeout_add(delay, lambda: (self.refresh(), False)[1])

    def flip(self, key):
        if not self.data or key in self.pending:
            return
        want = not self.data[key]
        device = self.data["wifi_device"]
        command = {
            "wifi": wifi_power(device, want),
            "bt": ["bluetoothctl", "power", "on" if want else "off"],
            "dark": [os.path.expanduser("~/.config/hypr/scripts/theme.sh"), "toggle"],
            "dnd": ["swaync-client", "--dnd-on" if want else "--dnd-off", "-sw"],
        }[key]
        self.pending[key] = want
        self.failed.pop(key, None)
        self.render()

        def done(_):
            def check(data):
                self.pending.pop(key, None)
                if data[key] != want:
                    self.failed[key] = "Couldn't turn " + ("on" if want else "off")
                self.apply(data)
            bg(self.fetch, check)
        bg(lambda: (sh(command, 20), time.sleep(1.2)), done)

    def fetch(self):
        found = re.search(r"(wl\w+)", ANSI.sub("", sh(["iwctl", "station", "list"])))
        device = found.group(1) if found else None
        station = ANSI.sub("", sh(["iwctl", "station", device, "show"])) if device else ""
        network = re.search(r"Connected network\s+(.+?)\s*$", station, re.M)
        radio = ANSI.sub("", sh(["iwctl", "device", device, "show"])) if device else ""
        controller = sh(["bluetoothctl", "show"])
        connected = [line.split(" ", 2)[2] for line in sh(["bluetoothctl", "devices", "Connected"]).splitlines()
                     if line.startswith("Device ")]
        level, muted = volume("@DEFAULT_AUDIO_SINK@")
        light = sh(["brightnessctl", "-m", "-c", "backlight"]).split(",")
        track = sh(["playerctl", "metadata", "--format", "{{status}}|||{{title}}|||{{artist}}"], 4).strip().split("|||")
        return {
            "wifi_device": device,
            "wifi": bool(re.search(r"Powered\s+on", radio)),
            "network": network.group(1) if network else "",
            "has_bt": "Controller" in controller,
            "bt": "Powered: yes" in controller,
            "bt_names": connected,
            "dark": "prefer-light" not in sh(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]),
            "dnd": sh(["swaync-client", "--get-dnd", "-sw"]).strip() == "true",
            "volume": level,
            "muted": muted,
            "brightness": int(light[3].strip("%")) if len(light) > 3 else None,
            "media": track if len(track) == 3 and track[0] in ("Playing", "Paused") else None,
        }

    def apply(self, data):
        self.data = data
        self.render()

    def render(self):
        data = self.data
        on = {key: self.pending.get(key, data[key]) for key in self.tiles}
        texts = {
            "wifi": (data["network"] or "Not connected") if on["wifi"] else "Off",
            "bt": (", ".join(data["bt_names"]) or "Not connected") if on["bt"] else "Off",
            "dark": "On" if on["dark"] else "Off",
            "dnd": "On" if on["dnd"] else "Off",
        }
        glyphs = {
            "wifi": G["wifi"][3] if on["wifi"] else G["wifi_off"],
            "bt": (G["bt_conn"] if data["bt_names"] else G["bt"]) if on["bt"] else G["bt_off"],
            "dark": G["theme"],
            "dnd": G["dnd"],
        }
        for key, tile in self.tiles.items():
            state = "\u2026" if key in self.pending else self.failed.get(key, texts[key])
            tile.show(glyphs[key], state, on[key])
        for key, present in (("wifi", data["wifi_device"]), ("bt", data["has_bt"])):
            self.tiles[key].set_visible(bool(present))
        level = data["volume"]
        self.volume_glyph.set_text(G["mute"] if data["muted"] else G["vol"][0 if level < 34 else 1 if level < 67 else 2])
        set_scale(self.volume, level)
        self.volume_value.set_text("Off" if data["muted"] else f"{level:.0f}%")
        self.status.set_text(f"Battery {read_battery()}% \u00b7 up for {metrics.uptime()}")
        self.brightness_row.set_visible(data["brightness"] is not None)
        if data["brightness"] is not None:
            set_scale(self.brightness, data["brightness"])
            self.brightness_value.set_text(f"{data['brightness']}%")
        self.media.set_visible(data["media"] is not None)
        if data["media"]:
            status, title, artist = data["media"]
            self.track.set_text(title or "Untitled")
            self.artist.set_text(artist)
            self.play_glyph.set_text(G["pause"] if status == "Playing" else G["play"])

    def refresh(self):
        bg(self.fetch, self.apply)
        return True


# ------------------------------------------------------------------ DOCKER
class DockerPanel(Gtk.Box):
    """Containers by compose project. Rows are rebuilt only when their state changes,
    so a refresh never swallows a click or moves the scroll."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.projects, self.error = None, None
        self.busy, self.failed, self.open = {}, {}, {}
        self.shown, self.statuses, self.loading = None, {}, False

        top = header(G["docker"], "Docker")
        self.summary = label("", "small")
        top.pack_end(self.summary, False, False, 0)
        self.pack_start(top, False, False, 0)
        row, self.counts = stats("Running", "Stopped", "Projects")
        self.pack_start(row, False, False, 0)
        self.pack_start(section("Containers"), False, False, 0)
        self.rows = vbox(2)
        self.list = scrolled(self.rows, 320)
        self.pack_start(self.list, False, False, 0)
        self.render()
        self.refresh()

    def refresh(self):
        if not self.loading:
            self.loading = True
            bg(containers.listing, self.apply)
        return True

    def apply(self, result):
        self.loading = False
        self.projects, self.error = result
        self.render()

    def render(self):
        signature = (self.error, self.projects is None, dict(self.busy), dict(self.failed), dict(self.open),
                     [(name, [(c["id"], c["name"], c["state"], "unhealthy" in c["status"]) for c in found])
                      for name, found in self.projects or []])
        if signature == self.shown:
            for ident, status in self.statuses.items():
                status.set_text(self.status_of(ident))
            return
        self.shown, self.statuses = signature, {}
        clear(self.rows)
        everything = [c for _, found in self.projects or [] for c in found]
        running = sum(c["state"] == "running" for c in everything)
        self.summary.set_text("Engine running" if self.projects is not None else "")
        for value, count in zip(self.counts, (running, len(everything) - running, len(self.projects or []))):
            value.set_text(str(count))
        if self.error or not everything:
            text = self.error or ("Loading\u2026" if self.projects is None else "No containers")
            message = label(text, "err" if self.error else "dim")
            message.set_line_wrap(True)
            message.set_max_width_chars(32)
            self.rows.pack_start(message, False, False, 24)
        else:
            for name, found in self.projects:
                self.add_project(name, found)
        self.rows.show_all()
        grow(self.list, self.rows)

    def status_of(self, ident):
        if ident in self.busy:
            return self.busy[ident]
        return next((c["status"] for _, found in self.projects or [] for c in found if c["id"] == ident), "")

    def button(self, glyph, tooltip, clicked, enabled=True):
        button = flat_button(label(G[glyph], "glyph"), "icon-btn")
        button.set_tooltip_text(tooltip)
        button.set_valign(Gtk.Align.CENTER)
        button.set_sensitive(enabled)
        button.connect("clicked", lambda *_: clicked())
        return button

    def add_project(self, name, found):
        active = [c for c in found if c["active"]]
        expanded = self.open.get(name, bool(active))
        key = "project:" + name
        busy = key in self.busy or any(c["id"] in self.busy for c in found)

        line = hbox(2)
        title = hbox(8)
        title.pack_start(label(G["chevron_down" if expanded else "chevron_right"], "glyph"), False, False, 0)
        title.pack_start(label(name or "Other", "title", True, 0), False, False, 0)
        title.pack_start(label(self.busy.get(key) or f"{len(active)}/{len(found)}", "pill" if active else "dim"), False, False, 0)
        toggle = flat_button(title)
        toggle.connect("clicked", lambda *_: (self.open.__setitem__(name, not expanded), self.render()))
        line.pack_start(toggle, True, True, 0)
        if len(active) < len(found):
            line.pack_start(self.button("play", "Start all", lambda: self.do("start", key, name, found), not busy), False, False, 0)
        if active:
            line.pack_start(self.button("stop", "Stop all", lambda: self.do("stop", key, name, found), not busy), False, False, 0)
        self.rows.pack_start(line, False, False, 0)
        self.add_error(key)
        if expanded:
            for container in found:
                self.add_container(container, key in self.busy)

    def add_container(self, c, project_busy):
        ident = c["id"]
        ready = not project_busy and ident not in self.busy
        line = hbox(2)
        line.set_margin_start(12)
        warn = c["state"] in ("restarting", "paused") or "unhealthy" in c["status"]
        dot = label("\u25cf", "dot")
        if c["active"]:
            dot.get_style_context().add_class("warn" if warn else "on")
        line.pack_start(dot, False, False, 6)
        names = vbox(0)
        for text, css in ((c["name"], None), (self.status_of(ident), "small")):
            part = label(text, css, True, 0)
            part.set_max_width_chars(13)
            part.set_width_chars(13)
            names.pack_start(part, False, False, 0)
        self.statuses[ident] = names.get_children()[1]
        names.set_tooltip_text(f'{c["container"]}\n{c["status"]}')
        line.pack_start(names, True, True, 0)

        def single(action):
            return lambda: self.do(action, ident, None, [c])
        if c["state"] in ("running", "restarting"):
            line.pack_start(self.button("stop", "Stop", single("stop"), ready), False, False, 0)
            line.pack_start(self.button("restart", "Restart", single("restart"), ready), False, False, 0)
        else:
            line.pack_start(self.button("play", "Start", single("start"), ready), False, False, 0)
        line.pack_start(self.button("logs", "Logs", lambda: self.terminal(containers.logs_command(c))), False, False, 0)
        if c["state"] == "running":
            line.pack_start(self.button("terminal", "Shell", lambda: self.terminal(containers.shell_command(c))), False, False, 0)
        self.rows.pack_start(line, False, False, 2)
        self.add_error(ident)

    def add_error(self, key):
        if key in self.failed:
            message = label(self.failed[key], "err", xalign=0)
            message.set_line_wrap(True)
            message.set_max_width_chars(34)
            message.set_margin_start(30)
            self.rows.pack_start(message, False, False, 0)

    def do(self, action, key, project, found):
        self.busy[key] = {"start": "Starting\u2026", "stop": "Stopping\u2026", "restart": "Restarting\u2026"}[action]
        self.failed.pop(key, None)
        self.render()

        def done(error):
            def show(result):
                self.busy.pop(key, None)
                if error:
                    self.failed[key] = error
                self.projects, self.error = result
                self.render()
            bg(containers.listing, show)
        bg(lambda: containers.act(action, project, found), done)

    def terminal(self, command):
        spawn(["setsid", "--fork", *command])
        Gtk.main_quit()


# ------------------------------------------------------------------- PORTS
class PortsPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.entries, self.shown, self.loading = None, None, False
        self.confirm, self.copied = None, None
        self.failed, self.busy, self.system = {}, set(), False

        top = header(G["ports"], "Ports")
        self.summary = label("", "small")
        top.pack_end(self.summary, False, False, 0)
        self.pack_start(top, False, False, 0)
        row, self.counts = stats("Containers", "Apps", "System")
        self.pack_start(row, False, False, 0)
        self.rows = vbox(2)
        self.list = scrolled(self.rows, 320)
        self.pack_start(self.list, False, False, 0)
        self.render()
        self.refresh()

    def refresh(self):
        if not self.loading:
            self.loading = True
            bg(ports.listing, self.apply)
        return True

    def apply(self, entries):
        self.loading = False
        self.entries = entries
        self.render()

    def render(self):
        signature = (self.entries, self.confirm, self.copied, dict(self.failed), set(self.busy), self.system)
        if signature == self.shown:
            return
        self.shown = signature
        clear(self.rows)
        entries = self.entries or []
        self.summary.set_text(f"{len(entries)} listening" if self.entries is not None else "")
        if not entries:
            self.rows.pack_start(label("Loading\u2026" if self.entries is None else "Nothing is listening", "dim"),
                                 False, False, 24)
        for value, kind in zip(self.counts, ("container", "process", "system")):
            value.set_text(str(sum(e["kind"] == kind for e in entries)))
        for kind, name in (("process", "Apps"), ("container", "Containers")):
            found = [e for e in entries if e["kind"] == kind]
            if found:
                self.rows.pack_start(section(name), False, False, 4)
            for entry in found:
                self.add(entry)
        system = [e for e in entries if e["kind"] == "system"]
        if system:
            title = hbox(8)
            title.pack_start(label(G["chevron_down" if self.system else "chevron_right"], "glyph"), False, False, 0)
            title.pack_start(label("System", "title"), False, False, 0)
            title.pack_start(label(str(len(system)), "dim"), False, False, 0)
            toggle = flat_button(title)
            toggle.connect("clicked", lambda *_: (setattr(self, "system", not self.system), self.render()))
            self.rows.pack_start(toggle, False, False, 0)
            if self.system:
                for entry in system:
                    self.add(entry)
        self.rows.show_all()
        grow(self.list, self.rows)

    def button(self, child, tooltip, clicked):
        button = flat_button(child, "icon-btn")
        button.set_tooltip_text(tooltip)
        button.set_valign(Gtk.Align.CENTER)
        button.connect("clicked", lambda *_: clicked())
        return button

    def add(self, entry):
        port = entry["port"]
        line = hbox(2)
        number = label(str(port), "port", xalign=0)
        number.set_width_chars(6)
        line.pack_start(number, False, False, 4)
        names = vbox(0)
        for text, css in ((entry["title"], None), (entry["detail"], "small")):
            if text:
                part = label(text, css, True, 0)
                part.set_max_width_chars(12)
                part.set_width_chars(12)
                names.pack_start(part, False, False, 0)
        names.set_valign(Gtk.Align.CENTER)
        names.set_tooltip_text(f'{entry["title"]}\n{entry["detail"]}')
        line.pack_start(names, True, True, 0)
        line.pack_start(self.button(label(G["open"], "glyph"), "Open in the browser", lambda: self.browse(port)), False, False, 0)
        line.pack_start(self.button(label(G["check" if self.copied == port else "copy"], "glyph"),
                                    f"Copy localhost:{port}", lambda: self.copy(port)), False, False, 0)
        if entry["kind"] != "system":
            verb = "Stop" if entry["kind"] == "container" else "Kill"
            asking = self.confirm == port
            child = label(f"{verb}?", "err") if asking else label(G["close"], "glyph")
            kill = self.button(child, f"{verb} {entry['title']}", lambda: self.kill(entry))
            kill.set_sensitive(port not in self.busy)
            line.pack_start(kill, False, False, 0)
        self.rows.pack_start(line, False, False, 2)
        if port in self.failed:
            self.rows.pack_start(label(self.failed[port], "err", xalign=0), False, False, 0)

    def browse(self, port):
        spawn(["setsid", "--fork", "xdg-open", f"http://localhost:{port}"])
        Gtk.main_quit()

    def copy(self, port):
        spawn(["wl-copy", f"localhost:{port}"])
        self.copied = port
        self.render()

    def kill(self, entry):
        """The first click asks, the second one within three seconds acts."""
        port = entry["port"]
        if self.confirm != port:
            self.confirm = port
            self.render()

            def forget():
                if self.confirm == port:
                    self.confirm = None
                    self.render()
                return False
            GLib.timeout_add_seconds(3, forget)
            return
        self.confirm = None
        self.busy.add(port)
        self.failed.pop(port, None)
        self.render()

        def done(error):
            self.busy.discard(port)
            if error:
                self.failed[port] = error
            self.render()
            self.refresh()
        bg(lambda: ports.kill(entry), done)


# ----------------------------------------------------------------- HOTSPOT
class HotspotPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.wanted = hotspot.settings()
        self.busy, self.failed, self.data, self.updating = None, None, None, False
        self.revealed = False

        self.switch = Gtk.Switch()
        self.switch.connect("state-set", lambda _s, on: self.flip(on))
        self.pack_start(header(G["hotspot"], "Hotspot", self.switch), False, False, 0)
        row, (self.state_value, self.devices_value) = stats("Status", "Devices")
        self.pack_start(row, False, False, 0)

        self.pack_start(section("Network"), False, False, 0)
        name = hbox(10)
        name.pack_start(label(G["wifi"][3], "glyph"), False, False, 0)
        name.pack_start(label(self.wanted["ssid"], "title", True, 0), True, True, 0)
        self.pack_start(name, False, False, 0)
        line = hbox(6)
        line.pack_start(label(G["lock"], "glyph"), False, False, 0)
        self.password = label("", None, True, 0)
        line.pack_start(self.password, True, True, 4)
        reveal = flat_button(label("Show", "small"), "icon-btn")
        reveal.connect("clicked", lambda button: self.reveal(button))
        line.pack_start(reveal, False, False, 0)
        self.copy_glyph = label(G["copy"], "glyph")
        copy = flat_button(self.copy_glyph, "icon-btn")
        copy.set_tooltip_text("Copy the password")
        copy.connect("clicked", lambda *_: self.copy())
        line.pack_start(copy, False, False, 0)
        self.pack_start(line, False, False, 0)

        self.pack_start(section("Internet"), False, False, 0)
        self.internet = label("", "small", xalign=0)
        self.internet.set_line_wrap(True)
        self.internet.set_max_width_chars(36)
        self.pack_start(self.internet, False, False, 0)
        self.note = footer(self)
        self.note.set_line_wrap(True)
        self.note.set_max_width_chars(36)
        self.show_password()
        self.refresh()

    def show_password(self):
        text = self.wanted["password"]
        self.password.set_text(text if self.revealed else "\u2022" * len(text))

    def reveal(self, button):
        self.revealed = not self.revealed
        button.get_child().set_text("Hide" if self.revealed else "Show")
        self.show_password()

    def copy(self):
        spawn(["wl-copy", "--sensitive", self.wanted["password"]])
        self.copy_glyph.set_text(G["check"])

    def refresh(self):
        bg(hotspot.status, self.apply)
        return True

    def apply(self, data):
        self.data = data
        on = data["active"]
        self.state_value.set_text(self.busy or ("On" if on else "Off"))
        self.devices_value.set_text(str(data["clients"]) if on else "\u2013")
        self.updating = True
        self.switch.set_active(on if self.busy is None else self.busy == "Starting\u2026")
        self.updating = False
        self.switch.set_sensitive(self.busy is None and data["ready"])
        self.internet.set_text(f"Sharing the connection from {data['upstream']}" if data["upstream"] else
                               "Nothing to share: this card can't stay on Wi-Fi while it is a hotspot. "
                               "Plug in a cable or a phone with USB tethering.")
        context = self.internet.get_style_context()
        (context.remove_class if data["upstream"] else context.add_class)("err")
        if not data["ready"]:
            self.note.set_text("Run once: sudo ~/.config/waybar/hotspot-setup.sh")
        else:
            self.note.set_text(self.failed or ("Turn it off to join Wi-Fi again" if on else
                                               "Turning it on disconnects Wi-Fi"))
        context = self.note.get_style_context()
        (context.add_class if self.failed else context.remove_class)("err")

    def flip(self, on):
        if self.updating or self.busy:
            return False
        self.busy, self.failed = "Starting\u2026" if on else "Stopping\u2026", None
        self.state_value.set_text(self.busy)
        self.switch.set_sensitive(False)

        def done(error):
            self.busy, self.failed = None, error
            self.refresh()
            spawn(["pkill", "-RTMIN+9", "-x", "waybar"])
        bg(hotspot.start if on else hotspot.stop, done)
        return False


# ------------------------------------------------------------------- NOTCH
NOTE_FILE = f"/run/user/{os.getuid()}/waybar-note"  # in memory: a reboot clears it
CAMERA = "/dev/video0"


class Mirror(Gtk.DrawingArea):
    """The camera, mirrored, in a circle. It only runs between a click and the panel closing."""

    SIZE = 140

    def __init__(self):
        super().__init__()
        self.set_size_request(self.SIZE, self.SIZE)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.process, self.frame, self.message = None, None, "Mirror"
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", lambda *_: (self.toggle(), True)[1])
        self.connect("draw", self.draw)

    def toggle(self):
        if self.process:
            self.stop()
            self.message = "Mirror"
        else:
            self.start()
        self.queue_draw()

    def start(self):
        side = self.SIZE * self.get_scale_factor()
        self.message = "Starting\u2026"
        try:
            self.process = subprocess.Popen(
                ["ffmpeg", "-nostdin", "-loglevel", "quiet", "-f", "v4l2", "-framerate", "30", "-video_size", "640x480",
                 "-i", CAMERA, "-vf", f"crop=ih:ih,scale={side}:{side},hflip,fps=20",
                 "-pix_fmt", "bgra", "-f", "rawvideo", "-"],
                # waybar passes on the login tty; a background ffmpeg that configures it gets the
                # whole panel stopped, which leaves its full screen surface swallowing every click
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            self.message = "Camera unavailable"
            return
        threading.Thread(target=self.read, args=(self.process, side), daemon=True).start()

    def read(self, process, side):
        size = side * side * 4
        while True:
            data = process.stdout.read(size)
            if len(data) < size:
                break
            GLib.idle_add(self.show_frame, process, bytearray(data), side)
        GLib.idle_add(self.ended, process)

    def show_frame(self, process, data, side):
        if process is self.process:
            self.frame = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, side, side, side * 4)
            self.queue_draw()
        return False

    def ended(self, process):
        if process is self.process:
            self.stop()
            self.message = "Camera unavailable"
            self.queue_draw()
        return False

    def stop(self):
        process, self.process, self.frame = self.process, None, None
        if process:
            process.terminate()

    def draw(self, _, cr):
        half = self.SIZE / 2
        cr.arc(half, half, half, 0, 2 * math.pi)
        cr.clip()
        if self.frame:
            scale = self.get_scale_factor()
            cr.scale(1 / scale, 1 / scale)
            cr.set_source_surface(self.frame, 0, 0)
            cr.paint()
            return
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.paint()
        cr.set_source_rgba(0.79, 0.83, 0.96, 0.85)
        for text, font, y in ((G["camera"], "Busca Icons 24", half - 26), (self.message, "Geist 10", half + 12)):
            layout = self.create_pango_layout(text)
            layout.set_font_description(Pango.FontDescription(font))
            width, _height = layout.get_pixel_size()
            cr.move_to(half - width / 2, y)
            PangoCairo.show_layout(cr, layout)


class Growth:
    """Opens the card from the island's shape to its full size, and back again."""

    OPEN, CLOSE = 0.34, 0.22

    def __init__(self, card, content, pill_width):
        self.card, self.content, self.pill = card, content, pill_width
        self.progress, self.direction, self.started, self.done = 0.0, 1, None, None
        card.get_style_context().add_class("island")
        card.connect("draw", self.draw)
        content.set_opacity(0)
        if not Gtk.Settings.get_default().get_property("gtk-enable-animations"):
            self.OPEN = self.CLOSE = 0.001
        card.add_tick_callback(self.tick)

    def draw(self, widget, cr):
        width, height = widget.get_allocated_width(), widget.get_allocated_height()
        eased = 1 - (1 - self.progress) ** 3
        w = self.pill + (width - self.pill) * eased
        h = BAR_H + (height - BAR_H) * eased
        r = 13 + 15 * eased
        x = (width - w) / 2
        cr.new_sub_path()
        cr.move_to(x, 0)
        cr.line_to(x + w, 0)
        cr.arc(x + w - r, h - r, r, 0, math.pi / 2)
        cr.arc(x + r, h - r, r, math.pi / 2, math.pi)
        cr.close_path()
        cr.set_source_rgb(0.02, 0.02, 0.02)
        cr.fill_preserve()
        cr.clip()  # what is inside only shows where the shape already is
        return False

    def tick(self, widget, clock):
        now = clock.get_frame_time() / 1e6
        if self.started is None:
            self.started = now - self.progress * self.OPEN if self.direction > 0 else now
        if self.direction > 0:
            self.progress = min(1.0, (now - self.started) / self.OPEN)
        else:
            self.progress = max(0.0, self.from_ - (now - self.started) / self.CLOSE)
        # the content arrives once there is room for it
        self.content.set_opacity(max(0.0, min(1.0, (self.progress - 0.35) / 0.5)))
        widget.queue_draw()
        if self.direction > 0 and self.progress >= 1:
            return False
        if self.direction < 0 and self.progress <= 0:
            self.done()
            return False
        return True

    def close(self, done):
        if self.direction < 0:
            return
        running = self.progress < 1
        self.direction, self.started, self.done, self.from_ = -1, None, done, self.progress
        if not running:
            self.card.add_tick_callback(self.tick)


class MarkdownView(Gtk.TextView):
    """Shows the result, never the markers. Ctrl+B bold, Ctrl+I italic, Ctrl+U underline,
    Ctrl+Shift+S strikethrough; typing **bold**, *italic*, ~~strike~~, `code` or "# " works too."""

    def __init__(self, content, saved):
        super().__init__()
        self.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.get_style_context().add_class("note")
        self.active = set()  # styles of what is typed next
        self.saved = saved
        buffer = self.get_buffer()
        buffer.create_tag("bold", weight=Pango.Weight.BOLD)
        buffer.create_tag("italic", style=Pango.Style.ITALIC)
        buffer.create_tag("underline", underline=Pango.Underline.SINGLE)
        buffer.create_tag("strike", strikethrough=True)
        buffer.create_tag("code", family="monospace", background_rgba=Gdk.RGBA(1, 1, 1, 0.10))
        buffer.create_tag("heading", weight=Pango.Weight.BOLD, scale=1.25)
        text, spans = markdown.load(content)
        buffer.set_text(text)
        for style, start, end in spans:
            buffer.apply_tag_by_name(style, buffer.get_iter_at_offset(start), buffer.get_iter_at_offset(end))
        self.follow_cursor()
        buffer.connect_after("insert-text", self.inserted)
        buffer.connect_after("end-user-action", self.convert)
        buffer.connect("mark-set", lambda b, _i, mark: mark == b.get_insert() and self.follow_cursor())
        buffer.connect("changed", lambda *_: self.save())
        self.connect("key-press-event", self.shortcut)

    def cursor(self):
        buffer = self.get_buffer()
        return buffer.get_iter_at_mark(buffer.get_insert()).get_offset()

    def text(self):
        buffer = self.get_buffer()
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)

    def has(self, offset, style):
        buffer = self.get_buffer()
        return buffer.get_iter_at_offset(offset).has_tag(buffer.get_tag_table().lookup(style))

    def follow_cursor(self):
        """Typing continues the style of the character before the cursor."""
        offset = self.cursor()
        previous = offset - 1
        inside = previous >= 0 and self.text()[previous] != "\n"
        self.active = {style for style in markdown.STYLES if inside and self.has(previous, style)}

    def save(self):
        spans = []
        for style in markdown.STYLES:
            start = None
            for offset in range(len(self.text()) + 1):
                on = offset < len(self.text()) and self.has(offset, style)
                if on and start is None:
                    start = offset
                elif not on and start is not None:
                    spans.append((style, start, offset))
                    start = None
        self.saved(markdown.dump(self.text(), spans))

    def paint(self, styles, start, end, on=True):
        buffer = self.get_buffer()
        change = buffer.apply_tag_by_name if on else buffer.remove_tag_by_name
        for style in styles:
            change(style, buffer.get_iter_at_offset(start), buffer.get_iter_at_offset(end))

    def inserted(self, buffer, location, text, _length):
        end = location.get_offset()
        start = end - len(text)
        self.paint(markdown.STYLES, start, end, on=False)
        self.paint(self.active, start, end)
        if "\n" in text:
            self.active.discard("heading")
        self.save()

    def convert(self, buffer):
        """Turns Markdown that was just completed by hand into its style."""
        cursor = self.cursor()
        found = markdown.typed(self.text(), cursor)
        if not found:
            return
        styles, start, inner_start, inner_end = found
        buffer.delete(buffer.get_iter_at_offset(inner_end), buffer.get_iter_at_offset(cursor))
        buffer.delete(buffer.get_iter_at_offset(start), buffer.get_iter_at_offset(inner_start))
        self.paint(styles, start, start + inner_end - inner_start)
        # a heading styles what comes next; a closed pair goes back to plain text
        self.active = {"heading"} if styles == ("heading",) else set()
        self.save()

    def shortcut(self, _, event):
        if not event.state & Gdk.ModifierType.CONTROL_MASK:
            return False
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        style = {(Gdk.KEY_b, False): "bold", (Gdk.KEY_i, False): "italic",
                 (Gdk.KEY_u, False): "underline",
                 (Gdk.KEY_s, True): "strike"}.get((Gdk.keyval_to_lower(event.keyval), shift))
        if not style:
            return False
        self.toggle(style)
        return True

    def toggle(self, style):
        buffer = self.get_buffer()
        bounds = buffer.get_selection_bounds()
        if bounds:
            start, end = (i.get_offset() for i in bounds)
        else:
            text, start = self.text(), self.cursor()
            end = start
            if 0 < start < len(text) and text[start - 1].isalnum() and text[start].isalnum():
                while start and text[start - 1].isalnum():
                    start -= 1
                while end < len(text) and text[end].isalnum():
                    end += 1
        if start == end:  # nothing to restyle: switch it for what comes next
            self.active ^= {style}
            return
        self.paint([style], start, end, on=not all(self.has(o, style) for o in range(start, end)))
        if not bounds:
            self.follow_cursor()
        self.save()


class Notes(Gtk.Stack):
    """Three notes, one tab each, kept in memory until reboot."""

    COUNT = 3

    def __init__(self):
        super().__init__()
        self.views, self.tabs = [], []
        for index in range(self.COUNT):
            self.add_note(index)
        try:
            chosen = int(open(NOTE_FILE + "-tab").read())
        except (OSError, ValueError):
            chosen = 0
        self.chosen = chosen if 0 <= chosen < self.COUNT else 0
        self.connect("realize", lambda *_: self.choose(self.chosen))

    def add_note(self, index):
        # the first keeps the old file name, so a note written before the tabs is still there
        path = NOTE_FILE if index == 0 else f"{NOTE_FILE}-{index + 1}"
        tab = flat_button(label(str(index + 1), "small"), "icon-btn")
        tab.get_style_context().add_class("tab")
        tab.connect("clicked", lambda *_: self.choose(index))

        def mark(filled):
            context = tab.get_style_context()
            (context.add_class if filled else context.remove_class)("filled")

        def save(content):
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                f.write(content)
        try:
            stored = open(path, encoding="utf-8").read()
        except OSError:
            stored = ""
        view = MarkdownView(stored, save)
        buffer = view.get_buffer()
        hint = label("Write something\u2026", "dim", xalign=0)
        hint.set_halign(Gtk.Align.START)
        hint.set_valign(Gtk.Align.START)
        hint.set_no_show_all(True)
        hint.set_visible(buffer.get_char_count() == 0)

        def changed(b):
            hint.set_visible(b.get_char_count() == 0)
            mark(b.get_char_count() > 0)
        buffer.connect("changed", changed)
        mark(buffer.get_char_count() > 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(view)
        over = Gtk.Overlay()
        over.add(scroll)
        over.add_overlay(hint)
        over.set_overlay_pass_through(hint, True)
        self.add_named(over, str(index))
        self.views.append(view)
        self.tabs.append(tab)

    def current(self):
        return self.views[getattr(self, "chosen", 0)]

    def choose(self, index):
        self.chosen = index
        self.get_child_by_name(str(index)).show_all()
        self.set_visible_child_name(str(index))
        for number, tab in enumerate(self.tabs):
            context = tab.get_style_context()
            (context.add_class if number == index else context.remove_class)("active")
        self.views[index].grab_focus()
        with open(os.open(NOTE_FILE + "-tab", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(str(index))


class NotchPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.player = None

        # what is playing
        self.art = Art(110, 16)
        self.art.set_valign(Gtk.Align.CENTER)
        self.art.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.art.connect("button-press-event", lambda *_: self.show_player())
        self.art.connect("realize", lambda w: w.get_window().set_cursor(
            Gdk.Cursor.new_from_name(w.get_display(), "pointer")))
        self.title, self.album, self.artist = label("", "mtitle", True, 0), label("", "martist", True, 0), label("", "small", True, 0)
        names = vbox(2)
        names.set_valign(Gtk.Align.CENTER)
        for line in (self.title, self.album, self.artist):
            line.set_max_width_chars(15)
            line.set_width_chars(15)
            names.pack_start(line, False, False, 0)
        controls = hbox(2)
        self.play_glyph = label(G["play"], "glyph")
        for glyph, command in ((label(G["prev"], "glyph"), "previous"), (self.play_glyph, "play-pause"),
                               (label(G["next"], "glyph"), "next")):
            button = flat_button(glyph, "icon-btn")
            button.connect("clicked", lambda _b, c=command: self.control(c))
            controls.pack_start(button, False, False, 0)
        self.controls = controls
        names.pack_start(controls, False, False, 4)
        media = hbox(14)
        media.pack_start(self.art, False, False, 0)
        media.pack_start(names, False, False, 0)
        def column(title, content, expand=False):
            box = vbox(8)
            box.pack_start(section(title), False, False, 0)
            box.pack_start(content, True, True, 0)
            self.pack_start(box, expand, expand, 0)

        column("Now playing", media)
        self.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

        self.notes = Notes()
        self.note = self.notes.current()
        box = vbox(8)
        top = hbox(2)
        top.pack_start(section("Note"), True, True, 0)
        for tab in self.notes.tabs:
            top.pack_start(tab, False, False, 0)
        box.pack_start(top, False, False, 0)
        frame = vbox(0)
        frame.get_style_context().add_class("notebox")
        frame.pack_start(self.notes, True, True, 0)
        box.pack_start(frame, True, True, 0)
        self.pack_start(box, True, True, 0)
        self.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

        self.mirror = Mirror()
        column("Mirror", self.mirror)
        self.refresh()

    def show_player(self):
        if self.player:
            # in its own process, so the focus change happens after this panel is gone
            spawn([sys.executable, os.path.abspath(__file__), "open-player", self.player, self.title.get_text()])
            Gtk.main_quit()
        return True

    def control(self, command):
        if self.player:
            spawn(["playerctl", "-p", self.player, command])
            GLib.timeout_add(250, lambda: (self.refresh(), False)[1])

    def apply(self, info):
        self.player = info["player"] if info else None
        self.art.set_file(info["art"] if info else None)
        self.title.set_text(info["title"] if info else "Nothing playing")
        self.album.set_text(info["album"] if info else "")
        self.artist.set_text(info["artist"] if info else "")
        self.controls.set_sensitive(bool(info))
        self.play_glyph.set_text(G["pause"] if info and info["status"] == "Playing" else G["play"])

    def refresh(self):
        bg(media_info, self.apply)
        return True


# ------------------------------------------------------------- ABRIR O PLAYER
def bus(*args):
    return sh(["busctl", "--user", *args], 3).strip()


def open_player(player, title=""):
    """Shows the app behind an MPRIS player: its window, else its tray icon, else launches it."""
    name = f"org.mpris.MediaPlayer2.{player}"
    owner = bus("call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "GetConnectionUnixProcessID", "s", name).split()
    pid = int(owner[1]) if len(owner) == 2 else None
    declared = re.match(r's "(.+)"$', bus("get-property", name, "/org/mpris/MediaPlayer2",
                                          "org.mpris.MediaPlayer2", "DesktopEntry"))
    entry = declared.group(1) if declared else player.split(".")[0]
    try:
        clients = json.loads(sh(["hyprctl", "clients", "-j"]))
    except ValueError:
        clients = []
    windows = ([c for c in clients if c["pid"] == pid]
               or [c for c in clients if entry.lower() in c["class"].lower()])
    if windows:
        # a browser may have several windows: prefer the one showing the track
        window = next((c for c in windows if title and title.lower() in c["title"].lower()), windows[0])
        sh(["hyprctl", "dispatch", f"hl.dsp.focus({{ window = 'address:{window['address']}' }})"])
        return
    tray = re.search(rf"^(org\.kde\.StatusNotifierItem-{pid}-\d+)\s", bus("list", "--no-legend"), re.M)
    if tray:
        bus("call", tray.group(1), "/StatusNotifierItem", "org.kde.StatusNotifierItem", "Activate", "ii", "0", "0")
    else:
        spawn(["gtk-launch", entry])


# -------------------------------------------------------------------- janela
# ------------------------------------------------------------------- MÍDIA
MEDIA_CACHE = f"/run/user/{os.getuid()}/waybar-media"
MEDIA_FMT = "|||".join(["{{status}}", "{{title}}", "{{artist}}", "{{album}}", "{{mpris:artUrl}}",
                        "{{position}}", "{{mpris:length}}", "{{playerName}}"])


def fmt_time(us):
    s = max(0, int(us / 1_000_000))
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


MAX_LEN_US = 24 * 3600 * 1_000_000  # acima disso (ex.: INT64_MAX de lives) a duração é inválida


def art_candidates(url):
    """URL original + variantes de maior resolução conhecidas (a melhor primeiro)."""
    out = []
    if "i.scdn.co/image/ab67616d00001e02" in url or "i.scdn.co/image/ab67616d00004851" in url:
        out.append(re.sub(r"ab67616d0000(1e02|4851)", "ab67616d0000b273", url))  # 640px
    m = re.match(r"(https://i\.ytimg\.com/vi(?:_webp)?/[^/]+/)[a-z0-9]+(\.\w+)", url)
    if m:
        out += [m.group(1) + "maxresdefault" + m.group(2), m.group(1) + "sddefault" + m.group(2)]
    out.append(url)
    return out


def fetch_image(url, dest):
    """Baixa para um arquivo temporário e só publica (rename atômico) se for uma imagem válida.
    Evita capa "quebrada": download cortado por timeout, página de erro, dois refreshes escrevendo juntos."""
    tmp = f"{dest}.{os.getpid()}.{threading.get_ident()}.part"
    sh(["curl", "-sfL", "--max-time", "6", "-o", tmp, url], 8)
    ok = os.path.exists(tmp) and mediaart.side(tmp) > 0
    if ok:
        os.replace(tmp, dest)
    elif os.path.exists(tmp):
        os.remove(tmp)
    return ok


def art_path(url):
    """Devolve um arquivo local com a capa na melhor resolução (cache em disco), ou None."""
    if not url:
        return None
    if url.startswith("file://"):
        path = urllib.parse.unquote(url[7:])
        return path if mediaart.side(path) > 0 else None  # o navegador regrava esse arquivo: só usa se legível
    os.makedirs(MEDIA_CACHE, exist_ok=True)
    for cand in art_candidates(url):
        path = os.path.join(MEDIA_CACHE, hashlib.md5(cand.encode()).hexdigest())
        if os.path.exists(path) and mediaart.side(path) == 0:
            os.remove(path)  # cache corrompido de versões antigas
        if os.path.exists(path) or fetch_image(cand, path):
            return path
    return None


def media_info():
    """Estado do player: prefere o que está tocando; None se não houver nenhum."""
    rows = []
    for line in sh(["playerctl", "-a", "metadata", "--format", MEDIA_FMT], 4).splitlines():
        f = line.split("|||")
        if len(f) == 8 and f[0] in ("Playing", "Paused"):
            rows.append(f)
    if not rows:
        return None
    f = next((r for r in rows if r[0] == "Playing"), rows[0])
    try:
        pos, ln = int(f[5] or 0), int(f[6] or 0)
    except ValueError:
        pos, ln = 0, 0
    if not 0 < ln <= MAX_LEN_US:  # live/stream ou valor lixo: sem duração, sem seek
        ln = 0
    elif pos > ln:
        pos = ln
    art = mediaart.best(f[1], f[2], art_path(f[4])) if f[1] else art_path(f[4])
    return {"status": f[0], "title": f[1] or "Sem título", "artist": f[2], "album": f[3],
            "art": art, "pos": pos, "len": ln, "player": f[7]}


class Art(Gtk.DrawingArea):
    """Capa do álbum com cantos arredondados (recorta o centro, como 'cover').
    A imagem original é reduzida com HYPER para o tamanho em pixels reais da tela
    (tamanho x fator de escala), e redesenhada se o fator mudar."""

    def __init__(self, size, radius, dynamic=False):
        super().__init__()
        self.size, self.radius, self.src, self.pix, self.path, self.sf = size, radius, None, None, None, 1
        self.pix_size = size
        self.dynamic, self.pending, self.horizontal = dynamic, None, True
        if dynamic:  # segue o espaço disponível (PiP redimensionável); quadrado centralizado
            self.set_size_request(size, 64)
            self.set_valign(Gtk.Align.FILL)
            self.set_halign(Gtk.Align.FILL)
            self.connect("size-allocate", self.on_alloc)
        else:
            self.set_size_request(size, size)
            self.set_valign(Gtk.Align.START)
            self.set_halign(Gtk.Align.CENTER)
        self.connect("draw", self.draw)
        self.connect("notify::scale-factor", lambda *_: self.rescale())

    def on_alloc(self, w, a):
        # horizontal: quadrado com lado = altura disponível (a largura se ajusta a isso)
        # vertical: quadrado com lado = menor dimensão disponível
        cur = max(64, a.height) if self.horizontal else max(48, min(a.width, a.height))
        if abs(cur - self.size) >= 2:
            self.size = cur
            self.queue_draw()
            if self.pending:
                GLib.source_remove(self.pending)
            self.pending = GLib.timeout_add(60, self.settle)  # reduz em HYPER só quando parar de arrastar
        want = cur if self.horizontal else 64
        if abs(self.get_size_request()[0] - want) >= 2:
            GLib.idle_add(lambda: (self.set_size_request(want, 64), False)[1])

    def settle(self):
        self.pending = None
        self.rescale()
        return False

    def set_file(self, path):
        if path == self.path:
            return
        try:
            self.src = GdkPixbuf.Pixbuf.new_from_file(path) if path else None
            self.path = path
        except Exception:
            self.src = None
            self.path = None  # não memoriza a falha: o próximo refresh tenta de novo
        self.rescale()

    def rescale(self):
        self.sf = max(1, self.get_scale_factor())
        src = self.src
        self.pix, self.pix_size = None, self.size
        if src:
            target = self.size * self.sf
            k = max(target / src.get_width(), target / src.get_height())
            self.pix = src.scale_simple(max(1, round(src.get_width() * k)), max(1, round(src.get_height() * k)),
                                        GdkPixbuf.InterpType.HYPER)
        self.queue_draw()

    def draw(self, w, cr):
        s, r = self.size, self.radius
        if self.dynamic:
            cr.translate((self.get_allocated_width() - s) / 2, (self.get_allocated_height() - s) / 2)
        cr.new_sub_path()
        for cx, cy, a in ((s - r, r, -90), (s - r, s - r, 0), (r, s - r, 90), (r, r, 180)):
            cr.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
        cr.close_path()
        cr.clip()
        if self.pix:
            # a imagem pode estar reduzida para um tamanho antigo (a reescala HYPER é adiada
            # durante o redimensionamento): escala no desenho para sempre preencher o quadrado
            k = s / (self.pix_size or s)
            cr.scale(k / self.sf, k / self.sf)
            Gdk.cairo_set_source_pixbuf(cr, self.pix, (self.pix_size * self.sf - self.pix.get_width()) / 2,
                                        (self.pix_size * self.sf - self.pix.get_height()) / 2)
            cr.get_source().set_filter(cairo.FILTER_BEST)
            cr.paint()
        else:
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.paint()
            cr.set_source_rgba(1, 1, 1, 0.25)
            lay = self.create_pango_layout(G["note"])
            lay.set_font_description(Pango.FontDescription(f"GeistMono Nerd Font Propo {int(s * 0.28)}px"))
            tw, th = lay.get_pixel_size()
            cr.move_to((s - tw) / 2, (s - th) / 2)
            PangoCairo.show_layout(cr, lay)
        return False


class MediaPanel(Gtk.Box):
    """Tocando agora: capa, título, progresso (com seek) e controles.
    compact=True é o layout horizontal do picture-in-picture."""

    def __init__(self, compact=False, on_close=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.compact, self.player, self.length = compact, None, 0
        self.art = Art(92 if compact else 284, 10 if compact else 18, dynamic=compact)  # 10 = 26 (card) - 2 (borda) - 14 (padding)
        self.title = label("", "mtitle", True, 0 if compact else 0.5)
        self.artist = label("", "martist", True, 0 if compact else 0.5)
        self.title.set_max_width_chars(26 if compact else 28)
        self.artist.set_max_width_chars(30 if compact else 32)
        self.cur, self.tot = label("0:00", "mtime", xalign=0), label("0:00", "mtime", xalign=1)
        self.scale = make_scale(self.seek, 0, 1)
        self.scale.get_style_context().add_class("mprogress")
        self.prev = self.btn("prev", ["previous"], "ctl")
        self.play = self.btn("play", ["play-pause"], "play")
        self.next = self.btn("next", ["next"], "ctl")

        controls = hbox(4)
        controls.set_halign(Gtk.Align.START if compact else Gtk.Align.CENTER)
        for b in (self.prev, self.play, self.next):
            controls.pack_start(b, False, False, 0)
        times = hbox(6)
        times.pack_start(self.cur, False, False, 0)
        times.pack_start(self.scale, True, True, 0)
        times.pack_start(self.tot, False, False, 0)

        self.empty = vbox(8)
        self.empty.pack_start(label(G["note"], "empty-glyph"), False, False, 0)
        self.empty.pack_start(label("Nada tocando", "dim"), False, False, 0)

        if compact:
            self.col, self.controls = vbox(2), controls
            self.col.set_valign(Gtk.Align.CENTER)
            for w in (self.title, self.artist, times, controls):
                self.col.pack_start(w, False, False, 0)
            # capa dentro de um Overlay: no modo minimalista os botões ficam sobre ela
            self.art_box = Gtk.Overlay()
            self.art_box.add(self.art)
            self.mini_play = self.btn("play", ["play-pause"], "play")
            self.mini = hbox(2)
            self.mini.get_style_context().add_class("mini-pill")
            self.mini.set_opacity(0)
            self.mini.set_halign(Gtk.Align.CENTER)
            self.mini.set_valign(Gtk.Align.END)
            self.mini.set_margin_bottom(12)
            for b in (self.btn("prev", ["previous"], "ctl"), self.mini_play, self.btn("next", ["next"], "ctl")):
                self.mini.pack_start(b, False, False, 0)
            self.mini.show_all()
            self.mini.set_no_show_all(True)
            self.mini.hide()
            self.art_box.add_overlay(self.mini)
            self.content = hbox(14)
            self.content.pack_start(self.art_box, False, False, 0)
            self.content.pack_start(self.col, True, True, 0)
            self.vertical = self.minimal = False
        else:
            self.content = vbox(10)
            self.content.pack_start(self.art, False, False, 0)
            tbox = vbox(2)
            tbox.pack_start(self.title, False, False, 0)
            tbox.pack_start(self.artist, False, False, 0)
            self.content.pack_start(tbox, False, False, 4)
            self.content.pack_start(times, False, False, 0)
            self.content.pack_start(controls, False, False, 0)
        self.pack_start(self.content, compact, compact, 0)
        self.pack_start(self.empty, False, False, 0)
        # show_all() da janela não pode reexibir os dois estados ao mesmo tempo
        for w in (self.content, self.empty):
            w.show_all()
            w.set_no_show_all(True)
        self.content.hide()
        self.refresh()

    def set_vertical(self, v):
        """PiP em pé: capa em cima, título/progresso/botões embaixo (flex-col); deitado: lado a lado."""
        if self.compact and v != self.vertical:
            self.vertical = v
            self.apply_layout()

    def set_minimal(self, m):
        """Minimalista: só a capa, com os botões anterior / play-pause / próximo sobre ela."""
        if self.compact and m != self.minimal:
            self.minimal = m
            self.apply_layout()

    def apply_layout(self):
        v, mini = self.vertical, self.minimal
        wide = not (v or mini)  # capa à esquerda, texto à direita
        self.art.horizontal = wide
        self.art.set_size_request(64, 64)
        self.art.radius = 16 if mini else 10  # concêntrico com o card (26 - 2 de borda - padding 8 ou 14)
        self.art.set_vexpand(True)
        self.content.set_orientation(Gtk.Orientation.HORIZONTAL if wide else Gtk.Orientation.VERTICAL)
        self.content.set_spacing(12 if v else 14)
        self.col.set_visible(not mini)
        self.mini.set_visible(mini)
        self.col.set_valign(Gtk.Align.END if v else Gtk.Align.CENTER)
        self.col.set_spacing(4 if v else 2)
        self.controls.set_halign(Gtk.Align.CENTER if v else Gtk.Align.START)
        for l in (self.title, self.artist):
            l.set_xalign(0.5 if v else 0)
        ctx = self.get_style_context()
        (ctx.add_class if v and not mini else ctx.remove_class)("vertical")
        self.content.child_set_property(self.col, "expand", False)
        self.content.child_set_property(self.art_box, "expand", not wide)
        self.content.child_set_property(self.art_box, "fill", not wide)
        self.art.queue_resize()
        self.art.queue_draw()

    def btn(self, glyph, cmd, css):
        b = flat_button(label(G[glyph], "glyph"), css)
        b.connect("clicked", lambda *_: (spawn(["playerctl", "-p", self.player] + cmd) if self.player else None,
                                         GLib.timeout_add(180, self.refresh_once)))
        return b

    def seek(self, v):
        if self.player:
            spawn(["playerctl", "-p", self.player, "position", str(int(v))])

    def apply(self, info):
        self.content.set_visible(info is not None)
        self.empty.set_visible(info is None)
        if not info:
            self.player = None
            return
        self.player, self.length = info["player"], info["len"]
        self.art.set_file(info["art"])
        self.title.set_text(info["title"])
        self.artist.set_text(info["artist"] or info["album"] or "")
        g = G["pause"] if info["status"] == "Playing" else G["play"]
        self.play.get_child().set_text(g)
        if self.compact:
            self.mini_play.get_child().set_text(g)
        has_len = info["len"] > 0
        self.scale.set_sensitive(has_len)
        self.scale.set_range(0, max(1, info["len"] / 1_000_000))
        set_scale(self.scale, info["pos"] / 1_000_000 if has_len else 0)  # sem duração: barra vazia
        self.cur.set_text(fmt_time(info["pos"]))
        self.tot.set_text(fmt_time(info["len"]) if has_len else "--:--")

    def refresh_once(self):
        self.refresh()
        return False

    busy = False

    def refresh(self):
        """Um refresh por vez: threads sobrepostas baixavam/escreviam a mesma capa ao mesmo tempo."""
        if self.busy:
            return True
        self.busy = True

        def work():
            try:
                return media_info()
            except Exception:
                return False  # erro transitório: mantém a tela como está

        def done(info):
            self.busy = False
            if info is not False:
                self.apply(info)

        bg(work, done)
        return True


# ---------------------------------------------------- PICTURE-IN-PICTURE
def run_pip():
    """Janela comum (não layer-shell) para o Hyprland fixar/flutuar via window_rule
    (class waybar-media-pip). Arraste com o botão esquerdo; bordas/cantos redimensionam; ✕ fecha."""
    GLib.set_prgname("waybar-media-pip")
    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    win = Gtk.Window(title="waybar-media-pip")
    win.set_decorated(False)
    win.set_resizable(True)
    win.set_app_paintable(True)
    win.set_visual(win.get_screen().get_rgba_visual())
    win.set_default_size(400, 132)
    win.set_size_request(300, 130)

    panel = MediaPanel(compact=True)
    card = vbox(0)
    card.get_style_context().add_class("card")
    card.get_style_context().add_class("pip")
    card.get_style_context().add_class("media")
    card.pack_start(panel, True, True, 0)

    close = flat_button(label(G["close"], "glyph"), "pip-close")
    close.connect("clicked", lambda *_: Gtk.main_quit())
    toggle = flat_button(label(G["mini"], "glyph"), "pip-close")
    toggle.set_tooltip_text("Modo minimalista (duplo clique ou botão do meio)")
    tools = hbox(6)
    tools.set_halign(Gtk.Align.END)
    tools.set_valign(Gtk.Align.START)
    tools.set_margin_top(12)
    tools.set_margin_end(12)
    tools.set_opacity(0)
    tools.pack_start(toggle, False, False, 0)
    tools.pack_start(close, False, False, 0)
    overlay = Gtk.Overlay()
    overlay.add(card)
    overlay.add_overlay(tools)
    win.add(overlay)

    state_file = os.path.expanduser("~/.local/state/waybar-media-pip-mini")

    def set_mini(m, resize=True):
        panel.set_minimal(m)
        ctx = card.get_style_context()
        (ctx.add_class if m else ctx.remove_class)("mini")
        toggle.get_child().set_text(G["maxi"] if m else G["mini"])
        win.set_size_request(*((150, 150) if m else (300, 130)))
        try:
            os.makedirs(os.path.dirname(state_file), exist_ok=True)
            if m:
                open(state_file, "w").close()
            elif os.path.exists(state_file):
                os.remove(state_file)
        except OSError:
            pass
        if resize:  # a regra do Hyprland só dimensiona na abertura; ajusta o tamanho ao trocar de modo
            w, h = (220, 220) if m else (400, 148)
            spawn(["hyprctl", "dispatch",
                   f'hl.dsp.window.resize({{ x = {w}, y = {h}, relative = false, window = "class:^waybar-media-pip$" }})'])

    toggle.connect("clicked", lambda *_: set_mini(not panel.minimal))

    anim = {}

    def fade(widget, target, ms=160):
        """Transição suave de opacidade (GTK3 CSS não anima opacity)."""
        if id(widget) in anim:
            GLib.source_remove(anim.pop(id(widget)))
        start, t0 = widget.get_opacity(), GLib.get_monotonic_time()

        def step():
            k = min(1.0, (GLib.get_monotonic_time() - t0) / (ms * 1000))
            widget.set_opacity(start + (target - start) * (1 - (1 - k) ** 3))  # ease-out
            if k >= 1.0:
                anim.pop(id(widget), None)
                return False
            return True
        anim[id(widget)] = GLib.timeout_add(16, step)

    # --- foco só com o mouse em cima -------------------------------------------------------
    # O PiP é fixo (aparece em todas as workspaces) e o Hyprland o escolhe como janela ativa
    # ao trocar de workspace (SUPER+1/2...). Aqui ele devolve o foco para a janela que estava
    # em uso sempre que ficar ativo sem o ponteiro sobre ele.
    hover = [False]
    PIP_CLASS = "waybar-media-pip"

    DEBUG = bool(os.environ.get("WAYBAR_PIP_DEBUG"))

    def dbg(*a):
        if DEBUG:
            print("[pip-focus]", *a, file=sys.stderr, flush=True)

    def release_focus():  # roda em thread (chama o hyprctl)
        try:
            aw = json.loads(sh(["hyprctl", "activewindow", "-j"]) or "{}")
            dbg("ativa:", aw.get("class"))
            if aw.get("class") != PIP_CLASS:
                return
            cur = cursor()
            ax, ay = aw["at"]
            aw_, ah = aw["size"]
            if drag["mode"] or (cur and ax <= cur[0] <= ax + aw_ and ay <= cur[1] <= ay + ah):
                dbg("ponteiro dentro / arrastando: mantém o foco")
                return
            # workspace ATIVA do monitor em foco (a do PiP fixo é só a "de origem", não a atual)
            mons = json.loads(sh(["hyprctl", "monitors", "-j"]))
            ws = next(m for m in mons if m.get("focused"))["activeWorkspace"]["id"]
            cands = [c for c in json.loads(sh(["hyprctl", "clients", "-j"]))
                     if c.get("mapped") and c.get("class") != PIP_CLASS
                     and c["workspace"]["id"] == ws and c.get("focusHistoryID", -1) >= 0]
            dbg("ws", ws, "candidatas", [c["class"] for c in cands])
            if cands:  # a mais recentemente focada nesta workspace
                best = min(cands, key=lambda c: c["focusHistoryID"])
                before = cursor()
                sh(["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{best["address"]}" }})'])
                # focar uma janela leva o cursor ao centro dela (o "mouse pula para o meio da tela"):
                # devolve o ponteiro para onde estava
                if before:
                    hypr(f'dispatch hl.dsp.cursor.move({{ x = {before[0]}, y = {before[1]} }})')
                dbg("devolveu foco para", best["class"], "| cursor restaurado em", before)
        except Exception as e:
            dbg("erro:", repr(e))

    def check_focus():
        dbg("check, hover =", hover[0])
        if not hover[0] and not drag["mode"]:
            bg(release_focus)
        return False

    def listen_hypr():  # thread: eventos do Hyprland (.socket2)
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        path = f"{os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')}/hypr/{sig}/.socket2.sock"
        while sig:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sk:
                    sk.connect(path)
                    for line in sk.makefile("r", errors="ignore"):
                        if line.startswith(("activewindowv2>>", "workspacev2>>")):
                            dbg("evento:", line.strip())
                            GLib.idle_add(lambda: (GLib.timeout_add(60, check_focus), False)[1])
            except OSError:
                pass
            threading.Event().wait(2)  # reconecta se o socket cair

    threading.Thread(target=listen_hypr, daemon=True).start()

    def on_leave_enter(w, ev):
        inside = ev.type == Gdk.EventType.ENTER_NOTIFY or ev.detail == Gdk.NotifyType.INFERIOR
        hover[0] = inside
        if not inside:  # o mouse saiu: se o PiP ficou com o foco, devolve
            GLib.timeout_add(120, check_focus)
        v = 1 if inside else 0
        fade(tools, v)
        fade(panel.mini, v)  # modo minimalista: botões só no hover, capa em evidência
        return False

    def on_size(w, a):  # vertical quando a janela é "alta"; histerese para não alternar na fronteira
        if a.height > a.width * 0.70:
            GLib.idle_add(lambda: (panel.set_vertical(True), False)[1])
        elif a.height < a.width * 0.55:
            GLib.idle_add(lambda: (panel.set_vertical(False), False)[1])

    win.connect("size-allocate", on_size)

    E = Gdk.WindowEdge
    EDGE_CURSOR = {E.NORTH: "n-resize", E.SOUTH: "s-resize", E.WEST: "w-resize", E.EAST: "e-resize",
                   E.NORTH_WEST: "nw-resize", E.NORTH_EAST: "ne-resize",
                   E.SOUTH_WEST: "sw-resize", E.SOUTH_EAST: "se-resize"}

    def edge_at(w, x, y, m=9):
        a = w.get_allocation()
        top, bot, left, right = y < m, y > a.height - m, x < m, x > a.width - m
        if top and left: return E.NORTH_WEST
        if top and right: return E.NORTH_EAST
        if bot and left: return E.SOUTH_WEST
        if bot and right: return E.SOUTH_EAST
        if top: return E.NORTH
        if bot: return E.SOUTH
        if left: return E.WEST
        if right: return E.EAST
        return None

    # Arrastar/redimensionar SEM begin_move_drag/begin_resize_drag: no Hyprland esses pedidos
    # do GTK fazem o ponteiro pular para o meio da tela. Aqui a janela é movida pelo socket de
    # comandos do Hyprland a partir da posição global do cursor, e o ponteiro não é tocado.
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    cmd_sock = f"{os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')}/hypr/{sig}/.socket.sock"
    SEL = f'window = "class:^{PIP_CLASS}$"'
    drag = {"mode": None}

    def hypr(cmd):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sk:
                sk.settimeout(0.5)
                sk.connect(cmd_sock)
                sk.sendall(cmd.encode())
                sk.shutdown(socket.SHUT_WR)
                out = b""
                while True:
                    chunk = sk.recv(65536)
                    if not chunk:
                        return out.decode()
                    out += chunk
        except OSError:
            return ""

    def cursor():
        try:
            c = json.loads(hypr("j/cursorpos"))
            return c["x"], c["y"]
        except Exception:
            return None

    def start_drag(edge):
        c = cursor()
        try:
            me = next(w for w in json.loads(hypr("j/clients")) if w.get("class") == PIP_CLASS)
        except Exception:
            me = None
        if c and me:
            drag.update(mode="move" if edge is None else "resize", edge=edge, c0=c, at0=me["at"],
                        size0=me["size"], last=None)

    def do_drag():
        c = cursor()
        if not c or drag["mode"] is None:
            return
        dx, dy = c[0] - drag["c0"][0], c[1] - drag["c0"][1]
        x0, y0 = drag["at0"]
        w0, h0 = drag["size0"]
        if drag["mode"] == "move":
            target = (x0 + dx, y0 + dy, w0, h0)
        else:
            e = drag["edge"]
            minw, minh = win.get_size_request()
            nx, ny, nw, nh = x0, y0, w0, h0
            if e in (E.EAST, E.NORTH_EAST, E.SOUTH_EAST):
                nw = max(minw, w0 + dx)
            if e in (E.WEST, E.NORTH_WEST, E.SOUTH_WEST):
                nw = max(minw, w0 - dx)
                nx = x0 + (w0 - nw)
            if e in (E.SOUTH, E.SOUTH_EAST, E.SOUTH_WEST):
                nh = max(minh, h0 + dy)
            if e in (E.NORTH, E.NORTH_EAST, E.NORTH_WEST):
                nh = max(minh, h0 - dy)
                ny = y0 + (h0 - nh)
            target = (nx, ny, nw, nh)
        if target == drag["last"]:
            return
        drag["last"] = target
        x, y, w_, h_ = target
        if drag["mode"] == "resize" and (w_, h_) != (w0, h0):
            hypr(f'dispatch hl.dsp.window.resize({{ x = {w_}, y = {h_}, relative = false, {SEL} }})')
        if (x, y) != (x0, y0):
            hypr(f'dispatch hl.dsp.window.move({{ x = {x}, y = {y}, relative = false, {SEL} }})')

    def on_motion(w, ev):
        if drag["mode"] and ev.state & Gdk.ModifierType.BUTTON1_MASK:
            do_drag()
            return False
        edge = edge_at(w, ev.x, ev.y)
        w.get_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(), EDGE_CURSOR[edge]) if edge else None)
        return False

    def on_release(w, ev):
        if ev.button == 1:
            drag["mode"] = None
        return False

    def on_press(w, ev):
        if ev.button == 1:
            start_drag(edge_at(w, ev.x, ev.y))
        elif ev.button == 3:
            Gtk.main_quit()
        elif ev.button == 2:
            set_mini(not panel.minimal)
        return False

    def on_double(w, ev):
        if ev.type == Gdk.EventType.DOUBLE_BUTTON_PRESS and ev.button == 1 and edge_at(w, ev.x, ev.y) is None:
            set_mini(not panel.minimal)
        return False

    win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                   Gdk.EventMask.BUTTON1_MOTION_MASK | Gdk.EventMask.POINTER_MOTION_MASK |
                   Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
    win.connect("enter-notify-event", on_leave_enter)
    win.connect("leave-notify-event", on_leave_enter)
    win.connect("button-press-event", on_press)
    win.connect("button-release-event", on_release)
    win.connect("button-press-event", on_double)
    win.connect("motion-notify-event", on_motion)
    win.connect("destroy", Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (Gtk.main_quit(), False)[1])
    GLib.timeout_add_seconds(1, panel.refresh)
    if os.path.exists(state_file):  # reabre no último modo
        set_mini(True, resize=False)
        GLib.timeout_add(500, lambda: (spawn(["hyprctl", "dispatch",
            'hl.dsp.window.resize({ x = 220, y = 220, relative = false, window = "class:^waybar-media-pip$" })']), False)[1])
    win.show_all()
    panel.apply(None)
    panel.refresh()
    Gtk.main()


CSS = b"""
window { background: transparent; }
.card {
  background: rgba(22, 22, 24, 0.70);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 22px;
  padding: 18px;
}
* { font-family: "Geist", "GeistMono Nerd Font Propo", sans-serif; color: #cad3f5; font-size: 13px; }
label.glyph, label.big-glyph, label.empty-glyph, label.profile-glyph { font-family: "Busca Icons"; }
label.glyph { font-size: 17px; }
label.big-glyph { font-size: 24px; color: #7dc4e4; }
label.empty-glyph { font-size: 38px; color: rgba(255,255,255,0.22); }
label.profile-glyph { font-size: 20px; }
label.title { font-size: 15px; font-weight: 600; }
label.dayhero { font-size: 48px; font-weight: 700; }
label.gval { font-size: 19px; font-weight: 700; }
label.dow { font-size: 11px; font-weight: 600; color: #8087a2; padding-bottom: 4px; }
label.wk { font-size: 10px; color: #5b6078; min-width: 22px; }
label.day { min-width: 36px; min-height: 34px; border-radius: 17px; font-size: 13px; }
label.day.weekend { color: #a5adcb; }
label.day.dim { color: #5b6078; }
label.day.today { background: #7dc4e4; color: #1e2030; font-weight: 700; }
label.small { font-size: 12px; color: #a5adcb; }
label.pct { font-size: 30px; font-weight: 700; }
label.accent { color: #7dc4e4; }
label.dim { color: #8087a2; }
label.err { color: #ed8796; }
button.icon-btn.tab { padding: 0 7px; margin: -3px 0; border-radius: 999px; }
button.tab label { color: #5b6078; }
button.tab.filled label { color: #cad3f5; }
button.tab.active { background: rgba(255,255,255,0.14); }
button.tab.active label { color: #ffffff; }
label.section { font-size: 10px; font-weight: 700; color: #8087a2; letter-spacing: 1px; margin-top: 2px; }
label.stat { font-size: 16px; font-weight: 700; }
.notebox label.small { font-size: 11px; }
label.dot { font-size: 9px; color: #5b6078; }
label.dot.on { color: #a6da95; }
label.dot.warn { color: #f5a97f; }
button.icon-btn:disabled label { color: #5b6078; }
label.pill { font-size: 11px; color: #a6da95; background: rgba(166,218,149,0.16); border-radius: 999px; padding: 1px 8px; }
label.pill.warn { color: #f5a97f; background: rgba(245,169,127,0.18); }
levelbar trough { min-height: 5px; padding: 0; border: none; border-radius: 3px; background: rgba(255,255,255,0.14); }
levelbar block { min-height: 5px; border: none; border-radius: 3px; }
levelbar block.empty { background: transparent; }
levelbar.cpu block.filled { background: #facc40; }
levelbar.gpu block.filled { background: #73d1e6; }
levelbar.battery trough, levelbar.battery block { min-height: 8px; border-radius: 4px; }
levelbar.battery block.filled { background: #a6da95; }
label.port { font-weight: 700; font-feature-settings: "tnum"; }
button.row, button.icon-btn, button.profile {
  background: transparent; border: none; box-shadow: none; outline: none;
  border-radius: 12px; padding: 8px 10px;
}
button.icon-btn { padding: 6px 8px; }
button.row:hover, button.icon-btn:hover, button.profile:hover { background: rgba(255,255,255,0.09); }
button.row.active { background: rgba(125,196,228,0.18); }
button.profile { padding: 10px 0; background: rgba(255,255,255,0.07); }
button.profile.active { background: rgba(125,196,228,0.30); }
button.profile.active label { color: #7dc4e4; }
button.dim label { color: #6e738d; }
button.spin label { color: #7dc4e4; }
.card.island { background: transparent; border: none; border-radius: 0; }
.card.island .notebox { background: rgba(255,255,255,0.08); }
.card.media { background: rgba(0, 0, 0, 0.75); border: 2px solid #52525b;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.10); }
.card.media label { color: #f4f4f5; }
.card.media label.mtitle { color: #ffffff; }
.card.media label.martist { color: #a1a1aa; }
.card.media label.mtime, .card.media label.dim, .card.media label.empty-glyph { color: #71717a; }
.card.media button.ctl label { color: #f4f4f5; }
.card.media button.ctl:hover, .card.media button.icon-btn:hover { background: rgba(255,255,255,0.10); }
.card.media button.play label { color: #0a0a0a; }
.card.media scale trough { background: rgba(255,255,255,0.16); }
.card.media scale highlight { background: #f4f4f5; }
.card.media scale slider { background: #ffffff; }
label.mtitle { font-size: 17px; font-weight: 700; }
label.martist { font-size: 13px; color: #a5adcb; }
label.mtime { font-size: 11px; color: #8087a2; font-feature-settings: "tnum"; }
.card.pip { padding: 14px; border-radius: 26px; box-shadow: inset 0 1px 0 rgba(255,255,255,0.12), inset 0 0 0 1px rgba(0,0,0,0.35); }
.vertical label.mtitle { font-size: 16px; }
button.pip-close { background: rgba(20,22,34,0.62); border: 1px solid rgba(255,255,255,0.14); border-radius: 999px; padding: 2px 6px; box-shadow: none; }
button.pip-close:hover { background: rgba(237,135,150,0.85); }
button.pip-close label { font-size: 13px; color: #ffffff; }
.card.pip.mini { padding: 8px; }
.mini-pill { background: rgba(0,0,0,0.62); border: 1px solid rgba(255,255,255,0.14); border-radius: 999px; padding: 3px 6px; }
.mini-pill button.ctl { padding: 4px 9px; }
.mini-pill button.play { padding: 4px 11px; }
.mini-pill button.ctl label, .mini-pill button.play label { font-size: 16px; }
.card.pip label.mtitle { font-size: 14px; }
.card.pip label.martist { font-size: 12px; }
button.ctl { border-radius: 999px; padding: 6px 12px; background: transparent; border: none; box-shadow: none; }
button.ctl:hover { background: rgba(255,255,255,0.10); }
button.ctl label { font-size: 20px; }
button.play { border-radius: 999px; padding: 6px 14px; background: rgba(255,255,255,0.92); border: none; box-shadow: none; }
button.play:hover { background: #ffffff; }
button.play label { color: #1e2030; font-size: 20px; }
scale.mprogress trough { min-height: 5px; }
scale.mprogress slider { min-width: 12px; min-height: 12px; margin: -4px; }
scale trough { min-height: 8px; border-radius: 4px; background: rgba(255,255,255,0.15); border: none; }
scale highlight { background: #7dc4e4; border-radius: 4px; border: none; }
scale slider { min-width: 18px; min-height: 18px; margin: -6px; border-radius: 9px; background: #f4f6ff; border: none; }
switch { background: rgba(255,255,255,0.18); border-radius: 14px; border: none; min-width: 46px; min-height: 26px; }
switch:checked { background: #7dc4e4; }
switch slider { background: #ffffff; border-radius: 12px; min-width: 22px; min-height: 22px; border: none; margin: 2px; }
.tile { background: rgba(255,255,255,0.07); border-radius: 14px; padding: 4px; }
.tile.active { background: rgba(125,196,228,0.24); }
.tile.active .tile-toggle label { color: #7dc4e4; }
button.tile-toggle, button.tile-body { background: transparent; border: none; box-shadow: none; border-radius: 10px; padding: 6px; }
button.tile-toggle:hover, button.tile-body:hover { background: rgba(255,255,255,0.09); }
label.tile-title { font-weight: 600; }
.notebox { background: rgba(255,255,255,0.07); border-radius: 14px; padding: 10px 12px; }
textview.note, textview.note text { background: transparent; color: #cad3f5; caret-color: #7dc4e4; }
separator { background: rgba(255,255,255,0.10); min-height: 1px; }
entry { background: rgba(255,255,255,0.10); border: none; border-radius: 10px; padding: 7px 10px; box-shadow: none; }
scrolledwindow undershoot, scrolledwindow overshoot { background: none; }
scrollbar { opacity: 0; }
"""


def cursor_and_monitor():
    try:
        cur = json.loads(sh(["hyprctl", "cursorpos", "-j"]))
        mons = json.loads(sh(["hyprctl", "monitors", "-j"]))
        mon = next((m for m in mons if m.get("focused")), mons[0])
        return cur["x"] - mon["x"], mon["width"] / mon.get("scale", 1)
    except Exception:
        return 960, 1920


def already_running():
    """Alterna: mesmo menu aberto -> fecha; outro menu -> substitui."""
    try:
        kind, pid = open(PIDFILE).read().split()
        pid = int(pid)
        os.kill(pid, 0)
        if "popup.py" in open(f"/proc/{pid}/cmdline").read():
            os.kill(pid, signal.SIGTERM)
            return kind == KIND
    except Exception:
        pass
    return False


def main():
    if KIND == "open-player":
        time.sleep(0.15)
        open_player(*sys.argv[2:4])
        return
    if already_running():
        return
    with open(PIDFILE, "w") as f:
        f.write(f"{KIND} {os.getpid()}")
    if KIND == "media-pip":
        try:
            run_pip()
        finally:
            try:
                os.remove(PIDFILE)
            except OSError:
                pass
        return

    cx, mw = cursor_and_monitor()
    if len(sys.argv) > 2 and KIND != "notch":  # x manual (testes)
        cx = int(sys.argv[2])
    width = CARD_W
    if KIND == "notch":  # hangs from the middle of the screen, wherever the pointer is
        width, cx = NOTCH_W, mw / 2
    left = int(max(8, min(cx - width / 2, mw - width - 8)))

    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    win = Gtk.Window()
    win.set_app_paintable(True)
    win.set_visual(win.get_screen().get_rgba_visual())
    GtkLayerShell.init_for_window(win)
    GtkLayerShell.set_namespace(win, "waybar-island-panel" if KIND == "notch" else "waybar-popup")
    GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
    GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.ON_DEMAND)
    for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
        GtkLayerShell.set_anchor(win, edge, True)
    GtkLayerShell.set_margin(win, GtkLayerShell.Edge.TOP, 0 if KIND == "notch" else BAR_H)
    GtkLayerShell.set_exclusive_zone(win, -1)

    panel = {"bluetooth": BluetoothPanel, "wifi": WifiPanel, "battery": BatteryPanel, "control": ControlPanel, "docker": DockerPanel, "ports": PortsPanel, "hotspot": HotspotPanel, "notch": NotchPanel, "calendar": CalendarPanel, "system": SystemPanel}[KIND]()
    card = vbox(0)
    card.get_style_context().add_class("card")
    card.set_size_request(width, -1)
    card.pack_start(panel, True, True, 0)

    fixed = Gtk.Fixed()
    fixed.put(card, left, 0 if KIND == "notch" else 8)
    growth = None
    if KIND == "notch":
        growth = Growth(card, panel, int(sys.argv[2]) if len(sys.argv) > 2 else 186)

    def dismiss():
        if growth:
            growth.close(Gtk.main_quit)
        else:
            Gtk.main_quit()
    win.add(fixed)

    win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)

    def on_press(w, ev):
        # a press that bubbles up from a child window carries that child's coordinates
        target = Gtk.get_event_widget(ev)
        if target is not None and (target is card or target.is_ancestor(card)):
            return False
        a = card.get_allocation()
        if not (a.x <= ev.x <= a.x + a.width and a.y <= ev.y <= a.y + a.height):
            dismiss()
        return False

    win.connect("button-press-event", on_press)
    win.connect("key-press-event", lambda w, ev: dismiss() if ev.keyval == Gdk.KEY_Escape else None)
    win.connect("destroy", Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (Gtk.main_quit(), False)[1])
    GLib.timeout_add_seconds(1 if KIND == "system" else 2, panel.refresh)

    win.show_all()
    if hasattr(panel, "pass_box"):
        panel.pass_box.hide()
    try:
        Gtk.main()
    finally:
        if KIND == "notch":
            panel.mirror.stop()
        try:
            if open(PIDFILE).read().split()[1] == str(os.getpid()):
                os.remove(PIDFILE)
        except Exception:
            pass


if __name__ == "__main__":
    main()
