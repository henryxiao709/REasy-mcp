r"""End-to-end check: drive the REasy MCP server through an independent MCP client over stdio.

Samples come from the environment; nothing is hard-coded:
    REASY_MCP_SOURCE        REasy source tree (the server requires it)
    REASY_MCP_TEST_SCN      a .scn file with a via.GameObject that has a Name
    REASY_MCP_TEST_MSG      a .msg file
    REASY_MCP_TEST_MOTLIST  a .motlist file

Run from the repository root:
    python -X utf8 server/tests/e2e_mcp_client.py

Exit code 0 means every check passed.
"""
import asyncio
import hashlib
import json
import os
import sys

sys.dont_write_bytecode = True  # never write .pyc into the REasy source tree
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SERVER_DIR = Path(__file__).resolve().parents[1]


def sample(var: str) -> Path:
    value = os.environ.get(var, "").strip()
    if not value or not Path(value).is_file():
        raise SystemExit(f"{var} must point to an existing sample file")
    return Path(value)


SCN = sample("REASY_MCP_TEST_SCN")
MSG = sample("REASY_MCP_TEST_MSG")
MOTLIST = sample("REASY_MCP_TEST_MOTLIST")

EXCLUDED = {"show_open_project_dialog", "show_create_project_dialog", "show_project_settings", "export_mod", "add_pak_file_to_project"}

failures: list[str] = []
checks = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if condition:
        print(f"PASS {label} {detail}")
    else:
        failures.append(label)
        print(f"FAIL {label} {detail}")


def payload(result) -> dict:
    text = "".join(getattr(item, "text", "") for item in result.content)
    return json.loads(text)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def name_target(inspected: dict) -> tuple[int, str]:
    """Instance id and Name of the first via.GameObject in the sample that has one."""
    for instance in inspected.get("result", {}).get("files", [{}])[0].get("instances", []):
        for field in instance.get("fields", []):
            value = field.get("value")
            if field.get("path") == "Name" and isinstance(value, dict) and value.get("text"):
                return int(instance["instance_id"]), str(value["text"])
    raise SystemExit("REASY_MCP_TEST_SCN has no via.GameObject with a Name")


async def main() -> int:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("REASY_MCP_ALLOW_DISK_WRITES", None)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-X", "utf8", "-m", "reasy_mcp.server"],
        cwd=str(SERVER_DIR),
        env=env,
    )
    before = {p.name: sha256(p) for p in (SCN, MSG, MOTLIST)}

    async with stdio_client(params, errlog=sys.stderr) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            info = getattr(init, "server_info", None) or getattr(init, "serverInfo", None)
            name = getattr(info, "name", None)
            version = getattr(info, "version", None)
            protocol = getattr(init, "protocol_version", None) or getattr(init, "protocolVersion", None)
            check("initialize", name == "reasy", f"name={name} version={version} protocol={protocol}")
            instructions = getattr(init, "instructions", "") or ""
            check("instructions", "REasy" in instructions, f"{len(instructions)} chars")

            listed = await session.list_tools()
            tools = listed.tools
            names = [t.name for t in tools]
            check("tools/list count", len(tools) == 66, f"{len(tools)} tools")
            check("tools/list unique", len(set(names)) == len(names))
            blob = json.dumps([t.model_dump(by_alias=True, exclude_unset=True) for t in tools], ensure_ascii=False)
            print(f"INFO tools/list payload: {len(blob)} chars")
            check("excluded absent", not (EXCLUDED & set(names)), f"missing={sorted(EXCLUDED & set(names))}")
            check("layer A present", {"probe_file", "motion_list", "motion_info", "rsz_summary", "pak_list", "soundbank_info"} <= set(names))
            check("layer B present", {"open_file", "inspect_rsz", "search_rsz", "inspect_msg", "edit_rsz", "edit_msg"} <= set(names))
            bad_schema = [t.name for t in tools if (getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}).get("type") != "object"]
            check("schemas are objects", not bad_schema, f"bad={bad_schema[:5]}")
            annotated = [t.name for t in tools if getattr(t, "annotations", None) is not None]
            check("annotations present", len(annotated) == len(tools), f"{len(annotated)}/{len(tools)}")
            no_desc = [t.name for t in tools if not (t.description or "").strip()]
            check("descriptions present", not no_desc, f"empty={no_desc[:5]}")

            status = payload(await session.call_tool("reasy_status", {}))
            check("reasy_status ok", status.get("ok") is True, f"version={status.get('reasy_version')}")
            check("policy denies disk writes", status.get("policy", {}).get("allow_disk_writes") is False)
            check("scene workspace reported", str(status.get("scene_workspace", "")).startswith("disabled"), status.get("scene_workspace", "")[:60])
            check("tool counts", status.get("tools") == {"layer_a": 10, "layer_b": 55}, str(status.get("tools")))

            motion = payload(await session.call_tool("motion_list", {"path": str(MOTLIST), "limit": 3}))
            total = int(motion.get("total_entries") or 0)
            check("motion_list", motion.get("ok") is True and total >= 1 and len(motion.get("items", [])) == min(3, total), json.dumps(motion, ensure_ascii=False)[:200])

            probe = payload(await session.call_tool("probe_file", {"path": str(SCN)}))
            check("probe_file scn", probe.get("ok") is True and str(probe.get("format", "")).lower() == "scn", json.dumps(probe, ensure_ascii=False)[:160])

            summary = payload(await session.call_tool("rsz_summary", {"path": str(SCN)}))
            expected_instances = int(summary.get("counts", {}).get("instance_infos") or 0)
            check("rsz_summary scn", summary.get("ok") is True and expected_instances >= 1, json.dumps(summary.get("counts"), ensure_ascii=False)[:200])

            opened = payload(await session.call_tool("open_file", {"path": str(SCN)}))
            scn_tab = str(opened.get("result", {}).get("opened_tab", {}).get("id") or "")
            scn_editor = str(opened.get("result", {}).get("opened_tab", {}).get("editor") or "")
            print(f"INFO scn tab editor: {scn_editor}")
            check("open_file scn", opened.get("ok") is True and scn_editor.casefold().startswith("rsz"), json.dumps(opened, ensure_ascii=False)[:200])

            inspected = payload(await session.call_tool("inspect_rsz", {"all_open": True, "type_filter": "via.GameObject",
                                                                        "include_fields": True, "limit": 5}))
            counts = inspected.get("result", {}).get("files", [{}])[0].get("counts", {})
            check("inspect_rsz", inspected.get("ok") is True and counts.get("instances") == expected_instances, f"counts={counts}")
            instance_id, original_name = name_target(inspected)

            found = payload(await session.call_tool("search_rsz", {"query": original_name, "all_open": True, "limit": 5}))
            matches = found.get("result", {}).get("matches", [])
            check("search_rsz", found.get("ok") is True and any(m.get("instance_id") == instance_id for m in matches), f"{len(matches)} matches")

            edited_name = original_name + "_EDITED"
            edited = payload(await session.call_tool("edit_rsz", {"tab": scn_tab, "actions": [
                {"operation": "set", "instance_id": instance_id, "path": "Name", "value": edited_name}]}))
            check("edit_rsz applies in memory", edited.get("ok") is True and edited.get("result", {}).get("changes_applied") == 1, json.dumps(edited, ensure_ascii=False)[:200])
            check("edit_rsz reports unsaved changes", edited.get("unsaved_changes") is True and edited.get("dirty_tracking") in (None, "host"), f"tracking={edited.get('dirty_tracking')} tabs={edited.get('host_marked_dirty')}")
            after_edit = payload(await session.call_tool("search_rsz", {"query": edited_name, "all_open": True, "limit": 5}))
            after_matches = after_edit.get("result", {}).get("matches", [])
            check("edited value visible", after_edit.get("ok") is True and any(
                m.get("instance_id") == instance_id and (m.get("value") or {}).get("text") == edited_name
                for m in after_matches), f"{len(after_matches)} matches")
            ctx_edit = payload(await session.call_tool("get_reasy_context", {}))
            flags = [t.get("modified") for t in ctx_edit.get("result", {}).get("open_tabs", [])]
            check("tab marked modified", flags == [True], str(flags))
            denied_edit = await session.call_tool("save_active_file", {})
            check("save denied with unsaved edits", denied_edit.is_error is True and payload(denied_edit).get("denied") is True)

            opened_msg = payload(await session.call_tool("open_file", {"path": str(MSG)}))
            check("open_file msg", opened_msg.get("ok") is True, json.dumps(opened_msg, ensure_ascii=False)[:160])
            msg = payload(await session.call_tool("inspect_msg", {"all_open": True, "limit": 2}))
            first = msg.get("result", {}).get("files", [{}])[0]
            entries = first.get("entries", [])
            check("inspect_msg", msg.get("ok") is True and first.get("entry_count", 0) >= 1
                  and first.get("returned_entry_count") == len(entries), f"entry_count={first.get('entry_count')}")
            saved = await session.call_tool("save_active_file", {})
            denied = payload(saved)
            check("save_active_file denied", saved.is_error is True and denied.get("denied") is True, json.dumps(denied, ensure_ascii=False)[:160])

            unknown = await session.call_tool("no_such_tool", {})
            check("unknown tool is an error", unknown.is_error is True, payload(unknown).get("error_type", ""))

            final = payload(await session.call_tool("reasy_status", {}))
            check("tabs tracked", final.get("window", {}).get("open_tabs") == 2, str(final.get("window")))
            viewerless = len(final.get("tabs_without_viewer", []))
            expected_host_dirty = [scn_tab] if viewerless else []
            check("host dirty list matches viewer state", final.get("host_dirty_tabs") == expected_host_dirty, f"viewerless={viewerless} host_dirty={final.get('host_dirty_tabs')}")
            check("viewer state reported", viewerless in (0, 1), f"tabs_without_viewer={final.get('tabs_without_viewer')}")
            native = final.get("native_dir")
            check("native dir reported", native is None or str(native).endswith("native"), str(native))

    after = {p.name: sha256(p) for p in (SCN, MSG, MOTLIST)}
    check("input files untouched", before == after, "sha256 identical" if before == after else "CHANGED")

    print(f"\n{checks - len(failures)}/{checks} checks passed")
    if failures:
        print("failed:", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
