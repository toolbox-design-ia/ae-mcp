"""MCP server for Adobe After Effects, in code mode (search the API, execute ExtendScript)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ae-mcp")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0"


def main() -> None:
    from .cli import main as cli_main

    cli_main()
