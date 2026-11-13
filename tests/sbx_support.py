# ABOUTME: Helpers for tests that run in Docker Sandboxes: the template they use, and removal of
# ABOUTME: exactly the sandboxes that mount a given test folder (never anyone else's).
import json
import os
import subprocess
from pathlib import Path

# Built by `just sbx-template java`: JDK 25 + Maven, for the demo project.
TEMPLATE = os.environ.get("FF_TEST_SBX_TEMPLATE", "flow-factory-java:latest")


def sbx_isolation_toml() -> str:
    return (
        'min_executor = "sbx"\n'
        '[isolation.workspace-readwrite]\nexecutor = "sbx"\n'
        '[isolation.workspace-readonly]\nexecutor = "sbx"\nmount = "readonly"\n'
    )


def project_template_toml(project: Path, template: str = TEMPLATE) -> str:
    return f'[project."{project.resolve().as_posix()}"]\ntemplate = "{template}"\n'


def sandboxes_mounting(root: Path) -> list[str]:
    listed = subprocess.run(
        ["sbx", "ls", "--json"],
        capture_output=True,
        text=True,
        check=True,
        stdin=subprocess.DEVNULL,
    )
    prefix = str(root.resolve())
    return [
        s["name"]
        for s in json.loads(listed.stdout)
        if s["name"].startswith("ff-")
        and any(m.startswith(prefix + "/") for m in s.get("mounts", []))
    ]


def remove_sandboxes_mounting(root: Path) -> None:
    names = sandboxes_mounting(root)
    if names:
        subprocess.run(
            ["sbx", "rm", "-f", *names], capture_output=True, stdin=subprocess.DEVNULL, check=True
        )


def in_sandbox(name: str, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sbx", "exec", name, *argv], capture_output=True, text=True, stdin=subprocess.DEVNULL
    )


def tagged_pids(sandbox: str, tag: str) -> list[int]:
    """Processes in the sandbox started by the `sbx exec` with this tag (see sbx.kill_tagged)."""
    script = (
        'for d in /proc/[0-9]*; do if tr "\\0" "\\n" < "$d/environ" 2>/dev/null'
        ' | grep -qx "FF_TAG=$1"; then echo "${d#/proc/}"; fi; done'
    )
    done = subprocess.run(
        ["sbx", "exec", "-u", "root", sandbox, "sh", "-c", script, "sh", tag],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return [int(pid) for pid in done.stdout.split()]
