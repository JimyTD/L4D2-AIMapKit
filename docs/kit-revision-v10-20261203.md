# Kit 修订 v10 交付对照：压缩平移 `shift_m` 在核验中计入（2026-12-03）

**工作区**：`C:/Users/jimygong/Documents/Codex/2026-12-03/kit-v10-shift/work/L4D2-AIMapKit`
**分支**：`codex/kit-v10-shift`（本地，未合入、未推送）
**基线**：Kit `main` `3785ae4`
**规格**：`KIT-REVISION-PROPOSAL-20261203-v10.md`，关联项目提交 `6bf8f8e`。SHA256 `5944CFEF13FE0DB35887A7C758FE4293892A81081DBE811A19821654322C2E11`：按提交 blob（`git cat-file -p 6bf8f8e:<路径>` 原样字节）核对，工作区文件的 SHA256 也相同。
**范围追加（总控确认）**：开工后发现 `area.py` 的“衔接门点和结构体文件的门一致”也未计入平移，已回报。总控③确认这一处属于规格第 2 条“所有把结构体文件坐标当整关世界坐标使用之处”，根因相同，不算新规则，按下述口径纳入。L04 验收预期同时改为“Kit 造成的失败消失；项目数据问题逐项列明归属”。

## 规格条目对照

### 1. 唯一口径：整关世界位置 = 结构体文件内世界坐标 + `shift_m`；缺省 `[0, 0]`

- `scripts/kitlib/structure.py:153` `layout_shift(entry)`：取 layout 条目的 `shift_m`，缺省或 `null` 时为 `(0, 0)`。
- `scripts/kitlib/structure.py:159` `level_frame(spec, name=None, shift=(0, 0))`：主 `frame` 或子 `frames[name]` 的原点加平移，转角不变。
- 所有改动处都只调用这两个函数，平移逻辑没有复制。

### 2. 核验、整关页统一计入（含主 `frame` 与子 `frames`）

| 位置 | 改前 | 改后 |
|---|---|---|
| `layout.py` `check()` 结构体轮廓（不重叠、整片在地图范围内） | `bmap[outline].geom` 原位 | 有平移时 `translate(geom, *shift)` |
| `layout.py` `entrance_points()`（门外地面 + 台阶 = 1F、台阶高、`layout.build.json` 的 `entrances`） | `frame.origin` | `level_frame(b, shift=…)` |
| `spec.py` `door_world()`（出入口外面有开放区接着、衔接、连通图） | 主/子 frame 原位 | `level_frame(spec, door.frame, shift)` |
| `spec.py` 补给：空间多边形、`item_spawn` 落点、大事件触发点 | 主/子 frame 原位 | `level_frame(…, shifts[pid])` |
| `spec.py` 补给：安全屋所在结构体时的 `room` 点 | 规划坐标原位 | 加上该结构体的平移，和平移后的空间多边形同口径 |
| `page.py` 整关页轮廓、室内路线、物件 | 原位 | 轮廓平移，路线和物件用 `level_frame` |
| `area.py` 衔接门点一致（总控确认纳入） | 主/子 frame 原位，手写旋转 | `level_frame(bsrc, door.frame, structure_shift(level, file))` |

`area.py` 的口径（`scripts/kitlib/area.py:36` `structure_shift`）：读该开放区所在关目录的 `layout.json`，按 `file` 找对应结构体的 `shift_m`；没有 layout 或 layout 里没有这个结构体时按 `[0, 0]`，行为与改前相同。同一结构体被多关引用、平移不同时，各关按自己的 layout 计。

导出口径不变：`layout.py` `export()` 一行未改，仍是 `frame.origin + shift_m - origin_m`。

### 3. 单个结构体核验不受影响

`kit detail structure`（`structure.py` 的 `check`、`run`）未改，仍在结构体文件坐标里做。

### 4. 格式文档

`references/format/level.md:29` 补一句：`shift_m` 缺省 `[0, 0]`；核验、整关页与导出都按平移后的位置，单个结构体自己的核验仍在结构体文件坐标里做。字段含义不变。

## 正/坏样本（`scripts/kitlib/v10_shift_tests.py`，已接入 `kit selftest`）

样本基于自带 selftest 样例的临时副本：A 楼 `shift_m: [0, -8]`，`compression.used: true`；院子范围南扩到 y = -2，在 (0,-2)–(0,0) 加一段栅栏；衔接 `Lout` 写平移后的门点 `[0.12, 0]`；主路线起点改为 `[-0.6, 0]`。

| 用例 | 结果 |
|---|---|
| 正：`kit detail area` / `layout` / `spec` / `page` 全过 | OK |
| 正：`origin_hammer` = `[-905.5, -826.8, 17.7]`，即 `(0+0-23, 0-8-13, 0.45)/0.0254` | OK |
| 正：`layout.build.json` 出入口在平移后的 (0, 0)，门外地面取自 `yard/G1` | OK |
| 正：`spec` 的“出入口 A/d_out 外面有开放区接着”按平移后门点找到 yard | OK |
| 正：整关页 A 楼轮廓 y 范围为 [-8, 4]（原为 [0, 12]） | OK |
| 坏：开放区门点按平移前写 `[0.12, 8]` → `FAIL [衔接] Lout 门点和结构体文件的门 d_out 一致 \| 8.00 m` | 报出 |
| 坏：开放区留在平移前位置、不写衔接 → `FAIL [衔接] 出入口 A/d_out 外面有开放区接着` | 报出 |
| 坏：平移量加大到 `[0, -400]` → `FAIL [总图] 整片在地图范围内（±15360 单位） \| 最远 16260 单位` | 报出 |
| 对照：不平移时同一份没写衔接的开放区仍接得到门，说明第二个坏样本只因平移失败 | OK |
| 对照：layout 显式写 `shift_m: [0, 0]` 时开放区核验与缺省相同 | OK |

同一正样本用基线 Kit `3785ae4` 跑：`kit detail area` 报门点偏差 8.00 m，`kit spec` 因此报“yard 自己的核验全部通过”失败。修改前的问题可以复现。

## 逐字节对照

驱动脚本放在工作区外的临时目录，基线 Kit（`D:/Fun/L4D2-AIMapKit` `3785ae4`）和修改后 Kit 各在一份样例副本上跑两遍 plan build → plan verify → structure → area → layout → estimate → spec → page，固定 `PYTHONHASHSEED=0`：

- 缺省样例（无 `shift_m`）：33 个文件，只有 `handoff.json` 的 `generated` 时间戳不同，其余逐字节相同，包括所有 check、build 和 page 输出。不固定 hash seed 时，基线自己两次运行的 `yard.build.json` 分级计数键顺序也会变，这是既有现象，与本修订无关。
- 带平移正样本：两版 `layout.build.json` 的 `instances`（含 `origin_hammer`）逐字节相同；不同的只有 `entrances` 的门点和门外地面来源、各 check 结果，以及据此生成的 spec 和页面，这正是本修订要改的。

## 关联项目只读核对

在工作区外的项目临时副本（不含 `.git`、`.venv`、`build` 等）里分别用基线 Kit 和修改后 Kit 跑，没有写关联项目。核对后 `design/detail/L03`、`L04` 的文件最后修改时间都早于本会话开工时间。

| 关 | 命令 | 基线 | 修改后 |
|---|---|---|---|
| L03 | 各开放区 `kit detail area` | 全过 | 全过（7 个） |
| L03 | `kit detail layout` | 58/58 | 58/58（范围项明细 14342 → 14320 单位） |
| L03 | `kit spec 3` | 121/121 | 121/121；`spec.json` 按 JSON 内容比较相同（逐字节差异只在开放区分级计数的键顺序，随 Python hash 随机化变化，是既有现象），`layout.build.json` 逐字节相同 |
| L04 | 各开放区 `kit detail area` | 全过 | 全过（5 个） |
| L04 | `kit detail layout` | 51/52（`整片在地图范围内` 最远 20144 单位） | 52/52；`instances` 不变，只有 `entrances` 换成平移后的坐标，`d_r3` 门外地面取自 `a-lawn/g_lawn_grass` |
| L04 | `kit spec 4` | 88/101 | 90/101 |

L04 消失的 Kit 造成的失败：`[总图] 整片在地图范围内`、`[单个文件] 总图核验全部通过`、`[衔接] 出入口 liren/d_r3 外面有开放区接着`。

L04 剩余 11 项，属于项目数据，归 L04 设计线处理：

| # | 失败项 | 归属与原因 |
|---|---|---|
| 1 | `[衔接] a-lawn 的 lnk_r3 已有结构体文件` | 项目数据：`lnk_r3` 仍是 `pending` |
| 2 | `[衔接] 出入口 liren/d_n 外面有开放区接着` | 项目数据：平移后门在 (41.71, -58.13)，离最近开放区 a-lawn 约 86 m；平移前同样无人接 |
| 3 | `[衔接] 出入口 liren/d_se 外面有开放区接着` | 项目数据：平移后门在 (145.53, -156.0)，离 a-lawn 约 160 m；平移前同样无人接 |
| 4 | `[连通] 从 R3（liren）经开放区和穿楼能到 R4（e-waterfront）` | 由第 1 项连带 |
| 5 | `[连通] library 和起点连在一起` | 由第 1 项连带 |
| 6 | `[连通] museum 和起点连在一起` | 由第 1 项连带 |
| 7 | `[连通] a-lawn 和起点连在一起` | 由第 1 项连带 |
| 8 | `[连通] b-east-steps 和起点连在一起` | 由第 1 项连带 |
| 9 | `[连通] c-west-bridges 和起点连在一起` | 由第 1 项连带 |
| 10 | `[连通] d-lake-bridges 和起点连在一起` | 由第 1 项连带 |
| 11 | `[连通] e-waterfront 和起点连在一起` | 由第 1 项连带 |

佐证：在另一份副本里把 `lnk_r3` 按平移后门点 `[-14.75, -132.34]` 接到 `liren.json` 的 `d_r3`，修改后 Kit 的结果是 `a-lawn` 208/208、layout 52/52、`kit spec 4` 99/101，只剩第 2、3 项。基线 Kit 下同样的数据报门点偏差 142.22 m。

## 测试命令与真实结果

- 设 `PYTHONIOENCODING=utf-8`，用关联项目的 python 跑 `scripts\kit.py --project <关联项目> selftest`：退出码 0，210 行 `OK`，0 行 `FAIL`/`MISS`，最后一行 `selftest: 全部通过`。本机找到了游戏目录，类名用例照常运行。
- `scripts/check_clean.py`：`clean: 21 keywords + model names, 150 files`，退出码 0。被忽略的 `scripts/forbidden.local.txt` 从主工作区原样复制，未提交。
- `git diff --check`：无输出，退出码 0。

## 支持边界

- 规划数据（`design/plan`）和 `kit plan verify`、`kit detail compress` 本来就各自按真实或压缩位置处理，未改。
- 生成线和 `kit verify` 读 `spec.json` 或 `layout.build.json` 的 Hammer 放置，导出口径没变，不受影响。
- 开放区自己的几何（边界贴楼、分级范围等）仍按 geodata 原始轮廓核验，这是开放区在世界坐标里的设计，不在本规格范围。若压缩后的开放区需要贴平移后的楼外墙，应另提规格。
