r"""Regression check for the host's stale dirty-flag repair.

REasy clears tab.modified on save but leaves viewer.modified set, so the next edit
never reaches the tab and save_all_modified_files skips it. The host clears the
stale viewer flag after a save. This check runs edit -> save -> edit -> save-all
on temporary copies with disk writes enabled; the originals are only read.

Samples come from the environment:
    REASY_MCP_SOURCE      REasy source tree
    REASY_MCP_TEST_SCN    a .scn file with a via.GameObject that has a Name
    REASY_MCP_TEST_MSG    a .msg file

Viewer creation needs REasy's native modules (setup/extract_native.py). Without
them the host has nothing to repair and this check fails on purpose.

Run from the repository root:
    python -X utf8 server/tests/run_host_save_checks.py
"""
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.dont_write_bytecode = True
SERVER_DIR = Path(__file__).resolve().parents[1]
ROOT = SERVER_DIR.parent
sys.path.insert(0, str(SERVER_DIR))
os.environ["REASY_MCP_ALLOW_DISK_WRITES"] = "1"

from reasy_mcp import file_tools
from reasy_mcp.host import HostConfig, ReasyHost


def sample(var: str) -> Path:
    value = os.environ.get(var, "").strip()
    if not value or not Path(value).is_file():
        raise SystemExit(f"{var} must point to an existing sample file")
    return Path(value)


SCN = sample("REASY_MCP_TEST_SCN")
MSG = sample("REASY_MCP_TEST_MSG")
TMP = ROOT / "tmp" / "host_checks" / "save_edit_saveall"

failures: list[str] = []
PASSED: list[str] = []


def check(label: str, condition: bool, detail: object = "") -> None:
    print(("PASS " if condition else "FAIL ") + label + " " + str(detail)[:200])
    if condition:
        PASSED.append(label)
    else:
        failures.append(label)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if TMP.exists():
        shutil.rmtree(TMP)
    TMP.mkdir(parents=True)
    scn = TMP / SCN.name
    msg = TMP / MSG.name
    shutil.copy2(SCN, scn)
    shutil.copy2(MSG, msg)
    originals = {p.name: sha(p) for p in (SCN, MSG)}

    host = ReasyHost(HostConfig.from_env())
    host.start()

    def call(name: str, arguments: dict) -> dict:
        payload = host.call_tool(name, arguments)
        if not payload.get("ok"):
            raise RuntimeError(f"{name} failed: {json.dumps(payload, ensure_ascii=False, default=str)[:400]}")
        return payload

    def flags() -> dict:
        context = call("get_reasy_context", {})["result"]
        return {tab["id"]: tab["modified"] for tab in context["open_tabs"]}

    def first_named_instance() -> int:
        inspected = call("inspect_rsz", {"all_open": True, "type_filter": "via.GameObject",
                                         "include_fields": True, "limit": 5})
        for instance in inspected["result"]["files"][0].get("instances", []):
            for field in instance.get("fields", []):
                value = field.get("value")
                if field.get("path") == "Name" and isinstance(value, dict) and value.get("text"):
                    return int(instance["instance_id"])
        raise SystemExit("REASY_MCP_TEST_SCN has no via.GameObject with a Name")

    def edit_language() -> str:
        info = call("inspect_msg", {"all_open": True, "limit": 1})["result"]["files"][0]
        names = [str(item.get("name")) for item in info.get("languages", []) if item.get("name")]
        return "English" if "English" in names else (names[0] if names else "English")

    msg_id = call("open_file", {"path": str(msg)})["result"]["opened_tab"]["id"]
    scn_id = call("open_file", {"path": str(scn)})["result"]["opened_tab"]["id"]
    check("two tabs open", len(flags()) == 2, flags())
    viewerless = host.status().get("tabs_without_viewer", [])
    check("both tabs have viewers", not viewerless, viewerless)
    instance_id = first_named_instance()
    language = edit_language()

    def edit_msg(text: str) -> None:
        call("edit_msg", {"tab": msg_id, "actions": [{"operation": "upsert_entry", "entry": 0,
                                                      "content": [{"language": language, "text": text}]}]})

    def edit_rsz(name: str) -> None:
        call("edit_rsz", {"tab": scn_id, "actions": [{"operation": "set", "instance_id": instance_id, "path": "Name", "value": name}]})

    edit_msg("first edit")
    check("msg edit 1 marks the tab modified", flags()[msg_id] is True, flags())
    call("activate_open_tab", {"tab": msg_id})
    before = sha(msg)
    saved = call("save_active_file", {})
    check("save_active_file writes the active msg", sha(msg) != before and saved["result"].get("saved") == str(msg), saved["result"])
    check("stale viewer flag cleared after save", len(saved.get("stale_viewer_flags_cleared", [])) == 1, saved.get("stale_viewer_flags_cleared"))
    check("msg clean after save", flags()[msg_id] is False, flags())
    edit_msg("second edit")
    check("msg edit 2 marks the tab modified again", flags()[msg_id] is True, flags())

    edit_rsz("first_edit")
    check("rsz edit 1 marks the tab modified", flags()[scn_id] is True, flags())
    call("activate_open_tab", {"tab": scn_id})
    before = sha(scn)
    call("save_active_file", {})
    check("save_active_file writes the active scn", sha(scn) != before, sha(scn)[:12])
    check("rsz clean after save", flags()[scn_id] is False, flags())
    edit_rsz("second_edit")
    check("rsz edit 2 marks the tab modified again", flags()[scn_id] is True, flags())

    before_msg, before_scn = sha(msg), sha(scn)
    save_all = call("save_all_modified_files", {})
    result = save_all["result"]
    check("save_all requests both tabs", result.get("requested_count") == 2, result)
    check("save_all writes both files", sha(msg) != before_msg and sha(scn) != before_scn)
    check("save_all leaves nothing modified", result.get("remaining_modified_count") == 0 and not any(flags().values()), flags())
    check("stale viewer flags cleared after save_all", len(save_all.get("stale_viewer_flags_cleared", [])) == 2, save_all.get("stale_viewer_flags_cleared"))

    search = next(spec for spec in file_tools.TOOLS if spec.name == "rsz_search").handler(path=str(scn), query="second_edit", limit=5)
    check("saved scn contains the second rsz edit", bool(search.get("ok")) and search.get("counts", {}).get("hits", 0) >= 1, search.get("counts"))

    status = host.status()
    check("status counts every cleared stale flag (1 msg save + 1 scn save + 2 save_all)", status.get("stale_viewer_flags_cleared") == 4, status.get("stale_viewer_flags_cleared"))
    check("originals untouched", {p.name: sha(p) for p in (SCN, MSG)} == originals)

    print(f"\n{len(PASSED)} checks passed; failures: {failures or 'none'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
