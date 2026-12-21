# 开放区文件 `design/detail/L<n>/areas/<id>.json`

一段开放区。坐标用项目坐标。

| 字段 | 含义 |
|---|---|
| `id`、`level`、`title` | id；关号；标题 |
| `area` | 可玩范围多边形，顶点顺序就是边界顺序 |
| `structures` | 范围内和看得到的每个结构体：`{"outline", "name", "grade", "file" 或 "pending", "note", "src"}`；`远景` 级要写 `height_m` 和 `look`。可选 `"under_area": true`（位于本开放区标高之下的基座/底座）或 `"over_area": true`（悬挑在本开放区上方的挑台/连廊），排除地面扣除与连通阻挡；`file` 含 `shell.tiers` 时匹配主轮廓或任一 tier 轮廓 |
| `ground` | 地面分区：`{"id", "surface": 项目 ground_types 里的 id, "polys": [环 或 {"shell", "holes"}], "src", ...}`，铺满范围内结构体以外的地面。标高见下文。 |
| `fixtures` | 同结构体的第 2 档构件，不写 `level`、`in`；可选 `refs`（照片编号） |
| `markings` | 画在地面上的线和图案（车位线、跑道线、斑马线、格网）：`{"id", "what", "color", "line" + "width_m" 或 "poly", "refs", "src"}`，要在范围内，`refs` 至少一张照片 |
| `atmosphere` | 同结构体；`scope` 写 `["area"]` 表示整段 |
| `blockers` | 封路：`{"id", "label", "line", "width_m", "h_m", "five", "cross", "src"}` |
| `passages` | 边界上能穿过的口子：`{"id", "line", "crossing": walk|trigger, "trigger", "fires", "src"}` |
| `boundary` | 首尾相接的边界段：`{"id", "kind": building|blocker|barrier|exit, "from", "to", "ref", "view", ...}`。`barrier` 写 `h_m`、`five`、`cross`；`exit` 写 `beyond`（出口外的一个点）和 `leads_to`（`area:<id>` 或 `end`） |
| `spawns` | 刷怪口：`{"id", "at", "note", "when": always|event:<id>, "src"}` |
| `objects` | 同结构体，多两种：`event_door`（`door` 写 `<结构体 id>/<门 id>`）和 `vehicle`（载具，见下） |
| `links` | 和结构体的衔接：`{"id", "at", "file", "door"}`；结构体文件还没做时写 `pending` |
| `route` | `{"main": 折线, "alts": [{"name", "path"}], "must_reach": {名字: 点}, "must_not_reach": {名字: 点}, "end_link": link id}` |
| `ident`、`ident_why` | 要素表，见 [common.md](common.md) 的“要素表” |
| `plan_refs`、`plan_deviations`、`questions`、`src_defs` | 见 [common.md](common.md) |
| `visible_extent` | 这段场地要建到多大：多边形（项目坐标，必须包含 `area`），或从最外圈登记对象外扩的米数（≥ `scene_extent_min_m`）。半径 12 m 就贴天空盒是“开阔处一步到虚空”，不是省面数 |
| `vista_sectors` | 真的开阔的方位：`[{"id", "from_deg", "to_deg", "why", "photo": {"ref", "bearing_deg", "fov_deg"}}]`。方位从 `area` 形心起算；单块 ≤ `scene_vista_sector_max_deg`，合计 ≤ 360°×`scene_vista_share_max`；照片要是资料库里用途含 `look` 的，且对着这个扇区 |
| `scenery` | 场地景物：树、树带、绿篱、围挡、建筑列、地形、车、停车、杂物、牌子、水。`{"id", "type", "tier", "at" 或 "line"+"width_m" 或 "poly" 或 "sector", "size_m", "material", "color", "count", "boundary_kind", "refs", "src"}`。`tier` 是 `play/near/mid/far/sky`，和到主路线的距离对得上（`kit spec` 查）；`boundary_kind`（`building_row/tree_line/terrain/fence`）表示它在边界上靠什么撑住视线，`wall` 不算 |
| `views` | 这里应该看到什么：`[{"id", "at", "yaw_deg", "fov_deg": 60–100, "sees": ["structure:A", "scenery:north_trees", "ground:G1", ...]}]`。每段至少一个；`sees` ≥ `scene_view_sees_min` 件、≥ `scene_view_types_min` 种，且都在本文件登记过。Kit 的 N3 按 BSP 复核这几件真的在画面里、没被更近的东西挡住 |
| `ground[].material` | 这一块地面顶面实际用的材质（不是类别）。`kit verify` N6 拿它和 BSP 顶面比，写得含糊就只能是“设计写了、地图用了别的” |
| `ground[].detail` | `{"kind": "grass|leaves|gravel|cracks|litter", "density": 正数}`：`planting`/`bare` 必填。detail props 只在带 `%detailtype` 的位移面上生成，所以这一类地面要做成位移面（见 [engine-facts.md](../engine-facts.md)） |
| `boundary[].boundary_kind` | `barrier`/`exit` 外面是什么撑住视线，取值同上。纯墙挡出来的只是空 |

开放区搭建数据中，`structures[].footprint_m` 是建筑外环，`structures[].holes_m` 是可选的闭合内环列表，均为项目坐标（米）。扣除建筑占地、摆放树木和登记核验时，用外环扣除所有内环。旧单环数据省略 `holes_m`。

## 地面标高

每个分区保留 `elev_m`（常值），或用以下一项替代，单位都是项目米。

- `profile: {"line": [[x,y], ...], "z_m": [z0, z1, ...]}`。折线至少两点，坐标与标高有限且一一对应。查询点投影至最近线段，按投影沿段的距离线性插值。线两侧沿横向延用投影点标高。
- `points: {"at": [[x,y,z], ...]}`。至少三个有限、不共线且 XY 不重复的分区内测点。按分区外环及洞边约束的三角网作线性插值。超出测点凸包的分区边界顶点采用最近凸包边上的插值。
- `steps: {"line": [[x,y], ...], "z_m": [z0, z1, ...], "riser_m": 0.15}`。台阶：折线与标高同 `profile`，高度按踏步离散上升，每级踏步高由 `riser_m` 决定（取整到整级，实际踏步高记在检查结果里）。`riser_m` 必填且为正数。生成线按同样的踏步数建出踏步，B3 按踏步高判，不按坡道纵坡判。

`scripts/kitlib/groundz.py` 的 `z(area_data, x, y)` 接受开放区地面数据或单个地面分区。构件定位和路线吸附以同一地面查询为基准，物件的 `z_m` 从当地地面起算。

接边可写 `edge: curb|ramp|flush`，分别表示路缘、坡道和平接。相邻任一分区标了 `flush` 的共边，标高差不得超过 0.02 m。坡面分区内部坡度上限为 `max_ground_slope_pct`，台阶按踏步高不超过 `step_max`。`src` 仍必填，坡面可另标 `basis: measured|mapped|inferred`。

地面有起伏是允许和鼓励的：`ground_slope_tol_m` 只用来比较设计与最终地图对不对得上（同一处地面标高差），不是要求地面平整，也不给“做成一块光溜溜的平板”背书。要台阶就写 `steps`，要缓坡就写 `profile`，别为了过检查把地形抹平。

真实水可选显式声明 `water: {"bottom_m": <绝对Z米>, "surface_m": <绝对Z米>}`，必须有限且 bottom_m < surface_m。要求该分区 polys 扣洞后的整段高度有真实 WATER contents；与 elev_m 独立，不默认深度，不重解释旧标高。坡面采样标高须低于 `surface_m`。不同河床深度分区声明。只有外观的装饰水面不需要该声明；明确真实水意图而未声明的列缺静态验收输入，不根据分区名字/贴图/move 猜水。

## 载具 `vehicle`

会开的车（玩家可以站上去、跟着走的卡车、轨道车等），对应原版 `func_tracktrain` 加 `path_track`。`at`、`yaw_deg`、`size_m` 是车停在起点时的位置、朝向和车体长宽高。再补：

| 字段 | 含义 |
|---|---|
| `enabled_by` | 哪个事件让车起步（必填） |
| `path` | 行驶路线：折线 `[[x, y], ...]`，或引用本文件路线 `"route:main"`、`"route:<分支 name>"`。起点就是车的位置 |
| `speed_m_s` | 车速，米每秒 |
| `boarding` | `{"wait_for": "humans"|"survivors"|"none", "stragglers": "teleport"|"left"}`：起步和每次继续前等谁上车（`humans` 只等活着的真人玩家，`survivors` 等全部活着的幸存者，`none` 不等）；等人时写没上车的人怎么办（`teleport` 传送回车上，`left` 留在原地） |
| `stops` | 停车点（和电梯 `stops` 的层号列表同名不同义，按 `kind` 区分），按行驶顺序：`[{"id", "at", "fires": [事件], "resume_when": [条件], "note"}]`。车开到 `at` 停下并触发 `fires`；`resume_when` 里的条件全部满足才继续。最后一个停车点是终点，在路线末端，不写 `resume_when` |
| `passes` | 经过时触发、不停车的点：`[{"id", "at", "fires", "note"}]` |

`resume_when` 的条件每条只写一项：`{"fired": 事件}` 事件已经触发过；`{"ended": 事件}` 事件已经结束（到了它的 `until`）；`{"time_s": 秒}` 停够这么久；`{"boarded": true}` 按 `boarding` 等到人上车。

“车到某处触发”写成停车点或经过点的 `fires`。“某事件之后才能打坏”写在被打的物件上：`breakable: true` 加 `enabled_by`（事件之前打不坏），打坏时触发的写 `fires`；车要等它被打坏，就在停车点写 `{"fired": <那个事件>}`。

```json
{"id": "o_truck", "kind": "vehicle", "at": [10, 20], "yaw_deg": 0, "size_m": [6, 2.4, 2.6], "blocks": true, "see_through": false, "vault": true,
 "enabled_by": "ev_truck_go", "path": "route:main", "speed_m_s": 4,
 "boarding": {"wait_for": "humans", "stragglers": "teleport"},
 "stops": [{"id": "tree", "at": [60, 20], "fires": ["ev_tree_stop"], "resume_when": [{"fired": "ev_tree_down"}, {"boarded": true}]},
           {"id": "end", "at": [120, 20], "fires": ["ev_truck_crash"]}],
 "what": "...", "src": "@play"}
{"id": "o_tree", "kind": "clutter_block", "breakable": true, "enabled_by": "ev_tree_stop", "fires": ["ev_tree_down"], ...}
```

生成线读 `.build.json` 里解析好的 `path_m`（折线）和 `path_len_m`。停车点和经过点在 `elements.json` 里各有自己的 key（collection 为 `vehicle_stop`、`vehicle_pass`，id 写 `<载具 id>.<点 id>`）。

**核验要点**

- 连通性在 0.5 m 网格上算。结构体、封路、围挡是实心的，通道是打开的。检查“走不到”时把出口关上，所以每段开放区要自己封好所有口子。“走不到”的测试点要放在范围外 1 m 以上。
- 地面分区不能重叠，覆盖率不低于 95%。主路线不能走在 `walkable: false` 的地面上。
- `ground_types` 里可写通用字段 `move`（减速，移速倍率 `0 < move ≤ 1`）和 `hazard`（致死，`{"trigger": "trigger_hurt", "damage": 500, "damagetype": 16384}`；原版参考 `c3m1_plankcountry` 的 `death_trigger`）。标了 `hazard` 的地面上方必须被对应伤害触发区盖满（`kit verify` H1）。

H1 保持每个 XY 的真实竖直截面 `hi_z > z+4u` 且 `lo_z <= z+36u` 的触及语义和 98% 阈值，不要求高度带每层填满。通过裁剪真实凸体到该高度带后求投影计算，禁止整个凸体投影加 AABB 高度。H2 用完整水柱凸体差集核验真实 contents，任何超出 0.001u 数值误差的剩余空间是缺口，不用平均水体积判过。仅支持有限凸 BSP 世界水刷与可完整三角化的分区（扣洞），复杂/运行水实体与过量差集明确未覆盖。实际移速、游水、伤害、淹死仍待运行；move 的合法值不是移速倍率实测。
- 离路线 25 m 以内的结构体至少要是外立面级。
- 范围内的刷怪口不能在结构体里，离路线至少 15 m；范围外的刷怪口，35 m 内要有感染者能翻的封路。
- `links` 的门点和结构体文件里那扇门的位置相差不超过 0.5 m。
- 载具：路线在范围内；车体按宽度沿路线扫过不碰楼、封路和围挡；停车点和经过点都在路线上（1.5 m 内），停车点按行驶顺序，最后一个在路线末端；沿途触发和等待的事件都在事件表里，并算作“有东西触发”。
- 交付细目与群组允差：`scenery`、远景 `structures`（按 `outline` 整关去重且自动排除与 `spec.structures` / `scenery` 建筑重复项）、室外 `fixtures` 与显式标注 `deliver_step`/`category` 的 `objects` 均由 `kit spec` 自动派生进 `deliverables.json`（与 N8 合账，N8 优先读取条目级 `group_tol.min_ratio`）。没写 `group_tol` 默认 100% 全做；单体（建筑、地标、单件设施）禁止设 `group_tol`；同类复数群组（树林、行道树、车阵、路灯列等）可写 `group_tol: {"min_ratio": 0.8, "min_area_cover": 0.6, "src": ...}`，`scenery.src` 与 `group_tol.src` 的 `question` 引用均纳入 D3 `questions` 核验。

