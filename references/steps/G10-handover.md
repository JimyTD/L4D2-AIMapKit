# G10 人工任务与反馈（每关一次，循环）

**目的**：用脚本列出这一版要负责人做的事和方法；收到反馈按坐标查回数据，分类处理。打包成插件、装进游戏不在这一步，是负责人主动要的发布（[release.md](../release.md)）；试走用的是发布出来的版本。

**静态与运行分开**：kit verify 只证已覆盖的静态必要条件；按钮/机关实际触发、打飞/破坏/拾取、伤害/水体、换关、真实客户端资源加载和联机仍需运行证据。手感、光照、AI寻路、声音、导演节奏、提示与暂定标准也按实际任务试走。见 [报告契约](../check-contract.md)。

## 读

G9 交付的地图；`work/L<nn>/invalidated.json`；`work/L<nn>/playtest.json`；followups.json 里 to 为 playtest、status 为 open 的项（暂定标准）；项目的 HUMAN.md（只写通用方法）。

## 做

1. **人工任务清单**：work/L<nn>/human-todo.json 与已有 playtest/交付记录，每项写 id、任务编号、所回归的问题条目编号 issue_id（issues.json / gaps.json 的 id；常规试走可为 null）、key、视点、result、包/BSP/NAV内容指纹、起始条件、操作、预期、实际和证据；未验保留 null。范围从 invalidated.json、playtest.json、followups.json 和 verify 的运行待验推导。返工优先定点重验；共享脚本/模板/碰撞/触发链依赖未变且范围证据完整才继承旧 PASS。范围不明先分析，不能只凭 key 未变，也不一律整图重玩。字段与记录核验见 [报告契约](../check-contract.md)。
2. **暂定标准试走确认后**：不写 followups.closed.json。登记一条交给这一项归属方的问题（decisions.json 填了以后的修改归总控，见 [sessions.md](../sessions.md)），由归属方把这一项改成已定、写 why，跟进项随之消失。负责人确认的结果是“先不改成已定、只是这次验过”的，把结果记进 human-todo.json 和生成线日志，跟进项保持 open（写进 followups.closed.json 的话，这一项以后改成已定时 `kit spec` 会报 key 对不上）。
3. HUMAN.md 只写通用方法（怎么生成导航、怎么用测试视点、怎么记坐标），不写某张图的清单；每张图的清单只在任务清单里。写进游戏 `left4dead2/cfg/` 目录的文件必须纯 ASCII，包括视点、进图和导航 cfg；`kit nav stage` 复制视点 cfg 前按字节检查，非 ASCII 报文件与首个字节偏移并拒绝复制，不改写项目源文件。
4. **收到反馈**：验收回归不通过的，对应问题条目退回“待处理”，按 [sessions 问题登记](../sessions.md#问题登记) 的“重开”规则处理，同时照下面的方式登记反馈。按 getpos 坐标用构件记录查到设计元素的 key（坐标查构件脚本做出来之前，由本步 agent 用 parts.json 的外包盒找包含这个坐标的行，找不到就取最近的三行），写进 `work/L<nn>/feedback.json`；按 [D7](D7-handoff.md) 的 affects 规则分类：为空的生成线自己改，只重跑受影响的部分；非空的写进 gaps.json，在本段拍板点交设计。
5. 任务清单里每项都要有结果：通过，或对应一条反馈。验收回归通过的，由发现方按 [sessions 问题登记](../sessions.md#问题登记) 关闭对应条目；发现方是用户时，总控按用户的验收结果代为改状态。

## 交给下一步

gaps.json 里交给设计的条目；负责人通过 `kit nav stage <关号>` → 游戏内生成/修补 → `kit nav collect <关号>` 收回并清理散装文件后的导航网格 `nav/<地图>.nav`（走 Git LFS 提交，无需重编 BSP，重跑 `kit release` 即可打进 VPK；多机/协作者分发 `.vpk` 走仓库 Release 附件，不把 `.vpk`/`.bsp` 塞进 Git LFS）。

## 完成

human-todo.json 里 result 没有 null；交给本线的问题都已关闭（需要验收回归的已通过），交给设计的都已写进 gaps.json 并在拍板点交出；负责人说可以后，按 [G9](G9-delivery.md) 的写法写一行“[拍板] L<nn>/G10”。

## 常见坑

- 每张图的事件表、导航属性表、主路线手写在 HUMAN.md：设计一改就过期，没人发现。
- “按坐标找数据”没有脚本：只能靠 AI 自己推。
- 返工后让人整关重走。
- 把静态必要条件通过写成按钮/事件/换关已运行通过；运行反馈按实际版本和证据登记，静态缺口在停顿点交 Kit 修订线。
- 暂定标准试走后写进 followups.closed.json，以后改成已定时 `kit spec` 报错。

