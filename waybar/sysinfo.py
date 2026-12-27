#!/usr/bin/env python3
"""Saída JSON para o módulo custom/cpu da waybar (ícone + tooltip com CPU, RAM, disco e temperatura)."""
import json
import os
import shutil
import time


def cpu_times():
    v = list(map(int, open("/proc/stat").readline().split()[1:]))
    return sum(v), v[3] + v[4]


def temp():
    best, base = None, "/sys/class/hwmon/"
    for h in sorted(os.listdir(base)):
        try:
            name = open(f"{base}{h}/name").read().strip()
        except Exception:
            continue
        if name not in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
            continue
        for fn in os.listdir(f"{base}{h}"):
            if fn.startswith("temp") and fn.endswith("_input"):
                try:
                    t = int(open(f"{base}{h}/{fn}").read()) / 1000
                    best = t if best is None else max(best, t)
                except Exception:
                    pass
    return best or 0


a = cpu_times()
time.sleep(0.3)
b = cpu_times()
dt, di = b[0] - a[0], b[1] - a[1]
cpu = 100 * (dt - di) / dt if dt else 0
mem = {k: int(v.split()[0]) for k, v in (l.split(":") for l in open("/proc/meminfo"))}
total = mem["MemTotal"] / 1048576
used = total - mem["MemAvailable"] / 1048576
du = shutil.disk_usage("/")
t = temp()
fmt = lambda x: f"{x:.1f}"
tip = (f"CPU: {cpu:.0f}%\\nRAM: {fmt(used)} / {fmt(total)} GB ({100 * used / total:.0f}%)\\n"
       f"Disk: {du.used / 1e9:.0f} / {du.total / 1e9:.0f} GB ({100 * du.used / du.total:.0f}%)\\nTemperature: {t:.0f}°C")
cls = "critical" if cpu >= 90 else "warning" if cpu >= 75 else ""
print(json.dumps({"text": "􀀗", "tooltip": tip.replace("\\n", "\n"), "class": cls}))
