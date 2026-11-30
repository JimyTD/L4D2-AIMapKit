# Kit v6 修订交付对照（2026-12-01）

状态：X1–X5 已实施并分项本地提交；新增样本、原有全量 selftest、清洁与 diff 检查全部通过，三关只读 quick 对照完成。保留本地分支交总控审核，不合入 main、不推送。

## 冻结规格、授权与开工记录

- 唯一规格：关联项目的 `issues/KIT-REVISION-PROPOSAL-20261201-v6.md`，项目冻结提交 `19c31758c2b71af6810230e376da96826dba1424`。
- 开工 SHA256 实测与指定值一致：`39eda47b06228451c091f36d810e3bd252fb4a4da057cbff0a52d382810673e6`。
- Kit 基线与开工 HEAD 一致：`8caed0031079f0e98419796083efd759da3caf9f`。
- 工作树：`C:/Users/jimygong/.codex/worktrees/619d/L4D2-AIMapKit`；分支：`codex/kit-v6-stock-collision`。
- 开工阻塞保留：初次 `git branch --show-current` 为空，`git worktree list` 显示 detached HEAD；按任务约束停止实施并向总控回报，新增本交付记录。总控随后明确授权检出现有指定分支；执行 `git switch codex/kit-v6-stock-collision` 成功后继续。本批没有自行改变冻结范围。
- 已读 Kit `SKILL.md`、`docs/kit-revision-guide.md`、`references/capabilities.md`、`references/verify.md`，以及关联项目 `AGENTS.md`、`PROJECT.md`、冻结规格；运行 `kit status`，没有 ack 或修改关联项目状态。
- 本文使用 `$projectRoot` 表示关联项目绝对目录，`$python` 表示任务指定的项目 `.venv/Scripts/python.exe`，避免把具体项目名称写入公开 Kit。完整实际输入路径和内容指纹保留在临时报告。

## 规格映射、文件、提交与样本

| 项 | 本地提交 | 文件与判定 | 正样本 | 坏样本 |
|---|---|---|---|---|
| X1 | `a709122`、补齐未知来源覆盖 `5768ead` | `capabilities.py` 使用现有实际来源解析结果，游戏归档 A6 差异 WARN，BSP/散装仍 FAIL，未知来源未覆盖；样点保留。`verify_v6_tests.py` 的 StockSurfaceTests；`selftest.py` 接入新套件。 | 同一网格和整盒 PHY 来自游戏归档时只提醒；真实一致表面不提醒。 | 相同几何标为 BSP/散装仍失败；未知来源有无差异均未覆盖。 |
| X2 | `99f72a8`、规则依赖指纹 `b1fde7f` | `verify.py` 复用 `check_visible()` 的网格承托/贴附结果，原版底差超过原容差记 WARN，物理道具记 A7 沉降待验。`checkcontract.py` 为 P3 纳入 `capabilities.py` 的实际来源解析依赖。StockPlacementTests。 | 原版 static/dynamic/physics/physics_override 网格贴地、PHY 底高 12u，P3 无失败；物理类有运行待验。 | 可见底高 8u、PHY 已贴地的原版模型仍失败；BSP/散装/未知来源物理模型按原规则失败。 |
| X3 | `d595470` | `capabilities.py` 可见交点用 `P + JITTER`，碰撞跨度传 P、内部使用相同偏移；容差、三点采样与阈值不变。SurfaceLineTests。 | 315° 旋转的上下闭合体，采样落在上层接缝，原线漏上层、偏移线命中；修订后不把下层误认暴露台面。 | BSP 模型的整盒盖住可见台面仍 A6 FAIL。 |
| X4 | `229fcd9` | `capabilities.py` 对已有 `collision_mode == trigger` 跳过同名族阻挡要求，本体核验不变。TriggerFamilyTests。 | 本体 func_brush 挡玩家，同名 trigger_once/multiple/hurt/info_changelevel 不挡，A5 无失败。 | 本体改成不挡玩家仍失败；未知同名刷体仍未覆盖。 |
| X5 | `a3f58c5` | `vmap.py` 在默认 body、LOD0 解码同步记录逐三角面材质槽、skin/folder；`capabilities.py` 读实际 VMT/patch 参数并检查焊接网格开放边、闭合部分，纯枝叶 WARN，明确 blocks=true 仍需阻挡。FoliageTests。 | alpha/半透明开放卡片、patch include、两种实际原版枝叶资源完整解析均通过；实际资源开放边 1366/422，闭合核心均为 0。 | 任一不透明三角面、所选不透明 skin、闭合主干（包括全 alpha 主干）、叶片共享主干边、明确 blocks=true 无阻挡、缺材质/缺 include 均不获例外。 |

上表脚本均位于 `scripts/kitlib/`。`references/capabilities.md` 与 `references/verify.md` 同步本批行为，随最终交付文档提交。没有模型名、项目名、关号或路径前缀特判。

## 命令与真实结果

在上述工作树执行，全部 Python 调用使用 `$python`，设置 `PYTHONDONTWRITEBYTECODE=1`、`PYTHONIOENCODING=utf-8`；单独新样本设置 `KIT_PROJECT=$projectRoot`。

```powershell
& $python scripts/kitlib/verify_v6_tests.py
& $python scripts/kit.py --project $projectRoot selftest
& $python scripts/check_clean.py
git diff --check
git diff --cached --check
# 对 n=1/2/3 分别执行，out 指向系统临时目录：
& $python scripts/kit.py --project $projectRoot verify $n --build quick --out "$env:TEMP/kit-v6-20261201/final/L0$n"
```

- 新增样本最终分项运行：11 个 unittest 全部通过，无跳过，耗时 0.334 秒，退出码 0；包含多组正/坏子样本，实际模型解析也已通过。
- 原有全量 selftest：退出码 0，最终输出 `selftest: 全部通过`，原有全部样本及新增套件完成，无跳过；四个 unittest 套件分别 33/11/7/11 个测试均通过，新套件全量运行耗时 0.173 秒；日志 `C:/Users/jimygong/AppData/Local/Temp/kit-v6-selftest-20261201.log`。
- check_clean：各分项本地提交钩子通过，21 个本地禁词及模型名、141 个文件；最终交付暂存后同样通过：142 个文件，退出码 0。
- diff 检查：分项 `git diff --check` 通过；最终交付暂存后 `git diff --check` 与 `git diff --cached --check` 同样通过，退出码 0。
- 开发中真实失败：X3 首次测试选错接缝点，断言失败，改为从实际旋转三角形取重心后通过；VMT 初次 splitlines 丢掉换行导致注释解析报错，保留换行后真实与合成材质样本均通过。同几何 X3 诊断首次猜错地图文件名导致 FileNotFoundError，改为读取已有报告中的真实 BSP 路径后成功。不隐藏这些中间失败。

## 三关只读核验与同输入对照

初次基线为 `before/`，首轮修订为 `after/`；发现 L01 并行生成更新了 BSP/VMF/部分资源，首轮 L01 不能作为同输入归因。随后使用仍为冻结 `8caed00` 的主 checkout 只读重跑 L01 基线至 `baseline-final/L01/`，再用最终修订代码 `b1fde7f` 跑 `final/L01/`。L02/L03 原 `before/` 与 `final/` 对照。最终 A5/A6/P3 所记录的文件指纹相同，共同读取的资源内容指纹相同；新增材质读取是 X5 所需的证据。没有复制、改写或冻结关联项目输入。

以下“检查数”沿用报告 checked，不把 WARN 当失败，不把未覆盖当通过。

| 关 | 规则 | 检查数 前→后 | FAIL 前→后 | WARN 前→后 | 未覆盖 前→后 |
|---|---|---|---|---|---|
| L01 | A5 | 4888→4888 | 55→0 | 0→50 | 154→154 |
| L01 | A6 | 1290→1290 | 102→1 | 0→106 | 91→47 |
| L01 | P3 | 1291→1291 | 4→0 | 0→19 | 0→0 |
| L02 | A5 | 4143→4143 | 0→0 | 0→1 | 75→75 |
| L02 | A6 | 1038→1038 | 61→0 | 0→61 | 22→22 |
| L02 | P3 | 1039→1039 | 0→0 | 0→20 | 0→0 |
| L03 | A5 | 4131→4131 | 0→0 | 0→8 | 31→31 |
| L03 | A6 | 1095→1095 | 7→0 | 0→5 | 18→18 |
| L03 | P3 | 1095→1095 | 0→0 | 0→35 | 0→0 |

| 关 | 全部失败 前→后 | 全部提醒 前→后 | 报告秒数 前→后 | 最终退出码 |
|---|---|---|---|---|
| L01 | 164→4 | 8→183 | 81.0→81.3 | 1 |
| L02 | 61→0 | 2→84 | 60.3→62.0 | 1 |
| L03 | 7→0 | 1→49 | 55.2→56.4 | 1 |

三关最终 quick 均退出码 1：L01 仍有 F1 新旧、BSP 内嵌模型 A6（static:733）、车辆 P1/P2 失败；L02 没有硬失败，但 A5/A6 有未覆盖；L03 没有硬失败，但 S2/A5/A6 有未覆盖。仍有待完整编译 C6/C7/G1/X1 及人工运行事项，不宣称整关技术或运行验收通过。

### X1–X5 各自的真实变化

- X1：最终原版 A6 WARN 为 L01 106、L02 61、L03 5；L01 自制内嵌模型仍保留 1 条 A6 FAIL。未知来源的未覆盖分支由回归样本验证，三关实际模型来源只包含归档/BSP，没有未知来源可作整关现场样本。
- X2：L01 原有 4 条 P3 失败全部消除；三关 PHY/可见底差提醒分别 19/20/35；新增明确“按 PHY 沉降”的 A7 待验理由分别 84/155/47 条，不代表已运行通过。L02/L03 基线没有 P3 失败。
- X3：L03 同几何逐对象重算：static:847/static:849 各由 2 个差异样点变成 0；其余五个对象仍有差异。L01 同输入的 A6 新增 5 个有差异对象（static:267/408/409/810/811），均来自游戏归档，按 X1 记提醒；原有差异对象没有消失。L02 差异对象集合不变。偏移改变了接缝采样是否看到遮盖/真实局部表面，因此不能把 A6 总量变化全部归为 X1。
- X4：L01 同名族辅助 trigger 导致的 11 条 A5 阻挡失败变成 0，本体阻挡核验保留；L02/L03 没有对应失败现场样本。未知类坏样本仍未覆盖。
- X5：L01 原 44 条有形无碰撞 A5 失败变成 0；最终纯枝叶提醒三关分别 50/1/8。L01 A6 缺碰撞几何未覆盖由 91 降到 47，减少的 44 个对象已由独立材质/网格证据确认纯卡片，无默认碰撞要求；不是把未知碰撞静默当通过。L02/L03 基线 A5 无该类失败，实际枝叶说明仍新增。

## 支持边界与证据位置

- 实际资源解析优先级不变。`game_archive_source_unconfirmed` 证明由配置游戏归档供给，不认证作者身份；只有该已有来源类型获得原版宽放。BSP/开发散装没有该宽放，未知来源 A6 明确未覆盖。
- X2 使用已有可见承托/贴附结果，保留原网格支持范围：缺网格、超过 1024u 的整栋建筑、最小边小于 0.5u 的薄片不能靠 PHY 底代替可见底，记 P3 未覆盖。自制模型 P3 及所有模型 P1/P2/P4/P5 原规则保持。运行时的沉降/陷地需人工验证。
- X3 仍是近水平三角形三个样点、4096 样点/100000 三角支持上限，原容差与采样误差边界不变；不宣称连续全表面精确覆盖。
- X5 只读实际默认 body/LOD0 和所选 skin，逐三角面对应材质槽；读取 VMT alpha test/半透明及 patch include。焊接使用坐标五位小数，去除反向重复卡片面；按共享边连通并剥离开放边面以识别附着叶片后的闭合核心。闭合/非流形核心、材质不明或不透明部分都不给纯枝叶例外，原碰撞要求保留。body/动画/网格不支持的对象仍按现有未覆盖口径，不用名称猜测。
- 没有改关联项目、游戏目录或依赖；没有启动游戏/专服；selftest 自带编译/发布/导航样本只使用系统临时目录，不安装到实际游戏。没有写关联项目 `work/L0n` 默认报告，没有合入 main 或推送。
- 验收目录：`C:/Users/jimygong/AppData/Local/Temp/kit-v6-20261201/`；机器对照 `comparison-final.json`，同几何诊断 `x3-same-input-L03.json`，每关保留 verify.json、verify-quick.json、VERIFY.md、object-facts.json、prt-baseline.json。完整路径、几何样点与实际资源指纹在这些临时文件中。额外的 `final-report-evidence-audit.json` 复核通过：172 条原版 A6 提醒均有归档来源与样点，59 条枝叶提醒均有全 alpha/open/无闭合核心证据，唯一 A6 失败确为 BSP 内嵌来源。
