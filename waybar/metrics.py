"""CPU, GPU, memory and temperatures for the System panel, with no GTK in it."""
import glob
import os

KEPT = 90


def read(path, default=""):
    try:
        with open(path) as handle:
            return handle.read()
    except OSError:
        return default


def counters():
    """Totals that only mean something as a difference between two readings."""
    cpu = list(map(int, read("/proc/stat").split("\n", 1)[0].split()[1:]))
    rc6 = next(iter(glob.glob("/sys/class/drm/card*/gt/gt0/rc6_residency_ms")), None)
    return {
        "total": sum(cpu),
        "idle": cpu[3] + cpu[4],
        "asleep": int(read(rc6, "0") or 0) if rc6 else None,
        "clock": float(read("/proc/uptime").split()[0]),
    }


def usage(before, now):
    """(cpu %, gpu % or None). The Intel GPU reports how long it slept."""
    total = now["total"] - before["total"]
    cpu = 100 * (total - (now["idle"] - before["idle"])) / total if total > 0 else 0
    elapsed = (now["clock"] - before["clock"]) * 1000
    gpu = None
    if now["asleep"] is not None and elapsed > 0:
        gpu = min(100, max(0, 100 - 100 * (now["asleep"] - before["asleep"]) / elapsed))
    return cpu, gpu


def parse_memory(text):
    """Sizes in GB."""
    kb = {key: int(value.split()[0]) for key, value in (line.split(":") for line in text.splitlines())}
    gb = lambda value: value / 1048576
    return {
        "total": gb(kb["MemTotal"]),
        "used": gb(kb["MemTotal"] - kb["MemAvailable"]),
        "cached": gb(kb["Cached"]),
        "swap": gb(kb["SwapTotal"] - kb["SwapFree"]),
    }


def memory():
    found = parse_memory(read("/proc/meminfo"))
    waiting = read("/proc/pressure/memory").split("avg10=")
    stalled = float(waiting[1].split()[0]) if len(waiting) > 1 else 0
    found["pressure"] = "Critical" if stalled >= 30 else "High" if stalled >= 10 else "Normal"
    return found


def temperature(sensor):
    for folder in glob.glob("/sys/class/hwmon/*"):
        if read(f"{folder}/name").strip() == sensor:
            value = read(f"{folder}/temp1_input")
            return int(value) / 1000 if value else None
    return None


def uptime():
    minutes = int(float(read("/proc/uptime").split()[0]) // 60)
    days, hours = minutes // 1440, minutes % 1440 // 60
    return f"{days}d {hours}h" if days else f"{hours}h {minutes % 60}m"
