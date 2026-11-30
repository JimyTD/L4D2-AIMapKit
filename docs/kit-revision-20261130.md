# 五包修订实施交付（2026-11-30）

实施依据为已批准的议案 v2，内容 SHA256 为 `18dbf54f6a1cce00b3cd310f0197cef55f7e5948a84641d44debb33feb55c59a`。基线为 `3a9f887168b3c03a7d65843887ee2951d5c53e8a`。以下说明 Kit 的实现与隔离测试，不代表任何实际地图已经重验、运行通过或获得交付拍板。

## 五包对照

| 包 | 实现与消费入口 | 提交/相关文件 | 验收证据 |
|---|---|---|---|
| 一：发布资源 | 收集可读开发散装资源；重新打开最终 VPK 与每张包内 BSP，核验只读本图内嵌、插件与锁定原版层；插件根、BSP 根和静态核验实际读取的资源内容必须一致；MDL/伴随 checksum 单独验证 | `df44966`，及本提交回归修正；`closure.py`、`release.py`、`resource-closure.md` | 缺伴随/PHY、贴图、被引用脚本、根/配置 hash 不同、开发散装不能补最终包、官方覆盖与可选伴随、动态依赖公开、真实打包安装与二次版本登记 |
| 二：对象能力 | 母表来自完整实体、static props 与原始刷体；可见网格、真实 PHY、hull 配置、原始 brush 与有效碰撞分别记录；A5 核配置/明确要求，A6 比同一 XY 暴露上表面，A7 保留实际运行未知 | `a7badca`，及本提交配置/覆盖修正；`capabilities.py`、`vmap.py`、`verify.py`、`capabilities.md`、G6 | 有形件无碰撞、缺 PHY/未知解析、整盒盖台面、同 XY 高背板、台面文件箱、关联替代阻挡、平面贴纸、冻结/碎屑配置、brush 默认、multiplayer 未覆盖、刷点运行未知 |
| 三：知识采用 | 复审既有 11 条条目，事实/前提/建议/变体/证据分开；show 默认完整；采用内容 hash 和不可变旧版本保存在已有产物；status/接班提示独立于 ack；删除、撤回也提示 | `ec62624`，及本提交入口/兼容展示修正；`kb.py`、`manage.py`、`kb/entries`、`kb.md`、SKILL、sessions 与步骤页 | 缺步骤不猜阶段、完整展示关键参数、检索变体、采用/共用消费者、无关新增不影响、已采用内容变动、ack 后仍提示、删除、旧版本可查 |
| 四：水与伤害 | 可选绝对米值 `water.bottom_m/surface_m` 不改 `elev_m`；真实凸水体逐体扣除声明水柱；H1 按真实竖直触及投影保持既定高度条件与 98% | `bb0af4a`，及本提交非有限参数回归；`area.py`、`watercheck.py`、`verify.py`、`format/area.md` | 完整水柱、漏高度段、无水/SOLID、带洞分区、非法声明、斜触发体不被 AABB 放行、薄体合法触及、对象 flags/禁用/伤害参数不符 |
| 五：报告/运行/NAV | `kit.verify/2.0` 独立状态、计数、规则/相关依赖版本与实际输入内容；发布按实际步骤消费必验集合；运行记录只核完整性/依赖继承；NAV 锁定来源、双清单、目标版本、收回凭据与逐文件清理重试 | 本提交；`checkcontract.py`、`runtimeproof.py`、`nav.py`、`release.py`、`check-contract.md`、`nav-transfer.md`、G10 与发布模板 | 零覆盖/混合未覆盖/旧 true/缺规则/过期规则/实际输入改变、缺 FGD 不伪称 I/O 已验、共享依赖变化、显式新包覆盖旧 build、任务冲突、目标更新、写入失败保留、部分删除重试、新 NAV 再变保护 |

本提交同时收口前四包的回归修正，使最终包内有效资源与静态报告实际资源一致，避免同 BSP 搭配另一版模型/PHY 却继承旧核验。没有新增五种机关拓扑硬检查、模型名豁免、物理数量配额或尺寸 noclip 规则。

## 验证命令与结果

以下命令在隔离 Kit 根目录运行，使用现有项目 Python 与既有依赖。所有地图、VPK、假游戏目录和测试安装目录均在系统临时目录中。未启动游戏或专服。

```text
<project-python> scripts/kit.py --project <associated-project> selftest
<project-python> scripts/kitlib/revision_tests.py
<project-python> scripts/check_clean.py
git diff --check
git diff --cached --check
```

- 首轮全量 selftest：退出 0；原有设计/交接/状态/几何/地图/发布/NAV 样本及当时新增 25 项 unittest 全部通过。
- 收尾配置与覆盖修正后：新增 28 项 unittest 退出 0；原有 good 样本定点重新生成、编译和核验退出 0。
- 最终冻结实现后的全量 selftest：退出 0，全部通过；原有所有回归及新增 28 项 unittest 全过，没有依赖缺失或样本跳过。实际日志 `kit-five-revision-selftest-ready.log`，SHA256：`2bb840e388c4b7f206a5156c31e3632f04210c2238220aed4be8b6527c49c531`。
- check_clean：退出 0，21 个项目禁词及模型名规则，133 个 tracked/staged 文件通过；工作区与暂存差异检查退出 0。

首轮通过后，补充 brush 默认/触及语义、未知 brush 覆盖、multiplayer 自动模式未覆盖、刷点运行未知、A6 解析未知传播及实际 FGD 输入绑定。中间诊断失败/中止的日志不作为最终通过证据。

完整刷体审计补齐了 `info_changelevel` 的触及体配置解释：FGD 的 Disable Touch 与原有换关实现支持这一类级前提，不把 contents=SOLID 当实体阻挡。补齐后定点真实两关发布（含第二版登记）退出 0，最终全量发布正/坏样本全部通过；换关实际运行仍待验。

执行策略拒绝清理隔离 Kit 中既有 ignored 字节码缓存（返回 blocked by policy）。缓存未暂存或提交；BSP/VPK/NAV、假游戏及测试安装产物均在系统临时目录，未写入正式项目地图目录。后续测试已设置 `PYTHONDONTWRITEBYTECODE=1`。

## 实际支持范围

- **资源**：正常 Source VPK/BSP 命名空间；BSP 实体、static props、材质、overlay、插件配置与显式入口；常规 MDL 渲染伴随/各皮肤材质/include model；常用 VMT 纹理键/include；字面量 VScript Include/Precache。模型伴随文件不能自由跨版本拼接。原版身份由已核实来源证据与全 VPK 分片内容锁定，不扫描整个开发机游戏目录作原版声明。
- **模型/碰撞**：刚性默认 body/LOD0 的 MDL+VVD+DX90 VTX 网格、真实 PHY 凸片、可重建凸 brush 与 blocker box。A5 从完整母表筛实际静态碰撞能力对象与明确要求，未知配置保留未覆盖。原始 brush contents 不能替代实体模式，已支持的触及体不当阻挡体。武器/物品刷点生成物另列 A7 运行未知。
- **局部表面**：每个近水平三角形三个样点，同 XY 比暴露最上表面与包含它的碰撞跨度。报告采样半径；4096 样点或 100000 三角以上、开放/非默认 body/动画/解析异常为未覆盖。hull 是已配置回退，不能冒充精确 PHY。
- **替代碰撞**：只认已有设计元素的关联命名族；复算可见网格顶点与三角中心全部覆盖，并报告样本数和关联对象。附近墙体不自动算替代。
- **水/伤害**：有限平面构成的凸 BSP 体、可完整三角化的分区与洞；水柱做真实三维差集，不按平均体积比例。几何误差 `0.001u`、单体平面上限 64、差集单元上限 4096；超过范围为未覆盖。H1 保持 `hi_z > z+4u`、`lo_z <= z+36u` 和 98% XY 阈值，不要求每层填满高度带。
- **运行记录**：核对包/BSP/NAV 版本、起始条件、操作、预期、实际、证据、依赖 hash 和范围证据；缺证据旧 PASS 不迁移，共享依赖改变则定点待验，范围不明待分析。该模块不判断测试是否真实发生或替代人工验收。
- **NAV**：只管 BSP/NAV 文件流转、任务身份/目标冲突保护、成功收回后的清理重试。保留人工游戏内方法；不解析、生成 NAV，不修连接，不验证 AI 行为。

## 兼容与未覆盖

旧报告的总 `passed=true` 不迁移成新增规则已验。新消费者核查实际步骤的静态必验 ID、相关函数/库版本、BSP/VMF/实例/设计/日志/实际 FGD/已读标准/资源内容。缺失、过期、失败或混合静态未覆盖均拒绝技术通过；G4 测试发布不补仅后续步骤适用的检查。

旧地面缺显式水声明时不自动填深度或重解释 elev。已有 WATER contents 或真实水要求缺声明，报缺静态输入/未覆盖；仅装饰水面不凭名称猜意图。旧 KB 无采用记录明确未建立追溯，不猜历史引用。旧散装 NAV 无本次 stage 绑定拒绝收回/误删，由人工核实现场。

动态脚本、命名声音/音景、运行物品变体、动画/父子变换、自定义碰撞组、multiplayer 自动/非实心模式、复杂破坏替代关系、复杂伤害启停与未支持几何均公开未覆盖或运行待验。已知硬错误不能借用途未知降级；缺必要静态证据不能为兼容旧地图而豁免。

## 交付停顿

本地审核分支 `codex/kit-five-package-revision` 交总控审核待合入。关联项目的地图、标准、审批、正式 build、NAV 与反馈待办均未由本修订线修改；本次不关闭它们的历史问题，不宣称实际地图技术重验或运行通过。后续内容修复、实际项目重验与用户触发的试玩/发布不属于本次 Kit 实施交付。

## 相对基线的完整文件清单

以下 50 个路径由 `git diff --name-only 3a9f887168b3c03a7d65843887ee2951d5c53e8a` 核对，覆盖前四包与本提交：

```text
SKILL.md
assets/project-template/RELEASE-GUIDE.md
docs/kit-revision-20261130.md
kb/entries/changelevel_temp_finale.json
kb/entries/door_clearance_envelope.json
kb/entries/elevator.json
kb/entries/noclip_decoration_alignment.json
kb/entries/saferoom_door.json
kb/entries/scavenge_respawn_items.json
kb/entries/text_overlays_decals.json
kb/entries/vbsp_snapvector_sliver.json
kb/entries/vehicle_tracktrain.json
kb/entries/water_slow_and_lethal.json
kb/entries/weapon_spawn_physics_support.json
references/capabilities.md
references/check-contract.md
references/format/area.md
references/kb.md
references/nav-transfer.md
references/release.md
references/resource-closure.md
references/sessions.md
references/steps/D0-detail-prep.md
references/steps/D2-structures.md
references/steps/D3-areas.md
references/steps/G0-art-standard.md
references/steps/G10-handover.md
references/steps/G3-geometry.md
references/steps/G4-runtime.md
references/steps/G5-look.md
references/steps/G6-dressing.md
references/steps/G7-environment.md
references/steps/G9-delivery.md
references/verify.md
scripts/kit.py
scripts/kitlib/area.py
scripts/kitlib/capabilities.py
scripts/kitlib/checkcontract.py
scripts/kitlib/closure.py
scripts/kitlib/kb.py
scripts/kitlib/manage.py
scripts/kitlib/nav.py
scripts/kitlib/release.py
scripts/kitlib/revision_tests.py
scripts/kitlib/runtimeproof.py
scripts/kitlib/selftest.py
scripts/kitlib/verify.py
scripts/kitlib/vmap.py
scripts/kitlib/vsamples.py
scripts/kitlib/watercheck.py
```
