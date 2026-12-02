"""Render with aerender, the command-line renderer that ships with After Effects."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .bridge import AEApp, AEError


def build_command(
    aerender: Path,
    project: str,
    comp: str | None = None,
    output: str | None = None,
    render_settings: str | None = None,
    output_module: str | None = None,
    start_frame: int | None = None,
    end_frame: int | None = None,
    extra_args: list[str] | None = None,
) -> list[str]:
    cmd = [str(aerender), "-project", project]
    if comp:
        cmd += ["-comp", comp]
    if output:
        if not comp:
            raise ValueError("`output` needs `comp`: without a comp, aerender renders the project's render queue as it is set up.")
        cmd += ["-output", output]
    if render_settings:
        cmd += ["-RStemplate", render_settings]
    if output_module:
        cmd += ["-OMtemplate", output_module]
    if start_frame is not None:
        cmd += ["-s", str(int(start_frame))]
    if end_frame is not None:
        cmd += ["-e", str(int(end_frame))]
    if extra_args:
        cmd += list(extra_args)
    return cmd


def run(app: AEApp, cmd: list[str], timeout: float) -> dict:
    if not app.aerender.exists():
        raise AEError(f"aerender not found at {app.aerender}")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
    except subprocess.TimeoutExpired as exc:
        raise AEError(f"aerender did not finish within {int(timeout)} s and was stopped.") from exc
    log = (proc.stdout + "\n" + proc.stderr).strip().splitlines()
    errors = [line for line in log if "error" in line.lower()]
    return {
        "ok": proc.returncode == 0 and not any("aerender error" in e.lower() for e in errors),
        "returncode": proc.returncode,
        "command": cmd,
        "errors": errors[-20:],
        "log_tail": log[-40:],
    }
