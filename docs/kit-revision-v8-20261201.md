# Kit 修订 v8 交付对照（2026-12-01）

**工作区**：`C:/Users/jimygong/.codex/worktrees/789a/L4D2-AIMapKit`
**分支**：`codex/kit-v8-rework`
**基线**：Kit `main` `799f574`
**规格**：批准规格 `KIT-REVISION-PROPOSAL-20261201-v8.md`（关联项目只读，已在上方记录工作区与基线）

开工核对 SHA256 `12A1AA8…E3C51`，与批准规格一致。中途规格追加后重新核对项目提交 `ae059d9`、SHA256 `CAB7FC8D…F8EB`，与新规格一致。追加只改 A2 和“谁开谁”，其余范围不变。

## 提交

| 项 | 提交 | 内容 |
|---|---|---|
| A | `fdd44db` | AGENTS.md 的 Kit 区、角色画像、`kit agents`、status 过期提示、P0 模板 |
| B | `07eecc6` | 返工合并到 `references/rework.md`，删除原处，改指向 |
| C | `d48f863` | 台账字段、`kit todo`、四块 TODO |
| D | `43d2595` | status 问题清单、未覆盖逐个结论、G9 完成口径 |
| 规格追加 | `62d73bc` | 会话归档、短标题、开场白只写正文 |

本文件随最终检查后提交。

## 验证

| 命令 | 结果 |
|---|---|
| `kit selftest`（项目 Python） | 退出码 2；新增 A/C/D 样本全部通过；原有发布样本后段报“找不到项目目录”。同一命令在基线 `799f574` 的临时 worktree 退出码也是 2，报同一问题，属基线既有失败，不是本批引入。 |
| `scripts/check_clean.py` | 通过：`clean: 21 keywords + model names, 149 files`。 |
| `git diff --check` | 通过，无输出。 |
| 全仓链接检索 | 现行文档中无 `feedback.md`、`sessions.md#问题登记`、`sessions 问题登记`、`review.md#修改和过期` 的指向；只留下历史修订记录里的原文引用，不参与 agent 现行阅读。 |
| 只读项目样本 | 用关联项目的 issues.json、work/L*/verify.json 试跑新检查：识别出 3 个规则、371 个未覆盖对象和现有台账偏差；没有写项目文件，没有启动游戏。 |

交付对照文档提交后再次运行 `scripts/check_clean.py`，结果 `clean: 21 keywords + model names, 150 files`。

`kit selftest` 全量失败的原样记录：

```text
OK   kit verify 应通过的样本 hanging_attached_ok（……
错误：找不到项目目录：在项目目录里运行，或加 --project <目录>
selftest_exit=2
```

修订版和基线日志均为 143 行，`^FAIL` 与 `^MISS` 都是 0，差异只在末尾报错里的临时路径文本。

基线对照：

```text
错误：C:/.../.tmp-baseline 不是项目目录（缺 PROJECT.md）
exit=2
```

## A：AGENTS.md 基础画像

对应规格 A1–A5 和 A2 追加。

### A1 Kit 区与项目区

- `scripts/kitlib/agents.py:1`：新模块。`agents.block()` 从 `SKILL.md` 的“硬规则”和 `references/sessions.md` 的“有哪些会话”逐字抽取，加固定说明，前后包 `<!-- kit:begin -->` / `<!-- kit:end -->`。`agents.agents()` 只重写 Kit 区；项目区逐字保留。
- `scripts/kitlib/manage.py:38`：`kit init` 生成 `AGENTS.md`。
- `scripts/kit.py:39`：新增 `kit agents`。
- `scripts/kitlib/manage.py:475`：`kit status` 检测 Kit 区过期并打印“AGENTS.md 的 Kit 区过期：跑 kit agents”。
- `assets/project-template/AGENTS.md:1`：删除模板里 6 行规则，改成占位；`kit init` 会覆盖为当前 Kit 区。
- `references/steps/P0-init.md:7`：只改原本提到项目 `AGENTS.md` 的那句，补“`kit init` 生成 `AGENTS.md`”。

改前：模板 `AGENTS.md` 自带 6 行与 SKILL 硬规则重复的规则。
改后：模板只留占位，`kit init` 用 Kit 区内容覆盖。

正样本：`kit agents` 重写 Kit 区时项目区逐字不变；旧文件没有标记时，原内容整体进入项目区，并提示用户自己清理重复规则。
坏样本：Kit 区被手改后，`kit status` 报过期；Kit 区前有内容时拒绝覆盖。
真实运行：`v8_a_tests.run()` 五项全部通过；项目 Python 直接调用 `kit agents` 的一次误写已用 `git checkout -- AGENTS.md` 恢复，关联项目最终无改动。

### A2 角色画像与规格追加

- `references/sessions.md:11`–`18`：原“有哪些会话”扩为总控、设计段、生成段、修订会话四段，每段只写认出自己、开工读什么、负责什么、不做什么、停在哪交什么；原四段内容并入，不保留两份。
- `references/sessions.md:15`–`18`：规格追加句写进四段画像：“会话到自己的接力点、交接写完后结束，由开它的会话（或用户）归档；修订会话交付合入后由总控归档。会话标题用短标题，开场白只写在正文。”
- `references/sessions.md:42`：只改原“开会话时设标题……”一句，改成短标题说法，不另加句子。
- `references/sessions.md:1`：标题改为“会话与接力”。

改前：总控四段散写，另列“每关的段会话”“子 agent”，标题含项目简称，开场白第一行写标题。
改后：四类画像各写五件事，短标题写在标题字段，开场白只写正文。

真实运行：A 项 `kit agents` 样本在追加提交后重跑，仍全部通过。

## B：返工一页

对应规格 B。

### 搬移对照

| 原位置 | 新位置 | 内容 |
|---|---|---|
| `references/feedback.md:1`–`19` | `references/rework.md:1`、`5`–`15`、`31`–`45`、`61`、`73` | 全文并入：任何阶段来源、总控只核实分类派工审核、七步、静态不足限制、结果写入现有记录。 |
| `references/sessions.md:54`–`75`“问题登记” | `references/rework.md:5`–`29`、`31`–`43` | 台账四类、状态定义、近景证据、重开、挡路才停；Kit 问题改为登记成交给用户的条目。 |
| `references/sessions.md:77`–`79`“修订会话” | `references/rework.md:73`–`75` | 原文整段搬入。 |
| `references/sessions.md:81`–`86`“返工” | `references/rework.md:47`–`50` | 机器部分整体重跑、AI/人只改受影响处、规划/盲审/生成器三条。 |
| `references/sessions.md:88`–`102`“依赖：改了什么，哪些要复查” | `references/rework.md:52`–`71` | 依赖表和生成线的过期判断整表整段搬入。 |
| `references/review.md:36`–`44`“修改和过期” | `references/rework.md:50`–`59` | 只改所属文件、四类过期、按过期范围重跑。 |

原处均直接删除，没有“见某页”残留；`references/feedback.md` 已删除。

### 指向修改

- `SKILL.md:16`：原“处理别的线交来的问题之前读 sessions.md”改为读 `rework.md`。
- `SKILL.md:32`：原“过期项处理（review.md）”改为 `rework.md`。
- `SKILL.md:75` 与 `:77`：参考表 `feedback.md` 改为 `rework.md`，sessions 行删去“问题交回”。
- `references/steps/G10-handover.md:14`、`:16`、`:17`：第 4、5 条等原指“sessions 问题登记”的句子改指 `rework.md`。
- `references/steps/G1-intake.md:18`、`references/steps/G4-runtime.md:40`、`references/steps/D7-handoff.md:12`、`references/project-layout.md:26`：原本引用搬移内容的句子改指 `rework.md`。
- `docs/flow.html:433`–`436`、`docs/rework.html:50`、`docs/kit-revision-guide.md:5`：人看页面的目录树与说明同步到新结构。

指向分段、谁开谁、文件归属、共用生成器的链接未动。

## C：待办由台账生成

对应规格 C1–C4。

- `scripts/kitlib/todo.py:1`：新命令读取 `issues.json` 和 `work/L<nn>/gaps.json`，生成四块 `TODO.md`；文件头“由 kit todo 生成，不手改”。手写 TODO.md 不覆盖，提示迁移。
- `scripts/kitlib/todo.py:31`：`to=user` 未关闭进“等你定”，写问题、建议与挡住什么、详情文件；已修复且 `regress` 非空按任务分组进“等你验收”；其余未关闭按接收方进“开发中”；已关闭只给数量。
- `scripts/kit.py:43`：新增 `kit todo`。
- `references/rework.md:15`：写台账字段 `quote`、`todo`、`regress`、`evidence_map`，以及 `kit todo` 的四块说明。
- `references/project-layout.md:8`、`27`：项目目录补 `TODO.md` 和 `work/L<nn>/uncovered.json`。

改前：台账没有这些字段，TODO.md 由项目手写。
改后：字段写在 rework 台账节，TODO.md 由命令生成。

正样本：四块分组正确、手写 TODO.md 不覆盖、坏台账格式报错。
真实运行：`v8_c_tests.run()` 全通过。

## D：工具暴露偏差与未覆盖逐个结论

对应规格 D1–D4。

- `scripts/kitlib/coverage.py:1`：新模块。`coverage_issues()` 输出已修复但没有 evidence、已修复但缺 regress、evidence_map 的 hash 与当前地图不一致、交给用户的未关闭条数、TODO.md 比台账旧。`uncovered_issues()` 用 verify.json 的 `reasons[].object` 对照 uncovered.json，缺对象或有问题没登记条目都报出。`completion()` 提供 G9 完成信号，不改 passed 和 C7。
- `scripts/kitlib/manage.py:658`：`kit status` 新增“问题清单”一块，只列数量和偏差，明细指向 TODO.md。
- `references/check-contract.md:3`：写“未覆盖不算通过；交付须逐个结论，不得整组以支持范围放过”。
- `references/steps/G9-delivery.md:40`、`:61`：G9 完成口径改为 passed 为 true，或只因静态未覆盖且逐个结论覆盖、有问题都修好；拍板消息写明未覆盖数、结论位置和查出问题数；自查加“交给本线的条目在 kit status 问题清单里没有偏差”。C7 和 passed 照原样报告。

正样本：每个 unsupported 对象都有结论后可完成，passed 仍按原值报告。
坏样本：四类状态偏差各一个；uncovered.json 缺对象、有问题没登记条目都报出。
真实运行：`v8_d_tests.run()` 全通过。只读项目样本输出：

```text
verify_unsupported_checks 3 objects 371
checks [('A5', 297), ('A6', 72), ('S2', 2)]
declared_verdicts 0
status_issues ['已修复但没有 evidence：61 条',
               '已修复但缺 regress 字段：94 条',
               'TODO.md 比台账旧：跑 kit todo']
uncovered_issues ["uncovered.json 缺 371 个对象的结论：S2:…、A5:brush:2740"]
```

这些是项目当前台账的真实偏差，不是 Kit 测试失败；本次没有替项目补写台账或 uncovered.json。

## 范围边界

“不在本批”的四类内容未做：A5 不认识实体类和 alphatest 误判、三份台账合并、长期不更新提醒、项目已有条目和 AGENTS.md/TODO.md 的迁移。没有写项目名、关号或项目条目编号进 Kit 规则正文；没有合入 main，没有推送，没有启动游戏。
