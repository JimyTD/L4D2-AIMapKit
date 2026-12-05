# Kit 修订交付对照：I1 开放区搜索上限与未覆盖保守语义（2026-12-05）

**工作区（分离 worktree）**：`C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\work\L4D2-AIMapKit`
**基线提交**：`69b6f470bfc5e1d37b97980fe9d53b205e2ef1f5`（本地 `main`，v12/v13 已合入）

## 一、改动内容与语义对照

| 模块 | 改动位置 | 改前 | 改后 |
|---|---|---|---|
| 单区 I1 搜索上限 | `scripts/kitlib/verify.py` (`build_region`) | `150000` 个 12u XY 网格列（`150k` 上限） | 放宽至 `250000` 个 12u XY 网格列（保持真实 BSP 碰撞、32×32×72/36 站蹲可达、96u `USE_RADIUS` 与视线遮挡） |
| 未覆盖保守语义 | `scripts/kitlib/verify.py` (`check_interact`) | `rep.ran("I1")` 仅计数量；当所在开放区未覆盖（`unsupported`）时仍会在 `use_from(...) is None` 处误报“按不到”`FAIL` | 改用 `rep.object_checked("I1", key)` 逐对象审计；当对象在 `uncovered_i1` 内且局部域未搜到可行站位时，跳过误报 `FAIL`、保守保留 `unsupported`；缺按约定命名按钮（`not use`）等不依赖搜索域的缺陷仍独立报 `FAIL`；若既有已搜区域（主路线走廊、必达点、结构体等）已有合格站位，`play()` 正常按压且不报 `FAIL`，同时保留保守未覆盖记录 |
| 规则文档 | `references/verify.md` | 写 `150000` 网格列上限 | 同步为 `250000` 网格列上限，并说明上述未覆盖保守语义 |
| 编译级回归测试 | `scripts/kitlib/verify_i1_tests.py`、`scripts/kitlib/selftest.py` | 无 `150k–250k` 区间、超 `250k` 与 `covered` 混杂审计编译测试 | 新增 2 个单元测试类方法（含真实 `vbsp.exe` 编译地图 `mid_crouch_ok` / `mid_crouch_blocked`）并接入 `selftest` |

## 二、`covered` 审计语义确认（含“缺按钮与超限同时发生”）

对照 `scripts/kitlib/checkcontract.py` (`result()`, 107–114 行)：
- `objects = rep.objects.get("I1")`（由 `rep.object_checked("I1", key)` 登记）
- `applicable = len(objects | unsupported_objects | runtime_objects)`
- `covered = len(objects - unsupported_objects)`
- `uncovered = len(unsupported_objects)`
- `state = "fail"`（只要 `failures` 非空）否则 `"unsupported"`（只要 `unsupported` 非空）

实测逐场景语义一致：
1. **已覆盖区通过 / 失败**：`applicable=1, covered=1, uncovered=0, state="pass"/"fail"`。
2. **超限（>250k）且按钮未搜到或已有走廊站位**：`applicable=1, covered=0, uncovered=1, state="unsupported", fail=0`（`reasons` 保留超限未覆盖，`evidence=[]`）。
3. **超限与缺按钮同时发生**：`applicable=1, covered=0, uncovered=1, state="fail", fail=1`（`evidence` 保留独立缺失按钮 `FAIL`，`reasons` 保留超限未覆盖，未覆盖不误计为已覆盖）。
4. **多开放区混合（1 个已覆盖 + 1 个超限缺按钮）**：`applicable=2, covered=1, uncovered=1, state="fail", fail=1`。

## 三、回归与清洁验证结果

所有命令均在分离 worktree `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\work\L4D2-AIMapKit` 执行（关联项目及 `main` 未改动）：
1. `verify_v5_tests.py`：7/7 `OK`（2.859s，退出码 0）。
2. `verify_i1_tests.py`：2/2 `OK`（29.493s，退出码 0；覆盖 `222,222.22` 列蹲行通过/24u 矮洞阻挡、穿墙/视线遮挡/超 96u/缺按钮、>250k、`249999/250000/250001` 边界、超限+缺按钮、超限+既有走廊可按、多区混杂审计）。
3. 全量 `kit.py --project <项目根目录> selftest`：退出码 0，`216` 行 `OK`、各单元测试子套件全部 `OK`、末行 `selftest: 全部通过`。原始日志：`C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\selftest.log`。
4. `scripts/check_clean.py`：`clean: 21 keywords + model names, 156 files`，退出码 0。
5. `git diff --check`：无输出，退出码 0。

## 四、同冻结 BSP 复测对比（基线 vs 新实现）

在关联项目既有冻结工作副本的同一份未改动快速档产物上复测（`--build quick`，`--inproc` 调用并由 Win32 `GetProcessMemoryInfo` 采集实际 Python 解释器峰值内存；输入 BSP 与参数完全相同）：
- **冻结快档 BSP**：`<关联项目>/build/_regress/lake-formal-clean/work/L03/lake-rebuild/world-displacement-v28-formal/quick/<地图名>.bsp`
- **BSP SHA256（复测前后一致）**：`487f129eca983d364d5c80a56a5224bb632444d93277ed6af92a33a584bec187`

| 指标 / 字段 | 基线（`69b6f47`，150k 上限） | 新实现（250k 上限 + 保守语义） | 变化 |
|---|---|---|---|
| 运行总耗时（含进程内载入）/ `verify` 内计秒 | `160.541s` / `148.7s` | `189.061s` / `176.7s` | `+28.520s` / `+28.0s` |
| `PeakWorkingSetSize` | `1,286,397,952 B`（`1226.80 MiB`） | `1,898,700,800 B`（`1810.74 MiB`） | `+612,302,848 B`（`+583.94 MiB`） |
| `PeakPagefileUsage` | `2,910,236,672 B`（`2775.42 MiB`） | `3,525,066,752 B`（`3361.77 MiB`） | `+614,830,080 B`（`+586.35 MiB`） |
| `PrivateUsage`（采样结尾值） | `2,198,315,008 B`（`2096.48 MiB`） | `2,253,168,640 B`（`2148.79 MiB`） | `+54,853,632 B`（`+52.31 MiB`） |
| 总体结论（`passed` / `fail` / `warn`） | `false` / `1` / `61`（退出码 `1`） | `true` / `0` / `61`（退出码 `0`） | `FAIL` 归零；`coverage_complete=false` 与 `static_uncovered=[S2, A5, A6, P7]` 均原样保留 |
| `I1` 检查状态与覆盖计数 | `fail` (`checked=2, applicable=3, covered=2, uncovered=1, fail=1`) | `pass` (`checked=2, applicable=2, covered=2, uncovered=0, fail=0`) | 原未覆盖目标（`223,480.38` 列）进入支持范围并经真实 BSP 行走与视线验证通过 |
| `I1` `rule_version.semantic_sha256` | `927809bf02b6b85bca41392b9122dcfbd9512cf82f7de90aa55580a94adc7b81` | `f0a764ccd7923be3c6f73d0eb9fbac6a8bcab26640b3bbc322341e681b95ce34` | 规则语义哈希已同步更新（`W1–W4/D1/I1/I2/G1–G4` 因共用 `build_region`/`Walker` 关联函数 AST 更新） |
| 其余非 `I1` 检查与 `findings` | 基准清单 | 与基线逐条完全一致 | 0 意外变化 |

原始复测产物绝对路径：
- 复测驱动脚本：`C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\run_v28_check.py`
- 基线（`69b6f47`）：
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_baseline_inproc\verify.json`
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_baseline_inproc\VERIFY.md`
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_baseline_inproc\run_meta.json`
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_baseline_inproc\stdout.txt`
- 新实现：
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_new_inproc\verify.json`
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_new_inproc\VERIFY.md`
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_new_inproc\run_meta.json`
  - `C:\Users\jimygong\Documents\Codex\2026-12-05\kit-i1\v28_new_inproc\stdout.txt`

## 五、生成线后续条件（与本次 I1 合入分界）

1. 本次仅交付 Kit `I1` 修订至分离 worktree 并等待独立合入 `main`；未改项目设计、生成器、未编完整档、未启动游戏、未推送远端。
2. 冻结快档（`487f129e...`）仍保持 `coverage_complete=false`（`static_uncovered=[S2, A5, A6, P7]`），合入后生成线仍须按现行规则继续完成正式 G3–G9：三关常量 `elev_m` 逐字节回归（新公共改动后重跑）、`S2/A5/A6/P7` 逐对象 `uncovered.json`、快档→完整编译（含 `C6/C7/G1/X1`）与外观/台账收口。
