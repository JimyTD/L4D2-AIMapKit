# Kit 修订 v8 交付对照（2026-12-01）

**工作区**：`C:/Users/jimygong/.codex/worktrees/789a/L4D2-AIMapKit`
**分支**：`codex/kit-v8-rework`
**基线**：Kit `main` `799f574`
**规格**：批准规格 `KIT-REVISION-PROPOSAL-20261201-v8.md`（关联项目只读，已在上方记录工作区与基线）

开工核对 SHA256 `12A1AA8…E3C51`，与批准规格一致。中途规格追加后重新核对项目提交 `ae059d9`、SHA256 `CAB7FC8D…F8EB`，与新规格一致。追加只改 A2 和“谁开谁”，其余范围不变。

## 交付复核退回后的追加修订（2026-12-01）

总控复核退回 1–9 条后，在同一分支追加修复。以下九条是追加修订的逐条对照；前面原有 A/B/C/D 分项和搬移对照保留。

### 1. 全量自检跑法、测试隔离与结论更正

- 涉及行：`scripts/kitlib/agents.py:8`、`47`、`56`；`scripts/kitlib/todo.py:15`、`43`、`64`、`88`、`96`；`scripts/kitlib/coverage.py:14`、`28`、`36`、`69`、`84`、`94`；`scripts/kitlib/manage.py:484`、`664`；`scripts/kitlib/v8_a_tests.py:29`–`44`；`scripts/kitlib/v8_c_tests.py:43`–`73`；`scripts/kitlib/v8_d_tests.py:31`–`72`。
- 对应规格：交付与验收“新命令和新检查加 selftest 正、坏样本”“原有全量 kit selftest 通过”；A3、A4、C3、D1、D2。
- 改前：三个新测试改环境变量 `KIT_PROJECT`，但 `project.root()` 有 `lru_cache`，仍指向 `--project` 给的关联项目；测试因此会读写关联项目。交付对照误写“基线既有失败”。
- 改后：三个命令模块都接受可选的显式 `project` 路径；测试把临时项目路径直接传进去，不再改环境变量。`kit agents`、`kit todo`、`kit status` 的常规调用仍走 `root()`，用法不变。
- 正样本：三个测试共 18 项全过；全量自检 172 项 `OK`、0 项 `FAIL`/`MISS`，最后输出 `selftest: 全部通过`，退出码 0。
- 坏样本：回归前总控复现 `v8_a_tests` 在临时文件上读到真实项目 AGENTS.md，报 `ValueError`；回归后同一测试在临时项目内闭合，不再写关联项目。
- 真实运行：按 v7 方法 `& $python scripts/kit.py --project $projectRoot selftest` 跑两次，退出码均为 0。测试前后保存关联项目的 `git status --short`：第一次为 121 行，逐行新增 0、删除 0；第二次运行中另一条后台任务继续修改关联项目，不能据此证明“整个项目 status 前后不变”。可证的是 `AGENTS.md` 和 `TODO.md` 自始至终没有出现在 status 中，三个测试的子进程命令行都指向临时目录，没有写关联项目。
- 更正：本文下方旧记录中“退出码 2”“基线既有失败”“原有发布样本后段报错”的说法不成立。此前没有加 `--project`，跑法错误；按 v7 方法基线也照常通过。旧日志和结论保留在文末，仅作错误记录，不代表验收结果。

### 2. 会话标题统一为短标题

- 涉及行：`references/sessions.md:15`–`18`、`42`。
- 对应规格：A2 规格追加“会话标题用短标题，开场白只写在正文”。
- 改前：四段画像写“按会话标题‘<项目简称> 总控’/‘<项目简称> L<nn> …’认出自己”，同一页接力规则写项目简称不进标题，互相矛盾。
- 改后：四段分别写按短标题“总控”“L<nn> 设计①/②/③”“L<nn> 生成①/②/③”“L<nn> 修订”认出自己；“谁开谁”沿用原句，只保留短标题说法，不另加句子。
- 正样本：`kit agents` 生成块内四段画像与接力规则一致。
- 坏样本：全仓检索没有 `<项目简称> 总控` 或 `<项目简称> L<nn>` 的现行画像规则。

### 3. C2 规则补进 review.md

- 涉及行：`references/review.md:15`。
- 对应规格：C2“停顿点消息里‘要你定的’每一条，发出前先登记成条目”。
- 改前：`review.md` 写停顿点消息格式，但没有登记规则；Kit 里找不到 C2。
- 改后：只在“要你定的”原句末尾加：“任何会话的停顿点消息里‘要你定的’每一条，发出前先登记成 `to=user` 条目，按 rework.md 写。”没有增加其他规则。
- 正样本：现行规则在消息格式处可被读到。
- 坏样本：没有新增独立小节或重复登记流程。

### 4. D1 的 regress 空列表

- 涉及行：`scripts/kitlib/coverage.py:43`–`45`；`scripts/kitlib/v8_d_tests.py:42`、`53`–`55`。
- 对应规格：C1“不需要运行确认的写 `[]`”；D1“已修复但缺 `regress` 字段”。
- 改前：`regress: []` 被当成缺字段，且同一类问题报两次。
- 改后：只有字段不存在或类型不是 list 才报“缺 regress 字段”，只报一次；空列表是合法值。
- 正样本：`v8_d_tests` 的“好样本：空 regress 不算偏差”通过。
- 坏样本：`v8_d_tests` 的“坏样本：缺 evidence、缺 regress、地图 hash 不一致都报出”通过，缺字段仍报。

### 5. kit todo 的空 regress 条目和字段名

- 涉及行：`scripts/kitlib/todo.py:43`–`53`、`69`；`scripts/kitlib/v8_c_tests.py:16`、`23`、`56`–`60`。
- 对应规格：C3“其余未关闭的进开发中”；C1 字段只有 `quote`、`todo`、`regress`、`evidence_map`。
- 改前：已修复且 `regress: []` 的条目被直接丢掉；代码和测试使用规格外字段 `regress_why`。
- 改后：这类条目按接收方进“开发中”；“等你验收”明细只用 `problem`；测试样本同步删除 `regress_why`。
- 正样本：`v8_c_tests` 的“等你验收按 G10 任务分组，空 regress 进开发中”和“开发中按接收方分组”通过。
- 坏样本：手写 `TODO.md` 不覆盖、坏台账报错仍通过。

### 6. 删除 completion() 死代码

- 涉及行：`scripts/kitlib/coverage.py:110`–`127`（删除）；`scripts/kitlib/v8_d_tests.py:72`（删断言）。
- 对应规格：D3 只改文档口径，不改 C7 和 passed；不新增规格外实现。
- 改前：`completion()` 只读最后一关、没有放行 C7 连带失败、无人调用。
- 改后：函数整体删除，相关测试断言删除；G9 完成口径继续只由 `references/steps/G9-delivery.md` 和 `references/check-contract.md` 表达，不留死代码。
- 正样本：全仓检索 `completion(` 无命中。
- 坏样本：全量自检和三个新测试都不依赖该函数。

### 7. B 项残留

- 涉及行：`SKILL.md:74`；`docs/rework.html:50`。
- 对应规格：B“原本引用这些内容的句子改指向 rework.md，只改指向”；`docs/rework.html` 同批更新。
- 改前：`SKILL.md` 参考表仍写 review.md “处理修改和过期”；`docs/rework.html` 仍写 agent 只按 `references/sessions.md` 工作。
- 改后：参考表只写“交评审、记拍板”；说明页写 agent 按 `references/sessions.md` 和 `references/rework.md` 工作。
- 正样本：全仓检索没有现行链接指向 `feedback.md`、`sessions.md#问题登记`、`sessions 问题登记` 或 `review.md#修改和过期`；只有历史交付记录里的原文引用。
- 坏样本：`docs/kit-revision-v3-20261130.md:9` 命中 `feedback.md`，但它是历史修订记录，不是现行规则或链接。

### 8. Kit 区相对链接

- 涉及行：`scripts/kitlib/agents.py:9`、`30`–`31`；`scripts/kitlib/v8_a_tests.py:31`。
- 对应规格：A1“Kit 区内容只从 Kit 现有原文抽取”；项目 AGENTS.md 可在项目根目录独立读。
- 改前：`agents.block()` 原样复制 `[sessions.md](rework.md)` 等 Markdown 链接，写进项目 AGENTS.md 后相对路径基准变成项目目录，链接断。
- 改后：生成 Kit 区时把 `[文字](路径)` 转成纯文本页名，理由是当前项目 AGENTS.md 放在项目根目录，无法也不应依赖 Kit 目录相对路径；原文义不变。
- 正样本：新增断言“Kit 区不带相对链接”通过；生成块中没有 `](`。
- 坏样本：测试若保留 Markdown 链接即失败。

### 9. 模板清理与 P0 去重

- 涉及行：`assets/project-template/AGENTS.md:1`（删除）；`scripts/kitlib/manage.py:35`–`38`；`references/steps/P0-init.md:7`；`docs/flow.html:96`、`445`。
- 对应规格：A5“kit init 生成 AGENTS.md，删除模板里重复的 6 行规则”；B“docs/flow.html 同批更新”；Kit 精简原则。
- 改前：模板只剩一行“# Kit 区占位”，而 `init` 已直接写 AGENTS.md；P0 第 1 步“骨架包括…项目 AGENTS.md”和“kit init 生成 AGENTS.md”重复。
- 改后：删除占位模板；`init` 复制骨架时显式忽略 `AGENTS.md`，仍直接生成当前 Kit 区；P0 第 1 步合并成一句“复制项目骨架，资料库、待决定列表、`PROJECT.md`、`HUMAN.md`；生成项目 `AGENTS.md`”；flow 页同步。
- 正样本：`kit init` 不依赖模板 AGENTS.md，仍写出完整 Kit 区。
- 坏样本：模板文件已删除，仓库里没有第二份 AGENTS.md 规则源。

## 退回后验证结果

| 命令 | 结果 |
|---|---|
| `& $python scripts/kit.py --project $projectRoot selftest` | 退出码 0；`OK` 172 项，`FAIL`/`MISS` 0 项；最后输出 `selftest: 全部通过`。 |
| 三个新测试单独跑 | 退出码 0；`kit agents` 6 项、`kit todo` 6 项、`kit status` 6 项全过。 |
| `scripts/check_clean.py` | 退出码 0；`clean: 21 keywords + model names, 149 files`。 |
| `git diff --check` | 退出码 0，无空白错误。 |
| 全仓链接检索 | `feedback.md`、已删章节锚点和“处理修改和过期”在现行规则中无命中；仅历史交付记录保留原文引用。 |

关联项目只读核对：第一次全量自检前后 `git status --short` 都是 121 行，完全一致；第二次运行中，另一条后台任务继续修改关联项目，状态从 121 行增长到 155 行，不能据这次证明整个项目 status 不变。两次运行里 `AGENTS.md` 和 `TODO.md` 都没有出现在 status 中；三个测试的子进程命令行都指向临时目录。没有启动游戏，没有推送，没有合入 main。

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
