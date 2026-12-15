# -*- coding: utf-8 -*-
"""Self-check for the Layer A file tools (server/reasy_mcp/file_tools.py).

Every expected value is derived at run time from an independent source:
REasy's own decoders called directly (file_handlers/...), the standard library
(wave), raw file bytes, or cross-tool / structural invariants. No value
measured from a sample is stored in this script.

Sample files come only from REASY_MCP_TEST_* environment variables; an unset
variable or missing file skips that sample group with one SKIP line.

Run (from the repository root, with PYTHONDONTWRITEBYTECODE=1):
  python -X utf8 server/tests/run_file_tools_checks.py

Writes only under <repository>/tmp/file_tools_checks/.
"""
import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
import uuid
import wave

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(WS, "server"))

TMP = os.path.join(WS, "tmp", "file_tools_checks")
assert os.path.normpath(TMP).endswith(os.path.join("tmp", "file_tools_checks")), TMP
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)

from reasy_mcp import file_tools as ft
from reasy_mcp.file_tools import TOOLS, ToolSpec, reasy_source_root, rsz_registry_path

PASSED = 0
SKIPPED = []


def check(condition, message):
    global PASSED
    if not condition:
        raise AssertionError(message)
    PASSED += 1


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


TEXT_LIMIT = 300


def _preview(value):
    text = "" if value is None else str(value)
    if len(text) <= TEXT_LIMIT:
        return text
    return text[: max(TEXT_LIMIT - 3, 0)] + "..."


def _read_all(path):
    with open(path, "rb") as handle:
        return handle.read()


def _first_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        for item in value:
            text = _first_text(item)
            if text:
                return text
    return ""


def _path_version(path, ext):
    name = os.path.basename(path).lower()
    match = re.search(r"\." + re.escape(ext) + r"\.(\d+)(?:\.[^.]+)*$", name)
    return int(match.group(1)) if match else 0


def _ensure_reasy():
    root = reasy_source_root()
    if not root or not os.path.isdir(root):
        raise FileNotFoundError("REasy source root is not configured (set REASY_MCP_SOURCE)")
    if root not in sys.path:
        sys.path.insert(0, root)


# ---------------------------------------------------------------------------
# sample files come only from the environment

SAMPLE_VARS = {
    "motlist": "REASY_MCP_TEST_MOTLIST",
    "mot": "REASY_MCP_TEST_MOT",
    "scn": "REASY_MCP_TEST_SCN",
    "pfb": "REASY_MCP_TEST_PFB",
    "msg": "REASY_MCP_TEST_MSG",
    "spck": "REASY_MCP_TEST_SPCK",
    "mdf2": "REASY_MCP_TEST_MDF2",
    "tex": "REASY_MCP_TEST_TEX",
    "mesh": "REASY_MCP_TEST_MESH",
    "rcol": "REASY_MCP_TEST_RCOL",
    "pak": "REASY_MCP_TEST_PAK",
    "jcns": "REASY_MCP_TEST_JCNS",
    "motbank": "REASY_MCP_TEST_MOTBANK",
    "skeleton": "REASY_MCP_TEST_SKELETON",
    "wav": "REASY_MCP_TEST_WAV",
}

S = {}
for _kind, _var in SAMPLE_VARS.items():
    _value = os.environ.get(_var, "").strip()
    if _value and os.path.isfile(_value):
        S[_kind] = _value
    else:
        SKIPPED.append(_kind)
        print("SKIP %s (set %s)" % (_kind, _var))

TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}
MOTION_LIST_PROPS = TOOLS_BY_NAME["motion_list"].input_schema["properties"]
LIMIT_DEFAULT = MOTION_LIST_PROPS["limit"]["default"]
LIMIT_MAX = MOTION_LIST_PROPS["limit"]["maximum"]


def call(name, **kwargs):
    tool = TOOLS_BY_NAME[name]
    result = tool.handler(**kwargs)
    check(isinstance(result, dict), f"{name} must return a dict")
    check("ok" in result and isinstance(result["ok"], bool), f"{name} result must carry boolean ok")
    text = json.dumps(result, ensure_ascii=False, allow_nan=False)
    check(isinstance(text, str), f"{name} result must be strict JSON serializable")
    if result["ok"]:
        check(kwargs.get("path", "") not in ("", None), f"{name} ok result should name the input")
    return result


def expect_ok(name, **kwargs):
    result = call(name, **kwargs)
    check(result["ok"] is True, f"{name} expected ok=True, got {result.get('error_type')}: {result.get('error')}")
    return result


def expect_value_error(fn, label):
    global PASSED
    try:
        fn()
    except ValueError:
        PASSED += 1
        return
    raise AssertionError(f"{label}: expected ValueError")


def expect_false(name, error_type=None, **kwargs):
    result = call(name, **kwargs)
    check(result["ok"] is False, f"{name} expected ok=False")
    check(isinstance(result.get("error_type"), str) and result["error_type"], f"{name} false result needs error_type")
    check(isinstance(result.get("error"), str) and result["error"], f"{name} false result needs error")
    if error_type is not None:
        check(result["error_type"] == error_type, f"{name} expected {error_type}, got {result['error_type']}: {result.get('error')}")
    return result


def check_fresh_imports():
    """Import file_tools (and parse one motion sample) in a fresh process and
    confirm neither mcp nor PySide6 is imported."""
    probe = (
        "import os, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import reasy_mcp.file_tools as ft\n"
        "def bad():\n"
        "    return sorted(m for m in sys.modules if m == 'mcp' or m.startswith('mcp.') or m == 'PySide6' or m.startswith('PySide6.'))\n"
        "assert not bad(), bad()\n"
        "sample = os.environ.get('REASY_MCP_TEST_MOTLIST', '').strip()\n"
        "if sample and os.path.isfile(sample):\n"
        "    tool = {t.name: t for t in ft.TOOLS}['probe_file']\n"
        "    r = tool.handler(path=sample)\n"
        "    assert r.get('ok') is True, r\n"
        "    assert not bad(), bad()\n"
        "print('CLEAN')\n"
    )
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run([sys.executable, "-X", "utf8", "-c", probe, os.path.join(WS, "server")],
                          capture_output=True, text=True, env=env)
    check(proc.returncode == 0 and "CLEAN" in proc.stdout,
          "fresh-process import check failed: " + (proc.stderr[-600:] or proc.stdout[-600:]))


# ---------------------------------------------------------------------------
# derived-motion helpers (source: REasy motion model objects, not the tools)


def _motion_derived_detail(item):
    channels = item.channels
    tracks = [t for ch in channels for t in (ch.translation, ch.rotation, ch.scale) if t is not None]
    properties = list(item.properties)
    skeleton = item.skeleton
    return {
        "name": _preview(item.name), "version": int(item.version),
        "end_frame": float(item.end_frame), "loop_frame": float(item.loop_frame),
        "raw_start_frame": float(item.raw_start_frame), "raw_end_frame": float(item.raw_end_frame),
        "fps": int(item.fps), "attributes": int(item.attributes), "error_flags": int(item.error_flags),
        "joint_count": int(item.joint_count),
        "skeleton_joints": len(skeleton.joints) if skeleton is not None else 0,
        "channels": len(channels), "tracks": len(tracks),
        "keyframes": sum(int(t.key_count) for t in tracks),
        "properties": len(properties),
        "property_keyframes": sum(int(p.track.key_count) for p in properties
                                  if getattr(p, "track", None) is not None),
        "sequences": len(item.sequences),
        "has_gpu": item.gpu is not None,
        "sync_blocks": len(item.sync), "raw_sync": len(item.raw_sync),
        "joint_poses": len(item.joint_poses) if item.joint_poses else 0,
        "append_classes": len(item.append.classes) if item.append is not None else 0,
        "jmap_path": _preview(item.jmap_path) if item.jmap_path else None,
    }


def _check_motion_detail(got, item):
    from file_handlers.motion.model import Motion

    check(isinstance(item, Motion), "derived object is not a Motion")
    for key, value in _motion_derived_detail(item).items():
        check(key in got, f"motion detail missing key {key}")
        check(got[key] == value, f"motion detail mismatch on {key}")
    gpu = item.gpu
    if gpu is None:
        check(got["gpu"] is None, "motion gpu should be null")
    else:
        want_gpu = {"frame_count": int(gpu.frame_count), "frame_rate": float(gpu.frame_rate),
                    "joint_hashes": len(gpu.joint_hashes),
                    "translation_bytes": len(gpu.translation.data),
                    "rotation_bytes": len(gpu.rotation.data)}
        check(got["gpu"] == want_gpu, "motion gpu detail mismatch")
    joint_preview = got["joint_preview"]
    skeleton = item.skeleton
    if skeleton is None:
        check(joint_preview == [], "joint preview should be empty without a skeleton")
    else:
        check(len(joint_preview) <= len(skeleton.joints), "joint preview exceeds joint count")
        for index, name in enumerate(joint_preview):
            check(name == _preview(skeleton.joints[index].name), "joint preview name mismatch")
    sequence_preview = got["sequence_preview"]
    check(len(sequence_preview) <= len(item.sequences), "sequence preview exceeds sequence count")
    for index, seq in enumerate(sequence_preview):
        source = item.sequences[index]
        check(seq["category"] == int(source.category) and seq["tracks"] == len(source.tracks),
              "sequence preview mismatch")
        check(seq["clip_tracks"] == len(getattr(source.clip, "tracks", ()) or ()),
              "sequence preview clip tracks mismatch")


def _compare_motion_row(got, entry):
    from file_handlers.motion.model import Motion, MotionTree

    item = entry.item
    check(got["id"] == int(entry.motion_id), "motion row id mismatch")
    if isinstance(item, Motion):
        check(got.get("name") == _preview(item.name), "motion row name mismatch")
        check(got.get("end_frame") == float(item.end_frame), "motion row end_frame mismatch")
        check(got.get("fps") == int(item.fps), "motion row fps mismatch")
        check(got.get("joint_count") == int(item.joint_count), "motion row joint_count mismatch")
    elif isinstance(item, MotionTree):
        check(got.get("name") == _preview(item.name) and got.get("nodes") == len(item.nodes),
              "tree row mismatch")


def _expected_motion_filter(entries, needle):
    from file_handlers.motion.model import Motion, MotionTree

    matched = []
    lowered = needle.casefold()
    for entry in entries:
        item = entry.item
        name = getattr(item, "name", None) or getattr(item, "path", "") or ""
        if lowered in str(name).casefold():
            matched.append(entry)
    return matched


# ---------------------------------------------------------------------------
# group check: motlist


def check_motlist():
    path = S["motlist"]
    _ensure_reasy()
    from file_handlers.motion.decode import read_file
    from file_handlers.motion.model import Motion, MotionList

    data = _read_all(path)
    obj = read_file(data)
    check(isinstance(obj, MotionList), "motlist sample did not decode as MotionList")
    entries = obj.entries
    motions = [e for e in entries if isinstance(e.item, Motion)]
    motion_count = len(motions)

    r = expect_ok("probe_file", path=path)
    check(r["format"] == "motlist" and r["version"] == int(obj.version), "motlist format/version")
    check(r["counts"]["entries"] == len(entries) and r["counts"]["motions"] == motion_count, "motlist counts")
    preview = r["preview"]["first_motions"]
    check(0 < len(preview) <= len(entries), "motlist preview size")
    for index, got in enumerate(preview):
        _compare_motion_row(got, entries[index])

    r = expect_ok("motion_list", path=path)
    check(r["total_entries"] == len(entries) and r["matched"] == len(entries), "motion_list totals")
    check(len(r["items"]) == min(len(entries), LIMIT_DEFAULT), "motion_list default page size")
    check(r["has_more"] == (len(r["items"]) < len(entries)), "motion_list has_more")
    for index, got in enumerate(r["items"]):
        _compare_motion_row(got, entries[index])

    page_limit = 2 if len(entries) >= 2 else 1
    offset = 1 if len(entries) > 1 else 0
    r = expect_ok("motion_list", path=path, limit=page_limit, offset=offset)
    want_page = entries[offset:offset + page_limit]
    check([x["id"] for x in r["items"]] == [int(e.motion_id) for e in want_page], "motion_list paging ids")
    check(r["has_more"] == (offset + len(want_page) < len(entries)), "motion_list paging has_more")
    check(r["matched"] == len(entries), "motion_list paging matched")

    if entries:
        first_name = getattr(entries[0].item, "name", None) or getattr(entries[0].item, "path", "") or ""
        if first_name:
            want = _expected_motion_filter(entries, first_name)
            r = expect_ok("motion_list", path=path, name_filter=first_name, limit=LIMIT_MAX)
            check(r["matched"] == len(want), "motion_list name_filter matched")
            check(len(r["items"]) == min(len(want), LIMIT_MAX), "motion_list name_filter page size")
    r = expect_ok("motion_list", path=path, name_filter="zzzz-no-such-motion-zzzz")
    check(r["matched"] == 0 and r["items"] == [], "motion_list empty filter")

    if motions:
        entry = motions[0]
        item = entry.item
        r = expect_ok("motion_info", path=path, motion=int(entry.motion_id))
        detail = r["motion"]
        check(detail["id"] == int(entry.motion_id), "motion_info id")
        _check_motion_detail(detail, item)
        check(detail.get("flags") == int(entry.flags) and detail.get("tag_hash") == int(entry.tag_hash)
              and detail.get("physics") == int(entry.physics) and detail.get("source_bank") == int(entry.source_bank)
              and detail.get("source_key") == int(entry.source_key) and detail.get("overrides") == len(entry.overrides),
              "motion_info entry info")
        if isinstance(item.name, str) and item.name:
            r = expect_ok("motion_info", path=path, motion=item.name)
            check(r["motion"]["id"] == int(entry.motion_id), "motion_info by name")
        r = expect_ok("motion_info", path=path, motion=str(int(entry.motion_id)))
        check(r["motion"]["id"] == int(entry.motion_id), "motion_info numeric string id")

        missing = max(int(e.motion_id) for e in entries) + 999999
        if not any(int(e.motion_id) == missing for e in entries):
            r = call("motion_info", path=path, motion=missing)
            check(r["ok"] is False and r["error_type"] == "LookupError", "motion_info missing motion")

        export_path = os.path.join(TMP, "export_%d.motlist" % int(entry.motion_id))
        r = expect_ok("motion_export", path=path, motion=int(entry.motion_id), output_path=export_path)
        exported_bytes = _read_all(export_path)
        exported = read_file(exported_bytes)
        check(isinstance(exported, MotionList) and len(exported.entries) == 1, "exported file re-reads as one motion")
        check(exported.name == obj.name, "exported list name")
        check(exported.entries[0].motion_id == entry.motion_id, "exported motion id")
        check(exported.entries[0].item.name == item.name and exported.entries[0].item.end_frame == item.end_frame,
              "exported motion fields")
        check(r["bytes"] == len(exported_bytes) == os.path.getsize(export_path), "motion_export byte size")
        check(r["source_size"] == len(data), "motion_export source size")
        check(r["verified"]["entries"] == 1 and r["verified"]["name"] == _preview(obj.name), "motion_export verified")
        r2 = expect_ok("motion_list", path=export_path)
        check(r2["total_entries"] == 1 and r2["items"][0]["name"] == _preview(item.name)
              and r2["items"][0]["end_frame"] == float(item.end_frame), "motion_list on exported file")
        r3 = expect_ok("motion_info", path=export_path, motion=item.name)
        check(r3["motion"]["name"] == _preview(item.name) and r3["motion"]["end_frame"] == float(item.end_frame),
              "motion_info on exported file")
        expect_value_error(lambda: ft._h_motion_export(path=path, motion=int(entry.motion_id),
                                                       output_path=export_path),
                           "motion_export refuses existing output")
        expect_value_error(lambda: ft._h_motion_export(path=path, motion=int(entry.motion_id),
                                                       output_path="relative_export.motlist"),
                           "motion_export requires absolute output path")
        expect_ok("motion_export", path=path, motion=int(entry.motion_id), output_path=export_path,
                  allow_overwrite=True)

    expect_value_error(lambda: ft._h_motion_list(path=path, limit=LIMIT_MAX + 1), "motion_list limit cap")
    expect_value_error(lambda: ft._h_motion_list(path=path, offset=-1), "motion_list offset min")
    expect_value_error(lambda: ft._h_motion_list(path=path, limit="10"), "motion_list limit type")


# ---------------------------------------------------------------------------
# group check: mot


def check_mot():
    path = S["mot"]
    _ensure_reasy()
    from file_handlers.motion.decode import read_file
    from file_handlers.motion.model import Motion

    data = _read_all(path)
    item = read_file(data)
    check(isinstance(item, Motion), "mot sample did not decode as Motion")
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "mot" and r["version"] == int(item.version), "mot format/version")
    check(r["counts"]["joint_count"] == int(item.joint_count) and r["counts"]["channels"] == len(item.channels)
          and r["counts"]["properties"] == len(item.properties) and r["counts"]["sequences"] == len(item.sequences),
          "mot counts")
    check(r["preview"]["name"] == _preview(item.name) and r["preview"]["end_frame"] == float(item.end_frame)
          and r["preview"]["loop_frame"] == float(item.loop_frame) and r["preview"]["fps"] == int(item.fps)
          and r["preview"]["has_gpu"] == (item.gpu is not None), "mot preview fields")
    check(r["preview"]["kind"] == "Motion", "mot preview kind")

    r = call("motion_list", path=path, limit=LIMIT_DEFAULT, offset=0)
    check(r["ok"] is False and r["error_type"] == "ValueError", "motion_list requires MotionList")

    r = expect_ok("motion_info", path=path, motion=item.name)
    _check_motion_detail(r["motion"], item)
    check(r["motion"]["type"] == "motion", "motion_info type")
    r = call("motion_info", path=path, motion="zzzz-no-such-motion-zzzz")
    check(r["ok"] is False and r["error_type"] == "LookupError", "motion_info unknown name on mot")


# ---------------------------------------------------------------------------
# group check: scn / pfb (RSZ)


def _decode_rsz(path):
    _ensure_reasy()
    from file_handlers.rsz.rsz_file import RszFile
    from utils.registry_manager import RegistryManager

    registry = RegistryManager.instance().get_registry(rsz_registry_path())
    check(registry is not None, "RSZ type registry could not be loaded")
    rsz = RszFile()
    rsz.type_registry = registry
    rsz.filepath = path
    rsz.game_version = "RE4"
    rsz.read(_read_all(path))
    return rsz, registry


def _rsz_derived_counts(rsz):
    return {
        "gameobjects": len(rsz.gameobjects),
        "folder_infos": len(rsz.folder_infos),
        "resource_infos": len(rsz.resource_infos),
        "prefab_infos": len(rsz.prefab_infos),
        "userdata_infos": len(rsz.userdata_infos),
        "gameobject_ref_infos": len(rsz.gameobject_ref_infos),
        "rsz_userdata_infos": len(rsz.rsz_userdata_infos),
        "object_table": len(rsz.object_table),
        "instance_infos": len(rsz.instance_infos),
        "parsed_elements": len(rsz.parsed_elements or {}),
    }


def _rsz_derived_gameobject(rsz, registry, helper, index):
    go = rsz.gameobjects[index]
    go_id = int(getattr(go, "id", index))
    instance_id = int(rsz.object_table[go_id]) if 0 <= go_id < len(rsz.object_table) else None
    default_name = ("PrefabObject_%d" if rsz.is_pfb else "GameObject_%d") % go_id
    name = helper.get_gameobject_name(instance_id, default_name) if instance_id is not None else default_name
    type_name = "<unknown>"
    if instance_id is not None and 0 <= instance_id < len(rsz.instance_infos):
        type_id = int(getattr(rsz.instance_infos[instance_id], "type_id", 0))
        info = registry.get_type_info(type_id) if type_id else None
        if isinstance(info, dict) and info.get("name"):
            type_name = str(info["name"])
        else:
            type_name = "<unknown type 0x%08X>" % type_id
    row = {"index": index, "id": go_id, "parent_id": int(getattr(go, "parent_id", 0)),
           "component_count": int(getattr(go, "component_count", 0)),
           "name": _preview(name), "type": _preview(type_name)}
    guid = getattr(go, "guid", None)
    if isinstance(guid, (bytes, bytearray)) and len(guid) == 16:
        row["guid"] = str(uuid.UUID(bytes_le=bytes(guid)))
    return row


def _find_rsz_string(rsz):
    from file_handlers.rsz.rsz_data_types import ArrayData, LazyRawValues, StructData

    budget = [200000]

    def walk(value):
        budget[0] -= 1
        if budget[0] <= 0:
            return None
        if isinstance(value, LazyRawValues):
            return None
        if isinstance(value, StructData):
            for element in value.values:
                if isinstance(element, dict):
                    for item in element.values():
                        found = walk(item)
                        if found:
                            return found
                else:
                    found = walk(element)
                    if found:
                        return found
            return None
        if isinstance(value, ArrayData):
            for item in value.values:
                found = walk(item)
                if found:
                    return found
            return None
        if isinstance(value, dict):
            for item in value.values():
                found = walk(item)
                if found:
                    return found
            return None
        raw = getattr(value, "value", None)
        if isinstance(raw, str):
            text = raw.rstrip("\x00").strip()
            if len(text) >= 4:
                return text[:100]
        return None

    for fields in rsz.parsed_elements.values():
        if fields:
            found = walk(fields)
            if found:
                return found
    return None


def check_rsz(key, fmt, with_search):
    path = S[key]
    rsz, registry = _decode_rsz(path)
    from file_handlers.rsz.utils.rsz_name_helper import RszViewerNameHelper

    counts = _rsz_derived_counts(rsz)
    helper = RszViewerNameHelper(rsz, registry)

    r = expect_ok("probe_file", path=path)
    check(r["format"] == fmt, f"{fmt} format")
    version = _path_version(path, fmt)
    if version:
        check(r["version"] == version, f"{fmt} path version")
    for name, value in counts.items():
        check(r["counts"][name] == value, f"{fmt} count {name}")
    gos = r["preview"]["gameobjects"]
    check(len(gos) <= len(rsz.gameobjects), f"{fmt} preview exceeds gameobject count")
    for index, got in enumerate(gos):
        derived = _rsz_derived_gameobject(rsz, registry, helper, index)
        for field in ("index", "id", "parent_id", "component_count", "name", "type", "guid"):
            if field in derived:
                check(got.get(field) == derived[field], f"{fmt} preview gameobject {field}")
            elif field in got:
                raise AssertionError(f"{fmt} preview unexpected gameobject field {field}")

    r = expect_ok("rsz_summary", path=path)
    check(r["format"] == fmt and r["game_version"] == "RE4", f"{fmt} summary identity")
    for name, value in counts.items():
        check(r["counts"][name] == value, f"{fmt} summary count {name}")
    summary_gos = r["gameobjects"]
    check(len(summary_gos) <= len(rsz.gameobjects), f"{fmt} summary preview exceeds gameobject count")
    for index, got in enumerate(summary_gos):
        derived = _rsz_derived_gameobject(rsz, registry, helper, index)
        check(got.get("name") == derived["name"] and got.get("type") == derived["type"],
              f"{fmt} summary gameobject name/type")

    if with_search:
        query = _find_rsz_string(rsz)
        if query:
            r = expect_ok("rsz_search", path=path, query=query, limit=LIMIT_DEFAULT)
            check(len(r["hits"]) >= 1 and len(r["hits"]) <= LIMIT_DEFAULT, "rsz_search hit bound")
            lowered = query.casefold()
            for hit in r["hits"]:
                check({"instance_id", "instance_type", "path", "match", "value"} <= set(hit), "rsz_search hit shape")
                if hit["match"] == "value":
                    check(lowered in hit["value"].casefold(), "rsz_search value hit mismatch")
                else:
                    check(lowered in hit["path"].casefold(), "rsz_search field hit mismatch")
            one = expect_ok("rsz_search", path=path, query=query, limit=1)
            check(len(one["hits"]) == 1, "rsz_search limit 1 hit count")
            if len(r["hits"]) > 1:
                check(one["counts"]["truncated"] is True, "rsz_search truncation flag")
        r = expect_ok("rsz_search", path=path, query="zzzz-no-such-token-zzzz", limit=LIMIT_DEFAULT)
        check(r["hits"] == [] and r["counts"]["truncated"] is False, "rsz_search no-hit result")
        expect_value_error(lambda: ft._h_rsz_search(path=path, query="x", limit=LIMIT_MAX + 1),
                           "rsz_search limit cap")


# ---------------------------------------------------------------------------
# group check: msg


def check_msg():
    path = S["msg"]
    _ensure_reasy()
    from file_handlers.msg.msg_handler import MsgHandler

    handler = MsgHandler()
    handler.read(_read_all(path))
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "msg" and r["version"] == int(handler.header.get("version", 0)), "msg format/version")
    check(r["counts"]["entries"] == len(handler.entries), "msg entries")
    check(r["counts"]["languages"] == len(handler.useLanguages), "msg languages")
    check(r["counts"]["user_params"] == len(handler.userParamTypes), "msg user params")
    check(r["preview"]["encrypted"] == bool(handler.is_encrypted), "msg encrypted flag")
    preview = r["preview"]["entries"]
    check(len(preview) <= len(handler.entries), "msg entry preview exceeds entry count")
    for index, got in enumerate(preview):
        source = handler.entries[index]
        check(got["name"] == _preview(source.get("name", "")), "msg entry name")
        check(got["content_preview"] == _preview(_first_text(source.get("content"))), "msg entry content preview")


# ---------------------------------------------------------------------------
# group check: spck


def check_spck():
    path = S["spck"]
    _ensure_reasy()
    from file_handlers.sound.bnk_parser import parse_soundbank
    from file_handlers.sound.pck_codec import parse_pck_layout

    data = _read_all(path)
    parsed = parse_soundbank(data)
    layout = parse_pck_layout(data)
    check(layout is not None, "spck sample did not parse as PCK layout")

    r = expect_ok("probe_file", path=path)
    check(r["format"] == "spck" and r["version"] == parsed.bank_version, "spck format/version")
    checks = {"tracks": len(parsed.tracks), "events": len(parsed.events), "objects": len(parsed.objects),
              "actions": len(parsed.actions), "pck_entries": len(parsed.pck_entries),
              "embedded_banks": len(parsed.embedded_banks), "didx_entries": len(parsed.didx_entries)}
    for name, value in checks.items():
        check(r["counts"][name] == value, f"spck count {name}")
    check(r["preview"]["container_type"] == parsed.container_type, "spck container_type")
    check(r["preview"]["bank_id"] == parsed.bank_id and r["preview"]["language_id"] == parsed.language_id,
          "spck ids")
    want_layout = {"version": int(layout.version), "header_size": int(layout.header_size),
                   "tables": [{"kind": t.kind, "entries": len(t.entries)} for t in layout.tables]}
    check(r["preview"]["pck_layout"] == want_layout, "spck layout preview")
    preview_entries = r["preview"]["pck_entries"]
    check(len(preview_entries) <= min(len(parsed.pck_entries), 200), "spck entry preview bound")
    for index, got in enumerate(preview_entries):
        source = parsed.pck_entries[index]
        check(got["id"] == int(source.entry_id) and got["offset"] == int(source.offset)
              and got["length"] == int(source.length) and got["language_id"] == int(source.language_id)
              and got["table_kind"] == source.table_kind and got["available"] == bool(source.available),
              "spck preview entry fields")

    r = expect_ok("soundbank_info", path=path)
    check(r["container_type"] == parsed.container_type and r["bank_version"] == parsed.bank_version,
          "soundbank identity")
    check(r["bank_id"] == parsed.bank_id and r["language_id"] == parsed.language_id, "soundbank ids")
    sound_counts = dict(checks)
    sound_counts["warnings"] = len(parsed.warnings)
    for name, value in sound_counts.items():
        check(r["counts"][name] == value, f"soundbank count {name}")
    check(r["warnings"] == [_preview(w) for w in parsed.warnings[:len(r["warnings"])]], "soundbank warnings")
    entries = r["pck_entries"]
    check(len(entries) == min(len(parsed.pck_entries), 200), "soundbank entries list length")
    check(r["pck_entries_total"] == len(parsed.pck_entries), "soundbank entries total")
    check(r["pck_entries_truncated"] == (len(parsed.pck_entries) > 200), "soundbank entries truncated flag")
    for index, got in enumerate(entries):
        source = parsed.pck_entries[index]
        check(got["id"] == int(source.entry_id) and got["offset"] == int(source.offset)
              and got["length"] == int(source.length) and got["language_id"] == int(source.language_id)
              and got["table_kind"] == source.table_kind and got["available"] == bool(source.available)
              and got["size"] == int(source.length), "soundbank entry fields")
    check(r["pck_layout"] == {"version": int(layout.version), "header_size": int(layout.header_size),
                              "tables": want_layout["tables"],
                              "entries": sum(len(t.entries) for t in layout.tables)}, "soundbank layout")

    entry = next((e for e in parsed.pck_entries
                  if e.length > 0 and 0 <= e.offset and e.offset + e.length <= len(data)), None)
    if entry is not None:
        out_path = os.path.join(TMP, "extracted_entry_%d.wem" % int(entry.entry_id))
        r = expect_ok("sound_extract_wem", path=path, entry_id=int(entry.entry_id), output_path=out_path)
        payload = data[entry.offset:entry.offset + entry.length]
        check(_read_all(out_path) == payload, "extracted payload equals raw source slice")
        check(r["bytes"] == len(payload) and r["magic"] == payload[:4].decode("latin1"), "extract size/magic")
        check(r["offset"] == int(entry.offset) and r["language_id"] == int(entry.language_id)
              and r["table_kind"] == entry.table_kind, "extract info")
        missing_id = max(int(e.entry_id) for e in parsed.pck_entries) + 999999
        if missing_id not in {int(e.entry_id) for e in parsed.pck_entries}:
            r = call("sound_extract_wem", path=path, entry_id=missing_id,
                     output_path=os.path.join(TMP, "missing_entry.wem"))
            check(r["ok"] is False and r["error_type"] == "LookupError", "sound_extract_wem missing id")
        expect_value_error(lambda: ft._h_sound_extract_wem(path=path, entry_id=str(int(entry.entry_id)),
                                                          output_path=os.path.join(TMP, "typed_entry.wem")),
                           "sound_extract_wem id type")


# ---------------------------------------------------------------------------
# group check: mdf2


def check_mdf2():
    path = S["mdf2"]
    _ensure_reasy()
    from file_handlers.mdf.mdf_file import MdfFile

    mdf = MdfFile()
    check(mdf.read(_read_all(path), path) is True, "mdf sample did not parse")
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "mdf2" and r["version"] == int(mdf.file_version) and r["preview"]["layout"] == mdf.layout,
          "mdf identity")
    check(r["counts"]["materials"] == len(mdf.materials), "mdf material count")
    preview = r["preview"]["materials"]
    check(len(preview) <= len(mdf.materials), "mdf material preview bound")
    for index, got in enumerate(preview):
        source = mdf.materials[index]
        header = getattr(source, "header", None)
        check(got["name"] == _preview(getattr(header, "mat_name", "")), "mdf material name")
        check(got["textures"] == len(getattr(source, "textures", ()) or ())
              and got["parameters"] == len(getattr(source, "parameters", ()) or ()), "mdf material counts")


# ---------------------------------------------------------------------------
# group check: tex


def check_tex():
    path = S["tex"]
    _ensure_reasy()
    from file_handlers.tex.tex_file import TexFile

    tex = TexFile()
    check(tex.read(_read_all(path), file_version=0) is True, "tex sample did not parse")
    header = tex.header
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "tex" and r["version"] == int(header.version), "tex identity")
    want = {"width": int(header.width), "height": int(header.height), "format": int(header.format),
            "image_count": int(header.image_count), "mip_count": int(header.mip_count),
            "mips": len(tex.mips), "stored_mips": len(tex.stored_mips)}
    for name, value in want.items():
        check(r["counts"][name] == value, f"tex count {name}")
    check(r["preview"]["depth"] == int(header.depth) and r["preview"]["layout"] == int(tex.layout)
          and r["preview"]["flags"] == int(header.flags), "tex preview fields")
    check(r["counts"]["mips"] == len(tex.mips) and r["counts"]["mip_count"] == int(header.mip_count), "tex mip invariant")


# ---------------------------------------------------------------------------
# group check: mesh


def check_mesh():
    path = S["mesh"]
    _ensure_reasy()
    from file_handlers.mesh.mesh_file import MeshFile, MeshLoadMode

    data = _read_all(path)
    version = _path_version(path, "mesh")
    mode = "FULL"
    full_exc = None
    mesh = MeshFile()
    try:
        mesh.read(data, file_version=version, load_mode=MeshLoadMode.FULL)
    except Exception as exc:
        mode = "LIGHT"
        full_exc = exc
        mesh = MeshFile()
        mesh.read(data, file_version=version, load_mode=MeshLoadMode.LIGHT)
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "mesh" and r["version"] == version, "mesh identity")
    check(r["counts"]["meshes"] == len(mesh.meshes) and r["counts"]["joint_count"] == int(mesh.joint_count)
          and r["counts"]["sections"] == len(mesh.sections), "mesh counts")
    check(r["preview"]["load_mode"] == mode, "mesh load mode")
    if full_exc is not None:
        check(r["preview"].get("full_error", "").startswith(type(full_exc).__name__ + ":"), "mesh full_error record")
    names = r["preview"]["mesh_names"]
    check(names == [_preview(n) for n in mesh.names[:len(names)]], "mesh names preview")
    materials = r["preview"]["material_names"]
    check(materials == [_preview(n) for n in mesh.material_names[:len(materials)]], "mesh material names preview")
    check(r["preview"]["blend_shape"] == (mesh.blend_shape_data is not None), "mesh blend shape flag")


# ---------------------------------------------------------------------------
# group check: rcol


def check_rcol():
    path = S["rcol"]
    _ensure_reasy()
    from file_handlers.rcol.rcol_file import RcolFile
    from utils.registry_manager import RegistryManager

    registry = RegistryManager.instance().get_registry(rsz_registry_path())
    check(registry is not None, "RSZ type registry could not be loaded")
    version = _path_version(path, "rcol")
    rcol = RcolFile()
    rcol.type_registry = registry
    rcol.read(_read_all(path), file_version=version, file_path=path)
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "rcol", "rcol format")
    if version:
        check(r["version"] == version, "rcol path version")
    else:
        check(r["version"] > 0, "rcol positive version")
    check(r["counts"]["groups"] == len(rcol.groups), "rcol group count")
    check(r["counts"]["request_sets"] == len(rcol.request_sets), "rcol request set count")
    check(r["counts"]["rsz_parsed"] == (rcol.rsz is not None), "rcol rsz parsed flag")
    preview = r["preview"]["groups"]
    check(len(preview) <= len(rcol.groups), "rcol group preview bound")
    for index, got in enumerate(preview):
        group = rcol.groups[index]
        info = getattr(group, "info", None)
        check(got["name"] == _preview(getattr(info, "name", "")), "rcol group name")
        check(got["shapes"] == len(getattr(group, "shapes", ()) or ())
              and got["mirror_shapes"] == len(getattr(group, "extra_shapes", ()) or ()), "rcol group shape counts")


# ---------------------------------------------------------------------------
# group check: pak


def check_pak():
    path = S["pak"]
    _ensure_reasy()
    from file_handlers.pak.pakfile import PakFile, read_entry, stream_reads

    handle = open(path, "rb")
    try:
        pak = PakFile()
        pak.filepath = path
        pak.read_contents(handle)
        total = len(pak.names)
        stored = 0
        decompressed = 0
        for row in pak.rows:
            compressed = int(row["compressed_size"])
            size = int(row["decompressed_size"])
            stored += compressed if compressed > 0 else size
            decompressed += size
        want_header = {"major": int(pak.header.major), "minor": int(pak.header.minor),
                       "feature_flags": int(pak.header.feature_flags),
                       "file_count": int(pak.header.file_count), "entry_size": int(pak.header.entry_size)}

        def derived_row(index):
            entry = pak.entry(index)
            return {"index": index, "hash": "%016x" % int(entry.combined_hash), "offset": int(entry.offset),
                    "compressed_size": int(entry.compressed_size), "decompressed_size": int(entry.decompressed_size),
                    "compression": int(entry.compression), "encryption": int(entry.encryption)}

        r = expect_ok("probe_file", path=path)
        check(r["format"] == "pak" and r["version"] == "%d.%d" % (want_header["major"], want_header["minor"]),
              "pak identity")
        check(r["counts"]["header"] == want_header, "pak header")
        check(r["counts"]["index_rows"] == total, "pak index rows")
        check(r["counts"]["has_attr_bit20"] == bool(pak.has_attr_bit20), "pak attr bit flag")
        check(r["counts"]["chunk_table_entries"] == len(pak.chunk_table), "pak chunk table count")
        check(r["counts"]["total_stored_bytes"] == stored and r["counts"]["total_decompressed_bytes"] == decompressed,
              "pak byte totals")
        check(r["size"] == os.path.getsize(path), "pak file size")
        first = r["preview"]["first_entries"]
        check(len(first) <= total, "pak preview exceeds entry count")
        for index, got in enumerate(first):
            check(got == derived_row(index), "pak preview entry fields")

        page = 3 if total >= 3 else max(total, 1)
        r = expect_ok("pak_list", path=path, limit=page, offset=0, hash_prefix="")
        check(r["matched"] == total, "pak_list matched total")
        check(len(r["items"]) == min(page, total), "pak_list page length")
        for index, got in enumerate(r["items"]):
            check(got == derived_row(index), "pak_list entry fields")
        check(r["header"] == want_header, "pak_list header")
        check(r["has_more"] == (len(r["items"]) < total), "pak_list has_more")
        check(r["counts"]["index_rows"] == total, "pak_list counts index_rows")

        tail_n = 4 if total >= 4 else max(total, 1)
        tail_off = max(0, total - tail_n)
        r = expect_ok("pak_list", path=path, limit=tail_n, offset=tail_off, hash_prefix="")
        check(len(r["items"]) == min(tail_n, total - tail_off), "pak_list tail length")
        check(r["has_more"] is False, "pak_list tail has_more")
        for index, got in enumerate(r["items"]):
            check(got == derived_row(tail_off + index), "pak_list tail entry fields")

        if total > 1:
            target = derived_row(1)
            prefix = target["hash"][:8]
            want_matched = 0
            for row in pak.rows:
                if ("%016x" % int(row["hash"])).startswith(prefix):
                    want_matched += 1
            r = expect_ok("pak_list", path=path, limit=LIMIT_DEFAULT, offset=0, hash_prefix=prefix)
            check(r["matched"] == want_matched, "pak_list hash filter matched count")
            check(all(item["hash"].startswith(prefix) for item in r["items"]), "pak_list hash filter prefix")
            if want_matched:
                first_hash = None
                for row in pak.rows:
                    text = "%016x" % int(row["hash"])
                    if text.startswith(prefix):
                        first_hash = text
                        break
                check(r["items"][0]["hash"] == first_hash, "pak_list hash filter first entry")
            expect_value_error(lambda: ft._h_pak_list(path=path, hash_prefix="zzzz"), "pak_list invalid prefix")

        candidate = None
        for index in range(total):
            entry = pak.entry(index)
            if int(entry.decompressed_size) <= 0:
                continue
            if candidate is None or int(entry.decompressed_size) < int(candidate.decompressed_size):
                candidate = entry
        if candidate is not None:
            wanted_hash = "%016x" % int(candidate.combined_hash)
            out_path = os.path.join(TMP, "pak_entry_%s.bin" % wanted_hash)
            payload = read_entry(candidate, stream_reads(handle), chunk_table=pak.chunk_table)
            r = expect_ok("pak_extract", path=path, entry_hash=wanted_hash, output_path=out_path)
            check(_read_all(out_path) == payload, "pak_extract bytes equal independent read_entry")
            check(len(payload) == int(candidate.decompressed_size) == r["bytes"], "pak_extract size")
            check(r["hash"] == wanted_hash and r["expected_decompressed"] == int(candidate.decompressed_size)
                  and r["compressed_size"] == int(candidate.compressed_size)
                  and r["compression"] == int(candidate.compression)
                  and r["encryption"] == int(candidate.encryption), "pak_extract info")
            expect_value_error(lambda: ft._h_pak_extract(path=path, entry_hash=wanted_hash, output_path=out_path),
                               "pak_extract refuses existing output")
            expect_value_error(lambda: ft._h_pak_extract(path=path, entry_hash=wanted_hash,
                                                         output_path="relative_extract.bin"),
                               "pak_extract requires absolute output path")
            if wanted_hash != "ffffffffffffffff":
                r = call("pak_extract", path=path, entry_hash="ffffffffffffffff",
                         output_path=os.path.join(TMP, "absent_entry.bin"))
                check(r["ok"] is False and r["error_type"] == "LookupError", "pak_extract missing hash")
            expect_value_error(lambda: ft._h_pak_extract(path=path, entry_hash="xyz",
                                                         output_path=os.path.join(TMP, "bad_hash.bin")),
                               "pak_extract invalid hash")
    finally:
        handle.close()


# ---------------------------------------------------------------------------
# group check: jcns


def _count_jcns_records(root):
    from file_handlers.jcns.model import Record

    seen = set()
    stack = [root]
    records = 0
    kinds = []
    while stack and records < 200000:
        record = stack.pop()
        if id(record) in seen:
            continue
        seen.add(id(record))
        records += 1
        if len(kinds) < 5:
            kinds.append(record.kind)
        for value in record.links.values():
            if isinstance(value, list):
                stack.extend(item for item in value if isinstance(item, Record))
    return records, kinds, bool(stack)


def check_jcns():
    path = S["jcns"]
    _ensure_reasy()
    from file_handlers.jcns.decode import read_jcns

    model = read_jcns(_read_all(path))
    records, kinds, truncated = _count_jcns_records(model.root)
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "jcns" and r["version"] == int(model.version), "jcns identity")
    check(r["counts"]["records"] == records, "jcns record count")
    check(r["counts"]["truncated"] == truncated, "jcns truncated flag")
    check(r["preview"]["expression_type"] == int(model.expression_type), "jcns expression type")
    check(r["preview"]["root_kind"] == model.root.kind, "jcns root kind")
    got_values = r["preview"]["root_values"]
    for key, value in got_values.items():
        source = None
        for original_key, original_value in model.root.values.items():
            if str(original_key) == key:
                source = original_value
                break
        check(source is not None and isinstance(source, (str, int, float, bool)), "jcns root value key")
        check(value == _preview(source), "jcns root value preview")
    got_kinds = r["preview"]["first_record_kinds"]
    check(len(got_kinds) <= len(kinds) and got_kinds == kinds[:len(got_kinds)], "jcns record kind preview")


# ---------------------------------------------------------------------------
# group check: motbank


def check_motbank():
    path = S["motbank"]
    _ensure_reasy()
    from file_handlers.motbank.motbank_file import MotbankFile

    bank = MotbankFile()
    bank.read(_read_all(path))
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "motbank" and r["version"] == int(bank.version), "motbank identity")
    check(r["counts"]["motlist_count"] == int(bank.motlist_count) and r["counts"]["items"] == len(bank.items),
          "motbank counts")
    check(r["preview"]["uvar_path"] == _preview(bank.uvar_path)
          and r["preview"]["jmap_path"] == _preview(bank.jmap_path), "motbank paths")
    preview = r["preview"]["items"]
    check(len(preview) <= len(bank.items), "motbank item preview bound")
    for index, got in enumerate(preview):
        source = bank.items[index]
        check(got["bank_id"] == int(source.bank_id) and got["bank_type"] == int(source.bank_type)
              and got["path"] == _preview(source.path), "motbank item fields")


# ---------------------------------------------------------------------------
# group check: skeleton


def check_skeleton():
    path = S["skeleton"]
    _ensure_reasy()
    from file_handlers.skeleton.skeleton_file import read_skeleton

    skeleton = read_skeleton(_read_all(path))
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "skeleton" and r["version"] == int(skeleton.version), "skeleton identity")
    check(r["counts"]["joints"] == len(skeleton.joints), "skeleton joint count")
    check(r["preview"]["err_flags"] == int(skeleton.err_flags)
          and r["preview"]["master_size"] == int(skeleton.master_size), "skeleton header fields")
    names = r["preview"]["first_joints"]
    check(len(names) <= len(skeleton.joints), "skeleton joint preview bound")
    check(names == [_preview(j.name) for j in skeleton.joints[:len(names)]], "skeleton joint preview names")


# ---------------------------------------------------------------------------
# group check: wav


def check_wav():
    path = S["wav"]
    with wave.open(path, "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.getnframes()
        compression = wav.getcomptype()
    r = expect_ok("probe_file", path=path)
    check(r["format"] == "wav", "wav format")
    check(r["counts"]["channels"] == channels and r["counts"]["sample_width"] == width
          and r["counts"]["rate"] == rate and r["counts"]["frames"] == frames, "wav counts")
    check(r["size"] == os.path.getsize(path), "wav file size")
    check(r["preview"]["compression"] == compression, "wav compression")
    check(r["preview"]["duration_seconds"] == (round(frames / rate, 4) if rate else 0.0), "wav duration")


def run_group(key, fn):
    if key in S:
        fn()


def main():
    # ---------------- contract ----------------
    check(isinstance(TOOLS, tuple), "TOOLS must be a tuple")
    check(all(isinstance(tool, ToolSpec) for tool in TOOLS), "TOOLS entries must be ToolSpec")
    check(len(TOOLS) >= 6, "TOOLS must contain the six required tools")
    names = [tool.name for tool in TOOLS]
    check(len(names) == len(set(names)), "tool names must be unique")
    for required in ("probe_file", "motion_list", "motion_info", "rsz_summary", "pak_list", "soundbank_info"):
        check(required in names, f"missing required tool {required}")
    for optional in ("motion_export", "rsz_search", "pak_extract", "sound_extract_wem"):
        check(optional in names, f"missing implemented optional tool {optional}")
    for tool in TOOLS:
        check(re.fullmatch(r"[a-z][a-z0-9_]*", tool.name) is not None and len(tool.name) <= 40,
              f"invalid tool name {tool.name}")
        check(isinstance(tool.description, str) and tool.description.strip() and "\n" not in tool.description,
              f"{tool.name}: description must be a non-empty single line")
        check(isinstance(tool.read_only, bool), f"{tool.name}: read_only must be bool")
        schema = tool.input_schema
        check(isinstance(schema, dict) and schema.get("type") == "object", f"{tool.name}: schema must be an object schema")
        check(schema.get("additionalProperties") is False, f"{tool.name}: additionalProperties must be False")
        props = schema.get("properties")
        check(isinstance(props, dict) and props, f"{tool.name}: properties must be a non-empty object")
        required = schema.get("required")
        check(isinstance(required, list) and set(required) <= set(props), f"{tool.name}: bad required list")
        json.dumps(schema)
        for prop_name, prop in props.items():
            check(isinstance(prop, dict) and "type" in prop, f"{tool.name}.{prop_name}: property needs a type")
            kinds = prop["type"] if isinstance(prop["type"], list) else [prop["type"]]
            check(all(k in ("string", "integer", "number", "boolean", "array", "object") for k in kinds),
                  f"{tool.name}.{prop_name}: unknown type")
        handler = tool.handler
        check(callable(handler), f"{tool.name}: handler must be callable")
        params = list(inspect.signature(handler).parameters.values())
        check(all(p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY) for p in params),
              f"{tool.name}: handler must not use *args/**kwargs")
        check({p.name for p in params} == set(props),
              f"{tool.name}: handler parameters {sorted(p.name for p in params)} != schema properties {sorted(props)}")
        for p in params:
            if p.name not in required:
                check(p.default is not inspect.Parameter.empty, f"{tool.name}.{p.name}: optional parameter needs a default")
        check(("output_path" in props) == (not tool.read_only), f"{tool.name}: output_path must exist iff not read_only")
    check(hasattr(ToolSpec, "__dataclass_fields__"), "ToolSpec must be a dataclass")
    try:
        TOOLS_BY_NAME["probe_file"].name = "changed"
    except Exception as exc:
        check(type(exc).__name__ == "FrozenInstanceError", f"ToolSpec must be frozen (got {type(exc).__name__})")
    else:
        raise AssertionError("ToolSpec must be frozen")

    source = open(ft.__file__, encoding="utf-8").read()
    check(re.search(r"^\s*(?:from|import)\s+(?:PySide6|mcp)\b", source, re.M) is None,
          "file_tools.py must not directly import PySide6 or mcp")
    check(re.search(r"^\s*(?:from|import)\s+threading\b", source, re.M) is None, "no threading import")

    current_source = reasy_source_root()
    check(isinstance(current_source, str), "reasy_source_root must return a string")
    check(current_source == os.environ.get("REASY_MCP_SOURCE", "").strip(),
          "reasy_source_root must mirror REASY_MCP_SOURCE")
    expected_registry = os.environ.get("REASY_MCP_RSZ_REGISTRY", "").strip() or os.path.join(
        current_source, "resources", "data", "dumps", "rszre4.json")
    check(rsz_registry_path() == expected_registry, "registry path derivation")
    old_source = os.environ.get("REASY_MCP_SOURCE")
    os.environ["REASY_MCP_SOURCE"] = WS
    try:
        check(reasy_source_root() == WS, "reasy_source_root override")
    finally:
        if old_source is None:
            os.environ.pop("REASY_MCP_SOURCE", None)
        else:
            os.environ["REASY_MCP_SOURCE"] = old_source
    old_registry = os.environ.get("REASY_MCP_RSZ_REGISTRY")
    os.environ["REASY_MCP_RSZ_REGISTRY"] = os.path.join(TMP, "reg.json")
    try:
        check(rsz_registry_path() == os.path.join(TMP, "reg.json"), "rsz_registry_path override")
    finally:
        if old_registry is None:
            os.environ.pop("REASY_MCP_RSZ_REGISTRY", None)
        else:
            os.environ["REASY_MCP_RSZ_REGISTRY"] = old_registry

    check_fresh_imports()

    # ---------------- argument validation without samples ----------------
    expect_value_error(lambda: ft._h_probe_file(), "probe_file missing path")
    expect_value_error(lambda: ft._h_probe_file(path=123), "probe_file path type")
    expect_value_error(lambda: TOOLS_BY_NAME["probe_file"].handler(path="dummy.bin", bogus=1),
                       "probe_file unexpected argument")
    expect_value_error(lambda: TOOLS_BY_NAME["probe_file"].handler("dummy.bin"),
                       "probe_file positional argument")
    expect_value_error(lambda: ft._h_motion_info(path="dummy.motlist"), "motion_info missing motion arg")
    expect_value_error(lambda: ft._h_rsz_search(path="dummy.scn", query=""), "rsz_search empty query")
    expect_value_error(lambda: ft._h_rsz_search(path="dummy.scn", query="x", limit=LIMIT_MAX + 1),
                       "rsz_search limit cap")
    expect_value_error(lambda: ft._h_pak_extract(path="dummy.pak", entry_hash="xyz",
                                                 output_path=os.path.join(TMP, "x.bin")), "pak_extract invalid hash")
    expect_value_error(lambda: ft._h_pak_list(path="dummy.pak", limit=0), "pak_list limit minimum")
    expect_value_error(lambda: ft._h_pak_list(path="dummy.pak", hash_prefix="zzzz"), "pak_list invalid prefix")
    expect_value_error(lambda: ft._h_sound_extract_wem(path="dummy.spck", entry_id="1",
                                                       output_path=os.path.join(TMP, "y.wem")),
                       "sound_extract_wem id type")
    expect_false("probe_file", "FileNotFoundError", path=os.path.join(TMP, "missing.bin"))
    unsupported = os.path.join(TMP, "unsupported_sample.txt")
    with open(unsupported, "w", encoding="utf-8") as handle:
        handle.write("not a game file\n")
    expect_false("probe_file", "ValueError", path=unsupported)

    baseline = {}
    for _key in ("motlist", "scn", "spck"):
        if _key in S:
            baseline[_key] = sha256(S[_key])

    # ---------------- sample groups ----------------
    run_group("motlist", check_motlist)
    run_group("mot", check_mot)
    run_group("scn", lambda: check_rsz("scn", "scn", True))
    run_group("pfb", lambda: check_rsz("pfb", "pfb", False))
    run_group("msg", check_msg)
    run_group("spck", check_spck)
    run_group("mdf2", check_mdf2)
    run_group("tex", check_tex)
    run_group("mesh", check_mesh)
    run_group("rcol", check_rcol)
    run_group("pak", check_pak)
    run_group("jcns", check_jcns)
    run_group("motbank", check_motbank)
    run_group("skeleton", check_skeleton)
    run_group("wav", check_wav)

    # ---------------- safety ----------------
    for key, digest in baseline.items():
        check(sha256(S[key]) == digest, f"input modified: {key}")
    try:
        from PySide6.QtWidgets import QApplication
        check(QApplication.instance() is None, "Layer A must not create a QApplication")
    except ImportError:
        pass
    check("fastwem" not in sys.modules, "wem decoding must not be attempted")

    print("OK: %d checks passed; %d tools (%d read-only); skipped groups: %s" % (
        PASSED, len(TOOLS), sum(1 for t in TOOLS if t.read_only), ", ".join(SKIPPED) or "none"))
    print("tools:", ", ".join(t.name for t in TOOLS))
    print("tmp outputs:", ", ".join(sorted(os.listdir(TMP))))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        print("FAILED after %d checks" % PASSED)
        raise SystemExit(1)
    raise SystemExit(0)
