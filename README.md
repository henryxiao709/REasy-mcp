# reasy-mcp

An MCP server that runs [REasy](https://github.com/seifhassine/REasy) without its window and exposes it to MCP clients such as [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness). An AI assistant can then read, search and edit RE Engine files (`.scn`, `.pfb`, `.msg`, `.motlist`, `.mdf2`, `.spck`, `.pak`, …) by itself, instead of asking you to click through REasy.

中文简介：reasy-mcp 让 REasy 离屏运行，通过 MCP 暴露 66 个工具（10 个文件级、55 个 REasy 内置、1 个状态）。AI 可以自己读、搜、改 RE Engine 文件；默认不写盘。

reasy-mcp is an independent project based on REasy. It contains no REasy code or binaries: it imports REasy's source tree at run time and hosts REasy's own assistant tools. It is not affiliated with or endorsed by REasy or Capcom.

## What it exposes

| Layer | Count | Tools |
| --- | --- | --- |
| File-level | 10 | `probe_file`, `motion_list`, `motion_info`, `rsz_summary`, `rsz_search`, `pak_list`, `pak_extract`, `soundbank_info`, `motion_export`, `sound_extract_wem` |
| REasy assistant tools | 55 | REasy's own tools inside an offscreen REasy window: `open_file`, `inspect_rsz`, `search_rsz`, `inspect_msg`, `inspect_mdf`, `edit_rsz`, `edit_msg`, … |
| Status | 1 | `reasy_status` |

The file-level tools parse files straight from disk. Five REasy tools that always open a modal dialog are left out.

## Requirements

- Windows. REasy's native modules are Windows builds.
- CPython 3.15 or newer. REasy's source uses `lazy import` statements, which older versions cannot parse.
- A checkout of the REasy source tree.
- An installed REasy, for `REasy.exe`. It is read once to extract native modules.
- The Python packages in `requirements.txt`. REasy's own `requirements.txt` lists more; only these were needed for the tools and tests here.

## Setup

1. Install the packages: `python -m pip install -r requirements.txt`
2. Extract the native modules: `python setup/extract_native.py --exe <path to REasy.exe>`. They go to `native/`, which git does not track. The source tree ships only two of them; without the rest REasy cannot create editor viewers.
3. Check the host from the `server` directory:

   ```
   set REASY_MCP_SOURCE=<REasy source root>
   python -m reasy_mcp.server --status
   ```

4. Register the server with your MCP client. For DeepSeek Harness, add the row in `config/dsh-reasy-mcp.example.yml` to the profile composition and replace the placeholders.

## Configuration

| Variable | Meaning |
| --- | --- |
| `REASY_MCP_SOURCE` | REasy source tree. Required. |
| `REASY_MCP_GAME` | Game root. Used to find `REasy/rszre4.json`, `REasy/settings.json` and `REasy/projects`. |
| `REASY_MCP_RSZ_REGISTRY` | RSZ type registry JSON. Defaults to the game or source copy. |
| `REASY_MCP_RUNTIME_DIR` | Private runtime directory. Defaults to `runtime/` in the repository root. |
| `REASY_MCP_NATIVE_DIR` | Directory with the extracted native modules. Defaults to `native/`; `off` disables them. |
| `REASY_MCP_ALLOW_DISK_WRITES` | `1` allows the disk-writing tools. Off by default. |
| `REASY_MCP_ENABLE_SCENE_WORKSPACE` | `1` lets REasy's 3D scene workspace load. Off by default; untested. |
| `REASY_MCP_SETTINGS`, `REASY_MCP_PROJECTS_DIR`, `REASY_MCP_GAME_VERSION`, `REASY_MCP_GUARD_INTERVAL_MS` | Overrides for the settings seed, the projects directory, the game version (default `RE4`) and the dialog guard interval. |
| `REASY_MCP_REASY_EXE` | Default `REasy.exe` for `setup/extract_native.py`. |

## Safety model

- Disk-writing tools are denied unless `REASY_MCP_ALLOW_DISK_WRITES=1`.
- No human is present, so every modal dialog is dismissed with the safest answer and counted in the tool result.
- REasy's settings are a private copy in the runtime directory; your REasy configuration is never written.
- The update check is disabled.
- Python does not write bytecode, so nothing lands in the REasy source tree.

## Tests

```
python -X utf8 server/tests/run_file_tools_checks.py
python -X utf8 server/tests/run_host_save_checks.py
python -X utf8 server/tests/e2e_mcp_client.py
```

`run_file_tools_checks.py` reads its samples from `REASY_MCP_TEST_*` variables and skips a group when its variable is unset. It derives every expected value at run time from an independent source (REasy's own decoders called directly, the standard library, raw bytes, or cross-tool invariants); no measured value is stored in the script. The other two need `REASY_MCP_TEST_SCN`, `REASY_MCP_TEST_MSG`, `REASY_MCP_TEST_MOTLIST`, the native modules and `REASY_MCP_SOURCE`. `run_host_save_checks.py` writes only to temporary copies.

## Known limits

- Tested with REasy 0.8.0 and RE4 files only.
- WEM decoding is unavailable: `fastwem` is not in the installed build. `sound_extract_wem` still returns the raw bytes.
- `.clip` failed to parse on the samples tested.
- 12 of the 55 assistant tools need a prerequisite: an open project with PAK files (`list_pak_files`, `open_pak_file`, the migrate and mod-folder update tools, `inspect_file_update_report`, `inspect_rsz_mod_folder_analysis`) or a JSON exported first (`import_msg_json`).
- The scene workspace is off by default and has not been tested.

## Repository layout

- `server/reasy_mcp/` — the server (`server.py`), the offscreen host (`host.py`) and the file-level tools (`file_tools.py`)
- `server/tests/` — the three checks above
- `setup/extract_native.py` — native module extraction
- `docs/` — analysis of REasy's assistant tool layer and measured tool availability, written against REasy 0.8.0
- `tools/privacy_scan.py` — fails when the tree contains machine-local or personal data

## Credits and license

reasy-mcp is released under the MIT License (see `LICENSE`); `THIRD-PARTY-NOTICES.md` carries the full notice, including REasy's MIT license text.

It is based on [REasy](https://github.com/seifhassine/REasy) by Battlezone, which is MIT licensed. The tool descriptions and parameter schemas in `docs/ai_tools_catalog.json` come from REasy's assistant tool definitions. "REasy" is used here only to say, factually, that this project is based on it.

This project is not affiliated with Capcom. It ships no game files.

[![](https://img.shields.io/badge/powered_by-dsh-4D6BFE?style=flat-square&logo=deepseek&logoColor=white)](https://github.com/deepseek-ai/deepseek-harness)
