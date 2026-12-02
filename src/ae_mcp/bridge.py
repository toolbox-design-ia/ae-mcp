"""Talk to a running After Effects: run ExtendScript through AppleScript `DoScriptFile` (macOS).

Each call writes a small .jsx (the agent's code wrapped by data/runtime.jsx) to a private temp
folder, asks After Effects to run it, and reads back the JSON result the script writes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

RUNTIME = files("ae_mcp").joinpath("data/runtime.jsx").read_text(encoding="utf-8")

# A running AE on macOS: /Applications/Adobe After Effects 2026/Adobe After Effects 2026.app/Contents/MacOS/After Effects
_PROC_RE = re.compile(r"(?P<bundle>/.*?/(?P<name>Adobe After Effects[^/]*)\.app)/Contents/MacOS/After Effects$")


class AEError(Exception):
    """After Effects could not be reached or did not answer."""


class AENotRunning(AEError):
    pass


@dataclass
class AEApp:
    name: str  # AppleScript application name, e.g. "Adobe After Effects 2026"
    bundle: str  # path to the .app

    @property
    def folder(self) -> Path:
        return Path(self.bundle).parent

    @property
    def aerender(self) -> Path:
        return self.folder / "aerender"


def running_apps(ps_output: str | None = None) -> list[AEApp]:
    """After Effects GUI processes currently running (macOS)."""
    if ps_output is None:
        if sys.platform != "darwin":
            return []
        ps_output = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True, check=False).stdout
    apps: list[AEApp] = []
    for line in ps_output.splitlines():
        m = _PROC_RE.search(line.strip())
        if m and not any(a.bundle == m["bundle"] for a in apps):
            apps.append(AEApp(name=m["name"], bundle=m["bundle"]))
    return apps


def installed_apps() -> list[AEApp]:
    root = Path("/Applications")
    if sys.platform != "darwin" or not root.exists():
        return []
    out = []
    for folder in sorted(root.glob("Adobe After Effects*")):
        for bundle in folder.glob("Adobe After Effects*.app"):
            if "Render Engine" in bundle.stem:
                continue
            out.append(AEApp(name=bundle.stem, bundle=str(bundle)))
    return out


def current_app() -> AEApp:
    """The After Effects to talk to: $AE_MCP_APP if set, else the newest running one."""
    wanted = os.environ.get("AE_MCP_APP")
    apps = running_apps()
    if wanted:
        for a in apps:
            if a.name == wanted or a.bundle == wanted:
                return a
        raise AENotRunning(f"{wanted} is not running. Open it first (AE_MCP_APP={wanted}).")
    if not apps:
        if sys.platform != "darwin":
            raise AEError("ae-mcp currently supports macOS only.")
        raise AENotRunning("After Effects is not running. Open it and try again.")
    return sorted(apps, key=lambda a: a.name)[-1]


def _js_string(s: str) -> str:
    # json.dumps with ensure_ascii gives a valid ES3 string literal made of ASCII only.
    return json.dumps(s, ensure_ascii=True).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def build_script(code: str, out_path: str, undo_name: str | None = "ae-mcp", depth: int = 3) -> str:
    return (
        RUNTIME.replace("__AE_MCP_OUT_PATH__", _js_string(out_path))
        .replace("__AE_MCP_UNDO__", _js_string(undo_name) if undo_name else "null")
        .replace("__AE_MCP_DEPTH__", str(int(depth)))
        # last, so the agent's code can't inject the other placeholders
        .replace("__AE_MCP_CODE__", _js_string(code))
    )


def _applescript_string(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _workdir() -> Path:
    d = Path(tempfile.gettempdir()) / f"ae-mcp-{os.getuid() if hasattr(os, 'getuid') else 'user'}"
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def run_jsx(code: str, *, timeout: float = 120.0, undo_name: str | None = "ae-mcp", depth: int = 3, app: AEApp | None = None) -> dict:
    """Run ExtendScript in After Effects and return the runtime's payload:
    {ok, result, error, logs, ms}."""
    app = app or current_app()
    work = _workdir()
    job = uuid.uuid4().hex
    jsx = work / f"{job}.jsx"
    out = work / f"{job}.json"
    jsx.write_text(build_script(code, str(out), undo_name, depth), encoding="ascii")
    secs = max(5, int(timeout))
    script = (
        f"with timeout of {secs} seconds\n"
        f"  tell application {_applescript_string(app.name)} to DoScriptFile (POSIX file {_applescript_string(str(jsx))})\n"
        "end timeout"
    )
    started = time.monotonic()
    try:
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=secs + 15)
    except subprocess.TimeoutExpired as exc:
        raise AEError(f"After Effects did not finish within {secs} s. The script may still be running in AE.") from exc
    finally:
        jsx.unlink(missing_ok=True)
    try:
        if not out.exists():
            detail = (proc.stderr or proc.stdout).strip()
            if "-1712" in detail:
                raise AEError(f"After Effects did not finish within {secs} s. The script may still be running in AE.")
            if "-1743" in detail or "Not authorized" in detail:
                raise AEError("macOS blocked the Apple Event. Allow this app to control After Effects in System Settings > Privacy & Security > Automation.")
            raise AEError(
                "After Effects returned no result. Check that Settings > Scripting & Expressions > "
                "'Allow Scripts to Write Files and Access Network' is on and that no dialog is open in AE."
                + (f"\nosascript: {detail}" if detail else "")
            )
        payload = json.loads(out.read_text(encoding="utf-8"))
    finally:
        out.unlink(missing_ok=True)
    payload["app"] = app.name
    payload.setdefault("ms", int((time.monotonic() - started) * 1000))
    return payload
