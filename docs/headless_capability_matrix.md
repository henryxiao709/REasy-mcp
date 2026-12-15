# REasy file_handlers headless (offscreen) parsing capability test matrix

Test environment: CPython 3.15.3, PySide6 6.12.1, numpy 2.5.5, zstandard 0.26.0. All conclusions come from read-only runs on real RE4 sample files; REasy.exe and the game were not launched, and neither the REasy source tree nor the game files were modified.

## Environment and reproduction

- Interpreter: CPython 3.15.3, run with -X utf8.
- Startup: sys.path.insert(0, <REasy source root>), QT_QPA_PLATFORM=offscreen; the probe creates QApplication([]) (0.28 s).
- Additional verification without QApplication (separate process, only QT_QPA_PLATFORM set): motion(read_file), scn(RszFile.read), msg(MsgHandler.read), spck(parse_soundbank), jcns(JcnsHandler.read), skeleton(SkeletonHandler.read), mesh(MeshHandler.from_bytes) all succeeded. The parser sources themselves (motion/rsz/msg/sound/pak/mdf/tex/motbank/jcns/skeleton/rcol/uvs/clip) do not import PySide6.
- Type registry: <REasy source root>/resources/data/dumps/rszre4.json (42,304,152 B); RegistryManager.instance().get_registry(path) loads it in about 0.63 s. RszFile.read() does not validate types by default (validate_type_registry=False).
- Native modules: the source root contains only fast_pakresolve.cp315-win_amd64.pyd (55,296 B) and fastmesh.cp315-win_amd64.pyd (74,752 B); fastwem is missing (decode_wem raises ModuleNotFoundError directly); fastjcns is referenced only by jcns/evaluate.py and is not needed for reading/writing. No compiler was installed.
- Reproduction: the test probe probe/headless/probe_capabilities.py and raw results docs/headless_results.json are not part of this repository (sample paths pointed at the local <game root>); one command runs it with exit code 0 and UTF-8 stdout.

## Capability matrix

| Format | Entry API (file:line) | Offscreen import | Native dependency | Real-file testing | Encode round trip | Known failures |
|---|---|---|---|---|---|---|
| .motlist.663 | read_file() file_handlers/motion/decode.py:79 (→ MotionList); write_file() motion/encode.py:49 | Yes (offscreen+QApplication; also passes without QApplication) | None | <sample.motlist>: version 663; entries / motions counts readable; end_frame, fps and joint_count of the leading motions readable. A second motlist sample has only 1 motion and is likewise readable | write_file: re-read motion counts match (not byte-identical); the second sample is byte-identical | GAC samples in the table below (14/18 failed) |
| .mot.613 | read_mot() motion/decode.py:57; read_file() :79 | Yes | None | <sample.mot>: Motion v613; end_frame, loop_frame, fps, joints, channels, properties, sequences and the gpu flag are all readable | After write_file, re-read counts match (not byte-identical) | — |
| .scn.20 | RszFile.read() rsz/rsz_file.py:645; RszFile.build() :1764 | Yes (also passes without QApplication); requires type_registry, game_version='RE4' and filepath to be set first | None | <sample.scn>: magic SCN\0; gameobjects, folder_infos, resource_infos, prefab_infos, object_table and instance_infos counts readable; parsed_instances 0 (fields parsed on demand) | After build(), byte-identical; re-read gameobjects count matches | — |
| .pfb.17 | Same as above: RszFile.read() :645 / build() :1764 | Yes | None | <sample.pfb>: magic PFB\0; gameobjects, resource_infos, userdata_infos, rsz_userdata_infos, object_table and instance_infos counts readable | After build(), re-read gameobjects count matches (not byte-identical) | — |
| .msg.22 | MsgHandler.read() msg/msg_handler.py:77; rebuild() :89 | Yes (also passes without QApplication) | None | <sample.msg>: version 22, encrypted=true; entries, languages and userParams counts readable | After rebuild(), re-read entries count matches (not byte-identical; encrypted pool rewritten) | — |
| .spck.1.x64.en | parse_soundbank() sound/bnk_parser.py:637; parse_pck_layout() sound/pck_codec.py:84 | Yes (also passes without QApplication) | Pure Python | <sample.spck>: container_type pck, bank_version 1; tracks, pck_entries, embedded_banks and warnings counts readable; entry counts of the banks / sounds / externals tables readable; the sound entry has id, offset and length, with a RIFF header | Not tested (no write-back performed) | Embedded wem decoding failed (see below) |
| .wem (inside spck) | decode_wem() sound/wem_decoder.py:17 | Import works (lazy import fastwem fails only when called) | Requires fastwem (missing); this machine has no MSVC, so it cannot be built here | Calling it on the RIFF wem inside the spck fails immediately | — | ModuleNotFoundError: No module named 'fastwem' |
| .wav | read_wav() sound/pcm.py:15; write_wav() :21 | Yes | None | <sample.wav>: rate, channels and frames readable | After writing a temporary file with write_wav, PCM samples are byte-identical | — |
| .pak | read_pak_header() pak/pakfile.py:90; PakFile.read_contents() :171 (index only) | Yes | Index reading needs no native code; path resolution in pak/reader.py uses fast_pakresolve (prebuilt and present, not called by this probe) | <sample.pak>: v4.0, feature_flags 0; file_count matches index row count (entry size 48), chunk_table 0; stored / decompressed byte totals readable; entries carry only 64-bit hashes; index read in 1.04 s without reading the whole pak | Not tested (no write-back) | Entries carry only 64-bit hashes, with no name table; name filtering / unpacking not tested |
| .mdf2.32 | MdfFile.read() mdf/mdf_file.py:539; MdfFile.write() :677 | Yes | None | <sample.mdf2>: version 32, layout standard; materials count and first material name readable | After write(), re-read materials count matches (not byte-identical; size grows) | — |
| .tex.143221013 | TexFile.read() tex/tex_file.py:181; TexHandler.read() tex/tex_handler.py:45; tex_to_dds() :208; rebuild() :62 | Yes | None | <sample.tex>: width/height, format, images, mips, stored_mips and layout all readable; tex_to_dds output carries a DDS header | After TexHandler.rebuild(), byte-identical; re-read dimensions and mips count match | — |
| .mesh.221108797 | MeshHandler.from_bytes() mesh/mesh_handler.py:63; MeshFile.read() mesh/mesh_file.py:4836; rebuild() :107 | Yes (also passes without QApplication) | ensure_fastmesh() at import → prebuilt fastmesh.pyd loads successfully | <sample.mesh>: readable in FULL mode; meshes, joints, sections and material_names counts readable | After rebuild(), re-read meshes count matches (not byte-identical) | 3 of 4 meshes raise ValueError: Canonical MESH contract: MeshData AABB chunk must be zero in FULL; another sample is readable in LIGHT but rebuild() raises CanonicalMeshWriteError: canonical serialization requires FULL mesh data |
| .motbank.3 | MotbankFile.read() motbank/motbank_file.py:62; write() :97 | Yes | None | <sample.motbank>: version 3; items count and paths readable, including the uvar path reference | After write(), byte-identical; re-read item count and paths match | — |
| .jcns.22 | JcnsHandler.read() jcns/jcns_handler.py:18; JcnsDocument.read() jcns/document.py:37; read_jcns() jcns/decode.py:11; document.write() :40 | Yes (also passes without QApplication) | Reading/writing needs no fastjcns (referenced only by jcns/evaluate.py) | <sample.jcns>: version 22; expression_type, root type and records count readable | After write(), byte-identical; re-read OK | — |
| .skeleton.5 | SkeletonHandler.read() skeleton/skeleton_handler.py:20; SkeletonDocument.read() skeleton/document.py:41; read_skeleton() skeleton/skeleton_file.py:70 | Yes (also passes without QApplication) | None | <sample.skeleton>: version 5; joints count, err_flags and clashes readable | After write(), byte-identical; re-read joints count matches | — |
| .rcol.25 | RcolFile.read() rcol/rcol_file.py:43; write() :780 (needs type_registry) | Yes | None | <sample.rcol>: groups and request_sets counts readable; embedded RSZ parsed successfully | After write(), re-read groups / request_sets counts match (not byte-identical) | 2 of 4 samples failed; see the failure list (UnicodeDecodeError) |
| .clip.54 | read_timeline() clip/decode.py:40; write_timeline() clip/encode.py:16 | Import works | None | <sample.clip>: parsing failed (both kind=None and ResourceKind.CLIP fail; there is only 1 clip sample) | Not tested (decode failed, so no round trip) | ClipFormatError: The c16 table overruns the file |
| .uvs | UvsFile.read() uvs/uvs_file.py:63; write() :171; UvsHandler.read() uvs/uvs_handler.py:27 | Import works | None | Not tested: no .uvs.* sample found under <game root> or its natives/, REtool/, REasy/ | Not tested | No sample |
| .uvar | UvarHandler.read() uvar/uvar_handler.py:236; rebuild() :245 | Import works | None | Not tested: no .uvar.* sample found | Not tested | No sample |
| .motpack | read_motpack() motion/decode.py:69; read_file() :79 | Import works | None | Not tested: no .motpack.* sample found | Not tested | No sample |
| .bnk (standalone file) | parse_soundbank() sound/bnk_parser.py:637 | Import works | Pure Python | Not tested: no standalone .bnk/.sbnk sample; the same entry point is already exercised by the spck sample | Not tested | No sample |

Note: parsed_instances being 0 is not a failure — REasy's RSZ field data is parsed on demand when a viewer/tool accesses an instance (RszFile.parse_instance_fields); this run only verified parsing of the file header/tables, object table and instance table.

## Reproduction of the old claim: GAC-modified motlist sequence formats

The old claim concerns a batch of GAC-modified motlists (identified by the series name in the file name, not listed here). Entry point: motion.decode.read_file(data); tested on 18 such samples: 4 readable, 14 failed.

| Result | Count | entries / motions | Exception type and message |
|---|---|---|---|
| Readable | 4 | entries / motions counts readable | — |
| Failed | 14 | — | 13 × MotionFormatError: A sequence's track table does not follow its clip; 1 × ClipFormatError: The nodes table is not where the previous table ends |

Conclusion: the old claim is reproducible, but not every such file fails — the 4 readable samples show that this must be judged per file.

## Failures (exception type + original text)

1. clip — file_handlers.clip.errors.ClipFormatError: The c16 table overruns the file (the only .clip.54 sample).
2. rcol sample — UnicodeDecodeError: 'utf-16-le' codec can't decode bytes ...: illegal UTF-16 surrogate (the failing position depends on the file; RszFile.read_headless → parse_instance_fields → rsz_data_types.py:168 parse → read_string_utf16).
3. Another rcol sample — same as above.
4. wem (inside spck) — ModuleNotFoundError: No module named 'fastwem' (wem_decoder.py:5 lazy import fastwem).
5. mesh FULL — 3 of 4 samples: ValueError: Canonical MESH contract: MeshData AABB chunk must be zero; readable in LIGHT, but rebuild() raises CanonicalMeshWriteError: canonical serialization requires FULL mesh data.
6. GAC motlist — 14 samples: 13 × MotionFormatError: A sequence's track table does not follow its clip, 1 × ClipFormatError: The nodes table is not where the previous table ends.

## Entry signatures (copied from source)

> Paths are relative to <REasy source root>; for class methods, the def line after @classmethod is cited.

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
rewrite_soundbank(...)                                                # bnk_parser.py:565 (untested)
parse_pck_layout(data: bytes) -> _PckLayout | None                    # pck_codec.py:84
rewrite_pck(data: bytes, replacements: dict[int, bytes], removed=(), languages=None) -> bytes  # pck_codec.py:221 (untested)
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
# file_handlers/uvs/ (untested)
class UvsFile:
    def read(self, data: bytes, version: int = 0) -> bool   # uvs_file.py:63
    def write(self) -> bytes                                # uvs_file.py:171
class UvsHandler:
    def read(self, data: bytes)                             # uvs_handler.py:27
# file_handlers/uvar/uvar_handler.py (untested)
class UvarHandler:
    def read(self, data: bytes)     # :236
    def rebuild(self) -> bytes      # :245
```

## Test command and key output
Below is an excerpt of one run's output; file-specific counts, byte sizes and entry values have been removed.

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

## Files written

- docs/headless_capability_matrix.md (this file)
- docs/headless_results.json (not part of this repository; raw numbers and failure details for every sample, including per-item results for all GAC samples)
- probe/headless/probe_capabilities.py (not part of this repository; reruns with one command, exit code 0, UTF-8 output)
- probe/headless/_run.log (not part of this repository; stdout log of this run, an intermediate artifact)

## Untested items and reasons

- .uvs, .uvar, .motpack, standalone .bnk: no samples in the game directory, natives/, REtool/, REasy/ or common mod directories; only confirmed that the corresponding modules import.
- .pak name filtering, entry unpacking, CachedPakReader.get_file(): this run only verified index reading; pak entries have no names inside the pak (hashes only), and no name mapping was wired in.
- rewrite_soundbank / rewrite_pck: no spck write-back was done; this run only verified parsing.
- .clip write-back: decode failed, so no round trip.
- Paths that depend on fastwem / fastkey / fasttexenc / fastgraph were not verified (missing on this machine and there is no compiler).
