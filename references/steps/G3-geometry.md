# G3 几何（每关一次）

知识入口：`kit kb list --step G3` 查看紧凑索引；机制实施前 `kit kb search <机制/类名>`、`kit kb show <id>` 读完整前提、做法、变体、限制和证据。实际采用与接班追溯见 [kb.md](../kb.md)。

**目的**：把结构体和开放区建成 brush 几何，同时记下每个构件是什么、该不该换。这一步只有脚本门槛。

## 读

spec 里的结构体、开放区、总图；美术规范的预算规则。
遇到门洞斜墙切割、安全屋门、细刺刷子（`vbsp` `SnapVector`）或水体地面机制时，先按需渐进查询知识库：`kit kb list --step G3` 或 `kit kb search <词/类名>`，命中后再 `kit kb show <id>`；未覆盖机制用 `kit game` 查实。

## 做

1. **结构体**：外墙线围成实心体，把空间、楼梯间、门洞、要挖的开口当空腔挖掉；没写的房间自然是实心（门后不建）。
2. **开口与立面壳体**：按 access，walk、view 挖开（view 装玻璃），none 不挖笔刷空洞（保留密封外墙壳体，省 `brushside` 且守 B1/vvis）。**Brush 不挖洞 ≠ 平面贴纸楼**：建筑门廊、雨棚、檐口、窗套、柱廊等立体凹凸层次留给 G5 用模块化 `prop_static` 实例化挂件承接；仅远景或非主角平贴面画在立面贴图上。
3. **竖向和挑空**：楼梯逐跑建踏步（func_detail），踏步上盖一层不画的斜坡碰撞，走起来不颠、AI 寻路顺；踏步和碰撞的做法用 `kit game find` 在原版地图里找楼梯先例，选一处，出处写进生成器注释，材质按部位槽取；往上封堵按 build_risers；挑空通到 to_level 层顶，回廊边建栏杆，采光顶做玻璃；电梯建井道和轿厢。
4. **开放区**：各段按 piece_order 合成；段间接缝不建出口；共用的栅栏只建一次；地面分区、封路、边界、台阶。
5. **范围外**：按预算规则，只沿可玩范围外缘封一圈 playerclip，远处地基不画顶面。
6. **可见性优化**（生成规则，脚本自动放）：
   - 连通室内外的门洞、商铺门口自动加 areaportal，门关着或看不到门里时不渲染室内。前提：门洞两侧的空间必须被墙、楼板完全隔开，没有别的缝；半开放的地方（敞开的商铺门面、没墙的雨棚下）不加，否则编译报错或失效。
   - 不负责挡视线的构件（踏步、栏杆、台阶、柱子、窗台、小构筑物）一律 func_detail，只让墙、楼板、地面切分区。
   - hint：在每个结构体外墙的每个凸角，沿两面外墙的延长线各放一块竖直 hint，高度到外墙顶；开放区不另放。
7. **构件记录**：每个构件按部位槽取材质（白盒阶段每个槽指向一种开发材质），生成时记一行（字段见“交给下一步”）。白盒阶段不用决定换成什么，但“这个要换”从这里就知道。
8. **不静默退回**：没有外观规则管到的可见面，不悄悄退回灰盒；via 记成“匹配失败”，在报告里单列，G5 处理。
9. **看不见的面画 nodraw**：贴地的底面、贴墙的背面、封死的面由生成器画成 nodraw；看不见的整体本来就不建。所以没有“看不见所以留着白盒”的情况。
10. **编译前先过要素表**：设计侧要素表里 `geometry: true` 的条目（凸出、凹进、开洞、改高度的），G3 写完 VMF 就要做到。在 `work/L<nn>/ident.done.json` 写清用什么做的（见 [G5](G5-look.md) 的产物），跑 `kit ident <关号> --vmf <VMF> --step G3`，过了才编译。没过就编译，`kit verify` 只报要素表还差哪几条，不跑技术检查。
11. 预算按美术规范的预算规则；超了先看是哪类构件占大头，优先把高频细碎 `func_detail` 立面构件改为实例化 `prop_static` 模块件减负（不占 `brushside`），远景非主角面再改贴图。本关在 `map_budget_ratio.approved` 里有批准记录的，按批准的 `ratio` 判；没有记录的，超了就是超了。
12. **生成器分公共和每关两部分**：只对这一关成立的处理放在这一关自己的文件里，不在公共代码里按关号分支；`kit.local.json` 的 `verify.generator` 按 common、levels 写（[sessions.md](../sessions.md) 的“多条生成线共用一个生成器”）。生成器每次写完 VMF 跑 `kit inputs <关号> --vmf <VMF> --used <这一关读过的待决定项>`，记下这张图用到的标准值，kit verify 的 F1 只在这些值改了时判过期。回归、试验和临时编译不写 `build/L<nn>/`。
13. **禁止篡改设计几何混过检查**：严禁为通过 `kit verify`（如 W1–W4、D1）删墙、在墙或房间里挖大块空洞、撑大门洞设计宽度、抬高/下沉设计物件或把设计构件换成占位方块；遇到设计本身卡死或放不下时，必须保持原几何并登记 `gaps.json` 交回设计，不得修改覆盖检查放过登记了 gap 的元素。

## 产物

`build/L<nn>/instances/<结构体>.vmf`、`build/L<nn>/<地图>.vmf`（内部中间产物，不对外交付）、`build/L<nn>/<地图>.inputs.json`、`build/L<nn>/report.json`、`build/L<nn>/stamps/G3.json`。

## 交给下一步

**构件记录** `build/L<nn>/parts.json`（脚本，每次生成整份重写）：每个 brush 构件、每个模型、每个实体（G4 并入）、每个挖出的空腔一行。字段：

| 字段 | 内容 |
|---|---|
| element | elements.json 的 key，或 null |
| owner | 结构体或开放区 id，每行都填 |
| made_by | design（对应设计元素，element 必填）；shell（结构体外壳和实心部分：外墙、楼板、屋顶、挖空后剩下的内墙，element 为 null）；generator（生成器自己加的 areaportal、hint、外缘 playerclip、远处地基，element 为 null，另写 what） |
| slot | 部位槽：外墙、门扇、可翻越物…… |
| asset | 现在用的材质或模型 |
| via | 按类 / 按 key / 无外观 / 匹配失败（见 [G5](G5-look.md) 的外观规则） |
| rule | 用到的外观规则 id（见 G5） |
| status | 白盒 / 凑合 / 成品 |
| 位置和外包盒 | G10 按坐标反查用 |

原文标签和类别从 elements.json 取，不另存。element 不在 elements.json 里的行，只允许 made_by 为 shell 或 generator。给人看的 `PARTS.md` 按部位槽和状态汇总（例：“门扇 N 个，白盒 a、成品 b”），匹配失败的单列。

## 完成

- **`kit verify <关号> --step G3` 通过**（[verify.md](../verify.md)）：地图比生成器和设计新、BSP 比 VMF 新；无漏点、vbsp 日志没有 bounds out of range、世界范围和笔刷面数在上限内、vbsp 没丢模型；玩家从起点走得到终点和设计路线上每个点、过道净宽够；开门后门洞净宽净高够。生成线自己写的检查只作自查，不作完成依据。
- 坐标在 ±(16384 − map_margin_u) 以内（[engine-facts.md](../engine-facts.md)）。
- 可见性：vis_ratio（每个分区平均看得到的分区数 ÷ 分区总数）低于 decisions.json 的 vis_ratio_max，kit verify 的 X1 在跑过 vvis 的地图上查；第一次实测后由生成线填暂定值、写 why，不问负责人；超了才由 AI 看是哪一片出了问题，改法写回生成规则。
- **`.prt` 膨胀预警（X2）**：vbsp 之后、完整 vvis 之前，`kit verify` 会读取同名的 `.prt` 与 `work/L<nn>/prt-baseline.json` 对比；若出现 X2 `WARN` 提示某坐标局部 portal 暴涨或碎裂，先排查是否误切了 world brush 或漏转 `func_detail`，再决定是否跑完整编译。
- **覆盖检查**（脚本）：kinds.json 里 need 含 look 的 key，加上 spawn（对应 info_target）和 event（对应 logic_relay，G4 后查），在 parts.json 里至少有一行。space 对应生成器挖这个空腔时记的一行；access 为 none 的 opening 对应它所在外墙立面那一行（立面行写上它覆盖的 opening key），不另要一行；link 对应它指向的那扇门，不另要一行；同一个轮廓的 shown_structure 在任一段有一行即可。没有的单列，“不建”的写理由，其余算错。
- 日常迭代用快速档（vvis、vrad 都 -fast），完整编译只在 G9 交付和发布前跑。先快速档后完整编译（[verify.md](../verify.md) 的“快速档和完整编译”）：带外观和摆件快速编译，`kit verify <关号> --step G3 --build quick` 除“待完整编译”的项以外全过，才开始完整编译；完整编译后再跑一次 `--build full`。G3 还没有外观和摆件，快速档的 Q1、Q2 从 G5、G6 起才查。

## 常见坑

- 凹进和细碎立面装饰全用 brush 挖出来，面数暴涨（应保持简洁密封外墙刷体，立体层次在 G5 用模块化 `prop_static` 挂件承接，远景再画贴图）。
- 改成 func_detail 不减 brushside。
- 斜放的楼每个面都会多出 bevel 面（朝向由 D1 定，代价已算进预算）。
- 范围外的 playerclip 和地基填满整个外包矩形，大量面数浪费在玩家到不了的地方。
- 没有 areaportal、hint，几乎每个分区都看得到整张图：完整 vvis 很慢，帧率有风险。
- 生成器知道每个面是什么、该不该换，却不记下来：精修只拿到“还剩多少面白模”，哪些东西、该换成什么全靠人想起来。
- 按名字关键词匹配，没匹配上就悄悄退回灰盒。
- areaportal 两侧没封严：编译报错或失效。
- 要素表还没做到就编译，靠 kit verify 一轮一轮找还差什么：编译是查做错的，不是查做没做；先 `kit ident` 过了再编译。

