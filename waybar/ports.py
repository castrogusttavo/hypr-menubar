"""What is listening on this machine, with no GTK in it."""
import os
import re
import signal
import subprocess
import time

import containers


def sockets():
    """{port: pid or None} of everything listening on TCP."""
    output = subprocess.run(["ss", "-Hltnp"], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=10).stdout
    return parse_sockets(output)


def parse_sockets(output):
    found = {}
    for line in output.splitlines():
        port = int(line.split()[3].rsplit(":", 1)[1])
        pid = re.search(r"pid=(\d+)", line)
        found[port] = found.get(port) or (int(pid.group(1)) if pid else None)
    return found


def parse_published(output):
    """{host port: (container id, name)} from `docker ps`."""
    found = {}
    for line in output.splitlines():
        ident, name, ports = line.split("\t")
        for first, last in re.findall(r":(\d+)(?:-(\d+))?->", ports):
            for port in range(int(first), int(last or first) + 1):
                found[port] = (ident, name)
    return found


def process(pid):
    """(name, folder it runs in)."""
    try:
        with open(f"/proc/{pid}/comm") as comm:
            name = comm.read().strip()
        folder = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return "unknown", ""
    plain = folder in ("/", os.path.expanduser("~"))
    return name, "" if plain else os.path.basename(folder)


def listing():
    """Containers and your own processes first; what only root can name is "system"."""
    published = parse_published(containers.run(["ps", "--format", "{{.ID}}\t{{.Names}}\t{{.Ports}}"])[0] or "")
    entries = []
    for port, pid in sorted(sockets().items()):
        entry = {"port": port, "pid": pid, "container": None, "kind": "system", "title": "System", "detail": ""}
        if port in published:
            ident, name = published[port]
            entry.update(kind="container", container=ident, title=name, detail="Container")
        elif pid:
            title, folder = process(pid)
            entry.update(kind="process", title=title, detail=folder or f"PID {pid}")
        entries.append(entry)
    return entries


def kill(entry):
    """Stops whatever holds the port. Returns the error."""
    if entry["kind"] == "container":
        return containers.run(["stop", entry["container"]], timeout=60)[1]
    if sockets().get(entry["port"]) != entry["pid"]:
        return None  # it is already gone
    try:
        os.kill(entry["pid"], signal.SIGTERM)
    except ProcessLookupError:
        return None
    except OSError as error:
        return error.strerror
    for _ in range(20):
        time.sleep(0.1)
        if sockets().get(entry["port"]) != entry["pid"]:
            return None
    return "Still listening"
