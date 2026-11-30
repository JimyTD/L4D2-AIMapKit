# Kit v4 verify 修订交付对照（2026-11-30）

本批只实施已批准的 V1/V2/V3。审核入口是本文与三个分项提交；尚未合入 main，也未推送。

## 冻结输入与工作区

- 规格：关联项目 `issues/KIT-REVISION-PROPOSAL-20261130-v4.md`，冻结项目提交 `06e0e0c`。
- 规格 SHA256：`3a08be5ca2994d7feb57194fb61d2343f0f8c8d750cdc174b23d4106a902ab82`，开工已核对。
- Kit 基线：`main=04ac045bc75249d6439c2084234406147c206750`，开工工作区干净。
- 隔离工作区：`C:/Users/jimygong/.codex/worktrees/kit-v4-verify-fixes/L4D2-AIMapKit`。
- 分支：`codex/kit-v4-verify-fixes`。
- 实现 HEAD：`1cd90cb7beaa496b19da8a70bbac652f87f19b1b`；最终交付 HEAD 以提交本文后的 `git rev-parse HEAD` 为准。
- Python：使用关联项目既有 `.venv/Scripts/python.exe`；设置 `PYTHONDONTWRITEBYTECODE=1`、`PYTHONIOENCODING=utf-8`。未安装或修改依赖。
- 隔离工作区复制了原 Kit 被忽略的 `scripts/forbidden.local.txt`，用于原有洁净检查；该文件不提交。

## 分项实现与样本

| 规格 | 分项提交 | 改动文件 | 满足方式与正/坏样本 |
|---|---|---|---|
| V1 中文实体文字写报告崩溃 | `0ea0f89e98c1e864dfeb20425055821739498363` | `scripts/kitlib/vmap.py`、`verify.py`、`verify_v4_tests.py`、`selftest.py` | BSP 实体读入后统一还原键、值及 I/O 字段；VMF 先解析 Keyvalues，再按同一路径还原。VMF 模型资源扫描也保留非法字节。最小 BSP/VMF 中文 hint_caption 与原文一致；非法 `0xff` 加字面 `\xff` 样本不崩溃，`raw_hex` 可还原并区分原始字节。检查 object-facts.json、verify.json、verify-quick.json 与 VERIFY.md 均可写出。另覆盖中文实体键和全部 I/O 文字字段。 |
| V2 H1 过滤器误判未覆盖 | `12b4309508435dd5787febf742dc92f691757bdf` | `scripts/kitlib/verify.py`、`verify_v4_tests.py` | 依据原版 FGD 的 team/name/class/multi 语义递归静态解析，接入真实 H1 几何检查。team=2/Negated=0 通过；team=3/Negated=0、team=2/Negated=1 排除生还者，H1 几何覆盖不足时失败。覆盖 class、全匹配 name、AND/OR、组合取反。找不到、同名多实体、未知类型、非法键值、循环引用等均明确未覆盖。H3 始终运行待验。 |
| V3 H2 凹分区剖分缺失 | `1cd90cb7beaa496b19da8a70bbac652f87f19b1b` | `scripts/kitlib/watercheck.py`、`verify_v4_tests.py` | 用约束 Delaunay 三角化完整剖分 Polygon/MultiPolygon，并以三角形并集与原分区的对称差面积验证误差 ≤ ERROR_U²。凹样本旧算法缺口约 30 平方单位，新剖分完整；带洞、分离分区通过；自交报不支持。初始剖分超过 4096 单元仍报未覆盖；保留凸体 64 平面、差集 4096 单元、ERROR_U=.001u。水平/高度水柱缺口仍存在，实际 H2 检查报失败。 |

## 验证命令与真实结果

以下命令在隔离工作区运行；`<PYTHON>` 指上述既有项目 Python，`<PROJECT>` 指关联项目绝对目录。终端日志放系统临时目录，不进入 Kit。

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONIOENCODING='utf-8'
& <PYTHON> scripts/kitlib/verify_v4_tests.py
& <PYTHON> scripts/kit.py --project <PROJECT> selftest
& <PYTHON> scripts/check_clean.py
git diff --check
git diff 04ac045bc75249d6439c2084234406147c206750 --check
& <PYTHON> scripts/kit.py --project <PROJECT> verify 3 --build quick
```

- 新增可执行回归：11 个测试全部通过，退出码 0。测试内部另含多个正/坏子样本。
- 全量 selftest：退出码 **0**，`selftest: 全部通过`，没有 NOTE/跳过或 FAIL/MISS。包括原有地图、release/nav 样本，既有 33 个修订单元测试及本批 11 个单元测试。日志 `$env:TEMP/kit-v4-selftest.log`，SHA256 `60c0cdb1b92ce30524f6f5773be33f99c56bb67975ddb1da85b081b1ca9aed5e`。
- `scripts/check_clean.py`：退出码 **0**，21 个禁用词 + 模型名检查，138 个受检文件通过（含交付文档）。
- `git diff --check` 与基线至交付的全部差异检查：退出码 **0**，无空白错误。

## L03 当前快速 BSP 验收

运行实现 HEAD `1cd90cb`，到 G9 的完整默认检查组，未用 `--only`。当前项目有其他专业会话的并行修改，本线未编辑其源文件。

- 输入 BSP：`build/L03/<map>.bsp`，160113060 字节，SHA256 `5fa28d1500146d5dcadad6f50b7d939b538beeeadd4a3f4072312f647ed0b1cd`。
- verify 耗时约 45 秒，报告正常完成，无 UnicodeEncodeError/Traceback；中文 hint_caption 在 object-facts.json 中正常可读，`entity_encoding=[]`。
- H1：`state=pass`，3 个适用对象、3 个覆盖，0 条失败。
- H2：`state=pass`，7 个适用对象、7 个覆盖，0 条失败。
- H3：`state=pending_runtime`；实际游水、移动、伤害与淹死未由静态检查代证。
- 整关命令退出码 **1**，`passed=false`：968 条错误、2 条提醒、0 项静态未覆盖；快速档另有 C6/C7/G1/X1 待完整编译。失败分布：F1=2、W4=1、I1=1、S2=1、A5=887、A6=43、P1=16、P2=2、P4=15。本批未修改这些检查判定或项目内容。
- 本次正常写出的项目报告：`work/L03/object-facts.json`、`verify.json`、`verify-quick.json`、`VERIFY.md`。终端日志：`$env:TEMP/kit-v4-l03-verify.log`。
- 验收报告 verify.json SHA256：`5bf1a89699945750555094edd46cfadf071941ccfcff85fe3e2a628efc1c59ff`；并行项目会话后续重跑可覆盖报告，本文记录本次结果。
- 验收后并行生成会话在 19:00（北京时间）替换了 L03 BSP，随后观测到 160300612 字节、SHA256 `71cc4b05491a65950350b8c8ba19ceef195534bacd95f9537dc73d72a5c00116`。上述通过结果绑定本次 18:52 核验的 `5fa28d15…` 输入，不能套用到后续重建版本；按规格仅执行一次实图验收，未抢写其他会话正在更新的产物。

## 支持边界与交接

- V1 针对实体读入文字；非法 UTF-8 用反斜杠字节转义显示，报告额外保存 source/field/display/raw_hex。显示文本本身不承担唯一编码，原字节以 raw_hex 为准。实体规范化发生在生成名称索引和报告事实之前。
- V2 生还者静态身份为 team=2、classname=player。team 仅接受 FGD 的 2/3；省略键按 FGD 默认 team=2、Negated=0、multi filtertype=0。class 支持精确名和单个末尾 `*`；name 仅 `*` 能证明覆盖全体生还者，其他依赖运行 targetname 的表达式明确未覆盖。multi 仅处理原版 Filter01–Filter10，任一子项未知仍标未覆盖，不用布尔短路吞掉缺证据。初始没有 filtername 的 trigger_hurt 保持无过滤器语义。实际运行启停和伤害仍待人工验证。
- V3 当前环境 Shapely 2.2.0 / GEOS 3.14.1 已支持约束三角化；能力需要 Shapely 2.1+ / GEOS 3.10+，能力缺失时明确报不支持，不回退到已知有缺口的旧算法。维持现有几何误差和 4u/36u/98% 伤害触及判定。
- 全量自测的样本与编译产物放临时项目；没有启动游戏或专服，没有改游戏目录、项目源文件或依赖。main 未变更，不合入、不推送。
- 完成后向已授权的总控回报工作区、分支、三个分项提交、交付提交、测试真实结果与上述边界；本文仍为审核与交接依据。
