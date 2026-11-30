# Kit 修订 v3 交付对照与本线日志（2026-11-30）

实施依据为负责人已批准的 `KIT-REVISION-PROPOSAL-20261130-v3.md`，规格所在项目提交为 `b6048120a46517a6d43ccc8b49903cda959da78b`，文件 SHA256 为 `4b18b7b4107b8085533518a50d33dd2d3ec380d35a3e19a8af2b7a78d9efafb2`。开工已核对指纹、干净工作区及 Kit 基线 `577b2213ef982bdc036669e7226eba6afe30a95a`，之后创建隔离本地分支 `codex/kit-v3-feedback-hints`。只实施 K1、K2、K4、K5、K6；K3 补给比例及规格列出的项目问题未纳入。

## 分项实现

| 项 | 本地提交 | 改动文件 | 如何满足规格 |
|---|---|---|---|
| K1 反馈处理 | `e73106a` | `references/feedback.md`、`SKILL.md`、`references/sessions.md` | 新参考页覆盖任何阶段、来源和批量；七步分别写输入、产物、停顿点。区分补反馈/方案讨论、Kit/项目、设计/生成，按 Kit 步骤合并拍板，已答复吻合项只告知，运行项交 G10 取证；明确总控只核实、分类、派工、审核。SKILL 参考表、sessions 总控职责和问题登记链接到新页，既有记录/关闭规则用链接引用，无新增脚本 |
| K2 接近提示 | `3304f89` | `references/rules.md`、`references/steps/G4-runtime.md` | 需要操作的关键开关和彩蛋靠近时能看出可交互、操作什么，提示不说破解法；惊吓、明显物资及原版熟悉机制维持原规则。G4 由执行线按现场选原版提示做法。已全文核查 D4，无冲突“不提示”表述，不需改动；未新增 verify 硬检查 |
| K4 cfg ASCII | `9bc812c` | `scripts/kitlib/nav.py`、`scripts/kitlib/revision_tests.py`、`references/steps/G10-handover.md`、`references/release.md`、`assets/project-template/RELEASE-GUIDE.md` | `_copy_views_cfg` 一次读取源字节，创建目标目录之前查首个大于 127 的字节；拒绝时给源文件、从 0 开始的字节偏移和十六进制值，不改写项目源文件。合法数据调用既有原子写入函数。G10、发布页和项目模板写明游戏 cfg 目录文件必须纯 ASCII；不将事故推广为所有中文注释都执行的引擎事实 |
| K5 回报授权 | `1298542` | `references/sessions.md` | 三条原则第 2 条补充用户书面授权例外：专业线可在停顿点、阻塞、完成时向总控回报，同时记录在本线日志或问题清单；文件仍是交接依据。总控不读其他会话对话记录等规则保持原文 |
| K6 修订备忘录 | `1298852` | `docs/kit-revision-guide.md` | 按需备忘录覆盖问题逐条拍板、独立隔离修订、规格约束、每项正/坏样本、全量 selftest/check_clean、逐项提交和交付对照、总控审核后授权合入、推送另授权、范围变化先回报；未接入 SKILL 必读清单，原“未经用户明确命令不改 Kit”保持原文 |

## 文档项的正/坏样本

下列为人工情景对照核查，不是游戏内测试，也未为文档新增硬检查或脚本。

| 项 | 正样本与预期处理 | 坏样本与预期处理 | 核查结果 |
|---|---|---|---|
| K1 | 一批反馈包含规则缺口、影响通行的门洞、提示措辞和仅运行能确认的机关：Kit 先拍板修订；完成后将门洞交设计、措辞交生成，开场白写起改步骤与依据；运行项交 G10。用户已有答复且吻合的只告知 | 用户只说“那里有问题”：列缺失反馈，不猜根因；按玩家路线反复拍板、总控代做排查、未批准就改 Kit：均不符合本页流程 | 七步及其输入/产物/停顿点覆盖上述情况，review/sessions/D7/G10/check-contract 链接已核对 |
| K2 | 靠近需操作的关键开关或彩蛋，只提醒可操作及按键；惊吓、明显物资与熟悉原版机制依旧按原规则 | 因是彩蛋一律不给交互提示，或提示直接说破解法：均与修订后的规则冲突 | rules 与 G4 一致；D4 无冲突原句；无脚本变动 |
| K5 | 项目 AGENTS.md 有用户书面授权，专业线在完成时回报并同步记入本线日志 | 无书面授权就发跨会话消息，或仅发消息不留文件：均不满足例外条件 | 例外包含授权、时点、文件记录三项；总控不读对话的原文保留 |
| K6 | 逐条批准后冻结规格，在隔离区实现、验证、分项提交并交审核 | 未批准改 Kit、顺手扩规则、自测通过就合入/推送：分别停在讨论、范围确认、对应审核授权 | 备忘录流程与情景表覆盖上述情况；未列入 SKILL 参考表或开工清单 |

## K4 可执行正/坏样本

现有 `revision_tests.NavTests` 新增 5 个测试方法，现有 selftest 已调用该模块，因此不另增测试入口。

- `test_ascii_views_cfg_stage_copies_exact_bytes`：ASCII 注释、CRLF、控制台命令经 stage 原样复制，源字节不变，无临时残片。
- `test_non_ascii_views_cfg_stage_refuses_without_cfg_artifact`：中文 UTF-8 注释被拒，错误含源路径、首字节偏移 3 和 `0xE6`，源不变，游戏 cfg 目录未创建。
- `test_non_ascii_views_cfg_preserves_existing_target`：UTF-8 BOM、尾部非法 UTF-8 字节 `0xFF`、带 BOM 的 UTF-16 三个坏样本；各自报告首字节偏移，旧目标与源均保留，不留半份文件。
- `test_ascii_views_cfg_fallback_and_missing_file`：无源时维持可选行为、不创建 cfg 目录；views 内唯一 cfg 的既有回退仍可原样复制。
- `test_ascii_views_cfg_failed_replace_leaves_no_partial_file`：合法源但目标替换失败，旧目标保留，原子写入候选清理。

## 验证命令与真实结果

使用关联项目既有 Python，环境 `PYTHONDONTWRITEBYTECODE=1`、`PYTHONIOENCODING=utf-8`。以下命令的尖括号是运行位置占位；本线实际完整命令和最终 HEAD 同时在交付回报中给总控。

```text
<project-python> scripts/kit.py --project <associated-project> selftest
<project-python> scripts/kitlib/revision_tests.py
<project-python> scripts/check_clean.py
git diff --check
git diff --cached --check
git diff 577b2213ef982bdc036669e7226eba6afe30a95a --check
```

- 新增样本及原有修订 unittest：退出 0，共 33 项通过（原有 28 项、新增 5 项），无跳过。
- 全量 selftest：退出 0，`selftest: 全部通过`；原有设计/交接/状态/几何/真实地图编译与核验/两关发布/NAV 样本及 33 项修订 unittest 全过。日志中无 NOTE 跳过、FAIL 或 MISS 结果行。临时日志 `kit-v3-selftest-20261130.log`，SHA256：`e1874df04ff4985925459a64470750addc67962d1155c5c12a2f071eb92ae2c4`。
- 最终 check_clean：退出 0，21 个项目禁词及模型名规则，136 个 tracked/staged 文件通过。工作区、暂存区和相对基线的 `git diff --check` 均退出 0。
- 文档核查：87 个本地链接目标存在；Kit 修改硬规则及总控原职责原文保留；修订备忘录未进入 SKILL 清单。文档项正/坏样本按上表人工对照通过。

## 支持边界与交付停顿

K1/K2/K5/K6 是流程文档要求，不能以它们替代实际项目修改、交互体验或运行验收。K4 只判文件字节是否属于 ASCII（0–127），不核 cfg 命令语法、注释内容或可否在当前游戏状态执行，也不新增“禁注释”的规则。

已检索 Kit 脚本中的 cfg 路径，直接写入游戏 `left4dead2/cfg/` 的路径只有 `_copy_views_cfg`；没有发现需要同步加守卫的其它直接写入路径。既有游戏 cfg、项目生成器和 VPK 内的资源不由本次扫描或改写。

`stage` 仍按既有顺序先完成 BSP/NAV 流转再复制可选视点 cfg；cfg 被拒不回滚已经完成的 BSP/NAV 任务。拒绝不会创建或覆盖 cfg，也不留 cfg 临时残片；已有任务绑定与散装文件继续按原 NAV 流转规则处理。此支持边界不把 cfg 失败说成整个 stage 都没写文件。

关联项目只读；未改实际游戏目录、安装依赖、启动游戏或专服、派额外代理、合入 main 或推送。测试地图、假游戏、安装候选与日志都在系统临时目录。本地 pre-commit 首次因隔离区缺少 git-ignored 的 `forbidden.local.txt` 拒绝提交；从 Kit 主工作区复制现有清单到本隔离区后正常核查，未改清单、未跳过检查、未提交该文件。

本文件兼作修订线完成日志，记录分项提交、命令与真实结果，交给总控审核的消息不替代本文件。文档提交只承载验收与交接记录；最终交付 HEAD 为包含本文件的交付提交，由 `git rev-parse HEAD` 核对并在完成回报给出。范围未变化，未发生需总控确认的阻塞。
