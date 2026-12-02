"""MCP server for Adobe After Effects, in "code mode": a few tools, the agent writes ExtendScript."""

from __future__ import annotations

import functools
import json
import shutil
import subprocess
import tempfile
import time as time_mod
import uuid
from pathlib import Path
from typing import Any

import anyio
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import __version__, apiindex, render as render_mod
from .bridge import AEError, current_app, run_jsx

INSTRUCTIONS = """\
Controls the After Effects that is open on this Mac, in code mode: instead of one tool per action,
you write ExtendScript (ES3 JavaScript) and `execute` runs it inside After Effects.

1. `search_api` first when unsure: it returns the relevant part of the After Effects scripting API
   and short guides (search_api("") lists everything; try "guide:basics", "guide:es3").
2. `execute` the code. Assign `result = ...` (or end with an expression) to get data back as JSON.
   Each call is one undo step. Use log(...) for extra output. Batch related work in one call.
3. `preview_frame` to look at a comp; `render` for final renders with aerender (AE stays usable).

ExtendScript is ES3: var only, no arrow functions, no Array.map/forEach, no JSON (use toJSON()).
Collections are 1-based. Never call alert/confirm/prompt or any *WithDialog method: AE would wait
for a click. When a member's name is uncertain, check it with members(obj) instead of guessing.
"""

ReadOnly = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
Edit = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)

mcp = MCPServer(name="aftereffects", title="After Effects MCP", version=__version__, instructions=INSTRUCTIONS)


async def _jsx(code: str, **kw: Any) -> dict:
    try:
        return await anyio.to_thread.run_sync(functools.partial(run_jsx, code, **kw))
    except AEError as exc:
        raise ToolError(str(exc)) from exc


def _raise_script_error(payload: dict) -> None:
    err = payload.get("error") or {}
    msg = f"{err.get('name', 'Error')}: {err.get('message', '')}"
    if err.get("line") is not None:
        msg += f" (line {err['line']})"
    if payload.get("logs"):
        msg += "\n\nlog before the error:\n" + "\n".join(payload["logs"][-20:])
    raise ToolError(msg)


@mcp.tool(annotations=ReadOnly)
def search_api(query: str = "", limit: int = 30) -> str:
    """Search the After Effects scripting API and ae-mcp guides.

    `query` can be keywords ("add solid layer", "keyframe ease", "render queue output"), a class
    name for all its members ("CompItem", "Property", "TextDocument"), a guide name ("guide:text",
    "guide:shapes", "guide:es3") or empty for the list of classes and guides.
    """
    return apiindex.search(query, limit=limit)


@mcp.tool(annotations=Edit)
async def execute(code: str, undo_name: str = "ae-mcp", timeout: float = 120, depth: int = 3) -> dict:
    """Run ExtendScript (ES3) inside the open After Effects and return the result as JSON.

    Assign `result = ...` or end with an expression to return a value; a top-level `return` works
    too. AE objects come back summarised (items, layers, properties with their values).
    Helpers: log(...), describe(obj, depth), members(obj), findComp(name), findItem(name, type),
    findItems(nameOrTest), activeComp(), toJSON(value).
    The whole call is one undo step named `undo_name` ("" for none). `depth` limits how deep
    plain objects and arrays are expanded (default 3). `timeout` is in seconds.

    Example:
        var comp = app.project.items.addComp("Main", 1920, 1080, 1, 10, 24);
        var s = comp.layers.addSolid([0.1, 0.1, 0.1], "BG", 1920, 1080, 1);
        s.transform.opacity.setValuesAtTimes([0, 1], [0, 100]);
        result = {comp: comp, layers: comp.numLayers};
    """
    payload = await _jsx(code, timeout=timeout, undo_name=undo_name or None, depth=depth)
    if not payload.get("ok"):
        _raise_script_error(payload)
    out = {"result": payload.get("result")}
    if payload.get("logs"):
        out["logs"] = payload["logs"]
    if payload.get("serializeError"):
        out["serializeError"] = payload["serializeError"]
    out["ms"] = payload.get("ms")
    return out


@mcp.tool(annotations=ReadOnly)
async def preview_frame(comp: str | None = None, time: float | None = None, max_size: int = 1280) -> Image:
    """Look at one rendered frame of a comp (PNG, scaled to fit `max_size` pixels).

    `comp` is a comp name (default: the active comp); `time` is in seconds (default: the comp's
    current time indicator).
    """
    work = Path(tempfile.gettempdir()) / "ae-mcp-previews"
    work.mkdir(exist_ok=True)
    png = work / f"{uuid.uuid4().hex}.png"
    code = f"""
var c = {json.dumps(comp)} ? findComp({json.dumps(comp)}) : activeComp();
if (!c) throw new Error({json.dumps(f"Comp not found: {comp}" if comp else "No active comp: open one in the timeline or pass `comp`.")});
var t = {json.dumps(time)};
if (t === null) t = c.time;
c.saveFrameToPng(t, new File({json.dumps(str(png))}));
result = {{comp: c.name, time: t, frame: Math.round(t / c.frameDuration)}};
"""
    payload = await _jsx(code, undo_name=None, timeout=120)
    if not payload.get("ok"):
        _raise_script_error(payload)

    # saveFrameToPng can finish writing after the script returns.
    def wait_and_read() -> bytes:
        deadline = time_mod.monotonic() + 30
        last = -1
        while time_mod.monotonic() < deadline:
            if png.exists():
                size = png.stat().st_size
                if size > 0 and size == last:
                    break
                last = size
            time_mod.sleep(0.25)
        if not png.exists() or png.stat().st_size == 0:
            raise ToolError("After Effects did not write the frame (saveFrameToPng).")
        if shutil.which("sips"):
            subprocess.run(["sips", "-Z", str(int(max_size)), str(png)], capture_output=True, check=False)
        data = png.read_bytes()
        png.unlink(missing_ok=True)
        return data

    data = await anyio.to_thread.run_sync(wait_and_read)
    return Image(data=data, format="png")



@mcp.tool(annotations=Edit)
async def render(
    comp: str | None = None,
    output: str | None = None,
    project: str | None = None,
    render_settings: str | None = None,
    output_module: str | None = None,
    start_frame: int | None = None,
    end_frame: int | None = None,
    save_first: bool = False,
    timeout: float = 3600,
) -> dict:
    """Render with aerender in a separate process, so the After Effects interface stays usable.

    `project` defaults to the project open in AE; aerender reads the saved .aep, so unsaved changes
    are not rendered unless `save_first` is true. With `comp` (and optionally `output`, a file path
    or a sequence pattern like /out/shot_[####].exr), that comp is rendered; without `comp`, the
    project's render queue is rendered as set up. `render_settings` / `output_module` are template
    names; the output module decides the file format (the extension in `output` does not). List
    them with execute: var rq = app.project.renderQueue.items.add(comp); result = {rs: rq.templates,
    om: rq.outputModule(1).templates}; rq.remove();  Frames are comp frame numbers.
    """
    try:
        app = current_app()
    except AEError as exc:
        raise ToolError(str(exc)) from exc

    if project is None:
        code = (
            "var f = app.project.file; if (!f) throw new Error('The open project has never been saved: save it or pass `project`.');"
            f"if (app.project.dirty && {json.dumps(save_first)}) app.project.save();"
            "result = {path: app.project.file.fsName, dirty: app.project.dirty};"
        )
        payload = await _jsx(code, undo_name=None)
        if not payload.get("ok"):
            _raise_script_error(payload)
        info = payload["result"]
        if info["dirty"]:
            raise ToolError("The open project has unsaved changes and aerender renders the saved file. Pass save_first=true or save in AE.")
        project = info["path"]
    elif not Path(project).expanduser().exists():
        raise ToolError(f"Project not found: {project}")

    try:
        cmd = render_mod.build_command(
            app.aerender, str(Path(project).expanduser()), comp, output, render_settings, output_module, start_frame, end_frame
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    if output:
        Path(output).expanduser().parent.mkdir(parents=True, exist_ok=True)
    try:
        return await anyio.to_thread.run_sync(functools.partial(render_mod.run, app, cmd, timeout))
    except AEError as exc:
        raise ToolError(str(exc)) from exc
