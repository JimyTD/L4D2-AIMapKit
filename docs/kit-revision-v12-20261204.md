# Kit 修订交付对照 v12（`displacement` 置换地形纳入 `Walker`）

**日期**：2026-12-04
**来源冻结规格**：关联项目 `issues/KIT-REVISION-PROPOSAL-20261204-v12.md`（提交 `91bf33a8838a7e5db1a92c16f3e01ee6e8e3147e`，SHA256 `A0469047B98FC7628B245023D78E94821A23FD4D8E6A129A961A15EFABE9EA4C`）
**基线**：`bceaa235bdffba5f0b1f2f34a883fc22baec9634`
**工作分支**：`codex/kit-v12-displacement-walk`

## 规格条目与实现对照

| 规格条目 | 改动文件 | 实现要点 |
|---|---|---|
| 1. 解析 `ddispinfo_t` 碰撞标志位与 `contents`，区分 `MASK_PLAYER` / `MASK_SIGHT` | `scripts/kitlib/vmap.py` | `MapData.displacements()` 解析 `ddispinfo_t` 176 字节中的 `minTess`（`DISP_INFO_FLAG_NO_HULL_COLL=0x20000000`、`DISP_INFO_FLAG_NO_RAY_COLL=0x10000000`、`DISP_INFO_FLAG_NO_PHYSICS_COLL=0x40000000`）与偏移 32 处的 `contents`，结合 `MapFace.texinfo` 材质与 `SURF_TRANS`/`SURF_NODRAW`/`SURF_SKY*` 标志生成 `player_coll` 与 `sight_coll`；新增轻量 `DispMesh` 与 `Grid.query` 掩码分流；已实测确认 VBSP 不会把带置换面的 world brush 重复编入 `VisLeaf.brushes` 实心碰撞（L03 匹配度 `0`）。 |
| 2. `Walker` 与 `W.grid` 统一计入置换地形 | `scripts/kitlib/vmap.py`、`scripts/kitlib/verify.py` | `Walker.__init__` 构建 `DispMesh` 纳入 `W.grid` 与 `Columns`；`Columns` 新增三角网 64u XY 分桶与 NumPy 向量化 2D SAT 相交及坡度判定（`nz >= 0.7` 承托站立，`nz < 0.7` 阻挡不可走）；`vmap.seg_hits` 与 `vmap.tris_box_overlap` 支持 `DispMesh`，使 `use_from` / `seen_from`（`I1`）、`blocker_near`（`W1`）、`clear_width`（`D1`）、`obb_hits`（`W4`）一致计入置换碰撞与视线遮挡。 |
| 3. 大地图性能约束 | `scripts/kitlib/verify.py`、`scripts/kitlib/vmap.py` | 无逐三角形重对象封装；三角形法线、平面常数与 2D 边法线在 `Columns._init_disps` 一次性向量化预计算，查询按 64u 桶懒打包。 |
| 4. 无置换地图零回归 | `scripts/kitlib/verify.py` | 当 `md.displacements()` 为空时 `Columns.disp_tv = None`，`disp_records` 零开销直接返回空数组。 |
| 5. 文档同步 | `references/verify.md` | 补入 `W1–W4`/`D1`/`I1` 中置换地形的碰撞与视线遮挡说明。 |

## 正/坏样本与回归测试

在 `scripts/kitlib/vsamples.py` 新增 3 条编译级样本（`vbsp` 真实编译）：
- `disp_walk_ok`（正样本，入 `MUST_PASS`）：东侧半区移除平刷、仅由 `power=3` 置换斜坡（`0 -> 48u`）承托主路线、`must_reach` 与可交互按钮，`W1/W2/W3/I1` 全过。
- `disp_blocked_wall`（坏样本）：置换地形局部拉高至 `160u` 陡墙阻断主路线，`W1/W2`（及下游 `W3/I1`）报错拦下。
- `disp_sight_blocked`（坏样本）：按钮周围置换地形隆起 `160u` 土脊遮挡/隔绝视线，主路线与 `must_reach` 保持畅通，唯独 `I1` 报按不到按钮。

## 验收命令与实测结果

1. **全量自测**：`$env:PYTHONIOENCODING='utf-8'; <venv_python> scripts\kit.py --project <project_dir> selftest` → 退出码 `0`，`selftest: 全部通过`（含上述 3 条新样本与全部既有单元/集成测试）。
2. **清洁与空白检查**：`scripts/check_clean.py` 退出码 `0`；`git diff --check` 退出码 `0` 无输出。
3. **关联项目只读核对与大地图性能实测**（报告写至系统临时目录，未写关联项目任何文件）：
   - **L03 v4 quick BSP**（`168` 块 `power=4` displacement，`86,016` 三角形）：
     - 基线 `bceaa23` 耗时 `183.5s`：`W2 3`、`W3 8`、`I1 1`（共 12 条，均卡在置换区边缘 `[1140, -6072, -79]`）。
     - 本修订耗时 `203.1s`（全流程增量仅 `+19.6s`）：东/南/西三片置换区前段共 9 条 `W2/W3` 假失败全部消解通过；仅余西区路线第 24 点（差 6.9 m）、该处按钮（`I1`）及 1 处室内必达点（`W3`）。
   - **L01 无置换 BSP**：`--only walk` 耗时 `27s`，静态核验全过，0 回归。
   - **原版 `c2m1_highway.bsp`**（`326` 块 displacement，`19,456` 三角形）：加载与解析 `0.378s`，`Columns` 分桶预计算 `0.072s`，200 桶查询 `0.011s`；精确识别出 `310` 块 `sight_coll=True` 与 `16` 块 `SKYBOX/URBAN_HORIZON_EVEN`（`flags=TRANSLUCENT|NOLIGHT`，`sight_coll=False`）。

## 支持边界

- 运行期由实体动态触发开关或移动的普通笔刷实体仍按 `Solid` 处理；`displacement` 在引擎中本身不作为动态移动实体，由静态 `DispMesh` 承接。
- 当 `DISPINFO` 显式设置 `NO_HULL_COLL` 时不承托也不阻挡玩家；显式设置 `NO_RAY_COLL` 或透明/天空盒材质时不遮挡 `+use` 视线。
