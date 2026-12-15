# REasy file_handlers 无头（offscreen）解析能力实测矩阵

实测环境：CPython 3.15.3，PySide6 6.12.1，numpy 2.5.5，zstandard 0.26.0。全部结论来自对真实 RE4 样本文件的只读运行；未运行 REasy.exe / 游戏，未改动 REasy 源码与游戏文件。

## 环境与复跑

- 解释器：CPython 3.15.3，以 -X utf8 运行。
- 启动方式：sys.path.insert(0, <REasy source root>)，QT_QPA_PLATFORM=offscreen，探针创建 QApplication([])（0.28 s）。
- 无需 QApplication 的额外核验（独立进程、只设 QT_QPA_PLATFORM）：motion(read_file)、scn(RszFile.read)、msg(MsgHandler.read)、spck(parse_soundbank)、jcns(JcnsHandler.read)、skeleton(SkeletonHandler.read)、mesh(MeshHandler.from_bytes) 均成功。解析器源码（motion/rsz/msg/sound/pak/mdf/tex/motbank/jcns/skeleton/rcol/uvs/clip）本身不导入 PySide6。
- 类型注册表：<REasy source root>/resources/data/dumps/rszre4.json（42,304,152 B），RegistryManager.instance().get_registry(path) 加载约 0.63 s。RszFile.read() 默认不校验类型（validate_type_registry=False）。
- 原生模块：源码根只有 fast_pakresolve.cp315-win_amd64.pyd（55,296 B）与 fastmesh.cp315-win_amd64.pyd（74,752 B）；fastwem 缺失（decode_wem 直接 ModuleNotFoundError）；fastjcns 仅被 jcns/evaluate.py 引用，读/写不需要。未安装编译器。
- 复跑：实测探针 probe/headless/probe_capabilities.py 与原始结果 docs/headless_results.json 不在本仓库内（样本路径指向本地 <game root>）；一条命令运行，退出码 0，stdout 为 UTF-8。

## 能力矩阵

| 格式 | 入口 API（file:line） | 离屏导入 | 原生依赖 | 真实文件实测 | 编码往返 | 已知失败 |
|---|---|---|---|---|---|---|
| .motlist.663 | read_file() file_handlers/motion/decode.py:79（→ MotionList）；write_file() motion/encode.py:49 | 可（offscreen+QApplication；无 QApplication 也通过） | 无 | <sample.motlist>：version 663；entries / motions 计数可读；前几个 motion 的 end_frame、fps、joint_count 可读。另一份 motlist 样本只有 1 个 motion，同样可读 | write_file：重读 motions 计数一致（非字节一致）；第二个样本字节一致 | GAC 样本见下表（14/18 失败） |
| .mot.613 | read_mot() motion/decode.py:57；read_file() :79 | 可 | 无 | <sample.mot>：Motion v613；end_frame、loop_frame、fps、joints、channels、properties、sequences、gpu 标志均可读 | write_file 后重读计数一致（非字节一致） | — |
| .scn.20 | RszFile.read() rsz/rsz_file.py:645；RszFile.build() :1764 | 可（无 QApplication 也通过）；需先设 type_registry、game_version='RE4'、filepath | 无 | <sample.scn>：magic SCN\0；gameobjects、folder_infos、resource_infos、prefab_infos、object_table、instance_infos 计数可读；parsed_instances 0（字段按需解析） | build() 后字节一致；重读 gameobjects 计数一致 | — |
| .pfb.17 | 同上 RszFile.read() :645 / build() :1764 | 可 | 无 | <sample.pfb>：magic PFB\0；gameobjects、resource_infos、userdata_infos、rsz_userdata_infos、object_table、instance_infos 计数可读 | build() 后重读 gameobjects 计数一致（非字节一致） | — |
| .msg.22 | MsgHandler.read() msg/msg_handler.py:77；rebuild() :89 | 可（无 QApplication 也通过） | 无 | <sample.msg>：version 22，encrypted=true；entries、languages、userParams 计数可读 | rebuild() 后重读 entries 计数一致（非字节一致，加密池重写） | — |
| .spck.1.x64.en | parse_soundbank() sound/bnk_parser.py:637；parse_pck_layout() sound/pck_codec.py:84 | 可（无 QApplication 也通过） | 纯 Python | <sample.spck>：container_type pck，bank_version 1；tracks、pck_entries、embedded_banks、warnings 计数可读；表 banks / sounds / externals 的条目数可读；sound 条目含 id、offset、length，RIFF 头 | 未测（未做写回） | 内含 wem 解码失败（见下） |
| .wem（spck 内） | decode_wem() sound/wem_decoder.py:17 | import 可（lazy import fastwem 到调用才失败） | 需 fastwem（缺失），本机无 MSVC，无法现编 | spck 内的 RIFF wem 调用即失败 | — | ModuleNotFoundError: No module named 'fastwem' |
| .wav | read_wav() sound/pcm.py:15；write_wav() :21 | 可 | 无 | <sample.wav>：rate、channels、frames 可读 | write_wav 临时文件后 PCM 样本逐字节一致 | — |
| .pak | read_pak_header() pak/pakfile.py:90；PakFile.read_contents() :171（仅索引） | 可 | 索引读取不需要原生；pak/reader.py 的路径解析走 fast_pakresolve（预编译存在，未在本探针调用） | <sample.pak>：v4.0，feature_flags 0；file_count 与索引行数一致（entry size 48），chunk_table 0；stored / decompressed 字节总量可读；条目只有 64-bit 哈希；索引读取 1.04 s，未整读 pak | 未测（无写回） | 条目只有 64-bit 哈希，无名称表；按名过滤/解包未实测 |
| .mdf2.32 | MdfFile.read() mdf/mdf_file.py:539；MdfFile.write() :677 | 可 | 无 | <sample.mdf2>：version 32，layout standard；materials 计数与首个材质名可读 | write() 后重读 materials 计数一致（非字节一致，体积增大） | — |
| .tex.143221013 | TexFile.read() tex/tex_file.py:181；TexHandler.read() tex/tex_handler.py:45；tex_to_dds() :208；rebuild() :62 | 可 | 无 | <sample.tex>：宽高、format、images、mips、stored_mips、layout 均可读；tex_to_dds 输出带 DDS 头 | TexHandler.rebuild() 后字节一致；重读尺寸与 mips 计数一致 | — |
| .mesh.221108797 | MeshHandler.from_bytes() mesh/mesh_handler.py:63；MeshFile.read() mesh/mesh_file.py:4836；rebuild() :107 | 可（无 QApplication 也通过） | import 时 ensure_fastmesh() → 预编译 fastmesh.pyd 加载成功 | <sample.mesh>：FULL 模式可读；meshes、joints、sections、material_names 计数可读 | rebuild() 后重读 meshes 计数一致（非字节一致） | 4 个 mesh 中 3 个 FULL 报 ValueError: Canonical MESH contract: MeshData AABB chunk must be zero；另有样本 LIGHT 可读但 rebuild() 报 CanonicalMeshWriteError: canonical serialization requires FULL mesh data |
| .motbank.3 | MotbankFile.read() motbank/motbank_file.py:62；write() :97 | 可 | 无 | <sample.motbank>：version 3；items 计数与路径可读，含 uvar 路径引用 | write() 后字节一致；重读项数、路径一致 | — |
| .jcns.22 | JcnsHandler.read() jcns/jcns_handler.py:18；JcnsDocument.read() jcns/document.py:37；read_jcns() jcns/decode.py:11；document.write() :40 | 可（无 QApplication 也通过） | 读/写不需要 fastjcns（仅 jcns/evaluate.py 引用） | <sample.jcns>：version 22；expression_type、root 类型、records 计数可读 | write() 后字节一致，重读 OK | — |
| .skeleton.5 | SkeletonHandler.read() skeleton/skeleton_handler.py:20；SkeletonDocument.read() skeleton/document.py:41；read_skeleton() skeleton/skeleton_file.py:70 | 可（无 QApplication 也通过） | 无 | <sample.skeleton>：version 5；joints 计数、err_flags、clashes 可读 | write() 后字节一致，重读 joints 计数一致 | — |
| .rcol.25 | RcolFile.read() rcol/rcol_file.py:43；write() :780（需 type_registry） | 可 | 无 | <sample.rcol>：groups、request_sets 计数可读，内含 RSZ 解析成功 | write() 后重读 groups / request_sets 计数一致（非字节一致） | 4 个样本中 2 个失败，见失败清单（UnicodeDecodeError） |
| .clip.54 | read_timeline() clip/decode.py:40；write_timeline() clip/encode.py:16 | 可 import | 无 | <sample.clip>：解析失败（kind=None 与 ResourceKind.CLIP 均失败；仅此 1 个 clip 样本） | 未测（decode 失败，无法往返） | ClipFormatError: The c16 table overruns the file |
| .uvs | UvsFile.read() uvs/uvs_file.py:63；write() :171；UvsHandler.read() uvs/uvs_handler.py:27 | import 可 | 无 | 未测：在 <game root> 及其 natives/、REtool/、REasy/ 下未找到任何 .uvs.* 样本 | 未测 | 无样本 |
| .uvar | UvarHandler.read() uvar/uvar_handler.py:236；rebuild() :245 | import 可 | 无 | 未测：未找到 .uvar.* 样本 | 未测 | 无样本 |
| .motpack | read_motpack() motion/decode.py:69；read_file() :79 | import 可 | 无 | 未测：未找到 .motpack.* 样本 | 未测 | 无样本 |
| .bnk（独立文件） | parse_soundbank() sound/bnk_parser.py:637 | import 可 | 纯 Python | 未测：无独立 .bnk/.sbnk 样本；同一入口已用 spck 样本跑通 | 未测 | 无样本 |

说明：parsed_instances 为 0 不是失败——REasy 的 RSZ 字段数据在查看器/工具访问实例时按需解析（RszFile.parse_instance_fields），本次只验证文件头/表/对象表/实例表的解析。

## 旧说法复现：GAC 改过的 motlist sequence 格式

旧说法针对一批 GAC 改过的 motlist（按文件名里的系列名识别，此处不列出）。入口 motion.decode.read_file(data)；在 18 个此类样本上实测：4 个可读、14 个失败。

| 结果 | 数量 | entries / motions | 异常类型与消息 |
|---|---|---|---|
| 可读 | 4 | entries / motions 计数可读 | — |
| 失败 | 14 | — | 13 个 MotionFormatError: A sequence's track table does not follow its clip；1 个 ClipFormatError: The nodes table is not where the previous table ends |

结论：旧说法可复现，但不是所有此类文件都失败——4 个可读样本表明需按文件判定。

## 失败项（异常类型 + 原文）

1. clip — file_handlers.clip.errors.ClipFormatError: The c16 table overruns the file（唯一的 .clip.54 样本）。
2. rcol 样本 — UnicodeDecodeError: 'utf-16-le' codec can't decode bytes ...: illegal UTF-16 surrogate（出错位置随文件而定；RszFile.read_headless → parse_instance_fields → rsz_data_types.py:168 parse → read_string_utf16）。
3. 另一 rcol 样本 — 同上。
4. wem（spck 内） — ModuleNotFoundError: No module named 'fastwem'（wem_decoder.py:5 lazy import fastwem）。
5. mesh FULL — 4 个样本中 3 个：ValueError: Canonical MESH contract: MeshData AABB chunk must be zero；LIGHT 可读但 rebuild()：CanonicalMeshWriteError: canonical serialization requires FULL mesh data。
6. GAC motlist — 14 个样本：13 个 MotionFormatError: A sequence's track table does not follow its clip，1 个 ClipFormatError: The nodes table is not where the previous table ends。

## 入口签名（照抄源码）

> 路径相对 <REasy source root>；类方法已标注 @classmethod 的 def 行。

```python
# file_handlers/motion/decode.py
read_mot(data: bytes, base: int = 0, *, standalone: bool = True) -> Motion          # :57
read_motlist(data: bytes) -> MotionList                                            # :63
read_motpack(data: bytes) -> MotionPack                                            # :69
read_file(data: bytes) -> Motion | MotionList | MotionTree | MotionPack            # :79
# file_handlers/motion/encode.py
write_mot(motion: Motion, *, embedded: bool = False, list_owner: bool = False) -> bytes  # :28
write_motlist(motion_list: MotionList) -> bytes                                    # :32
write_motpack(pack: MotionPack) -> bytes                                           # :36
write_file(root: Motion | MotionList | MotionTree | MotionPack) -> bytes           # :49
# file_handlers/clip/decode.py, encode.py
read_timeline(data: bytes, kind: ResourceKind | None = None, start: int = 0, first_unique_id: int = 0) -> Timeline  # decode.py:40
write_timeline(timeline: Timeline) -> bytes                                        # encode.py:16
# file_handlers/rsz/rsz_file.py
class RszFile:
    def read(self, data: bytes, skip_data: bool = False, validate_type_registry: bool = False)   # :645
    def build(self, special_align_enabled=False) -> bytes                                      # :1764
# file_handlers/msg/msg_handler.py
class MsgHandler:
    def read(self, data: bytes)         # :77
    def rebuild(self) -> bytes          # :89
# file_handlers/sound/
parse_soundbank(data: bytes) -> BnkParseResult                        # bnk_parser.py:637
rewrite_soundbank(...)                                                # bnk_parser.py:565（未测）
parse_pck_layout(data: bytes) -> _PckLayout | None                    # pck_codec.py:84
rewrite_pck(data: bytes, replacements: dict[int, bytes], removed=(), languages=None) -> bytes  # pck_codec.py:221（未测）
decode_wem(wem: bytes) -> Pcm                                        # wem_decoder.py:17
read_wav(path) -> Pcm                                                # pcm.py:15
write_wav(audio: Pcm, target) -> None                                # pcm.py:21
# file_handlers/pak/pakfile.py
read_pak_header(f: BinaryIO, label: str, *, supported_only: bool = True) -> PakHeader   # :90
class PakFile:
    def read_contents(self, f: BinaryIO, expected_paths: Optional[dict[int, str]] = None) -> None  # :171
# file_handlers/mdf/mdf_file.py
class MdfFile:
    def read(self, data: bytes, file_path: str = '') -> bool    # :539
    def write(self) -> bytes                                    # :677
# file_handlers/tex/
class TexFile:
    def read(self, data: bytes, file_version: int = 0) -> bool  # tex_file.py:181
class TexHandler:
    def read(self, data: bytes)           # tex_handler.py:45
    def rebuild(self) -> bytes            # tex_handler.py:62
tex_to_dds(tex: TexFile) -> bytes         # tex_handler.py:208
# file_handlers/mesh/
class MeshHandler:
    @classmethod
    def from_bytes(filepath: str, data: bytes, *, app=None, resource_context: ResourceResolutionContext | None = None, game_version: str = '', load_mode: MeshLoadMode | str = MeshLoadMode.FULL) -> 'MeshHandler'  # mesh_handler.py:63
    def read(self, data: bytes)           # mesh_handler.py:302
    def rebuild(self) -> bytes            # mesh_handler.py:107
class MeshFile:
    def read(self, data: bytes, *, file_version: int, load_mode: MeshLoadMode | str = MeshLoadMode.FULL, streaming_data: bytes | None = None, streaming_data_loader: Callable[[], bytes | None] | None = None) -> bool  # mesh_file.py:4836
# file_handlers/motbank/motbank_file.py
class MotbankFile:
    def read(self, data: bytes) -> bool   # :62
    def write(self) -> bytes              # :97
# file_handlers/jcns/
class JcnsHandler:
    def read(self, data: bytes) -> None   # jcns_handler.py:18
class JcnsDocument:
    @classmethod
    def read(data: bytes, parent: QObject | None = None) -> JcnsDocument  # document.py:37
    def write(self) -> bytes              # document.py:40
read_jcns(data: bytes) -> JointConstraints   # decode.py:11
# file_handlers/skeleton/
class SkeletonHandler:
    def read(self, data: bytes) -> None   # skeleton_handler.py:20
class SkeletonDocument:
    @classmethod
    def read(data: bytes, parent: QObject | None = None) -> SkeletonDocument  # document.py:41
    def write(self) -> bytes              # document.py:44
read_skeleton(data: bytes) -> SkeletonFile   # skeleton_file.py:70
# file_handlers/rcol/rcol_file.py
class RcolFile:
    def read(self, data: bytes | bytearray, file_version: int = 0, file_path: str = '') -> bool  # :43
    def write(self, file_version: int = 0) -> bytes                                              # :780
# file_handlers/uvs/ (未测)
class UvsFile:
    def read(self, data: bytes, version: int = 0) -> bool   # uvs_file.py:63
    def write(self) -> bytes                                # uvs_file.py:171
class UvsHandler:
    def read(self, data: bytes)                             # uvs_handler.py:27
# file_handlers/uvar/uvar_handler.py (未测)
class UvarHandler:
    def read(self, data: bytes)     # :236
    def rebuild(self) -> bytes      # :245
```

## 实测命令与关键输出
下面是一次运行的输出节选；与样本文件相关的计数、字节数和条目值已删除。

```
$ cd <reasy-mcp checkout>
$ python -X utf8 probe/headless/probe_capabilities.py > probe/headless/_run.log 2>&1; echo EXIT:$?   # the probe is not part of this repository
EXIT: 0
OK   bootstrap_qt                 0.28s {"app": "QApplication"}
OK   registry_load                0.63s {"loaded": true}
OK   motlist                      0.75s {"kind": "MotionList", "version": 663}
OK   mot                         0.01s {"kind": "Motion", "version": 613}
OK   gac_motlists                 1.69s 4/18 OK; MotionFormatError / ClipFormatError reproduced
OK   scn                          0.06s counts readable; parsed_instances 0
OK   pfb                          0.02s counts readable
OK   msg                          0.46s {"version": 22, "encrypted": true}
OK   spck_soundbank               0.19s {"container_type": "pck"}
OK   wav_pcm                      0.01s PCM header readable
OK   pak_index                    1.04s header and index rows readable
OK   mdf                          0.33s {"version": 32}
OK   tex                          0.14s header readable
OK   mesh                         0.27s FULL mesh readable
OK   mesh_aabb_fail               0.03s FULL ValueError; LIGHT readable
OK   motbank                      0.01s {"version": 3}
OK   jcns                         0.07s {"version": 22}
OK   skeleton                     0.03s {"version": 5}
OK   rcol                         0.04s RSZ parsed
OK   rcol_failures                0.01s 2 samples UnicodeDecodeError (utf-16-le surrogate)
FAIL clip                         0.01s ClipFormatError: The c16 table overruns the file
OK   imports                      0.08s uvs_file / uvar_handler / motion.decode import ok
summary: 23 probes, 1 failed: ['clip']
```

## 写出的文件

- docs/headless_capability_matrix.md（本文件）
- docs/headless_results.json（不在本仓库内；每个样本的原始数字与失败信息，含全部 GAC 样本逐项结果）
- probe/headless/probe_capabilities.py（不在本仓库内；一条命令复跑，退出码 0，UTF-8 输出）
- probe/headless/_run.log（不在本仓库内；本次运行的 stdout 日志，中间产物）

## 未测与原因

- .uvs、.uvar、.motpack、独立 .bnk：在游戏目录、natives/、REtool/、REasy/ 及常见模组目录中均无样本；仅确认对应模块可导入。
- .pak 按名过滤、条目解包、CachedPakReader.get_file()：本次只验证索引读取；pak 内条目名不在 pak 内（仅哈希），未接入名称映射。
- rewrite_soundbank / rewrite_pck：未做 spck 写回；本次只验证解析。
- .clip 写回：decode 失败，无法往返。
- 未验证依赖 fastwem / fastkey / fasttexenc / fastgraph 的路径（本机缺失且无编译器）。
