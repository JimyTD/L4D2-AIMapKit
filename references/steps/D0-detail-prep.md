# D0 详设准备（项目级，只做一次，不拍板）

知识入口：`kit kb list --step D0` 查看紧凑索引；机制实施前 `kit kb search <机制/类名>`、`kit kb show <id>` 读完整前提、做法、变体、限制和证据。实际采用与接班追溯见 [kb.md](../kb.md)。

**目的**：定下所有关共用的尺度目标和分工，避免并行的几关各定一套。这一步只过脚本：这些值用户在看到白模、试玩之前无从判断，试玩后有问题由用户提出再改。

## 做

1. **尺度目标**：用 `kit game measure <原版地图> <笔刷实体类名或模型路径>` 量原版地图的同类空间，包括走廊、门、楼梯、层高、封路高度。量完写进待决定列表里 `step: "D0"` 的项，依据写进 `why`（如 `game:c1m1_hotel ...`），标“暂定”。最低值只给有意做窄的地方用，常规空间按量到的目标做。用法见 [tools.md](../tools.md)。
2. **地面类型清单** `ground_types`：这张地图用哪几种地面，每种写 `id`、能不能走（`walkable`）、默认标高，以及可选的减速（`move`：移速倍率）和致死（`hazard`：`{"trigger": "trigger_hurt", "damage", "damagetype"}`；原版深水致死参考 `c3m1_plankcountry` 的 `death_trigger`，damage 500、damagetype 16384）。看起来不一样的地面分成不同类型（红色跑道、格网铺地、石板路不都写成 paving），可选写 `look`：一句话外观，`kit detail describe` 用它描述地面。
3. **共享结构体**：`kit status` 按规划数据自动列出多关都用到的结构体（衔接安全屋、多关都穿过的），以及“谁先用到谁写”。写入关写外壳和它自己用到的部分；后一关不改写入关的文件，要走得更深就在自己关里写扩展文件（[format/structure.md](../format/structure.md) 的“扩展文件”）。照它的结果写进 `PROJECT.md` 的“共享结构体”。
4. **并行主线**：同时开发几关在 P0 已经问过（`kit.local.json` 的 `max_parallel_lines`）。每关的设计线分三段，第一批设计① 由总控开，在 `PROJECT.md` 的“主线分工”登记每一关现在第几段、归哪个会话。分段、接力和开会话的规则见 [sessions.md](../sessions.md)。

## 完成

待决定列表里 `step: "D0"` 的项都有值，`PROJECT.md` 写了共享结构体和主线分工。`kit status` 自动显示 D0 完成，不需要 `kit approve`。
