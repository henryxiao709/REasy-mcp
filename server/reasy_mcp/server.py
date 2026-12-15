"""MCP stdio server that exposes REasy (headless) to DSH.

Two layers of tools share one server:

* Layer A - file-level tools from reasy_mcp.file_tools. No Qt, no window; they
  parse RE Engine files straight from disk.
* Layer B - REasy's own assistant tools, executed inside an offscreen REasy
  window by reasy_mcp.host.

Run from the server directory:

    python -m reasy_mcp.server            # MCP over stdio
    python -m reasy_mcp.server --status   # print host status as JSON and exit
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys

# The REasy source tree belongs to the user; never write __pycache__ into it.
sys.dont_write_bytecode = True

from dataclasses import dataclass
from typing import Any, Callable

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import file_tools
from .host import HostConfig, ReasyHost

LOG = logging.getLogger("reasy_mcp.server")
# Kept alive so the original stdout object is never collected (and flushed) while it is the wire.
_WIRE_STDOUT: Any = None

SERVER_NAME = "reasy"
SERVER_VERSION = "0.1.0"
MAX_RESULT_CHARS = 300_000

# REasy tools whose default path opens an application-modal dialog. Offscreen
# the dialog is dismissed without an answer, so the tool would report "dialog
# shown" while doing nothing. They are not exposed.
EXCLUDED_REASY_TOOLS = frozenset(
    {
        "show_open_project_dialog",
        "show_create_project_dialog",
        "show_project_settings",
        "export_mod",
        "add_pak_file_to_project",
    }
)

INSTRUCTIONS = (
    "REasy (RE Engine file editor, headless) for RE4 modding.\n"
    "Layer A tools (probe_file, motion_list, motion_info, rsz_summary, rsz_search, pak_list, "
    "pak_extract, soundbank_info, motion_export, sound_extract_wem) read files directly from "
    "disk; prefer them for inspection.\n"
    "Layer B tools are REasy's own editor tools and act on files opened with open_file: "
    "open_file first, then inspect_rsz / search_rsz / inspect_msg / inspect_mdf and the edit_* "
    "tools. Edits stay in memory until a save_* tool runs.\n"
    "Tools that write to disk are denied unless the server was started with "
    "REASY_MCP_ALLOW_DISK_WRITES=1; reasy_status reports the active policy.\n"
    "reasy_status also reports whether REasy's scene workspace is available."
)


@dataclass(frozen=True)
class _Entry:
    name: str
    description: str
    schema: dict[str, Any]
    read_only: bool
    destructive: bool
    call: Callable[[dict[str, Any]], dict[str, Any]]


def _reasy_entries(host: ReasyHost) -> list[_Entry]:
    tools = host._tools
    definitions = {d.name: d for d in tools.tool_definitions()}
    schemas = {item["function"]["name"]: item["function"] for item in tools.schemas(None, ())}
    entries: list[_Entry] = []
    for name, definition in definitions.items():
        if name in EXCLUDED_REASY_TOOLS:
            continue
        function = schemas[name]
        description = str(function.get("description") or definition.description)
        if definition.persistent:
            description = (
                "Writes to disk; denied unless the server runs with REASY_MCP_ALLOW_DISK_WRITES=1. "
                + description
            )
        elif definition.mutation:
            description = "Edits the in-memory editor only; nothing is saved. " + description
        entries.append(
            _Entry(
                name=name,
                description=description,
                schema=dict(function.get("parameters") or {"type": "object", "properties": {}}),
                read_only=not (definition.mutation or definition.persistent),
                destructive=definition.persistent,
                call=lambda arguments, tool=name: host.call_tool(tool, arguments),
            )
        )
    return entries


def _status_entry(host: ReasyHost | None, host_error: str | None, layer_a: int, layer_b: int) -> _Entry:
    def call(_arguments: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {"tools": {"layer_a": layer_a, "layer_b": layer_b}}
        if host is None:
            payload.update({"ok": False, "error": host_error or "REasy host is not available"})
            return payload
        payload.update(host.status())
        return payload

    return _Entry(
        name="reasy_status",
        description=(
            "Report the REasy MCP server state: REasy version, host policy for disk-writing tools, "
            "open tabs, enabled capabilities, whether the scene workspace is available, and tool counts."
        ),
        schema={"type": "object", "properties": {}, "additionalProperties": False},
        read_only=True,
        destructive=False,
        call=call,
    )


def build_entries(host: ReasyHost | None, host_error: str | None = None) -> dict[str, _Entry]:
    entries = [
        _Entry(
            name=spec.name,
            description=spec.description,
            schema=dict(spec.input_schema),
            read_only=spec.read_only,
            destructive=not spec.read_only,
            call=lambda arguments, handler=spec.handler: handler(**arguments),
        )
        for spec in file_tools.TOOLS
    ]
    layer_b = 0
    if host is not None:
        reasy_entries = _reasy_entries(host)
        layer_b = len(reasy_entries)
        entries.extend(reasy_entries)
    entries.append(_status_entry(host, host_error, len(file_tools.TOOLS), layer_b))
    registry: dict[str, _Entry] = {}
    for entry in entries:
        if entry.name in registry:
            raise RuntimeError(f"duplicate tool name: {entry.name}")
        registry[entry.name] = entry
    return registry


def _result(payload: dict[str, Any], *, is_error: bool) -> types.CallToolResult:
    text = json.dumps(payload, ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_CHARS:
        too_large = {
            "ok": False,
            "tool": payload.get("tool"),
            "error_type": "ResultTooLarge",
            "error": (
                f"The result is {len(text)} characters; narrow the request "
                "(limit, offset, filters) so it fits under "
                f"{MAX_RESULT_CHARS}."
            ),
        }
        text = json.dumps(too_large, ensure_ascii=False)
        is_error = True
    return types.CallToolResult(content=[types.TextContent(text=text)], is_error=is_error)


async def _pump_qt(host: ReasyHost) -> None:
    app = host._app
    while True:
        app.processEvents()
        await asyncio.sleep(0.01)


async def _serve() -> None:
    async with stdio_server() as (read_stream, write_stream):
        # REasy reports diagnostics with print(). The MCP wire owns stdout, and the
        # SDK serves the original stdout buffer in place when it cannot divert fd 1,
        # so every stray write is routed to stderr at the Python level. The SDK already
        # holds its own reference to the wire buffer, which this does not touch.
        global _WIRE_STDOUT
        _WIRE_STDOUT = sys.stdout
        sys.stdout = sys.stderr
        host: ReasyHost | None = None
        host_error: str | None = None
        try:
            host = ReasyHost(HostConfig.from_env())
            host.start()
        except Exception as exc:  # noqa: BLE001 - Layer A must stay usable without the host
            host_error = f"{type(exc).__name__}: {exc}"
            LOG.exception("REasy host could not start; serving Layer A only")
            host = None
        entries = build_entries(host, host_error)
        LOG.info("serving %d tools (host %s)", len(entries), "ready" if host else "unavailable")

        async def list_tools(_ctx: Any, _params: Any) -> types.ListToolsResult:
            return types.ListToolsResult(
                tools=[
                    types.Tool(
                        name=entry.name,
                        description=entry.description,
                        input_schema=entry.schema,
                        annotations=types.ToolAnnotations(
                            read_only_hint=entry.read_only,
                            destructive_hint=entry.destructive,
                            idempotent_hint=entry.read_only,
                            open_world_hint=False,
                        ),
                    )
                    for entry in entries.values()
                ]
            )

        async def call_tool(_ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
            entry = entries.get(params.name)
            if entry is None:
                return _result(
                    {"ok": False, "tool": params.name, "error_type": "UnknownTool", "error": f"unknown tool: {params.name}"},
                    is_error=True,
                )
            arguments = dict(params.arguments or {})
            try:
                payload = entry.call(arguments)
            except Exception as exc:  # noqa: BLE001 - reported to the caller as a tool error
                LOG.exception("tool %s failed", params.name)
                return _result(
                    {"ok": False, "tool": params.name, "error_type": type(exc).__name__, "error": str(exc)},
                    is_error=True,
                )
            payload.setdefault("tool", params.name)
            return _result(payload, is_error=payload.get("ok") is False)

        server = Server(
            SERVER_NAME,
            version=SERVER_VERSION,
            instructions=INSTRUCTIONS,
            on_list_tools=list_tools,
            on_call_tool=call_tool,
        )
        pump: asyncio.Task[None] | None = None
        if host is not None:
            pump = asyncio.create_task(_pump_qt(host))
        try:
            await server.run(read_stream, write_stream, server.create_initialization_options())
        finally:
            if pump is not None:
                pump.cancel()


def _status() -> int:
    wire = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    host: ReasyHost | None = None
    host_error: str | None = None
    try:
        host = ReasyHost(HostConfig.from_env())
        host.start()
    except Exception as exc:  # noqa: BLE001
        host_error = f"{type(exc).__name__}: {exc}"
    entries = build_entries(host, host_error)
    payload = entries["reasy_status"].call({})
    payload["tool_names"] = sorted(entries)
    wire.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    wire.flush()
    return 0 if host is not None else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reasy_mcp.server", description="REasy MCP server")
    parser.add_argument("--status", action="store_true", help="print host status as JSON and exit")
    parser.add_argument("--log-level", default=os.environ.get("REASY_MCP_LOG", "INFO"))
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if args.status:
        return _status()
    asyncio.run(_serve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
