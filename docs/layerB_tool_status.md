# Layer B tool test availability matrix (55 REasy built-in AI tools)

Command: `cd <reasy-mcp> && PYTHONDONTWRITEBYTECODE=1 python -X utf8 probe/layerB/run_layerB.py` (that test script is not part of this repository)
Host: `reasy_mcp.host.ReasyHost` + `HostConfig.from_env()` (offscreen, QT_QPA_PLATFORM=offscreen, runtime points to tmp/layerB/runtime); the default policy does not allow disk writes.
Result file: `docs/layerB_tool_status.json` (not part of this repository, contains sample paths; array of 55 entries, fields name/category/call/outcome/error_type/error/dialogs/evidence + blocker/writes_disk/with_writes_enabled).

Environment: REasy 0.8.0, Python 3.15.3, scene_workspace=disabled: disabled by host policy; set REASY_MCP_ENABLE_SCENE_WORKSPACE=1 to enable it
tabs_without_viewer count this round: 0; dialogs_intercepted: 0
Sample SHA-256 unchanged before/after (asserted in the script): yes, covering 7 original samples.
Disk-write tests were performed only on copies under tmp/layerB (second process with REASY_MCP_ALLOW_DISK_WRITES=1, only copies/, filops2/, exports/).

outcome definitions: ok = real call succeeded under the default policy; denied = rejected by the host's disk-write policy (confirm callback returns CANCEL, no dialog); needs_prerequisite = the tool correctly reported a missing prerequisite (project/PAK/tab/report/analysis/viewer); failed = other exceptions. dialogs = number of modal dialogs intercepted by the host during this call.

## Summary table (55 rows)

| Tool | Category | Result | Basis |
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
| save_active_file | file | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.; with writes enabled (tmp copy)=ok, writes_disk=True |
| save_all_modified_files | file | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.; with writes enabled (tmp copy)=ok, writes_disk=True |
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
| apply_file_operations | file_management | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.; with writes enabled (tmp copy)=ok, writes_disk=True |
| inspect_msg | msg_read | ok | ok=True keys=files,file_count,read_in_memory,tabs_activated |
| compare_msg_files | msg_read | ok | ok=True keys=identical,difference_count,differences,truncated,left,right,selection_misses,read_in_memory,tabs_activated,files_modified |
| select_msg_entry | msg_read | ok | ok=True keys=entry_index,uuid,name,language_code |
| edit_msg | msg_edit | ok | ok=True keys=status,requested_count,applied_count,changes_planned,changes_applied,results,entry_count,language_count,attribute_count,complete,target s |
| copy_msg_values | msg_edit | ok | ok=True keys=status,cancelled,changes_planned,changes_applied,added_element_count,changes,source_only_value_count,source_only_values,source_only_detai |
| migrate_msg_files | msg_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| update_msg_mod_folder | msg_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| import_msg_json | msg_edit | needs_prerequisite | JSON file does not exist: tmp/layerB/exports/msg_export.json; with writes enabled (tmp copy)=ok |
| export_msg_json | msg_read | denied | Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them.; with writes enabled (tmp copy)=ok, writes_disk=True |
| inspect_rsz | rsz_read | ok | ok=True keys=files,count |
| describe_rsz_types | rsz_read | ok | ok=True keys=types,missing |
| search_rsz | rsz_read | ok | ok=True keys=query,mode,matches,match_count,truncated,arrays_truncated |
| trace_rsz_references | rsz_read | ok | ok=True keys=segment,root_instance_id,direction,depth,visited_instances,edges,edge_count,truncated,external_references,external_references_truncated |
| edit_rsz | rsz_edit | ok | ok=True keys=status,changes_applied,changes,structural,atomic,output_validated,target status=completed |
| migrate_rsz_files | rsz_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| analyze_rsz_mod_folder_update | rsz_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |
| inspect_rsz_mod_folder_analysis | rsz_edit | needs_prerequisite | RSZ update analysis was not found: deadbeef. Analyze the mod folder again. |
| update_rsz_mod_folder | rsz_edit | needs_prerequisite | This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the A |

## I. Usable now (ok under the default policy): 39

`get_reasy_context`, `enable_ai_capability`, `activate_open_tab`, `list_project_files`, `open_project_file`, `open_file`, `list_projects`, `open_project`, `close_active_project`, `inspect_mdf`, `compare_mdf_files`, `copy_mdf_values`, `batch_edit_files`, `select_mdf_material`, `edit_mdf_header`, `add_mdf_material`, `delete_mdf_material`, `edit_mdf_overview`, `edit_mdf_flags`, `upsert_mdf_texture`, `delete_mdf_texture`, `upsert_mdf_parameter`, `delete_mdf_parameter`, `upsert_mdf_gpu_buffer`, `delete_mdf_gpu_buffer`, `upsert_mdf_shader_lod`, `delete_mdf_shader_lod`, `list_folder_entries`, `plan_file_operations`, `inspect_msg`, `compare_msg_files`, `select_msg_entry`, `edit_msg`, `copy_msg_values`, `inspect_rsz`, `describe_rsz_types`, `search_rsz`, `trace_rsz_references`, `edit_rsz`

## II. Requires prerequisites (or a policy switch): 16

- `inspect_file_update_report`: needs_prerequisite — No completed RSZ or MSG file update report is available.
- `list_pak_files`: needs_prerequisite — No REasy project is active.
- `open_pak_file`: needs_prerequisite — No REasy project is active.
- `save_active_file`: denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them. (tested on a tmp copy with writes enabled: ok, writes_disk=True)
- `save_all_modified_files`: denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them. (tested on a tmp copy with writes enabled: ok, writes_disk=True)
- `migrate_mdf_files`: needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `update_mod_folder`: needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `apply_file_operations`: denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them. (tested on a tmp copy with writes enabled: ok, writes_disk=True)
- `migrate_msg_files`: needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `update_msg_mod_folder`: needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `import_msg_json`: needs_prerequisite — JSON file does not exist: tmp/layerB/exports/msg_export.json (tested on a tmp copy with writes enabled: ok, writes_disk=False)
- `export_msg_json`: denied — Disk-writing tools are denied by policy. Set REASY_MCP_ALLOW_DISK_WRITES=1 to allow them. (tested on a tmp copy with writes enabled: ok, writes_disk=True)
- `migrate_rsz_files`: needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `analyze_rsz_mod_folder_update`: needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not
- `inspect_rsz_mod_folder_analysis`: needs_prerequisite — RSZ update analysis was not found: deadbeef. Analyze the mod folder again.
- `update_rsz_mod_folder`: needs_prerequisite — This file update cannot continue. The user must open the relevant game project themselves and load that game's PAK files in the Project Browser; the AI assistant will not

## III. Unavailable in the current environment and why: 0


## Notes
- Call order when prerequisites are involved: open_file(scn/msg/msg2/mdf/mdf2) → activate_open_tab → inspect_* → edit_*; open_project uses tmp/layerB/projects/RE4/LayerBDemo (a copy, not a user project).
- apply_file_operations is denied under the default policy; a second process successfully copied a.txt→b.txt under tmp/layerB/filops2. save_active_file/save_all_modified_files/export_msg_json succeeded on MSG copies under tmp/layerB/copies; import_msg_json successfully imported that exported file.
- Test finding (continuing to edit after save_active_file): after save_active_file succeeds, tab.modified=False but viewer.modified is still True; another edit_msg returns changes_applied=1 without setting tab.modified (FileTab.handle_file_save only clears tab.modified, ui/file_tab.py:497; MsgViewer._set_modified only emits when the value changes, file_handlers/msg/msg_viewer.py:658-661); therefore the immediately following save_all_modified_files reports requested_count=0 and writes nothing (diagnostic test). The save_all_modified_files result in this matrix was measured on an independent copy.
- The 5 excluded REasy tools (always show a modal dialog, not among the 55): show_open_project_dialog, show_create_project_dialog, show_project_settings, export_mod, add_pak_file_to_project.
- Script: probe/layerB/run_layerB.py (not part of this repository); SHA-256 of all original samples is asserted at the end of the script, and a mismatch exits with non-0 status.

## Host fix (2026-12-15, Lead)

The stale dirty-flag problem from "Test finding" above has been fixed in the host layer: after a successful save, the host clears the leftover modified flag on the viewer
(_clear_stale_viewer_flags in host.py); subsequent edits mark the tab modified again, and save_all_modified_files no longer skips.
Regression test: server/tests/run_host_save_checks.py (edit → save → edit again → save all, writing only to tmp copies).
The REasy source was not modified.
