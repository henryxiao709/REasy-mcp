# reasy-mcp

[English](README.md)

一个让 [REasy](https://github.com/seifhassine/REasy) 不打开窗口就运行、并把它暴露给 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) 等 Harness 的 MCP 服务器。AI 助手可以自己读取、搜索和编辑 RE Engine 文件（`.scn`、`.pfb`、`.msg`、`.motlist`、`.mdf2`、`.spck`、`.pak` 等），不必再让你在 REasy 里点界面。

reasy-mcp 是一个基于 REasy 的独立项目。它不包含 REasy 的代码或二进制文件：运行时导入 REasy 的源码树，并托管 REasy 自己的助手工具。它与 REasy 和 Capcom 没有任何关系。

## 暴露的工具

| 层级 | 数量 | 工具 |
| --- | --- | --- |
| 文件级 | 10 | `probe_file`、`motion_list`、`motion_info`、`rsz_summary`、`rsz_search`、`pak_list`、`pak_extract`、`soundbank_info`、`motion_export`、`sound_extract_wem` |
| REasy 助手工具 | 55 | 运行在离屏 REasy 窗口里的 REasy 自带工具：`open_file`、`inspect_rsz`、`search_rsz`、`inspect_msg`、`inspect_mdf`、`edit_rsz`、`edit_msg` 等 |
| 状态 | 1 | `reasy_status` |

文件级工具直接从磁盘解析文件。有 5 个必然弹出模态框的 REasy 工具没有包含在内。

## 环境要求

- Windows。REasy 的原生模块是 Windows 构建。
- CPython 3.15 或更新版本。REasy 的源码使用 `lazy import` 语句，旧版本无法解析。
- 一份 REasy 源码树的检出。
- 已安装的 REasy，用于 `REasy.exe`。只读取一次，用来提取原生模块。
- `requirements.txt` 里的 Python 包。REasy 自己的 `requirements.txt` 列得更多；这里的工具和测试只需要这些。

## 安装（苦手可以直接叫DSH大肥鱼帮你安装）

1. 安装依赖包：`python -m pip install -r requirements.txt`
2. 提取原生模块：`python setup/extract_native.py --exe <path to REasy.exe>`。模块会放到 `native/`，该目录不受 git 跟踪。源码树只自带其中两个；缺少其余模块时 REasy 无法创建编辑器查看器。
3. 在 `server` 目录里检查宿主：

   ```
   set REASY_MCP_SOURCE=<REasy source root>
   python -m reasy_mcp.server --status
   ```

4. 把服务器注册到你的 MCP 客户端。对于 DeepSeek Harness，把 `config/dsh-reasy-mcp.example.yml` 里的那一行加入 profile composition，并替换其中的占位符。

## 配置

| 变量 | 含义 |
| --- | --- |
| `REASY_MCP_SOURCE` | REasy 源码树。必填。 |
| `REASY_MCP_GAME` | 游戏根目录。用于查找 `REasy/rszre4.json`、`REasy/settings.json` 和 `REasy/projects`。 |
| `REASY_MCP_RSZ_REGISTRY` | RSZ 类型注册表 JSON。默认使用游戏或源码里的那份。 |
| `REASY_MCP_RUNTIME_DIR` | 私有运行时目录。默认为仓库根目录下的 `runtime/`。 |
| `REASY_MCP_NATIVE_DIR` | 存放提取出的原生模块的目录。默认为 `native/`；设为 `off` 则禁用。 |
| `REASY_MCP_ALLOW_DISK_WRITES` | 设为 `1` 时允许写盘工具。默认关闭。 |
| `REASY_MCP_ENABLE_SCENE_WORKSPACE` | 设为 `1` 时让 REasy 的 3D 场景工作区加载。默认关闭；未测试。 |
| `REASY_MCP_SETTINGS`、`REASY_MCP_PROJECTS_DIR`、`REASY_MCP_GAME_VERSION`、`REASY_MCP_GUARD_INTERVAL_MS` | 分别覆盖设置种子、工程目录、游戏版本（默认 `RE4`）和对话框守卫间隔。 |
| `REASY_MCP_REASY_EXE` | `setup/extract_native.py` 默认使用的 `REasy.exe`。 |

## 安全模型

- 除非设置 `REASY_MCP_ALLOW_DISK_WRITES=1`，否则写盘工具一律被拒绝。
- 运行时没有人值守，所以每个模态框都以最保守的答案关闭，并计入工具结果。
- REasy 的设置是运行时目录里的一份私有副本；你的 REasy 配置不会被写入。
- 更新检查已禁用。
- Python 不写字节码，因此 REasy 源码树里不会留下任何文件。

## 测试

```
python -X utf8 server/tests/run_file_tools_checks.py
python -X utf8 server/tests/run_host_save_checks.py
python -X utf8 server/tests/e2e_mcp_client.py
```

`run_file_tools_checks.py` 从 `REASY_MCP_TEST_*` 变量读取样本，某个变量未设置时跳过对应的一组。它在运行时从独立来源推导每一个期望值（直接调用 REasy 自己的解码器、标准库、原始字节，或跨工具不变量）；脚本里不保存任何测得的数值。另外两个需要 `REASY_MCP_TEST_SCN`、`REASY_MCP_TEST_MSG`、`REASY_MCP_TEST_MOTLIST`、原生模块和 `REASY_MCP_SOURCE`。`run_host_save_checks.py` 只写临时副本。

## 已知限制

- 只在 REasy 0.8.0 和 RE4 文件上测试过。
- WEM 解码不可用：已安装的构建里没有 `fastwem`。`sound_extract_wem` 仍会返回原始字节。
- 在测试过的样本上，`.clip` 解析失败。
- 55 个助手工具中有 12 个需要前置条件：已打开带 PAK 文件的工程（`list_pak_files`、`open_pak_file`、migrate 类和 mod 文件夹更新类工具、`inspect_file_update_report`、`inspect_rsz_mod_folder_analysis`），或先导出 JSON（`import_msg_json`）。
- 场景工作区默认关闭，且未测试。

## 仓库结构

- `server/reasy_mcp/` — 服务器（`server.py`）、离屏宿主（`host.py`）和文件级工具（`file_tools.py`）
- `server/tests/` — 上面三套检查
- `setup/extract_native.py` — 原生模块提取
- `docs/` — 针对 REasy 0.8.0 写的 REasy 助手工具层分析与工具可用性实测
- `tools/privacy_scan.py` — 发现仓库里有本机信息或个人信息时以非零退出

## 致谢与许可

reasy-mcp 以 MIT 许可发布（见 `LICENSE`）；`THIRD-PARTY-NOTICES.md` 里有完整声明，包括 REasy 的 MIT 许可全文。

它基于 [REasy](https://github.com/seifhassine/REasy)，后者采用 MIT 许可。`docs/ai_tools_catalog.json` 里的工具描述和参数结构来自 REasy 的助手工具定义。这里使用 "REasy" 这个名字，只是如实说明本项目基于 REasy。

本项目与 Capcom 没有关联，不附带任何游戏文件。

[![](https://img.shields.io/badge/powered_by-dsh-4D6BFE?style=flat-square&logo=deepseek&logoColor=white)](https://github.com/deepseek-ai/deepseek-harness)
