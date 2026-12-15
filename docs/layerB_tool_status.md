# Layer B 工具实测可用性矩阵（55 个 REasy 内置 AI 工具）

命令：`cd <reasy-mcp> && PYTHONDONTWRITEBYTECODE=1 python -X utf8 probe/layerB/run_layerB.py`（该实测脚本不在本仓库内）
宿主：`reasy_mcp.host.ReasyHost` + `HostConfig.from_env()`（离屏，QT_QPA_PLATFORM=offscreen，runtime 指向 tmp/layerB/runtime）；默认策略不允许写盘。
结果文件：`docs/layerB_tool_status.json`（不在本仓库内，含样本路径；数组 55 条，字段 name/category/call/outcome/error_type/error/dialogs/evidence + blocker/writes_disk/with_writes_enabled）。

环境：REasy 0.8.0，Python 3.15.3，scene_workspace=disabled: disabled by host policy; set REASY_MCP_ENABLE_SCENE_WORKSPACE=1 to enable it
本轮 tabs_without_viewer 数量：0；dialogs_intercepted：0
样本 SHA-256 前后一致（脚本内断言）：是，覆盖 7 个原始样本。
写盘实测只在 tmp/layerB 下的副本上进行（第二进程 REASY_MCP_ALLOW_DISK_WRITES=1，仅 copies/、filops2/、exports/）。

outcome 口径：ok=默认策略下真实调用成功；denied=被宿主写盘策略拒绝（confirm 回调返回 CANCEL，无弹窗）；needs_prerequisite=工具正确报缺前置（工程/PAK/标签页/报告/分析/查看器）；failed=其他异常。dialogs=本次调用被宿主拦截的模态框数。

## 汇总表（55 行）

| 工具 | 类别 | 结果 | 依据 |
|---|---|---|---|
| get_reasy_context | context | ok | ok=True keys=active_project,active_game,active_tab_id,active_workspace,standalone_tab_count,open_projects,open_tabs |
| inspect_file_update_report | context | needs_prerequisite | No completed RSZ or MSG file update report is available. |
| enable_ai_capability | context | ok | ok=True keys=enabled,available_next_round |
| activate_open_tab | context | ok | ok=True keys=activated,reused_in_memory,disk_reloaded |
| list_project_files | project | ok | ok=True keys=project,files,count,truncated |
| open_project_file | project | ok | ok=True keys=opened,project_relative_path |
| list_pak_files | pak | needs_prerequisite | No REasy project is active. |
| open_pak_file | pak | needs_prerequisite | No REasy project is active. |
| open_file | file | ok | ok=True keys=opened,opened_tab,reused_open_tab,disk_reloaded |
| list_projects | project | ok | ok=True keys=projects_root,projects,count,truncated |
| open_project | project | ok | ok=True keys=opened,dialog_shown |
| close_active_project | project | ok | ok=True keys=closed |
| save_active_file | file | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.；写入开启(tmp 副本)=ok，写盘=True |
| save_all_modified_files | file | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.；写入开启(tmp 副本)=ok，写盘=True |
| inspect_mdf | mdf_read | ok | ok=True keys=mode,files,count,read_in_memory,tabs_activated |
| compare_mdf_files | mdf_read | ok | ok=True keys=identical,difference_count,differences,truncated,left,right,selection_misses,read_in_memory,tabs_activated,files_modified |
| copy_mdf_values | mdf_edit | ok | ok=True keys=status,source,source_file,destination,destination_file,destination_pak_backed,editable_in_memory,save_requires_copy,destination_version,d |
| migrate_mdf_files | mdf_migrate | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| update_mod_folder | mdf_migrate | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| batch_edit_files | batch | ok | ok=True keys=status,requested_count,successful_count,applied_count,failed_count,complete,results status=completed |
| select_mdf_material | mdf_read | ok | ok=True keys=selected_material,section |
| edit_mdf_header | mdf_edit | ok | ok=True keys=changed,version,target |
| add_mdf_material | mdf_edit | ok | ok=True keys=added_material,index,target |
| delete_mdf_material | mdf_edit | ok | ok=True keys=deleted_material,index,target |
| edit_mdf_overview | mdf_edit | ok | ok=True keys=material,changed,target |
| edit_mdf_flags | mdf_edit | ok | ok=True keys=material,changed,target |
| upsert_mdf_texture | mdf_edit | ok | ok=True keys=material,texture_index,action,target |
| delete_mdf_texture | mdf_edit | ok | ok=True keys=material,texture_index,action,target |
| upsert_mdf_parameter | mdf_edit | ok | ok=True keys=material,parameter_index,action,target |
| delete_mdf_parameter | mdf_edit | ok | ok=True keys=material,parameter_index,action,target |
| upsert_mdf_gpu_buffer | mdf_edit | ok | ok=True keys=material,gpu_buffer_index,action,target |
| delete_mdf_gpu_buffer | mdf_edit | ok | ok=True keys=material,gpu_buffer_index,action,target |
| upsert_mdf_shader_lod | mdf_edit | ok | ok=True keys=material,shader_lod_index,action,target |
| delete_mdf_shader_lod | mdf_edit | ok | ok=True keys=material,shader_lod_index,action,target |
| list_folder_entries | file_management | ok | ok=True keys=root,path,entries,count,truncated |
| plan_file_operations | file_management | ok | ok=True keys=plan_id,root,operation_count,total_size,contains_delete,operations,status,expires_in_seconds,action_mode,confirmation_required,permanent_ |
| apply_file_operations | file_management | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.；写入开启(tmp 副本)=ok，写盘=True |
| inspect_msg | msg_read | ok | ok=True keys=files,file_count,read_in_memory,tabs_activated |
| compare_msg_files | msg_read | ok | ok=True keys=identical,difference_count,differences,truncated,left,right,selection_misses,read_in_memory,tabs_activated,files_modified |
| select_msg_entry | msg_read | ok | ok=True keys=entry_index,uuid,name,language_code |
| edit_msg | msg_edit | ok | ok=True keys=status,requested_count,applied_count,changes_planned,changes_applied,results,entry_count,language_count,attribute_count,complete,target s |
| copy_msg_values | msg_edit | ok | ok=True keys=status,cancelled,changes_planned,changes_applied,added_element_count,changes,source_only_value_count,source_only_values,source_only_detai |
| migrate_msg_files | msg_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| update_msg_mod_folder | msg_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| import_msg_json | msg_edit | needs_prerequisite | JSON file does not exist: tmp/layerB/exports/msg_export.json；写入开启(tmp 副本)=ok |
| export_msg_json | msg_read | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.；写入开启(tmp 副本)=ok，写盘=True |
| inspect_rsz | rsz_read | ok | ok=True keys=files,count |
| describe_rsz_types | rsz_read | ok | ok=True keys=types,missing |
| search_rsz | rsz_read | ok | ok=True keys=query,mode,matches,match_count,truncated,arrays_truncated |
| trace_rsz_references | rsz_read | ok | ok=True keys=segment,root_instance_id,direction,depth,visited_instances,edges,edge_count,truncated,external_references,external_references_truncated |
| edit_rsz | rsz_edit | ok | ok=True keys=status,changes_applied,changes,structural,atomic,output_validated,target status=completed |
| migrate_rsz_files | rsz_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| analyze_rsz_mod_folder_update | rsz_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| inspect_rsz_mod_folder_analysis | rsz_edit | needs_prerequisite | RSZ update analysis was not found: deadbeef. Analyze the mod folder again. |
| update_rsz_mod_folder | rsz_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |

## 一、现在就能用（默认策略下 ok）：39 个

`get_reasy_context`、`enable_ai_capability`、`activate_open_tab`、`list_project_files`、`open_project_file`、`open_file`、`list_projects`、`open_project`、`close_active_project`、`inspect_mdf`、`compare_mdf_files`、`copy_mdf_values`、`batch_edit_files`、`select_mdf_material`、`edit_mdf_header`、`add_mdf_material`、`delete_mdf_material`、`edit_mdf_overview`、`edit_mdf_flags`、`upsert_mdf_texture`、`delete_mdf_texture`、`upsert_mdf_parameter`、`delete_mdf_parameter`、`upsert_mdf_gpu_buffer`、`delete_mdf_gpu_buffer`、`upsert_mdf_shader_lod`、`delete_mdf_shader_lod`、`list_folder_entries`、`plan_file_operations`、`inspect_msg`、`compare_msg_files`、`select_msg_entry`、`edit_msg`、`copy_msg_values`、`inspect_rsz`、`describe_rsz_types`、`search_rsz`、`trace_rsz_references`、`edit_rsz`

## 二、需要前置条件（或策略开关）：16 个

- `inspect_file_update_report`：needs_prerequisite — No completed RSZ or MSG file update report is available.
- `list_pak_files`：needs_prerequisite — No REasy project is active.
- `open_pak_file`：needs_prerequisite — No REasy project is active.
- `save_active_file`：denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.（开启写盘后的 tmp 副本实测：ok，写盘=True）
- `save_all_modified_files`：denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.（开启写盘后的 tmp 副本实测：ok，写盘=True）
- `migrate_mdf_files`：needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `update_mod_folder`：needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `apply_file_operations`：denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.（开启写盘后的 tmp 副本实测：ok，写盘=True）
- `migrate_msg_files`：needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `update_msg_mod_folder`：needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `import_msg_json`：needs_prerequisite — JSON file does not exist: tmp/layerB/exports/msg_export.json（开启写盘后的 tmp 副本实测：ok，写盘=False）
- `export_msg_json`：denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.（开启写盘后的 tmp 副本实测：ok，写盘=True）
- `migrate_rsz_files`：needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `analyze_rsz_mod_folder_update`：needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `inspect_rsz_mod_folder_analysis`：needs_prerequisite — RSZ update analysis was not found: deadbeef. Analyze the mod folder again.
- `update_rsz_mod_folder`：needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not

## 三、当前环境不可用及原因：0 个


## 备注
- 依赖前置的调用顺序：open_file(scn/msg/msg2/mdf/mdf2) → activate_open_tab → inspect_* → edit_*；open_project 使用 tmp/layerB/projects/RE4/LayerBDemo（副本，非用户工程）。
- apply_file_operations 在默认策略下 denied；第二进程在 tmp/layerB/filops2 复制 a.txt→b.txt 实测成功。save_active_file/save_all_modified_files/export_msg_json 在 tmp/layerB/copies 的 MSG 副本上实测成功；import_msg_json 导入该导出文件成功。
- 实测发现（save_active_file 后继续编辑）：save_active_file 成功后 tab.modified=False 但 viewer.modified 仍为 True；再次 edit_msg 返回 changes_applied=1 却不置 tab.modified（FileTab.handle_file_save 只清 tab.modified，ui/file_tab.py:497；MsgViewer._set_modified 仅在值变化时 emit，file_handlers/msg/msg_viewer.py:658-661），因此紧接着的 save_all_modified_files 报 requested_count=0、不写盘（diagnostic 实测）。本矩阵的 save_all_modified_files 结果在独立副本上测得。
- 被排除的 5 个 REasy 工具（必然弹模态框，不在 55 个内）：show_open_project_dialog、show_create_project_dialog、show_project_settings、export_mod、add_pak_file_to_project。
- 脚本：probe/layerB/run_layerB.py（不在本仓库内）；所有原始样本 SHA-256 在脚本末尾断言，不等则以非 0 退出。

## 宿主修复（2026-12-15，Lead）

上面「实测发现」里的陈旧脏标记问题已在宿主层修复：保存成功后，宿主清掉查看器上残留的 modified 标记
（host.py 的 _clear_stale_viewer_flags），之后的编辑会重新把标签页标为已修改，save_all_modified_files 不再跳过。
回归测试：server/tests/run_host_save_checks.py（编辑 → 保存 → 再编辑 → 全部保存，只在 tmp 副本上写盘）。
REasy 源码未改动。
