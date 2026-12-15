"""Offscreen REasy host for the MCP server.

Owns a QApplication, an REasyEditorApp window and REasy's own
ReasyAssistantTools on the Qt main thread. Nothing is shown on screen
(QT_QPA_PLATFORM=offscreen) and no human is present, so:

* every modal dialog is dismissed by a guard timer with the safest answer
  and recorded, never with an approval;
* REasy's confirmation hooks are replaced by a policy callback
  (disk-writing tools need REASY_MCP_ALLOW_DISK_WRITES=1);
* REasy's settings.json is a private copy under the runtime directory, so
  the user's REasy configuration is never written;
* the GitHub update check is disabled;
* REasy's scene workspace is replaced by a no-op controller when its native
  dependency (fastgraph) is unavailable.
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import queue
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

LOG = logging.getLogger("reasy_mcp.host")

_HERE = Path(__file__).resolve().parent
_DEFAULT_RUNTIME = _HERE.parent.parent / "runtime"

# REasy tools that open an application-modal dialog on their default path.
FILE_TOOL_NAMES = frozenset({"list_folder_entries", "plan_file_operations", "apply_file_operations"})
# REasy tools that save editor tabs back to disk.
SAVE_TOOL_NAMES = frozenset({"save_active_file", "save_all_modified_files"})


def _norm(value: str) -> str:
    return str(value or "").strip().replace("\\", "/").rstrip("/").casefold()


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().casefold() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class HostConfig:
    source_root: Path
    runtime_dir: Path
    seed_settings: Path | None
    projects_dir: Path | None
    rsz_registry: Path | None
    game_version: str = "RE4"
    allow_disk_writes: bool = False
    guard_interval_ms: int = 50

    @classmethod
    def from_env(cls) -> "HostConfig":
        source = os.environ.get("REASY_MCP_SOURCE", "").strip()
        if not source:
            raise ValueError("REASY_MCP_SOURCE is not set; it must point to the REasy source tree")
        game = os.environ.get("REASY_MCP_GAME", "").strip()
        game_path = Path(game) if game else None
        registry = os.environ.get("REASY_MCP_RSZ_REGISTRY")
        if registry:
            registry_path: Path | None = Path(registry)
        else:
            installed = game_path / "REasy" / "rszre4.json" if game_path is not None else None
            bundled = Path(source) / "resources" / "data" / "dumps" / "rszre4.json"
            registry_path = installed if installed is not None and installed.is_file() else (bundled if bundled.is_file() else None)
        seed = os.environ.get("REASY_MCP_SETTINGS")
        seed_path = Path(seed) if seed else (game_path / "REasy" / "settings.json" if game_path is not None else None)
        projects = os.environ.get("REASY_MCP_PROJECTS_DIR")
        projects_path = Path(projects) if projects else (game_path / "REasy" / "projects" if game_path is not None else None)
        return cls(
            source_root=Path(source),
            runtime_dir=Path(os.environ.get("REASY_MCP_RUNTIME_DIR") or _DEFAULT_RUNTIME),
            seed_settings=seed_path if seed_path is not None and seed_path.is_file() else None,
            projects_dir=projects_path if projects_path is not None and projects_path.is_dir() else None,
            rsz_registry=registry_path,
            game_version=os.environ.get("REASY_MCP_GAME_VERSION") or "RE4",
            allow_disk_writes=_env_flag("REASY_MCP_ALLOW_DISK_WRITES"),
            guard_interval_ms=int(os.environ.get("REASY_MCP_GUARD_INTERVAL_MS") or 50),
        )


class _NullSceneController:
    """Stand-in for REasy's ScnSceneController when the scene workspace cannot load.

    Every raw editor tab calls into app.scenes on open, reload, save and edit
    (ui/file_tab.py:228,447,504,533,756; file_handlers/rsz/rsz_handler.py:335,452,460).
    The real controller lives in ui/scene/scn_scene_workspace.py, whose import chain
    ends in "import fastgraph" (file_handlers/sdf/graph_snapshot.py:5) - a native
    module that is not shipped in the source tree and cannot be built without MSVC.

    This object keeps the raw editor tabs working and disables only the scene
    workspace: nothing is registered, nothing is routed, and every ignored call is
    recorded so the host can report it. None of REasy's 60 assistant tools uses the
    scene workspace directly.
    """

    def __init__(self, app: Any) -> None:
        self.app = app
        self.document_store = self
        self.calls: list[str] = []

    def _ignore(self, name: str) -> Callable[..., None]:
        def call(*_args: Any, **_kwargs: Any) -> None:
            self.calls.append(name)
            LOG.debug("scene workspace disabled: %s ignored", name)

        return call

    def route_owned_open(self, *_args: Any, **_kwargs: Any) -> bool:
        self.calls.append("route_owned_open")
        return False

    def can_add_source(self, *_args: Any, **_kwargs: Any) -> bool:
        self.calls.append("can_add_source")
        return False

    def tabs(self) -> tuple:
        self.calls.append("tabs")
        return ()

    def __getattr__(self, name: str) -> Callable[..., None]:
        if name.startswith("__"):
            raise AttributeError(name)
        return self._ignore(name)


class ReasyHost:
    def __init__(self, config: HostConfig):
        self._cfg = config
        self._queue: "queue.Queue[tuple[Callable[[], Any], concurrent.futures.Future]]" = queue.Queue()
        self._started = False
        self._app: Any = None
        self._window: Any = None
        self._tools: Any = None
        self._decision: Any = None
        self._qmessagebox: Any = None
        self._dialog_total = 0
        self._call_dialogs: list[dict[str, Any]] | None = None
        self._denied: list[str] = []
        self._request_prompt = ""
        self._reasy_version = ""
        self._scene_fallback: str | None = None
        self._native_dir: Path | None = None
        self._host_dirty: set[str] = set()
        self._stale_cleared_total = 0
        self._call_host_dirty: list[str] | None = None

    # ------------------------------------------------------------------ setup
    def _seed_settings(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        if self._cfg.seed_settings is not None:
            try:
                loaded = json.loads(self._cfg.seed_settings.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError) as exc:
                LOG.warning("could not read seed settings %s: %s", self._cfg.seed_settings, exc)
        registry = str(self._cfg.rsz_registry) if self._cfg.rsz_registry else ""
        data.update(
            {
                "rcol_json_path": registry,
                "game_version": self._cfg.game_version,
                "enum_prompt_checked_json_path": f"{registry}|{self._cfg.game_version}" if registry else "",
                "projects_dir": str(self._cfg.projects_dir) if self._cfg.projects_dir else "",
                # every file plan must pass our policy callback, never REasy's autopilot
                "ai_file_action_mode": "review",
                "ai_file_autopilot_trash": False,
                "show_ai_chat": False,
                "discord_presence": False,
                "workbench": {"restore_session": False},
            }
        )
        return data

    def start(self) -> None:
        if self._started:
            return
        cfg = self._cfg
        if not cfg.source_root.is_dir():
            raise FileNotFoundError(f"REasy source root not found: {cfg.source_root}")
        cfg.runtime_dir.mkdir(parents=True, exist_ok=True)
        os.chdir(cfg.runtime_dir)
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        self._install_native_modules()
        if str(cfg.source_root) not in sys.path:
            sys.path.insert(0, str(cfg.source_root))

        import settings as reasy_settings

        reasy_settings.SETTINGS_FILE = str(cfg.runtime_dir / "settings.json")
        (cfg.runtime_dir / "settings.json").write_text(
            json.dumps(self._seed_settings(), indent=2), encoding="utf-8"
        )

        import app_config
        import ui.update_notification as update_notification

        self._reasy_version = str(getattr(app_config, "CURRENT_VERSION", ""))
        update_notification.UpdateNotificationManager._start_update_check = lambda self: None
        update_notification.UpdateNotificationManager.check_for_updates = lambda self: None

        from PySide6.QtCore import QTimer, Qt
        from PySide6.QtWidgets import QApplication, QMessageBox

        self._qmessagebox = QMessageBox
        if QApplication.instance() is None:
            # Static QFileDialog / QColorDialog calls would open a native Windows
            # dialog on the user's desktop; the Qt widget dialog stays offscreen.
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
        self._app = QApplication.instance() or QApplication([])
        from ui.styles import ReasyStyle

        self._app.setStyle(ReasyStyle())
        from ui.main_window import REasyEditorApp

        self._window = REasyEditorApp()
        self._install_scene_fallback()
        from ui.ai.action_policy import AiChangeDecision
        from ui.ai.tools import ReasyAssistantTools

        self._decision = AiChangeDecision
        self._tools = ReasyAssistantTools(
            self._window,
            confirm_file_copy=self._confirm_file_copy,
            confirm_tool_action=self._confirm_tool_action,
        )
        self._install_execute_wrapper()
        self._guard_timer = QTimer()
        self._guard_timer.setInterval(max(10, cfg.guard_interval_ms))
        self._guard_timer.timeout.connect(self._dismiss_modal)
        self._guard_timer.start()
        self._drain_timer = QTimer()
        self._drain_timer.setInterval(10)
        self._drain_timer.timeout.connect(self._drain)
        self._drain_timer.start()
        self._started = True

    def _install_native_modules(self) -> None:
        """Put the extracted REasy native modules on the import path when they are present.

        The source tree ships only fast_pakresolve and fastmesh; setup/extract_native.py
        copies the rest (fastgraph, ...) out of the installed REasy.exe into
        reasy-mcp/native. Without them REasy cannot create editor viewers.
        """
        raw = os.environ.get("REASY_MCP_NATIVE_DIR")
        if raw is None:
            native: Path | None = _HERE.parent.parent / "native"
        else:
            text = raw.strip()
            native = Path(text) if text and text.casefold() not in {"off", "none", "0", "false"} else None
        if native is None or not native.is_dir():
            self._native_dir = None
            return
        try:
            os.add_dll_directory(str(native))
        except OSError as exc:
            LOG.warning("could not add DLL directory %s: %s", native, exc)
        if str(native) not in sys.path:
            sys.path.insert(0, str(native))
        self._native_dir = native

    def _install_scene_fallback(self) -> None:
        import importlib.util

        # The scene workspace assembles several .scn files into one 3D scene and can
        # take ownership of a document (ui/scene/scn_scene_workspace.py). None of
        # REasy's assistant tools uses it, and offscreen it would add 3D preview
        # widgets and hidden raw tabs. It stays off unless explicitly enabled.
        if not _env_flag("REASY_MCP_ENABLE_SCENE_WORKSPACE"):
            self._scene_fallback = "disabled by host policy; set REASY_MCP_ENABLE_SCENE_WORKSPACE=1 to enable it"
            LOG.info("%s", self._scene_fallback)
            self._window.scenes = _NullSceneController(self._window)
            return
        try:
            available = importlib.util.find_spec("fastgraph") is not None
        except (ImportError, ValueError) as exc:
            LOG.debug("fastgraph probe failed: %s", exc)
            available = False
        if available:
            return
        self._scene_fallback = "fastgraph native module is not available, so REasy's scene workspace is disabled"
        LOG.warning("%s", self._scene_fallback)
        self._window.scenes = _NullSceneController(self._window)

    # ------------------------------------------------------------- Qt thread
    def run(self) -> int:
        return int(self._app.exec())

    def request_stop(self) -> None:
        self._queue.put((self._app.quit, concurrent.futures.Future()))

    def submit(self, fn: Callable[[], Any]) -> concurrent.futures.Future:
        future: concurrent.futures.Future = concurrent.futures.Future()
        self._queue.put((fn, future))
        return future

    def _drain(self) -> None:
        while True:
            try:
                fn, future = self._queue.get_nowait()
            except queue.Empty:
                return
            if future.cancelled():
                continue
            try:
                future.set_result(fn())
            except BaseException as exc:  # noqa: BLE001 - relayed to the waiting caller
                future.set_exception(exc)

    def _tab_by_id(self, tab_id: str) -> Any:
        if not tab_id:
            return None
        for tab in self._window.tabs.values():
            if getattr(tab, "_reasy_ai_tab_id", "") == tab_id:
                return tab
        return None

    def _mark_host_dirty(self, definition: Any, result: Any) -> str | None:
        """Record an in-memory edit that REasy's own dirty flag could not see.

        When a tab has no viewer (viewer creation needs the fastgraph native
        module), REasy's edit tools still change the handler's data, but nothing
        carries that to tab.modified (ui/ai/rsz_tools.py:599-608 ->
        ui/file_tab.py:258,326). save_all_modified_files would then skip the tab
        (ui/project_manager/project_sessions.py:242). The host sets the flag
        itself and reports it, so no edit is silently lost.
        """
        if not definition.mutation or not isinstance(result, dict):
            return None
        target = result.get("target")
        if not isinstance(target, dict):
            return None
        if result.get("status") in {"no_changes", "already_up_to_date"}:
            return None
        if result.get("changes_applied") == 0:
            return None
        tab_id = str(target.get("tab_id") or "")
        tab = self._tab_by_id(tab_id)
        if tab is None or getattr(tab, "viewer", None) is not None:
            return None
        if bool(getattr(tab, "modified", False)):
            return None
        tab.modified = True
        self._host_dirty.add(tab_id)
        LOG.info("tab %s has no viewer; the host set its modified flag", tab_id)
        return tab_id

    def _clear_stale_viewer_flags(self, name: str, result: Any) -> list[str]:
        """Reset a viewer's stale modified flag after REasy saved its tab.

        ui/file_tab.py:497 clears tab.modified on save but leaves viewer.modified
        set. The viewers emit modified_changed only when the value changes
        (file_handlers/msg/msg_viewer.py:658-661; file_handlers/mdf/mdf_viewer.py:112-116),
        so the next edit never reaches the tab and save_all_modified_files skips it
        (ui/project_manager/project_sessions.py:242): the edit is silently lost.

        A tab that is clean while its viewer still reports modified can only come
        from a completed save, so the host finishes that save by clearing the
        viewer's flag. REasy's source is not modified.
        """
        if name not in SAVE_TOOL_NAMES or not isinstance(result, dict):
            return []
        if name == "save_active_file":
            saved = isinstance(result.get("saved"), str) and bool(result["saved"])
        else:
            saved = result.get("success") is True
        if not saved:
            return []
        cleared: list[str] = []
        for tab in self._window.tabs.values():
            if bool(getattr(tab, "modified", False)):
                continue
            viewer = getattr(tab, "viewer", None)
            if viewer is None or getattr(viewer, "modified", False) is not True:
                continue
            try:
                viewer.modified = False
            except Exception as exc:  # noqa: BLE001 - report, never fail a completed save
                LOG.warning("could not clear the stale modified flag of %s: %s", getattr(tab, "filename", ""), exc)
                continue
            cleared.append(str(getattr(tab, "filename", "") or ""))
        if cleared:
            self._stale_cleared_total += len(cleared)
            LOG.info("cleared stale viewer modified flags after save: %s", cleared)
        return cleared

    def _install_execute_wrapper(self) -> None:
        """Send every tools.execute call through dirty tracking, including batch_edit_files' inner ones."""
        tools = self._tools
        original = tools.execute

        def execute(name: str, arguments: dict[str, Any]) -> Any:
            result = original(name, arguments)
            definition = tools.tool_definition(name)
            if definition is not None:
                tab_id = self._mark_host_dirty(definition, result)
                if tab_id is not None and self._call_host_dirty is not None:
                    self._call_host_dirty.append(tab_id)
            return result

        tools.execute = execute

    # ---------------------------------------------------------------- policy
    def _confirm_tool_action(self, name: str, arguments: dict[str, Any]) -> Any:
        if self._cfg.allow_disk_writes:
            LOG.warning("approving disk-writing tool %s (REASY_MCP_ALLOW_DISK_WRITES=1)", name)
            return self._decision.ALLOW_ONCE
        LOG.warning("denying disk-writing tool %s (set REASY_MCP_ALLOW_DISK_WRITES=1 to allow)", name)
        self._denied.append(name)
        return self._decision.CANCEL

    def _confirm_file_copy(self, source: dict[str, Any], destination: dict[str, Any], change_count: int) -> Any:
        # copy_mdf_values / copy_msg_values only change the in-memory editor.
        LOG.info("approving in-memory copy of %s value(s)", change_count)
        return self._decision.ALLOW_ONCE

    def _dismiss_modal(self) -> None:
        widget = self._app.activeModalWidget()
        if widget is None:
            return
        box = self._qmessagebox
        record: dict[str, Any] = {"class": type(widget).__name__, "title": widget.windowTitle()}
        try:
            if isinstance(widget, box):
                record["text"] = str(widget.text())[:300]
                button = None
                for role in (box.StandardButton.No, box.StandardButton.Cancel, box.StandardButton.Ok, box.StandardButton.Yes):
                    button = widget.button(role)
                    if button is not None:
                        break
                if button is None:
                    button = widget.defaultButton()
                if button is not None:
                    record["action"] = "click"
                    record["button"] = button.text()
                    button.click()
                else:
                    record["action"] = "reject"
                    widget.reject()
            else:
                record["action"] = "reject"
                widget.reject()
        except Exception as exc:  # noqa: BLE001 - a stuck dialog must never hang the server
            record["error"] = f"{type(exc).__name__}: {exc}"
            try:
                widget.close()
            except Exception:  # noqa: BLE001
                pass
        self._dialog_total += 1
        if self._call_dialogs is not None:
            self._call_dialogs.append(record)
        LOG.warning("dismissed modal dialog: %s", record)

    # ----------------------------------------------------------------- tools
    def _ensure_file_request(self, name: str, arguments: dict[str, Any]) -> None:
        if name not in FILE_TOOL_NAMES:
            return
        root = str(arguments.get("root") or "").strip()
        if not root or _norm(root) in _norm(self._request_prompt):
            return
        prompt = f"list files in {root}"
        self._tools.begin_request(prompt)
        self._request_prompt = prompt

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Run one REasy assistant tool on the Qt thread and return a JSON-ready payload."""
        definition = self._tools.tool_definition(name)
        if definition is None:
            raise ValueError(f"unknown REasy tool: {name}")
        self._ensure_file_request(name, arguments)
        previous = self._call_dialogs
        previous_dirty = self._call_host_dirty
        self._call_dialogs = []
        self._call_host_dirty = []
        try:
            authorized = self._tools.authorize_tool_json(name, json.dumps(arguments, ensure_ascii=False))
            if not authorized:
                return {
                    "ok": False,
                    "tool": name,
                    "denied": True,
                    "reason": "Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.",
                    "dialogs": list(self._call_dialogs),
                }
            result = self._tools.execute(name, arguments)
            stale_cleared = self._clear_stale_viewer_flags(name, result)
            dialogs = list(self._call_dialogs)
            host_dirty = list(self._call_host_dirty)
        finally:
            self._call_dialogs = previous
            self._call_host_dirty = previous_dirty
        payload: dict[str, Any] = {"ok": True, "tool": name, "result": result, "dialogs": dialogs}
        if stale_cleared:
            payload["stale_viewer_flags_cleared"] = stale_cleared
        if host_dirty:
            payload["dirty_tracking"] = "host"
            payload["host_marked_dirty"] = sorted(set(host_dirty))
            payload["unsaved_changes"] = True
        if definition.unsaved_result:
            payload["unsaved_changes"] = True
        if definition.persistent:
            payload["may_write_disk"] = True
        return payload

    def status(self) -> dict[str, Any]:
        window = self._window
        return {
            "ok": True,
            "reasy_version": self._reasy_version,
            "python": sys.version.split()[0],
            "qt_platform": os.environ.get("QT_QPA_PLATFORM"),
            "source_root": str(self._cfg.source_root),
            "runtime_dir": str(self._cfg.runtime_dir),
            "rsz_registry": str(self._cfg.rsz_registry) if self._cfg.rsz_registry else None,
            "projects_dir": str(self._cfg.projects_dir) if self._cfg.projects_dir else None,
            "policy": {
                "allow_disk_writes": self._cfg.allow_disk_writes,
                "denied_tools": list(self._denied),
            },
            "window": {
                "open_tabs": len(window.tabs),
                "current_project": window.current_project,
                "current_game": window.current_game,
            },
            "capabilities": {
                "enabled": sorted(self._tools.enabled_capabilities),
                "blocked": sorted(self._tools.blocked_capabilities),
            },
            "dialogs_intercepted": self._dialog_total,
            "native_dir": str(self._native_dir) if self._native_dir else None,
            "stale_viewer_flags_cleared": self._stale_cleared_total,
            "scene_workspace": (
                "enabled" if self._scene_fallback is None else f"disabled: {self._scene_fallback}"
            ),
            "scene_calls_ignored": len(getattr(window.scenes, "calls", ())),
            "tabs_without_viewer": [
                str(getattr(tab, "filename", "") or "")
                for tab in window.tabs.values()
                if getattr(tab, "viewer", None) is None
            ],
            "host_dirty_tabs": [
                tab_id
                for tab_id in sorted(self._host_dirty)
                if (tab := self._tab_by_id(tab_id)) is not None and bool(getattr(tab, "modified", False))
            ],
        }
