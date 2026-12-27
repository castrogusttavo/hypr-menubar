"""What the Docker menu shows and does, with no GTK in it.

It lists, starts and stops. Nothing here removes a container, image or volume.
"""
import subprocess

FIELDS = ("{{.ID}}", "{{.Names}}", "{{.State}}", "{{.Status}}",
          '{{.Label "com.docker.compose.project"}}', '{{.Label "com.docker.compose.service"}}')
ACTIVE = ("running", "restarting", "paused")
LOOSE = ""  # containers that belong to no compose project


def run(args, timeout=10):
    """(output, None) on success, (None, the reason) on failure."""
    try:
        done = subprocess.run(["docker", *args], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=timeout)
    except FileNotFoundError:
        return None, "Docker isn't installed"
    except subprocess.TimeoutExpired:
        return None, "Docker didn't answer in time"
    if done.returncode:
        lines = done.stderr.strip().splitlines()
        return None, lines[-1] if lines else "Docker returned an error"
    return done.stdout, None


def parse(output):
    """[(project, containers)]: projects with something up come first."""
    projects = {}
    for line in output.splitlines():
        ident, name, state, status, project, service = line.split("\t")
        projects.setdefault(project, []).append({
            "id": ident, "name": service or name, "container": name,
            "state": state, "status": status.replace(" (healthy)", ""), "active": state in ACTIVE,
        })
    for containers in projects.values():
        containers.sort(key=lambda c: (not c["active"], c["name"]))
    return sorted(projects.items(), key=lambda item: (
        not any(c["active"] for c in item[1]), item[0] == LOOSE, item[0]))


def listing():
    output, error = run(["ps", "--all", "--format", "\t".join(FIELDS)])
    if error is None:
        return parse(output), None
    lowered = error.lower()
    if "permission denied" in lowered:
        return None, "No permission to use Docker"
    if "cannot connect" in lowered or "failed to connect" in lowered:
        return None, "Docker isn't running"
    return None, error


def act(action, project, containers):
    """start, stop or restart a whole project (by name) or single containers. Returns the error."""
    if project:
        args = ["compose", "--project-name", project, action]
    else:
        paused = action == "start" and all(c["state"] == "paused" for c in containers)
        args = ["unpause" if paused else action, *(c["id"] for c in containers)]
    return run(args, timeout=180)[1]


def logs_command(container):
    return ["ghostty", "--wait-after-command=true", "-e",
            "docker", "logs", "--follow", "--tail", "200", container["container"]]


def shell_command(container):
    return ["ghostty", "-e", "docker", "exec", "-it", container["container"],
            "sh", "-c", "command -v bash >/dev/null && exec bash; exec sh"]
