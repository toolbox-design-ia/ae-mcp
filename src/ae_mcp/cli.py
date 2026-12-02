"""Command line entry point: run the MCP server, check the connection, or run a snippet."""

from __future__ import annotations

import argparse
import json
import sys


def _serve(args: argparse.Namespace) -> None:
    from .server import mcp

    mcp.run("stdio")


def _status(args: argparse.Namespace) -> None:
    from .bridge import AEError, installed_apps, run_jsx, running_apps

    info: dict = {
        "installed": [a.name for a in installed_apps()],
        "running": [a.name for a in running_apps()],
    }
    try:
        payload = run_jsx(
            "result = {version: app.version, project: app.project.file ? app.project.file.fsName : null,"
            " items: app.project.numItems, dirty: app.project.dirty};",
            undo_name=None,
            timeout=30,
        )
        info["connected"] = payload.get("ok", False)
        info["app"] = payload.get("app")
        info["result"] = payload.get("result") if payload.get("ok") else payload.get("error")
    except AEError as exc:
        info["connected"] = False
        info["reason"] = str(exc)
    print(json.dumps(info, indent=2))
    if not info["connected"]:
        raise SystemExit(1)


def _run(args: argparse.Namespace) -> None:
    from .bridge import AEError, run_jsx

    code = sys.stdin.read() if args.code == "-" else args.code
    try:
        payload = run_jsx(code, undo_name=args.undo_name or None, timeout=args.timeout)
    except AEError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    if not payload.get("ok"):
        raise SystemExit(1)


def _search(args: argparse.Namespace) -> None:
    from .apiindex import search

    print(search(" ".join(args.query)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ae-mcp", description="MCP server for Adobe After Effects (code mode).")
    sub = parser.add_subparsers(dest="cmd")

    serve = sub.add_parser("serve", help="run the MCP server over stdio (default)")
    serve.set_defaults(func=_serve)

    status = sub.add_parser("status", help="check that After Effects answers")
    status.set_defaults(func=_status)

    run = sub.add_parser("run", help="run ExtendScript in After Effects and print the result ('-' reads stdin)")
    run.add_argument("code")
    run.add_argument("--undo-name", default="ae-mcp")
    run.add_argument("--timeout", type=float, default=120)
    run.set_defaults(func=_run)

    search = sub.add_parser("search", help="search the API index")
    search.add_argument("query", nargs="*")
    search.set_defaults(func=_search)
    return parser


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["serve"]
    args = build_parser().parse_args(argv)
    args.func(args)
