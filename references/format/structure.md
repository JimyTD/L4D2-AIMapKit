# 结构体文件 `design/detail/L<n>/structures/<id>.json`

一个可进入的结构体。按“先外壳，再竖向通道，最后只写需要的内部”的顺序组织。每个看得见的结构体都要有外壳；内部只写玩家会走进去或会看到的部分。进不去的房间不写成房间，只在墙上记一扇关着的门。

本页描述规则建筑（平面轮廓加楼层）。不规则结构体用这套格式表达不了，见 [D2](../steps/D2-structures.md)。

## 顶层

| 字段 | 含义 |
|---|---|
| `id`、`level`、`name`、`title` | 文件名同名的 id；所在关号；名字；评审页标题 |
| `outline` | 轮廓 id。轮廓就是外墙线 |
| `grade` | `可进入`（默认）或 `外立面`。外立面只写外壳，`floors`、`cores`、`objects`、`fixtures` 都为空 |
| `frame` | 局部坐标：`origin`（项目坐标里的一个轮廓角点）、`u_angle_deg`（u 轴方向，从正东逆时针）、`corner`（文字说明）。v 轴为 u 逆时针转 90° |
| `frames` | 可选：其他局部坐标 `{id: {origin, u_angle_deg}}`，给不垂直的两翼用。空间、门、物件可以写 `frame` 指明用哪一套 |
| `module` | 交接约定：作为一个 `func_instance` 交付。原点 = `frame.origin`，高度零点 = 1F 楼面，+X = u，+Y = v |
| `storeys`、`storeys_src`、`slab_m` | 每层 `{level, elevation_m, height_m}`，包括不开放的楼层；层高的来源；楼板厚 |
| `shell` | 外壳（必填） |
| `cores` | 竖向通道 |
| `floors` | 内部，只写有内部的楼层 |
| `objects`、`fixtures`、`atmosphere` | 物件三档 |
| `interiors` | 室内意图：每个建出来的空间一条（见下面“室内意图”） |
| `route` | 结构体内的路线 |
| `ident`、`ident_why` | 要素表，见 [common.md](common.md) 的“要素表”。外立面级照样写，只写朝向路线的外壳 |
| `parts` | 可选：拆分文件名列表。每个文件含 `floors`、`objects`、`fixtures`、`atmosphere`、`interiors` 等，核验时合并 |
| `plan_refs`、`plan_deviations`、`questions`、`src_defs` | 见 [common.md](common.md) |

## 扩展文件（共享结构体的后一关）

共享结构体的外壳和坐标归写入关。后一关要走得比写入关更深（写入关没建内部的楼层，或规划里有穿过它的室内段），就在**自己的关卡目录**里写一个同名的扩展文件 `structures/<id>.json`，不改写入关的文件：

```json
{"extends": "design/detail/L<写入关>/structures/<id>.json", "level": <本关>, "remove": ["<写入关里要去掉的元素 id>"],
 "floors": [...], "cores": [...], "fixtures": [...], "atmosphere": [...], "interiors": [...], "ident": [...],
 "objects": [...], "route": {...}, "plan_refs": [...], "plan_deviations": [...], "questions": [...], "src_defs": {...}}
```

- 继承写入关的外壳、坐标、层高和全部内部；不能写 `shell`、`frame`、`frames`、`outline`、`storeys`、`storeys_src`、`slab_m`、`module`、`grade`、`parts`。外壳要改，找写入关。
- `floors` 按楼层合并：空间、门、关着的门按 `id` 新增或替换；新楼层直接加。`cores`、`fixtures`、`atmosphere`、`interiors`、`ident` 按 `id` 合并。`remove` 去掉写入关的元素（比如本关要打开的那扇关着的门）；若去掉了外门，对应 `shell.entrances` 自动移除 `door`/`to` 并置 `state: "blocked"`；继承 `cores[].doors` 中 `id` 或 `to` 被去掉的门同步过滤；被抽空的继承楼层自动移除。
- `objects`、`route`、`plan_refs`、`plan_deviations`、`questions` 只写本关的，不继承。
- 核验和生成都读合并后的结果；扩展文件是本关的拍板单元，不影响写入关的拍板和写入关的 `spec.json`。
- 写入关的文件以后改了，扩展文件的核验会过期，`kit status` 会提示重跑。

## 外壳 `shell`

| 字段 | 含义 |
|---|---|
| `wall_m`、`parapet_m` | 外墙厚；女儿墙高 |
| `units` | 立面单元：`{"type": "window", "w_m", "h_m", "sill_m"}` 或 `{"type": "balcony", "w_m", "recess_m", "rail_h_m", ...}` |
| `facades` | 每段外墙一条：`edge`（轮廓的第几条边，从 0 起）、`side`、`len_m`、`runs`（`{"s": [起, 止], "unit", "count", "levels"}`；`unit: "blank"` 表示实墙）、`src` |
| `roof_boxes` | 出屋面小屋：`{"id", "rect": [u0, v0, u1, v1], "h_m", "src"}` |
| `entrances` | 出入口：`{"id", "edge", "level", "s", "w_m", "h_m", "steps": {"count", "riser_m"}, "door": 内部门 id, "to", "src"}`。没有内部的出入口写 `"state": "locked"` |
| `tiers` | 可选：退台/分段外轮廓列表 `[{"id", "outline", "levels": [...], "parapet_m", "facades", "entrances", "roof_boxes"}]`。`levels` 互不重叠；主 `outline` 与主 `shell` 负责其余楼层，内部空间/外墙门按各自楼层轮廓核验 |

搭建数据的 `shell.edges` 按原外环编号，门窗仍用这些边号。原建筑有内院时，`shell.holes_m` 给出全部闭合内环，坐标与 `edges[].from_m` 同为楼壳局部米。生成墙体、楼板、屋面或判断实体占地时，用外环扣除全部内环。各 `tier` 使用自身的 `edges` 和 `holes_m`。无内环时省略 `holes_m`，旧数据按单环读取。

外壳开口怎么做由脚本推出，写进搭建数据的 `access` 字段：`walk` 表示挖开，后面是能走的阳台；`view` 表示挖开装玻璃，后面有内部空间；`none` 表示画在立面贴图上、不挖。这个字段不手写，要改就改内部空间。

## 竖向通道 `cores`

| 字段 | 含义 |
|---|---|
| `id`、`kind` | `stair` 或 `shaft` |
| `rect` | 局部矩形（封闭双跑楼梯间必填；`open_single` 敞开单跑斜梯不写 `rect`） |
| `depth` | `full`（会走，写 `levels`）或 `visible`（只看得到，写 `visible_levels`） |
| `stair` | 封闭双跑：`run_axis`（`u`/`v`）、`start_end`（第一跑从 `min` 还是 `max` 端起）、`first_flight_side`、`flight_w_u`、`gap_u`、`riser_u`、`risers_per_storey`、`tread_u`、`landing_u`、`floor_landing_u`、`mid_landing_u`。敞开单跑斜梯：`{"style": "open_single", "flights": [...]}`（每跑含 `id`, `risers`, `riser_u`, `tread_u`, `flight_w_u`, 可选 `landing_from_u`/`landing_to_u`/`rail_h_m`, `from`/`to`: `{"level", "space", "at", "normal"}`） |
| `doors` | 每层的楼梯门：`{"id", "level", "to", "at", "axis" 或 "dir" 或 "angle_deg", "width", "height", "state", "kind"}`；被封住的门要写 `five` 和 `cross` |
| `above` | 往上的封堵：`five`、`cross`、`build`（说明）、`build_risers`（实际建几级） |

封闭双跑楼梯门必须开在平台一端，核验两个平台加一跑梯段正好等于楼梯间长、踏步数 × 踏步高 = 层高。`open_single` 敞开单跑斜梯的起终点 `from`/`to` 必须落在对应空间边界上、`normal` 指向空间外侧（`from.normal` 顺梯段、`to.normal` 逆梯段）、起终点水平距离与 `(landing_from_u + (risers - 1) * tread_u + landing_to_u) * UNIT_M` 一致、接入点若设 `doors[]` 须对准端点且落在空间边界上，导出时在 `void_edges_m` 自动扣出梯段口并带出 `normal_m`。

## 内部 `floors[]`

| 字段 | 含义 |
|---|---|
| `level`、`title` | 楼层；说明 |
| `walls.interior_m` | 内墙厚。空间矩形是净空，墙在矩形之间 |
| `spaces` | `{"id", "kind": corridor|room|hall|service|balcony|void, "rects" 或 "poly", "use", "src", "frame", "squeeze", "void", "visible_only", "highlight", "label"}` |
| `doors` | `{"id", "between": [a, b|outside|closed], "at", "axis", "width", "height", "state": open|locked|blocked|event_open, "kind": door|opening|shutter|gate, "src"}`；被封住的写 `five` 和 `cross` |
| `closed_doors` | 进不去的房间的门：`{"id", "on": 空间, "axis", "at", "width", "height", "label"}`。一排同样的门可以写 `{"line", "from", "to", "count", "skip"}` |
| `windows` | 玩法用得到的窗 |

- `squeeze`：有意做窄的一人通道，宽度按 `squeeze_min` 核验。
- `highlight`、`label`：评审页默认显示这一层，房间上标这个名字。
- **挑空 `void`**：写在一个空间最底下那层：`{"to_level", "edge": rail|parapet|wall, "rail_h_m", "top": skylight|slab, "roof_box", "src"}`。上面各层在这块范围里没有楼板，也不能有空间压进来。
- `kind: "void"` 的空间只看得到、走不到，必须和路线上的空间相邻。
- 阳台空间要用 `opening` 对应外壳的阳台开口，并写栏板 `rail: {h_m, five, cross}`。

## 路线 `route`

`{"path": [[层, 空间], ["core", 楼梯 id], ..., "outside"], "must_reach": [[层, 空间]], "must_not_reach": [...]}`。

核验要求：路线上相邻两步之间有开着的门；每个内部空间要么在路线上、要么在 `must_reach` 里、要么是只看得到的空间。

## 物件三档

| 档 | 是什么 | 写到什么程度 | 字段 |
|---|---|---|---|
| 1 互动物件 | 玩家会碰、会触发、会拿的 | 精确点位、朝向、尺寸、实体、互动方式 | `objects` |
| 2 影响走位的构件 | 挡路、挡视线、形成窄口、可翻越的 | 位置和外形尺寸，挡不挡路、能否看穿、能否翻；不写样式 | `fixtures` |
| 3 氛围陈设 | 只看不碰 | 氛围写故事和痕迹（发生过什么、留下了什么）；每个空间是什么房间写进室内意图，摆什么由生成线按用途定 | `atmosphere`、`interiors` |

**`objects`**：`{"id", "level", "in", "at", "yaw_deg", "size_m", "z_m", "kind", "what", "src", "plan", "blocks", "see_through", "vault"}`，再按 `kind` 补字段：

- `yaw_deg` 是模型本地 +X 轴在物件坐标框架中的方向，逆时针为正，0° 指框架 u 轴。
- `face_deg` 是交互面向外的方向（按钮、柜门、招牌正面），使用相同坐标框架。省略时等于 `yaw_deg`。
- 结构体角度相对于该物件所用 `frame` 的 u/v 轴，含显式指定的子框架。世界方向 = `u_angle_deg` + 字段角度。开放区角度相对于项目坐标轴，直接是项目方向。

| kind | 补什么 | 对应原版实体 |
|---|---|---|
| `item_spawn` | `items: [{"entity", "count", "options"}]`，二选一加 `pick: 1` | `items` 里的类名 |
| `button` | `fires`、`face_deg`；需要按住的写 `hold_s` | `func_button` / `func_button_timed` |
| `alarm` | `fires` | 车辆用 `prop_car_alarm`，其他用按钮或触发区 |
| `saferoom_door`、`event_door` | `door`（门 id）；`event_door` 还要写 `opened_by` | `prop_door_rotating_checkpoint` / `prop_door_rotating` |
| `clutter_block` | `cross` | 静态道具加玩家阻挡 |
| `prop` | 可选 `fires` | 静态或物理道具 |
| `fire` | `damage` | `env_fire` |
| `elevator` | `stops`（停靠的层号列表，如 `[1, 3]`）、`shaft`、`landings: {层: 空间}` | `func_movelinear` 加按钮 |
| `mounted_gun` | `entity` | `prop_minigun` / `prop_minigun_l4d1` / `prop_mounted_machine_gun` |
| `infected` | `type`（Tank、Witch 等）、`count`、`when`、可选 `points` | 固定刷特殊感染者 |

所有物件都可以写 `enabled_by`，表示先发生哪个事件，这个物件才能用。`prop`、`clutter_block` 可以写 `breakable: true`，表示能被打坏（加 `enabled_by` 就是那个事件之前打不坏），打坏时触发的事件写 `fires`。会开的车只放在开放区，见 [area.md](area.md) 的“载具”；载具的 `stops` 是停车点对象列表，和电梯的 `stops`（层号）同名不同义，按 `kind` 区分。
`item_spawn` 可以写 `"special": true` 表示特殊探索补给，不计入 `supply_base` 基础补给下限（见 [rules.md](../rules.md)）。

**`fixtures`**：`{"id", "level", "in", "at", "yaw_deg", "size_m", "kind": furniture|equipment|partition|clutter|plant|structure, "blocks", "see_through", "vault", "what", "src"}`。挡路的构件不能挡住门口（门两侧 0.9 m 以内）。

**`atmosphere`**：`{"id", "scope": [[层, 空间], ...] 或 ["shell"], "text", "refs"}`。外壳和每个内部空间都要被至少一条覆盖到。

## 室内意图 `interiors`

每个建出来的空间一条，要求只有一句：**做出来要符合它的设计和用途**。没有互动物的空间也要写；本来就该空的空间，写清为什么空。

```json
{"id": "i_<空间>", "space": [<层>, "<空间 id>"],
 "is": "<这是什么房间、平时做什么用>",
 "now": "<出事后成了什么样；本来就该空的写为什么空>"}
```

| 字段 | 含义 |
|---|---|
| `id`、`space` | 编号；`[层, 空间 id]`，楼梯间写 `["core", 楼梯 id]` |
| `is` | 这是什么房间、平时做什么用 |
| `now` | 出事后成了什么样；本来就该空的，写为什么空 |
| `must` | 可选：有特殊要求才写，比如必须照照片还原的部分、和玩法有关必须在某处的东西 |
| `refs` | 可选：照片编号 |
| `question` | 地标没有照片时挂的问题 |
| `must_props` | 可选（进入交付细目表 R 类硬闸）：房间必备大件品类与最低数量 `[{"category": "furniture|equipment|...", "min": 2}]`，品类取 10 类粗闭集（`tree/bush/vehicle/lamp/sign/door_win/furniture/equipment/arch_prop/clutter`） |

外壳 `shell` 可选写 `features` 数组（建筑立面大件特征，如雨棚、阳台护栏、门头招牌、外机等），由 `kit spec` 自动派生进交付细目表 `B-` 类并归属 G5；共享结构体扩展文件仍禁止写 `shell`，但可在顶层写 `shell_features` 数组由 `load_spec` 按 `id` 合并进外壳特征。`interiors[].empty` 为中文留空说明字符串时不影响 `must_props` 派生（仅 `empty: true` 且未写 `must_props` 时跳过）。凡要求生成线必造的立面或室内必备大件，设计线必须写入结构化字段；未写入导致漏造属设计侧责任。
- 房间里摆什么、怎么摆、墙地顶什么样，由生成线按用途判断，不写进设计，也不交用户定。
- 缺本址照片时，先参考同一张地图里同类室内的照片，找不到合适的再参考其他同类型室内的照片。只取照片中可见的局部，按当前房间的尺度和布局适配。仍找不到可用照片时，室内意图按用途合理补充，不用停下来问。只有分级表里 `landmark` 为 true 的结构体，室内要照片，没有就挂一个问题。
- 进不去的房间仍然只是一扇关着的门，不写意图。
- 室内意图只影响外观：改它只让生成线的布景过期，不影响几何、导航和事件。
- 旧稿里多写的字段（如 `first_sight`、`has`、`surfaces`、`basis`）照常通过，脚本不读。

核验要求：每个建出来的空间（含会走的楼梯间）有且只有一条；写了 `is` 和 `now`；引用的照片存在；地标结构体有照片或挂了问题。

室内照片比对项 `interiors[].items[]` 可以选填 `feature_target`，把照片所问的完整特征绑定到本房间。`{"door":"门编号"}` 使用本楼本层、与该房间相连的门，两扇边、门框和门楣上方均计入范围。其他特征用 `{"box_m":[[u_min,v_min,z_min],[u_max,v_max,z_max]]}`，水平坐标取建筑主 frame 的局部米，竖向从本层楼面起算。范围须包住整项可见特征；同门的两项可分别引用同一个门。仅当目标整体落在进门图画幅外才可使用补图。`ask`、`photo.ref/box`、`expect` 和 `tolerance` 仍描述原比对项。生成线用法见 [G6 室内盲审](../steps/G6-dressing.md)。
