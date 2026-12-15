"""Layer A (pure file-level) tools for the REasy MCP server.

This module has no MCP SDK, no PySide6, no QApplication, no threads and no
network access. Parsing is delegated to REasy's own pure-Python decoders
(imported lazily from reasy_source_root()). Parsing failures are returned as
{"ok": False, "error_type": ..., "error": ...}; argument validation failures
raise ValueError. REasy stdout output is captured and logged to stderr.

Every handler exposes exactly the parameters declared in its ToolSpec schema
(handler(**kwargs) only). Missing, mistyped, unexpected or malformed arguments
raise ValueError with an English message; parsing failures are returned as data.

This module itself imports no PySide6/Qt or MCP SDK and never creates a Qt
object or QApplication. Note that two REasy modules reached through their own
entry points import PySide6 transitively when it is installed: msg_handler
imports file_handlers.base_handler (PySide6.QtCore) and the file_handlers.tex
package __init__ imports TexHandler. No Qt API is used from this module.
"""

import contextlib
import dataclasses
import functools
import inspect
import io
import logging
import os
import re
import sys
import uuid
import wave
from dataclasses import dataclass
from typing import Any, Callable

logger = logging.getLogger(__name__)

_DEFAULT_LIMIT = 50
_MAX_LIMIT = 500
_MAX_STRING = 300
_MAX_PREVIEW = 5
_MAX_PCK_ENTRIES = 200
_MAX_IN_MEMORY = 25 * 1024 * 1024


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., Any]
    read_only: bool


def reasy_source_root() -> str:
    """Return the REasy source root from REASY_MCP_SOURCE (empty when unset)."""
    return os.environ.get("REASY_MCP_SOURCE", "").strip()


def rsz_registry_path() -> str:
    """Return the REasy RSZ type registry JSON path for this source root."""
    value = os.environ.get("REASY_MCP_RSZ_REGISTRY", "").strip()
    if value:
        return value
    return os.path.join(reasy_source_root(), "resources", "data", "dumps", "rszre4.json")


# --------------------------------------------------------------------------
# schema helpers


def _path_prop(description: str = "Path to the input file; it is opened read-only.") -> dict[str, Any]:
    return {"type": "string", "minLength": 1, "description": description}


def _output_prop() -> dict[str, Any]:
    return {"type": "string", "minLength": 1, "description": "Absolute path of the file to create."}


def _limit_prop(default: int = _DEFAULT_LIMIT) -> dict[str, Any]:
    return {"type": "integer", "minimum": 1, "maximum": _MAX_LIMIT, "default": default,
            "description": "Maximum number of items to return."}


def _offset_prop() -> dict[str, Any]:
    return {"type": "integer", "minimum": 0, "default": 0, "description": "Number of matching items to skip."}


def _schema(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


def _validate(schema: dict[str, Any], values: dict[str, Any]) -> None:
    props = schema["properties"]
    if set(values) != set(props):
        raise ValueError("internal error: handler arguments do not match the schema")
    required = set(schema.get("required", ()))
    for name, spec in props.items():
        value = values[name]
        if value is None:
            if name in required:
                raise ValueError(f"missing required argument '{name}'")
            raise ValueError(f"argument '{name}' must not be null")
        types = spec.get("type")
        types = types if isinstance(types, list) else [types]
        ok = False
        for kind in types:
            if kind == "string" and isinstance(value, str):
                ok = True
            elif kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
                ok = True
            elif kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
                ok = True
            elif kind == "boolean" and isinstance(value, bool):
                ok = True
            if ok:
                break
        if not ok:
            raise ValueError(
                f"argument '{name}' must be {' or '.join(str(k) for k in types)}, got {type(value).__name__}"
            )
        if isinstance(value, str):
            if len(value) < int(spec.get("minLength", 0)):
                raise ValueError(f"argument '{name}' must not be empty")
            if "maxLength" in spec and len(value) > int(spec["maxLength"]):
                raise ValueError(f"argument '{name}' must be at most {spec['maxLength']} characters")
        if isinstance(value, int) and not isinstance(value, bool):
            if "minimum" in spec and value < int(spec["minimum"]):
                raise ValueError(f"argument '{name}' must be >= {spec['minimum']}, got {value}")
            if "maximum" in spec and value > int(spec["maximum"]):
                raise ValueError(f"argument '{name}' must be <= {spec['maximum']}, got {value}")


def _strict_kwargs(schema: dict[str, Any]):
    """Accept keyword arguments only; reject unexpected names with ValueError.

    inspect.signature(handler) still reports the declared handler parameters.
    """
    allowed = set(schema["properties"])

    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if args:
                raise ValueError("arguments must be passed as keyword arguments")
            extra = sorted(set(kwargs) - allowed)
            if extra:
                raise ValueError(f"unexpected argument(s): {', '.join(extra)}")
            return fn(**kwargs)

        wrapper.__signature__ = inspect.signature(fn)
        return wrapper

    return decorate


def _validate_output_path(output_path: str, allow_overwrite: bool) -> str:
    if not isinstance(output_path, str) or not output_path.strip():
        raise ValueError("missing required argument 'output_path'")
    if not os.path.isabs(output_path):
        raise ValueError("argument 'output_path' must be an absolute path")
    if os.path.exists(output_path) and not allow_overwrite:
        raise ValueError(
            f"output_path already exists: {output_path} (pass allow_overwrite=true to replace it)"
        )
    parent = os.path.dirname(output_path) or os.path.dirname(os.path.abspath(output_path))
    if not os.path.isdir(parent):
        raise ValueError(f"output directory does not exist: {parent}")
    return output_path


def _write_bytes(output_path: str, data: bytes) -> None:
    with open(output_path, "wb") as handle:
        handle.write(data)


# --------------------------------------------------------------------------
# runtime helpers


def _clip(value: Any, limit: int = _MAX_STRING) -> str:
    text = "" if value is None else str(value)
    if len(text) <= limit:
        return text
    return text[: max(limit - 3, 0)] + "..."


def _ensure_source() -> str:
    root = reasy_source_root()
    if not root:
        raise FileNotFoundError("REASY_MCP_SOURCE is not set; it must point to the REasy source tree")
    if not os.path.isdir(root):
        raise FileNotFoundError(f"REasy source root not found: {root}")
    if root not in sys.path:
        sys.path.insert(0, root)
    return root


def _read_all(path: str, limit: int = _MAX_IN_MEMORY) -> bytes:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"input file not found: {path}")
    size = os.path.getsize(path)
    if size > limit:
        raise ValueError(f"file is too large to parse in memory: {size} bytes exceeds {limit} bytes")
    with open(path, "rb") as handle:
        return handle.read()


def _resource_version(path: str, ext: str) -> int:
    name = os.path.basename(path).lower()
    match = re.search(r"\." + re.escape(ext) + r"\.(\d+)(?:\.[^.]+)*$", name)
    return int(match.group(1)) if match else 0


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _first_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        for item in value:
            text = _first_text(item)
            if text:
                return text
    return ""


def _failure(exc: BaseException) -> dict[str, Any]:
    return {"ok": False, "error_type": type(exc).__name__, "error": _clip(str(exc) or type(exc).__name__)}


def _guard(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run a parse body, capturing REasy stdout so it cannot corrupt MCP stdio."""
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            result = fn()
    except Exception as exc:  # parsing failures become data, never exceptions
        captured = buffer.getvalue().strip()
        if captured:
            logger.info("REasy output during failed call: %s", _clip(captured, 1000))
        logger.warning("tool failed: %s: %s", type(exc).__name__, _clip(str(exc)))
        return _failure(exc)
    captured = buffer.getvalue().strip()
    if captured:
        logger.info("REasy output: %s", _clip(captured, 1000))
    if not isinstance(result, dict):
        return _failure(TypeError("tool implementation did not return a dict"))
    out: dict[str, Any] = {"ok": True}
    out.update(result)
    return out


def _get_registry():
    path = rsz_registry_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"RSZ type registry not found: {path} (set REASY_MCP_RSZ_REGISTRY or REASY_MCP_SOURCE)"
        )
    from utils.registry_manager import RegistryManager

    registry = RegistryManager.instance().get_registry(path)
    if registry is None:
        raise RuntimeError(f"failed to load RSZ type registry: {path}")
    return registry


def _load_rsz(path: str):
    _ensure_source()
    from file_handlers.rsz.rsz_file import RszFile

    registry = _get_registry()
    data = _read_all(path)
    rsz = RszFile()
    rsz.type_registry = registry
    rsz.filepath = path
    rsz.game_version = "RE4"
    rsz.read(data)
    return rsz, registry, len(data)


# --------------------------------------------------------------------------
# motion helpers


def _load_motion(path: str):
    _ensure_source()
    from file_handlers.motion.decode import read_file

    data = _read_all(path)
    return read_file(data), len(data)


def _motion_entry_row(entry: Any) -> dict[str, Any]:
    from file_handlers.motion.model import Motion, MotionTree

    item = entry.item
    row: dict[str, Any] = {"id": _int(entry.motion_id)}
    if isinstance(item, Motion):
        row.update({"type": "motion", "name": _clip(item.name), "end_frame": _float(item.end_frame),
                    "fps": _int(item.fps), "joint_count": _int(item.joint_count)})
    elif isinstance(item, MotionTree):
        row.update({"type": "tree", "name": _clip(item.name), "nodes": len(item.nodes)})
    else:
        row.update({"type": type(item).__name__.lower(), "name": _clip(getattr(item, "path", ""))})
    return row


def _motion_summary(obj: Any) -> dict[str, Any]:
    from file_handlers.motion.model import Motion, MotionList, MotionPack, MotionTree

    if isinstance(obj, MotionList):
        entries = obj.entries
        return {
            "kind": "MotionList", "name": _clip(obj.name),
            "counts": {
                "entries": len(entries),
                "motions": sum(isinstance(e.item, Motion) for e in entries),
                "trees": sum(isinstance(e.item, MotionTree) for e in entries),
                "other": sum(not isinstance(e.item, (Motion, MotionTree)) for e in entries),
            },
            "first_motions": [_motion_entry_row(e) for e in entries[:_MAX_PREVIEW]],
        }
    if isinstance(obj, MotionTree):
        return {"kind": "MotionTree", "name": _clip(obj.name),
                "counts": {"nodes": len(obj.nodes), "links": len(obj.links), "motions": len(obj.motions)},
                "first_motions": []}
    if isinstance(obj, MotionPack):
        return {"kind": "MotionPack", "counts": {"entries": len(obj.entries)}, "first_motions": [],
                "name": ""}
    return {"kind": "Motion", "name": _clip(obj.name),
            "counts": {"joint_count": _int(obj.joint_count), "channels": len(obj.channels),
                       "properties": len(obj.properties), "sequences": len(obj.sequences)},
            "first_motions": [],
            "motion": {"end_frame": _float(obj.end_frame), "loop_frame": _float(obj.loop_frame),
                       "fps": _int(obj.fps), "has_gpu": obj.gpu is not None}}


def _select_motion_entry(obj: Any, motion: Any, path: str):
    """Return (motion_id, item) by motion id or motion name."""
    from file_handlers.motion.model import Motion, MotionList

    if isinstance(obj, MotionList):
        entries = obj.entries
        if isinstance(motion, int) and not isinstance(motion, bool):
            wanted_id = motion
        elif isinstance(motion, str) and motion.strip().isdigit():
            wanted_id = int(motion.strip())
        else:
            wanted_id = None
        if wanted_id is not None:
            for entry in entries:
                if _int(entry.motion_id, -1) == wanted_id:
                    return _int(entry.motion_id), entry.item, entry
        wanted_name = str(motion).strip()
        for entry in entries:
            if getattr(entry.item, "name", None) == wanted_name:
                return _int(entry.motion_id), entry.item, entry
        raise LookupError(f"motion {motion!r} not found in {os.path.basename(path)}")
    if isinstance(obj, Motion):
        if (isinstance(motion, int) and motion == 0) or str(motion) in ("0", obj.name):
            return 0, obj, None
        raise LookupError(f"motion {motion!r} not found in single-motion file {os.path.basename(path)}")
    raise ValueError("file does not contain motion data that can be selected")


def _motion_detail(motion_id: int, item: Any, entry: Any) -> dict[str, Any]:
    from file_handlers.motion.model import Motion

    if not isinstance(item, Motion):
        return {"id": motion_id, "type": type(item).__name__.lower(),
                "name": _clip(getattr(item, "name", None) or getattr(item, "path", ""))}
    channels = item.channels
    tracks = [t for ch in channels for t in (ch.translation, ch.rotation, ch.scale) if t is not None]
    properties = list(item.properties)
    property_tracks = [p.track for p in properties if getattr(p, "track", None) is not None]
    skeleton = item.skeleton
    joint_names = [j.name for j in skeleton.joints[:_MAX_PREVIEW]] if skeleton is not None else []
    sequences = []
    for seq in item.sequences[:_MAX_PREVIEW]:
        clip = getattr(seq, "clip", None)
        sequences.append({"category": _int(seq.category), "tracks": len(seq.tracks),
                          "clip_tracks": len(getattr(clip, "tracks", ()) or ())})
    gpu = item.gpu
    gpu_info = None
    if gpu is not None:
        gpu_info = {"frame_count": _int(gpu.frame_count), "frame_rate": _float(gpu.frame_rate),
                    "joint_hashes": len(gpu.joint_hashes),
                    "translation_bytes": len(gpu.translation.data), "rotation_bytes": len(gpu.rotation.data)}
    detail: dict[str, Any] = {
        "id": motion_id, "type": "motion", "name": _clip(item.name), "version": _int(item.version),
        "end_frame": _float(item.end_frame), "loop_frame": _float(item.loop_frame),
        "raw_start_frame": _float(item.raw_start_frame), "raw_end_frame": _float(item.raw_end_frame),
        "fps": _int(item.fps), "attributes": _int(item.attributes), "error_flags": _int(item.error_flags),
        "joint_count": _int(item.joint_count),
        "skeleton_joints": len(skeleton.joints) if skeleton is not None else 0,
        "channels": len(channels), "tracks": len(tracks),
        "keyframes": sum(_int(t.key_count) for t in tracks),
        "properties": len(properties), "property_keyframes": sum(_int(t.key_count) for t in property_tracks),
        "sequences": len(item.sequences), "sequence_preview": sequences,
        "has_gpu": gpu is not None, "gpu": gpu_info,
        "sync_blocks": len(item.sync), "raw_sync": len(item.raw_sync),
        "joint_poses": len(item.joint_poses) if item.joint_poses else 0,
        "append_classes": len(item.append.classes) if item.append is not None else 0,
        "jmap_path": _clip(item.jmap_path) if item.jmap_path else None,
        "joint_preview": [_clip(name) for name in joint_names],
    }
    if entry is not None:
        detail.update({"flags": _int(entry.flags), "tag_hash": _int(entry.tag_hash),
                       "physics": _int(entry.physics), "source_bank": _int(entry.source_bank),
                       "source_key": _int(entry.source_key), "overrides": len(entry.overrides)})
    return detail


# --------------------------------------------------------------------------
# rsz helpers


def _rsz_type_name(rsz: Any, registry: Any, instance_id: int | None) -> str:
    if instance_id is None or not (0 <= instance_id < len(rsz.instance_infos)):
        return "<unknown>"
    type_id = _int(getattr(rsz.instance_infos[instance_id], "type_id", 0))
    try:
        info = registry.get_type_info(type_id) if registry is not None and type_id else None
    except Exception:
        info = None
    if isinstance(info, dict) and info.get("name"):
        return str(info["name"])
    return f"<unknown type 0x{type_id:08X}>"


def _rsz_gameobject_preview(rsz: Any, registry: Any, limit: int = _MAX_PREVIEW) -> list[dict[str, Any]]:
    from file_handlers.rsz.utils.rsz_name_helper import RszViewerNameHelper

    helper = RszViewerNameHelper(rsz, registry)
    rows: list[dict[str, Any]] = []
    for index, go in enumerate(rsz.gameobjects[:limit]):
        go_id = _int(getattr(go, "id", index))
        instance_id = None
        if 0 <= go_id < len(rsz.object_table):
            instance_id = _int(rsz.object_table[go_id])
        default_name = f"PrefabObject_{go_id}" if rsz.is_pfb else f"GameObject_{go_id}"
        name = helper.get_gameobject_name(instance_id, default_name) if instance_id is not None else default_name
        row: dict[str, Any] = {
            "index": index, "id": go_id, "parent_id": _int(getattr(go, "parent_id", 0)),
            "component_count": _int(getattr(go, "component_count", 0)),
            "name": _clip(name), "type": _clip(_rsz_type_name(rsz, registry, instance_id)),
        }
        guid = getattr(go, "guid", None)
        if isinstance(guid, (bytes, bytearray)) and len(guid) == 16:
            row["guid"] = str(uuid.UUID(bytes_le=bytes(guid)))
        rows.append(row)
    return rows


def _rsz_counts(rsz: Any) -> dict[str, int]:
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


# --------------------------------------------------------------------------
# format parsers used by probe_file


def _parse_motion_format(path: str, size: int) -> dict[str, Any]:
    obj, file_bytes = _load_motion(path)
    from file_handlers.motion.model import Motion, MotionList, MotionTree

    summary = _motion_summary(obj)
    version = _int(getattr(obj, "version", 0))
    result: dict[str, Any] = {"format": "motlist" if isinstance(obj, MotionList) else
                              "mot" if isinstance(obj, Motion) else
                              "motpack" if not isinstance(obj, MotionTree) else "motion_tree",
                              "version": version, "file_bytes": file_bytes,
                              "counts": summary["counts"], "preview": {"kind": summary["kind"],
                                                                        "name": summary.get("name", "")}}
    if summary.get("first_motions"):
        result["preview"]["first_motions"] = summary["first_motions"]
    if "motion" in summary:
        result["preview"].update(summary["motion"])
    return result


def _parse_motbank(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.motbank.motbank_file import MotbankFile

    data = _read_all(path)
    bank = MotbankFile()
    bank.read(data)
    preview = [{"bank_id": _int(item.bank_id), "bank_type": _int(item.bank_type),
                "path": _clip(item.path)} for item in bank.items[:_MAX_PREVIEW]]
    return {"format": "motbank", "version": _int(bank.version), "file_bytes": len(data),
            "counts": {"motlist_count": _int(bank.motlist_count), "items": len(bank.items)},
            "preview": {"uvar_path": _clip(bank.uvar_path), "jmap_path": _clip(bank.jmap_path),
                        "items": preview}}


def _parse_jcns(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.jcns.decode import read_jcns
    from file_handlers.jcns.model import Record

    data = _read_all(path)
    model = read_jcns(data)
    seen: set[int] = set()
    stack = [model.root]
    records = 0
    kinds: list[str] = []
    while stack and records < 200000:
        record = stack.pop()
        if id(record) in seen:
            continue
        seen.add(id(record))
        records += 1
        if len(kinds) < _MAX_PREVIEW:
            kinds.append(record.kind)
        for value in record.links.values():
            if isinstance(value, list):
                stack.extend(item for item in value if isinstance(item, Record))
    root_values = {str(k): _clip(v) for k, v in list(model.root.values.items())[:10]
                   if isinstance(v, (str, int, float, bool))}
    return {"format": "jcns", "version": _int(model.version), "file_bytes": len(data),
            "counts": {"records": records, "truncated": bool(stack)},
            "preview": {"expression_type": _int(model.expression_type), "root_kind": model.root.kind,
                        "root_values": root_values, "first_record_kinds": kinds}}


def _parse_skeleton(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.skeleton.skeleton_file import read_skeleton

    data = _read_all(path)
    skeleton = read_skeleton(data)
    return {"format": "skeleton", "version": _int(skeleton.version), "file_bytes": len(data),
            "counts": {"joints": len(skeleton.joints), "clashes": 0},
            "preview": {"err_flags": _int(skeleton.err_flags), "master_size": _int(skeleton.master_size),
                        "first_joints": [_clip(j.name) for j in skeleton.joints[:_MAX_PREVIEW]]}}


def _parse_rsz(path: str, size: int) -> dict[str, Any]:
    rsz, registry, file_bytes = _load_rsz(path)
    fmt = "pfb" if rsz.is_pfb else "scn" if rsz.is_scn else "usr"
    version = _resource_version(path, "pfb" if fmt == "pfb" else "scn")
    counts = _rsz_counts(rsz)
    counts["gameobjects"] = len(rsz.gameobjects)
    result: dict[str, Any] = {"format": fmt, "file_bytes": file_bytes, "counts": counts,
                              "preview": {"gameobjects": _rsz_gameobject_preview(rsz, registry)}}
    if version:
        result["version"] = version
    return result


def _parse_rcol(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.rcol.rcol_file import RcolFile

    registry = _get_registry()
    data = _read_all(path)
    version = _resource_version(path, "rcol") or 25
    rcol = RcolFile()
    rcol.type_registry = registry
    rcol.read(data, file_version=version, file_path=path)
    groups = []
    for group in rcol.groups[:_MAX_PREVIEW]:
        info = getattr(group, "info", None)
        groups.append({"name": _clip(getattr(info, "name", "")),
                       "shapes": len(getattr(group, "shapes", ()) or ()),
                       "mirror_shapes": len(getattr(group, "extra_shapes", ()) or ())})
    return {"format": "rcol", "version": version, "file_bytes": len(data),
            "counts": {"groups": len(rcol.groups), "request_sets": len(rcol.request_sets),
                       "resource_infos": len(rcol.resource_infos), "rsz_parsed": rcol.rsz is not None},
            "preview": {"groups": groups}}


def _parse_msg(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.msg.msg_handler import MsgHandler

    data = _read_all(path)
    msg = MsgHandler()
    msg.read(data)
    entries = []
    for entry in msg.entries[:_MAX_PREVIEW]:
        entries.append({"name": _clip(entry.get("name", "")),
                        "content_preview": _clip(_first_text(entry.get("content")))})
    return {"format": "msg", "version": _int(msg.header.get("version", 0)), "file_bytes": len(data),
            "counts": {"entries": len(msg.entries), "languages": len(msg.useLanguages),
                       "user_params": len(msg.userParamTypes)},
            "preview": {"encrypted": bool(msg.is_encrypted), "entries": entries}}


def _parse_soundbank(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.sound.bnk_parser import parse_soundbank
    from file_handlers.sound.pck_codec import parse_pck_layout

    data = _read_all(path)
    parsed = parse_soundbank(data)
    layout = parse_pck_layout(data)
    entries = [{"id": _int(e.entry_id), "offset": _int(e.offset), "length": _int(e.length),
                "language_id": _int(e.language_id), "table_kind": e.table_kind,
                "available": bool(e.available)} for e in parsed.pck_entries[:_MAX_PCK_ENTRIES]]
    layout_info = None
    if layout is not None:
        layout_info = {"version": _int(layout.version), "header_size": _int(layout.header_size),
                       "tables": [{"kind": table.kind, "entries": len(table.entries)} for table in layout.tables]}
    preview_entries = entries[:_MAX_PREVIEW]
    return {"format": "spck" if layout is not None else "bnk",
            "version": _int(parsed.bank_version) if parsed.bank_version is not None else None,
            "file_bytes": len(data),
            "counts": {"tracks": len(parsed.tracks), "events": len(parsed.events),
                       "objects": len(parsed.objects), "actions": len(parsed.actions),
                       "pck_entries": len(parsed.pck_entries),
                       "embedded_banks": len(parsed.embedded_banks),
                       "didx_entries": len(parsed.didx_entries)},
            "preview": {"container_type": parsed.container_type,
                        "bank_id": parsed.bank_id, "language_id": parsed.language_id,
                        "warnings": [_clip(w) for w in parsed.warnings[:_MAX_PREVIEW]],
                        "pck_layout": layout_info, "pck_entries": preview_entries}}


def _parse_mdf(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.mdf.mdf_file import MdfFile

    data = _read_all(path)
    mdf = MdfFile()
    if not mdf.read(data, path):
        raise ValueError("Failed to parse MDF file")
    materials = []
    for mat in mdf.materials[:_MAX_PREVIEW]:
        header = getattr(mat, "header", None)
        materials.append({"name": _clip(getattr(header, "mat_name", "")),
                          "textures": len(getattr(mat, "textures", ()) or ()),
                          "parameters": len(getattr(mat, "parameters", ()) or ())})
    return {"format": "mdf2", "version": _int(mdf.file_version), "file_bytes": len(data),
            "counts": {"materials": len(mdf.materials)},
            "preview": {"layout": mdf.layout, "materials": materials}}


def _parse_tex(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.tex.tex_file import TexFile

    data = _read_all(path)
    tex = TexFile()
    version_hint = _resource_version(path, "tex")
    if not tex.read(data, file_version=version_hint):
        raise ValueError("Failed to parse TEX file")
    header = tex.header
    return {"format": "tex", "version": _int(header.version), "file_bytes": len(data),
            "counts": {"width": _int(header.width), "height": _int(header.height),
                       "format": _int(header.format), "image_count": _int(header.image_count),
                       "mip_count": _int(header.mip_count), "mips": len(tex.mips),
                       "stored_mips": len(tex.stored_mips)},
            "preview": {"depth": _int(header.depth), "layout": _int(tex.layout), "flags": _int(header.flags)}}


def _parse_mesh(path: str, size: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.mesh.mesh_file import MeshFile, MeshLoadMode

    data = _read_all(path)
    file_version = _resource_version(path, "mesh")
    full_error = None
    mesh = MeshFile()
    load_mode = "FULL"
    try:
        mesh.read(data, file_version=file_version, load_mode=MeshLoadMode.FULL)
    except Exception as exc:
        full_error = f"{type(exc).__name__}: {_clip(str(exc))}"
        load_mode = "LIGHT"
        mesh = MeshFile()
        mesh.read(data, file_version=file_version, load_mode=MeshLoadMode.LIGHT)
    preview: dict[str, Any] = {
        "load_mode": load_mode, "mesh_names": [_clip(n) for n in mesh.names[:_MAX_PREVIEW]],
        "material_names": [_clip(n) for n in mesh.material_names[:_MAX_PREVIEW]],
        "blend_shape": mesh.blend_shape_data is not None,
    }
    if full_error is not None:
        preview["full_error"] = full_error
    return {"format": "mesh", "version": file_version, "file_bytes": len(data),
            "counts": {"meshes": len(mesh.meshes), "joint_count": _int(mesh.joint_count),
                       "sections": len(mesh.sections)},
            "preview": preview}


def _parse_wav(path: str, size: int) -> dict[str, Any]:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"input file not found: {path}")
    with wave.open(path, "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.getnframes()
        compression = wav.getcomptype()
    return {"format": "wav", "version": None, "file_bytes": size,
            "counts": {"channels": channels, "sample_width": width, "rate": rate, "frames": frames},
            "preview": {"compression": compression,
                        "duration_seconds": round(frames / rate, 4) if rate else 0.0}}


def _open_pak(path: str):
    _ensure_source()
    from file_handlers.pak.pakfile import PakFile

    if not os.path.isfile(path):
        raise FileNotFoundError(f"input file not found: {path}")
    handle = open(path, "rb")
    try:
        pak = PakFile()
        pak.filepath = path
        pak.read_contents(handle)
    except Exception:
        handle.close()
        raise
    return handle, pak


def _pak_counts(pak: Any) -> dict[str, Any]:
    rows = pak.rows
    stored = 0
    decompressed = 0
    for row in rows:
        compressed = int(row["compressed_size"])
        size = int(row["decompressed_size"])
        stored += compressed if compressed > 0 else size
        decompressed += size
    return {"header": {"major": int(pak.header.major), "minor": int(pak.header.minor),
                       "feature_flags": int(pak.header.feature_flags),
                       "file_count": int(pak.header.file_count), "entry_size": int(pak.header.entry_size)},
            "index_rows": len(pak.names), "has_attr_bit20": bool(pak.has_attr_bit20),
            "chunk_table_entries": len(pak.chunk_table),
            "total_stored_bytes": stored, "total_decompressed_bytes": decompressed}


def _pak_row(pak: Any, index: int) -> dict[str, Any]:
    entry = pak.entry(index)
    return {"index": index, "hash": "%016x" % int(entry.combined_hash), "offset": _int(entry.offset),
            "compressed_size": _int(entry.compressed_size), "decompressed_size": _int(entry.decompressed_size),
            "compression": _int(entry.compression), "encryption": _int(entry.encryption)}


def _parse_pak(path: str, size: int) -> dict[str, Any]:
    handle, pak = _open_pak(path)
    try:
        counts = _pak_counts(pak)
        first = [_pak_row(pak, i) for i in range(min(len(pak.names), _MAX_PREVIEW))]
    finally:
        handle.close()
    version = f"{counts['header']['major']}.{counts['header']['minor']}"
    return {"format": "pak", "version": version, "file_bytes": size, "counts": counts,
            "preview": {"first_entries": first}}


_FORMAT_PARSERS: dict[str, Callable[[str, int], dict[str, Any]]] = {
    "motlist": _parse_motion_format,
    "mot": _parse_motion_format,
    "motpack": _parse_motion_format,
    "motbank": _parse_motbank,
    "jcns": _parse_jcns,
    "skeleton": _parse_skeleton,
    "scn": _parse_rsz,
    "pfb": _parse_rsz,
    "rcol": _parse_rcol,
    "msg": _parse_msg,
    "spck": _parse_soundbank,
    "bnk": _parse_soundbank,
    "mdf2": _parse_mdf,
    "tex": _parse_tex,
    "mesh": _parse_mesh,
    "wav": _parse_wav,
    "pak": _parse_pak,
}

_EXT_FORMATS = (
    ("motlist", "motlist"), ("motbank", "motbank"), ("motpack", "motpack"), ("mot", "mot"),
    ("jcns", "jcns"), ("skeleton", "skeleton"), ("scn", "scn"), ("pfb", "pfb"),
    ("rcol", "rcol"), ("msg", "msg"), ("spck", "spck"), ("sbnk", "bnk"), ("bnk", "bnk"),
    ("mdf2", "mdf2"), ("tex", "tex"), ("mesh", "mesh"), ("wav", "wav"), ("pak", "pak"),
)


def _detect_format(path: str, head: bytes) -> str | None:
    name = os.path.basename(path).lower()
    for ext, fmt in _EXT_FORMATS:
        if f".{ext}." in name or name.endswith("." + ext):
            return fmt
    if head[:4] == b"KPKA":
        return "pak"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if len(head) >= 8 and head[4:8] == b"GMSG":
        return "msg"
    if head[:4] == b"SCN\x00":
        return "scn"
    if head[:4] == b"PFB\x00":
        return "pfb"
    return None


# --------------------------------------------------------------------------
# tool implementations


def _impl_probe_file(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"input file not found: {path}")
    size = os.path.getsize(path)
    with open(path, "rb") as handle:
        head = handle.read(16)
    fmt = _detect_format(path, head)
    if fmt is None:
        raise ValueError(f"unsupported file format: {os.path.basename(path)}")
    body = _FORMAT_PARSERS[fmt](path, size)
    result: dict[str, Any] = {"path": path, "size": size, "format": body.pop("format", fmt)}
    result.update(body)
    return result


def _impl_motion_list(path: str, name_filter: str, limit: int, offset: int) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.motion.model import MotionList

    obj, file_bytes = _load_motion(path)
    if not isinstance(obj, MotionList):
        raise ValueError("file does not contain a MotionList (.motlist)")
    needle = name_filter.casefold()
    matched = []
    for entry in obj.entries:
        item = entry.item
        name = getattr(item, "name", None) or getattr(item, "path", "") or ""
        if needle and needle not in str(name).casefold():
            continue
        matched.append(entry)
    page = matched[offset:offset + limit]
    items = [_motion_entry_row(entry) for entry in page]
    return {"path": path, "file_bytes": file_bytes, "version": _int(obj.version),
            "name": _clip(obj.name), "total_entries": len(obj.entries), "matched": len(matched),
            "offset": offset, "limit": limit, "items": items,
            "has_more": offset + len(items) < len(matched)}


def _impl_motion_info(path: str, motion: Any) -> dict[str, Any]:
    obj, file_bytes = _load_motion(path)
    motion_id, item, entry = _select_motion_entry(obj, motion, path)
    detail = _motion_detail(motion_id, item, entry)
    return {"path": path, "file_bytes": file_bytes, "motion": detail}


def _impl_rsz_summary(path: str) -> dict[str, Any]:
    rsz, registry, file_bytes = _load_rsz(path)
    return {"path": path, "file_bytes": file_bytes,
            "format": "pfb" if rsz.is_pfb else "scn" if rsz.is_scn else "usr",
            "game_version": rsz.game_version,
            "counts": _rsz_counts(rsz),
            "gameobjects": _rsz_gameobject_preview(rsz, registry, _MAX_PREVIEW)}


def _normalize_hex(value: str, name: str, allow_empty: bool = False) -> str:
    token = value.strip().lower()
    if token.startswith("0x"):
        token = token[2:]
    pattern = r"[0-9a-f]{0,16}" if allow_empty else r"[0-9a-f]{1,16}"
    if re.fullmatch(pattern, token) is None:
        raise ValueError(f"argument '{name}' must be " + ("0-16" if allow_empty else "1-16") + " hexadecimal characters")
    return token


def _impl_pak_list(path: str, limit: int, offset: int, prefix: str) -> dict[str, Any]:
    handle, pak = _open_pak(path)
    try:
        counts = _pak_counts(pak)
        rows = pak.rows
        matched = 0
        items: list[dict[str, Any]] = []
        for index in range(len(pak.names)):
            if prefix and not ("%016x" % int(rows["hash"][index])).startswith(prefix):
                continue
            if matched >= offset and len(items) < limit:
                items.append(_pak_row(pak, index))
            matched += 1
    finally:
        handle.close()
    return {"path": path, "size": os.path.getsize(path), "header": counts.pop("header"),
            "counts": counts, "matched": matched, "offset": offset, "limit": limit,
            "items": items, "has_more": offset + len(items) < matched}


def _impl_soundbank_info(path: str) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.sound.bnk_parser import parse_soundbank
    from file_handlers.sound.pck_codec import parse_pck_layout

    data = _read_all(path)
    parsed = parse_soundbank(data)
    layout = parse_pck_layout(data)
    entries = [{"id": _int(e.entry_id), "offset": _int(e.offset), "length": _int(e.length),
                "language_id": _int(e.language_id), "table_kind": e.table_kind,
                "available": bool(e.available), "size": _int(e.length)}
               for e in parsed.pck_entries[:_MAX_PCK_ENTRIES]]
    layout_info = None
    if layout is not None:
        layout_info = {"version": _int(layout.version), "header_size": _int(layout.header_size),
                       "tables": [{"kind": t.kind, "entries": len(t.entries)} for t in layout.tables],
                       "entries": sum(len(t.entries) for t in layout.tables)}
    return {"path": path, "file_bytes": len(data), "container_type": parsed.container_type,
            "bank_version": parsed.bank_version, "bank_id": parsed.bank_id,
            "language_id": parsed.language_id,
            "counts": {"tracks": len(parsed.tracks), "events": len(parsed.events),
                       "objects": len(parsed.objects), "actions": len(parsed.actions),
                       "pck_entries": len(parsed.pck_entries),
                       "embedded_banks": len(parsed.embedded_banks),
                       "didx_entries": len(parsed.didx_entries),
                       "warnings": len(parsed.warnings)},
            "warnings": [_clip(w) for w in parsed.warnings[:_MAX_PREVIEW]],
            "pck_layout": layout_info, "pck_entries_total": len(parsed.pck_entries),
            "pck_entries": entries, "pck_entries_truncated": len(parsed.pck_entries) > _MAX_PCK_ENTRIES}


def _impl_motion_export(path: str, motion: Any, output_path: str) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.motion.encode import write_file
    from file_handlers.motion.decode import read_file
    from file_handlers.motion.model import MotionList

    obj, file_bytes = _load_motion(path)
    if not isinstance(obj, MotionList):
        raise ValueError("file does not contain a MotionList (.motlist) to export from")
    from file_handlers.motion.model import Motion

    motion_id, item, entry = _select_motion_entry(obj, motion, path)
    if not isinstance(item, Motion):
        raise ValueError(f"motion {motion!r} is not an exportable Motion")
    new_list = dataclasses.replace(obj, entries=[entry])
    out = write_file(new_list)
    reloaded = read_file(out)
    verified_entries = len(reloaded.entries) if isinstance(reloaded, MotionList) else -1
    verified_name = reloaded.name if isinstance(reloaded, MotionList) else None
    if verified_entries != 1 or verified_name != obj.name:
        raise ValueError("export verification failed: re-read output does not contain the expected single motion")
    _write_bytes(output_path, out)
    return {"output_path": output_path, "bytes": len(out), "source_size": file_bytes,
            "motion": {"id": motion_id, "name": _clip(item.name), "end_frame": _float(item.end_frame)},
            "verified": {"kind": "MotionList", "entries": verified_entries, "name": _clip(verified_name)}}


def _impl_rsz_search(path: str, query: str, limit: int) -> dict[str, Any]:
    rsz, registry, file_bytes = _load_rsz(path)
    from file_handlers.rsz.rsz_data_types import ArrayData, StructData, LazyRawValues
    from file_handlers.rsz.utils.rsz_name_helper import RszViewerNameHelper

    needle = query.casefold()
    helper = RszViewerNameHelper(rsz, registry)
    go_map: dict[int, dict[str, Any]] = {}
    for index, go in enumerate(rsz.gameobjects):
        go_id = _int(getattr(go, "id", index))
        if not (0 <= go_id < len(rsz.object_table)):
            continue
        root_iid = _int(rsz.object_table[go_id])
        default_name = f"PrefabObject_{go_id}" if rsz.is_pfb else f"GameObject_{go_id}"
        name = helper.get_gameobject_name(root_iid, default_name)
        info = {"index": index, "name": _clip(name)}
        go_map[root_iid] = info
        for offset in range(1, _int(getattr(go, "component_count", 0)) + 1):
            component_object_id = go_id + offset
            if 0 <= component_object_id < len(rsz.object_table):
                go_map.setdefault(_int(rsz.object_table[component_object_id]), info)

    hits: list[dict[str, Any]] = []
    budget = [200000]
    truncated = [False]

    def add_hit(instance_id: int, path_text: str, match: str, value: str) -> None:
        hits.append({"instance_id": instance_id,
                     "instance_type": _clip(_rsz_type_name(rsz, registry, instance_id)),
                     "gameobject": go_map.get(instance_id),
                     "path": _clip(path_text), "match": match, "value": _clip(value)})

    def value_preview(value: Any) -> str:
        raw = getattr(value, "value", value)
        if isinstance(raw, (str, int, float, bool)):
            return str(raw)
        return type(value).__name__

    def walk(instance_id: int, value: Any, path_text: str) -> None:
        if len(hits) >= limit:
            truncated[0] = True
            return
        if budget[0] <= 0:
            truncated[0] = True
            return
        budget[0] -= 1
        if isinstance(value, LazyRawValues):
            return
        if isinstance(value, StructData):
            for element in value.values:
                if len(hits) >= limit or budget[0] <= 0:
                    truncated[0] = True
                    break
                if isinstance(element, dict):
                    for key, item in element.items():
                        new_path = f"{path_text}.{key}" if path_text else str(key)
                        if needle in str(key).casefold():
                            add_hit(instance_id, new_path, "field", f"{key}={value_preview(item)}")
                        walk(instance_id, item, new_path)
                else:
                    walk(instance_id, element, path_text + "[]")
            return
        if isinstance(value, ArrayData):
            for element_index, item in enumerate(value.values):
                if len(hits) >= limit or budget[0] <= 0:
                    truncated[0] = True
                    break
                walk(instance_id, item, f"{path_text}[{element_index}]")
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if len(hits) >= limit or budget[0] <= 0:
                    truncated[0] = True
                    break
                new_path = f"{path_text}.{key}" if path_text else str(key)
                if needle in str(key).casefold():
                    add_hit(instance_id, new_path, "field", f"{key}={value_preview(item)}")
                walk(instance_id, item, new_path)
            return
        raw = getattr(value, "value", None)
        if isinstance(raw, str) and needle in raw.casefold():
            add_hit(instance_id, path_text, "value", raw)

    for instance_id, fields in rsz.parsed_elements.items():
        if not fields or len(hits) >= limit:
            continue
        walk(instance_id, fields, "")
    return {"path": path, "file_bytes": file_bytes, "query": _clip(query), "limit": limit,
            "counts": {"hits": len(hits), "truncated": truncated[0], "budget_remaining": budget[0]},
            "hits": hits}


def _impl_pak_extract(path: str, token: str, output_path: str) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.pak.pakfile import read_entry, stream_reads

    wanted = int(token, 16)
    handle, pak = _open_pak(path)
    try:
        rows = pak.rows
        target = None
        for index in range(len(pak.names)):
            if int(rows["hash"][index]) == wanted:
                target = index
                break
        if target is None:
            raise LookupError(f"pak entry hash not found: {token}")
        entry = pak.entry(target)
        data = read_entry(entry, stream_reads(handle), chunk_table=pak.chunk_table)
    finally:
        handle.close()
    _write_bytes(output_path, data)
    return {"path": path, "hash": "%016x" % wanted, "entry_index": target, "output_path": output_path,
            "bytes": len(data), "expected_decompressed": _int(entry.decompressed_size),
            "compressed_size": _int(entry.compressed_size), "compression": _int(entry.compression),
            "encryption": _int(entry.encryption)}


def _impl_sound_extract_wem(path: str, entry_id: int, output_path: str) -> dict[str, Any]:
    _ensure_source()
    from file_handlers.sound.pck_codec import parse_pck_layout

    data = _read_all(path, limit=200 * 1024 * 1024)
    layout = parse_pck_layout(data)
    if layout is None:
        raise ValueError("file is not an AKPK/SPCK PCK container")
    found = None
    for table in layout.tables:
        for entry in table.entries:
            if _int(entry.entry_id, -1) == entry_id:
                found = entry
                break
        if found is not None:
            break
    if found is None:
        raise LookupError(f"PCK entry id not found: {entry_id}")
    if found.offset < 0 or found.length < 0 or found.offset + found.length > len(data):
        raise ValueError(f"PCK entry {entry_id} payload range is outside the file")
    payload = data[found.offset:found.offset + found.length]
    _write_bytes(output_path, payload)
    return {"path": path, "entry_id": entry_id, "output_path": output_path, "bytes": len(payload),
            "offset": _int(found.offset), "language_id": _int(found.language_id),
            "table_kind": found.table_kind, "magic": payload[:4].decode("latin1")}


# --------------------------------------------------------------------------
# schemas + handlers


_PROBE_FILE_SCHEMA = _schema({"path": _path_prop()}, ("path",))

_MOTION_LIST_SCHEMA = _schema({
    "path": _path_prop("Path to a .motlist file."),
    "name_filter": {"type": "string", "default": "", "maxLength": 200,
                    "description": "Case-insensitive substring filter on the motion name."},
    "limit": _limit_prop(),
    "offset": _offset_prop(),
}, ("path",))

_MOTION_INFO_SCHEMA = _schema({
    "path": _path_prop("Path to a .motlist or .mot file."),
    "motion": {"type": ["string", "integer"],
               "description": "Motion id (integer or digit string) or exact motion name."},
}, ("path", "motion"))

_RSZ_SUMMARY_SCHEMA = _schema({"path": _path_prop("Path to a .scn or .pfb file.")}, ("path",))

_PAK_LIST_SCHEMA = _schema({
    "path": _path_prop("Path to a .pak file."),
    "limit": _limit_prop(),
    "offset": _offset_prop(),
    "hash_prefix": {"type": "string", "default": "", "maxLength": 18,
                    "description": "Optional hexadecimal prefix of the 16-digit combined entry hash."},
}, ("path",))

_SOUNDBANK_SCHEMA = _schema({"path": _path_prop("Path to an .spck or .bnk file.")}, ("path",))

_MOTION_EXPORT_SCHEMA = _schema({
    "path": _path_prop("Path to a .motlist file."),
    "motion": {"type": ["string", "integer"],
               "description": "Motion id (integer or digit string) or exact motion name."},
    "output_path": _output_prop(),
    "allow_overwrite": {"type": "boolean", "default": False,
                        "description": "Allow replacing an existing output file."},
}, ("path", "motion", "output_path"))

_RSZ_SEARCH_SCHEMA = _schema({
    "path": _path_prop("Path to a .scn or .pfb file."),
    "query": {"type": "string", "minLength": 1, "maxLength": 200,
              "description": "Case-insensitive substring searched in field names and string values."},
    "limit": _limit_prop(),
}, ("path", "query"))

_PAK_EXTRACT_SCHEMA = _schema({
    "path": _path_prop("Path to a .pak file."),
    "entry_hash": {"type": "string", "minLength": 1, "maxLength": 18,
                   "description": "64-bit entry hash as 1-16 hexadecimal digits (0x prefix allowed)."},
    "output_path": _output_prop(),
    "allow_overwrite": {"type": "boolean", "default": False,
                        "description": "Allow replacing an existing output file."},
}, ("path", "entry_hash", "output_path"))

_SOUND_EXTRACT_SCHEMA = _schema({
    "path": _path_prop("Path to an .spck file."),
    "entry_id": {"type": "integer", "description": "PCK sound entry id (from soundbank_info)."},
    "output_path": _output_prop(),
    "allow_overwrite": {"type": "boolean", "default": False,
                        "description": "Allow replacing an existing output file."},
}, ("path", "entry_id", "output_path"))


@_strict_kwargs(_PROBE_FILE_SCHEMA)
def _h_probe_file(path: Any = None) -> dict[str, Any]:
    _validate(_PROBE_FILE_SCHEMA, {"path": path})
    return _guard(lambda: _impl_probe_file(path))


@_strict_kwargs(_MOTION_LIST_SCHEMA)
def _h_motion_list(path: Any = None, name_filter: Any = "", limit: Any = _DEFAULT_LIMIT,
                   offset: Any = 0) -> dict[str, Any]:
    _validate(_MOTION_LIST_SCHEMA, {"path": path, "name_filter": name_filter, "limit": limit, "offset": offset})
    return _guard(lambda: _impl_motion_list(path, name_filter, limit, offset))


@_strict_kwargs(_MOTION_INFO_SCHEMA)
def _h_motion_info(path: Any = None, motion: Any = None) -> dict[str, Any]:
    _validate(_MOTION_INFO_SCHEMA, {"path": path, "motion": motion})
    return _guard(lambda: _impl_motion_info(path, motion))


@_strict_kwargs(_RSZ_SUMMARY_SCHEMA)
def _h_rsz_summary(path: Any = None) -> dict[str, Any]:
    _validate(_RSZ_SUMMARY_SCHEMA, {"path": path})
    return _guard(lambda: _impl_rsz_summary(path))


@_strict_kwargs(_PAK_LIST_SCHEMA)
def _h_pak_list(path: Any = None, limit: Any = _DEFAULT_LIMIT, offset: Any = 0,
                hash_prefix: Any = "") -> dict[str, Any]:
    _validate(_PAK_LIST_SCHEMA, {"path": path, "limit": limit, "offset": offset, "hash_prefix": hash_prefix})
    prefix = _normalize_hex(hash_prefix, "hash_prefix", allow_empty=True)
    return _guard(lambda: _impl_pak_list(path, limit, offset, prefix))


@_strict_kwargs(_SOUNDBANK_SCHEMA)
def _h_soundbank_info(path: Any = None) -> dict[str, Any]:
    _validate(_SOUNDBANK_SCHEMA, {"path": path})
    return _guard(lambda: _impl_soundbank_info(path))


@_strict_kwargs(_MOTION_EXPORT_SCHEMA)
def _h_motion_export(path: Any = None, motion: Any = None, output_path: Any = None,
                     allow_overwrite: Any = False) -> dict[str, Any]:
    _validate(_MOTION_EXPORT_SCHEMA, {"path": path, "motion": motion, "output_path": output_path,
                                      "allow_overwrite": allow_overwrite})
    _validate_output_path(output_path, allow_overwrite)
    return _guard(lambda: _impl_motion_export(path, motion, output_path))


@_strict_kwargs(_RSZ_SEARCH_SCHEMA)
def _h_rsz_search(path: Any = None, query: Any = None, limit: Any = _DEFAULT_LIMIT) -> dict[str, Any]:
    _validate(_RSZ_SEARCH_SCHEMA, {"path": path, "query": query, "limit": limit})
    return _guard(lambda: _impl_rsz_search(path, query, limit))


@_strict_kwargs(_PAK_EXTRACT_SCHEMA)
def _h_pak_extract(path: Any = None, entry_hash: Any = None, output_path: Any = None,
                   allow_overwrite: Any = False) -> dict[str, Any]:
    _validate(_PAK_EXTRACT_SCHEMA, {"path": path, "entry_hash": entry_hash, "output_path": output_path,
                                    "allow_overwrite": allow_overwrite})
    _validate_output_path(output_path, allow_overwrite)
    token = _normalize_hex(entry_hash, "entry_hash")
    return _guard(lambda: _impl_pak_extract(path, token, output_path))


@_strict_kwargs(_SOUND_EXTRACT_SCHEMA)
def _h_sound_extract_wem(path: Any = None, entry_id: Any = None, output_path: Any = None,
                         allow_overwrite: Any = False) -> dict[str, Any]:
    _validate(_SOUND_EXTRACT_SCHEMA, {"path": path, "entry_id": entry_id, "output_path": output_path,
                                      "allow_overwrite": allow_overwrite})
    _validate_output_path(output_path, allow_overwrite)
    return _guard(lambda: _impl_sound_extract_wem(path, entry_id, output_path))


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="probe_file",
        description="Detect the RE4 format of a file path and parse it headless, returning version, key counts and a bounded preview.",
        input_schema=_PROBE_FILE_SCHEMA,
        handler=_h_probe_file,
        read_only=True,
    ),
    ToolSpec(
        name="motion_list",
        description="List motions in a .motlist file with id, name, end_frame, fps and joint_count, with substring filtering and paging.",
        input_schema=_MOTION_LIST_SCHEMA,
        handler=_h_motion_list,
        read_only=True,
    ),
    ToolSpec(
        name="motion_info",
        description="Return details of one motion selected by id or name from a .motlist or .mot file.",
        input_schema=_MOTION_INFO_SCHEMA,
        handler=_h_motion_info,
        read_only=True,
    ),
    ToolSpec(
        name="rsz_summary",
        description="Parse a .scn or .pfb file and return table and instance counts plus a bounded preview of gameobject names and types.",
        input_schema=_RSZ_SUMMARY_SCHEMA,
        handler=_h_rsz_summary,
        read_only=True,
    ),
    ToolSpec(
        name="pak_list",
        description="Page through a .pak index, optionally filtered by a hexadecimal hash prefix, without reading entry payloads.",
        input_schema=_PAK_LIST_SCHEMA,
        handler=_h_pak_list,
        read_only=True,
    ),
    ToolSpec(
        name="soundbank_info",
        description="Parse an .spck or .bnk soundbank and return container counts and up to 200 PCK entries with id, offset and length.",
        input_schema=_SOUNDBANK_SCHEMA,
        handler=_h_soundbank_info,
        read_only=True,
    ),
    ToolSpec(
        name="motion_export",
        description="Export one motion from a .motlist to a new absolute .motlist path and verify that it re-reads.",
        input_schema=_MOTION_EXPORT_SCHEMA,
        handler=_h_motion_export,
        read_only=False,
    ),
    ToolSpec(
        name="rsz_search",
        description="Search parsed RSZ instance field names and string values for a case-insensitive query and return bounded matches.",
        input_schema=_RSZ_SEARCH_SCHEMA,
        handler=_h_rsz_search,
        read_only=True,
    ),
    ToolSpec(
        name="pak_extract",
        description="Extract one entry selected by its 64-bit hexadecimal hash from a .pak file to a new absolute output path.",
        input_schema=_PAK_EXTRACT_SCHEMA,
        handler=_h_pak_extract,
        read_only=False,
    ),
    ToolSpec(
        name="sound_extract_wem",
        description="Extract the raw WEM payload of one PCK sound entry id from an .spck file to a new absolute output path.",
        input_schema=_SOUND_EXTRACT_SCHEMA,
        handler=_h_sound_extract_wem,
        read_only=False,
    ),
)
