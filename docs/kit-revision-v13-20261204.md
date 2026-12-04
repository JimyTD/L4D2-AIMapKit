# Kit v13 修订交付对照（2026-12-04）

- **规格来源**：关联项目 `issues/KIT-REVISION-PROPOSAL-20261204-v13.md`（提交 `e53e6ff`，SHA256 `1275CA59219EC260CB28950C2FAC6C1804FC62D63A721097AC0BDAEC4192B131`）
- **基线提交**：`8317613`
- **目标分支**：`codex/kit-v13-stepped`

## 改动对照

| 模块 | 改动文件 | 对应规格条目 | 说明 |
|---|---|---|---|
| A. 扩展裁剪联动 | `scripts/kitlib/structure.py` | A.1 | `load_spec()` 深拷贝 `base["shell"]`；`remove` 联动清理 `shell.entrances`（移除 `door`/`to` 并置 `state="blocked"`）、过滤继承 `cores[].doors`、移除被抽空的继承楼层 |
| A. 关闭入口跳过 | `scripts/kitlib/layout.py` | A.2 | `entrance_points()` 跳过无内部门且 `state in ("locked", "blocked")` 的外壳出入口，不再要求门外地面匹配或写入 `layout.build.json` `entrances` |
| B. 退台分层外壳 | `scripts/kitlib/structure.py` | B.1 | 支持可选 `shell.tiers`（唯一 `id`、有效 `outline`、不重叠 `levels`、各 tier `facades`/`entrances`/`roof_boxes` 核验、按楼层 `fp_for(lv)`、`opening_access`、`brushside_estimate`、以及 `.build.json` 向后兼容导出） |
| B. 交接与整关页 | `scripts/kitlib/handoff.py`、`scripts/kitlib/page.py` | B.2 | `elements()` 收集各 tier 的 `openings`/`entrances`/`roof_boxes`；`page.py` 将各 tier `outline` 标入 `graded` 并绘制轮廓 |
| C. 总图标高判重叠与多层入口 | `scripts/kitlib/layout.py` | C.1–C.2 | 按结构体/tier 切片生成竖向标高区间 `[z_lo, z_hi]`，仅竖向相交超过 `0.02 m` 才判平面重叠；支持非 1F 出入口按楼层 `elevation_m` 核验门外地面（优先同高或以下开放区，再查下层结构体顶面） |
| C. 平台开放区 | `scripts/kitlib/area.py` | C.3 | 支持 `structures[]` 可选 `under_area: true` / `over_area: true` 排除地面扣除与连通阻挡；`open_ground.area < 1e-3` 时覆盖率计 `1.0` |
| D. 格式文档与自测 | `references/format/{structure,level,area}.md`、`scripts/kitlib/v13_stepped_tests.py`、`scripts/kitlib/selftest.py` | D.1–D.2 | 精简同步格式文档；新增 2 个正样本与 3 个坏样本并接入 `selftest` |

## 验证记录

- `kit selftest --project <关联项目>`：全量通过（退出码 `0`）。
- `scripts/check_clean.py` 与 `git diff --check`：通过（退出码 `0`）。
- 关联项目临时副本只读核验：L01、L02、L03 的 `structure`/`area`/`layout`/`spec` 全部 `0` 失败，无回归；L04 共享结构体扩展裁剪非本关门与空间后 `structure` 通过，`layout` 中该共享结构体相关核验全过。
