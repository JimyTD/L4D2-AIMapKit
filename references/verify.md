# kit verify：通用验收

报告状态、规则/依赖版本、输入内容指纹与发布消费见 [check-contract.md](check-contract.md)。碰撞事实/表面支持见 [capabilities.md](capabilities.md)；水柱声明见 [format/area.md](format/area.md)。静态必要条件、技术发布门槛与真实运行验收分开。

生成线的交付门槛。G3–G9 每一步做完跑一次，按结果自己改，直到通过。生成线自己写的检查只作自查，不作任何一步的完成依据。

## 为什么由 Kit 来查

检查如果由生成线自己写、读自己的中间数据（构件记录、摆放记录），它和生产同源：生成器想错的地方，检查也会照着想错，于是检查全过、负责人一进游戏就发现问题。kit verify 使用以下输入：

- **最终地图**：编译用的 VMF（含它引用的实例文件，只用来判断新旧）、编译出来的 BSP、编译日志；
- **设计数据**：kit 产出的 spec.json、elements.json，项目的 decisions.json、campaign.json；
- **游戏文件**：FGD、原版地图、模型和材质（游戏目录和 BSP 打包的文件）。
- **外观核对输入**：G5 模型本地正面轴声明、设计侧 `design/detail/L<nn>/ident.json`、做法记录 `ident.done.json`、编译前核对结果 `ident-check.json`、带当前画面指纹的 `ident-review.json`，以及不可比项的独立参照审阅 `ident-review-evidence.json` 和来源索引 `sources/index.json`。

不读任何生成器的代码和中间数据（parts.json、placements.json 等）；读生成器代码只为比较修改时间（F1）。

生成线可能由能力较弱的模型执行，返工会多。所以每条错误都写清：哪一项检查、设计元素 key、Hammer 坐标、地图里的实体（类名、名字、hammerid、模型）、错在哪、为什么要紧、怎么改；挡路的情况另附附近的东西。执行者照着改即可，不需要先自己找原因。

## 用法

```
kit verify <关号> [--step G3|G4|G5|G6|G7|G9] [--build quick|full] [--only 组,组] [--bsp 文件] [--vmf 文件] [--log 文件]
```

- 默认找 `build/L<nn>/` 里唯一的 BSP，VMF、日志和它同名（`.vmf`、`.log`；日志是 vbsp、vvis、vrad 的输出按顺序追加的那一份）。
- `--step` 跑到哪一步为止的全部检查（每一步都把前面步骤的检查重跑一遍）：G3 新旧、编译、`.prt` 可见性代价预警、设计几何一致性、走路、门；G4 加接线、补给、致死地面、换关、互动、玩法实体；G5 加资源、要素表、文字、模型和贴图、外观；G6 加摆放、摆件、场地归属/虚空/视点；G7 加光照、音景、可见性、地面密度和远景；G9 全部。
- `--build` 说明这张图是快速编译还是完整编译，不写时按日志判断（见下面“快速档和完整编译”）。
- 结果写进固定文件 `work/L<nn>/verify.json`（机器读）和 `work/L<nn>/VERIFY.md`（人读），每次覆盖。退出码 0 是通过，1 是有错误。
- 生成器在哪写在 `kit.local.json`，公共部分和每关自己的部分分开写：`"verify": {"generator": {"common": ["<公共部分的目录或文件>"], "levels": {"L01": ["<只给 L01 用的文件>"], "L02": […]}}}`（路径相对项目根）。只写一个列表的，整份算公共部分。
- 生成器写完 VMF 后跑 `kit inputs <关号> --vmf <VMF> --used <这一关读过的待决定项 id，逗号分隔>`，在 VMF 旁边写 `<地图>.inputs.json`（这张图用到的标准值、spec 指纹），F1 按它判断（见 F1）。
- 阈值全部从 `standards/decisions.json` 读。项目还没有的项，用 Kit 模板（`assets/decisions-template.json` 的 start）里的起始值跑，报告开头列为“待补”，按 [G0](steps/G0-art-standard.md) 第 7 条加进项目（暂定，写 why 和 verify）。

- **要素表门槛**：本关有设计侧要素表时，先查 `kit ident` 的做法与位置检查是否覆盖这份 VMF（G3、G4 只查 `geometry: true` 的条目，G5 起查全部）。做法或位置没过、没跑、VMF 或要素表之后改过时，只报要素表还差哪几条并退出 1。不可比答案的合规错误由 R3 在当前画面上复核并报出。
## 快速档和完整编译

完整编译（完整 vvis、不加 -fast 的 vrad）要一个小时以上。问题要在快速编译上查出来，不能等完整编译以后才发现：花了钱买广告，才发现产品有问题。所以：

- **先快速档**：G3–G7 每一步、G9 交付、发布之前，先把带外观和摆件的地图快速编译（vvis、vrad 都 -fast），跑 `kit verify <关号> --step <这一步> --build quick`。除了下面标“待完整编译”的项，全部通过才开始完整编译。结果另存一份 `work/L<nn>/verify-quick.json`。
- **待完整编译**：只有完整编译才能判的项（C6、C7、G1 补丁数、X1 可见比例）在快速档上标“待完整编译”，不算错也不算过，verify.json 的 `pending_full` 列出它们，VERIFY.md 的结果栏写“待完整编译”。
- **快速档要是真的地图**：外观（Q1）和摆件（Q2）在快速档上同样查，白盒的、没摆件的快速档直接报错，不能拿不完整的地图过关。
- **完整 `vvis` 前 `.prt` 膨胀预警（X2）**：即使在 `--build quick` 阶段，也会读取地图同名 `.prt` 文件统计 cluster、portal、高连接度簇与最大 portal 面积，并与上一次保存的基线 `work/L<nn>/prt-baseline.json` 对比；一旦暴涨或局部碎 portal 聚集就立即发出 `WARN`，避免等几个小时完整 `vvis` 超时后才发现切碎了 world brush。
- **再完整编译**：完整编译后跑 `kit verify <关号> --step <这一步> --build full`（不加 --only），这时 C7 要求同一份 VMF（含实例文件，按内容比）先在快速档上过了同一步或更后一步的检查，C6 要求日志里 vvis、vrad 都真的完整跑过。

怎么从日志判断：完整 vvis 在 BasePortalVis 之后还跑 PortalFlow（两段进度条），-fast 只有第一段；完整 vrad 会细分补丁（patches after subdivision 比 before 多），-fast 不细分。只看日志里最后一次 vvis、vrad。

## 命名约定（kit verify 靠它把地图和设计对上）

- 事件 `<id>` 的 relay 叫 `@ev_<id>`，id 里字母数字下划线以外的字符换成下划线（`event:0` → `@ev_event_0`）。
- 结构体里设计元素的实体叫 `<结构体 id>-<元素 id>`（func_instance 以结构体 id 命名、加前缀），开放区的叫 `<元素 id>` 或 `<开放区 id>-<元素 id>`；同一个元素的辅助实体在后面加 `_<任意>`。门就是门的 id（双扇加 `_0`、`_1`）。
- 找不到按约定命名的实体，算“没做”（E1、I1、L3、L5）。

## 检查清单

每项写：查什么、为什么、原版怎么做。编号固定，增补只加新号。

### 新旧（fresh，G3 起）

- **F1 VMF 是用现在的生成器和设计数据做的**。改了生成器或设计却没重新生成，编译的还是旧地图，这时报“已修好”是假的。按这一关的依赖判断，别的关改了不算：
  - 生成器：比较 VMF 和这一关依赖的代码的修改时间——公共部分加这一关自己的部分；公共目录里被别的关列为“自己的”文件不算。
  - 标准：有 `<地图>.inputs.json` 的，逐项比较它记下的值和 decisions.json 现在的值，只比这一关用到的项；没用到的项改了不算，why、status 改了也不算。`map_budget_ratio` 只看这一关自己的：`approved` 里别的关的批准记录不算，`request_max` 只在这一关有批准时才看。没有这份文件的，退回比较 decisions.json 整个文件的修改时间，报告的说明里写一句。
  - 设计：有 inputs.json 的比较 spec 指纹（spec.json 去掉嵌在里面的标准表）；没有的比较 spec.json、elements.json 的修改时间。
  常见错误：每关的特殊处理写在公共代码里，只影响一关的修改把所有关都判旧，大家习惯性忽略 F1；或者反过来，改了某关用到的标准，地图没重新生成。
- **F2 BSP 比 VMF 和全部实例文件新**。VMF 改了没重新编译等于没改。
- **F3 编译日志是这次编译的**。漏点、bounds out of range、vbsp 丢模型都只写在日志里，退出码照样是 0。日志比 BSP 早超过 15 分钟（打包会改 BSP 的时间）就算旧。

### 编译（compile，G3 起）

- **C1 无漏点**。有漏点时 vvis 不做、vrad 全图照亮。原版地图全部封闭。
- **C2 vbsp 日志没有 bounds out of range**。vbsp 把近乎轴向的斜面吸附成轴向却不挪距离，细长的刷子编译时变成无界，退出码 0，游戏拒绝加载（Map coordinate extents are too large）。只看最后一次 vbsp 的输出。
- **C3 编译后世界包围盒在 ±16384 以内**（引擎上限，见 [engine-facts.md](engine-facts.md)）。
- **C4 笔刷、笔刷面不超 map_budget_ratio 的判定比例乘上限（本关在 `approved` 里有批准记录的取批准的 `ratio`）；平面不超 65536；实体超 `entity_warn_cap`（默认 1600）预警、超 2048 提醒**。同时**硬拦纯静态装饰错用 `prop_dynamic` / `prop_dynamic_override`**（无 I/O 引用、无父子联动、无动画/发光/特效模式且模型支持静态或属自制打包模型；严格豁免原版 `NOT_static_ok` 物理模型防与 C5 死锁），防止无谓耗尽 2048 实体上限。
- **C5 vbsp 没有丢掉模型**：日志里的 Error loading studio model、Static prop … outside the map、不能做静态道具。这些模型在地图里直接消失，日志只有一行。
- **C6 说是完整编译的，日志里 vvis、vrad 都完整跑过**（--build full 时查）：快速档的可见性和光照是粗估，当完整编译交付或发布，进游戏才发现帧率和光照不对。
- **C7 完整编译的这份 VMF 先在快速档上过了 kit verify**（完整编译时查）：`work/L<nn>/verify-quick.json` 记的 VMF 指纹和这次相同、passed 为 true、没加 --only、跑到的步骤不早于这次。`passed` 只看已执行的静态项有没有错，不看还有多少对象没覆盖（覆盖到什么程度另看 `coverage_complete` 和 `kit status`，交付看覆盖清单）。没有快速档记录就说明快速档能查出的问题被拖到了完整编译以后。

### 设计几何一致性（geometry，G3 起）

严禁为了通过检查（W1–W4、D1、P1–P5 等）而篡改设计几何形状：删减设计墙体、在墙或房间里挖大块空洞、撑大门洞设计宽度、用 `modelscale` 缩放模型绕过碰撞、抬高或下沉设计物件、把设计构件换成占位方块。确实与设计冲突导致放不下或走不通的，原样保留几何并登记 `gaps.json` 交回设计。

- **B1 设计墙体和门洞轮廓与最终地图一致**。带孔楼层先合并 `interior_walls_m` 墙片，再按连续墙段取样。内墙中部高度和门洞两侧的采样扣除本层设计立面开口实际占据的宽度、进深和高度范围。其余设计实心墙须由建筑笔刷覆盖，整段缺墙、挖大洞和撑大门洞仍报错。
- **B3 地面坡面**：逐分区在最终 BSP 的刷面或位移面上按 0.5 m 网格取样，超出 `ground_slope_tol_m` 报错。这个容差只比较设计与地图对不对得上，不要求地面平整；地面起伏是允许和鼓励的。主路线经过坡面时沿路线取样比较 `max_route_slope_pct`；经过 `steps` 台阶分区时改比踏步高，超过 `step_max` 才报，不按坡道纵坡判。
- **B2 禁止用模型缩放（`modelscale` / `uniformscale` ≠ 1）绕过碰撞或塞进狭小空间**：编译后地图（及 VMF 中的静态道具）不得对非门扇模型设置偏离 `1.0` 的缩放比例（`prop_door*` 按 D1 规则配合门洞调整除外）。

### 走路（walk，G3 起）

用玩家碰撞体（站立 32×32×72、蹲伏 32×32×36，引擎事实）在最终地图上走：算入所有有碰撞的东西——世界笔刷、置换地形（displacement，含可走坡面与陡坡阻挡；排除显式关闭玩家碰撞的标志位）、playerclip、会挡人的笔刷实体（func_brush、门、电梯、按钮……）、静态模型和实体模型的碰撞体（.phy；没有 .phy 的模型不挡人）、env_player_blocker、env_physics_blocker。能上 step_max 高的台阶、斜面坡度在 45° 以内、往下最多跳 walk_drop_max_u；在设计路线两侧 walk_corridor_m 以内、建出来的空间（外扩 48u）、起终点和 must_reach 连线里找路。含 I1 互动物件的开放区还纳入明确 walkable=true 的 ground 面，裁到 area 边界并保留孔洞；不扩大到其他开放区或整图。设计 ground 只扩大搜索范围，连通与遮挡仍以真实 BSP 碰撞为准；缺有效地面或单区扩展超过 250000 个 12u XY 网格列的支持上限时，I1 明确记未覆盖：因未扩展而搜不到可行站位时只记未覆盖、不报按不到失败；缺按约定命名的按钮等不依赖搜索范围的缺陷仍独立报错；若现有已搜索区域（主路线走廊、必达点、结构体等）已有合格站位，推演正常按压且不报按不到失败，但仍保守保留该开放区的未覆盖记录。

走路和互动交替进行：走得到、按得到的按钮就按，走进的触发区就触发，看得见的可破坏物就打（玩家都有枪），按 FGD 的输入推演结果（门开锁、阻挡体被关掉、电梯和车开动）；然后再走一遍，直到不再有新变化。载具和电梯停靠的每一站都能上下。

- **W1 从起点走到终点**。起点取设计的起点房，终点取设计的终点房。走不到时报出能走到的离终点最近的点、它在哪个设计空间，以及那附近挡路的东西。只能蹲着过去的提醒（原版主路线不要求蹲行）。
- **W2 设计路线上每个点都走得到**（结构体每层的 route_m、开放区的 main 和 alts）。同一段的多个点只报第一个。
- **W3 必达点都走得到**（must_reach）。
- **W4 过道净宽**：设计里 kind 为 corridor 的空间，沿长度每 48 单位量一次，要能放下 corridor_min（squeeze 的按 squeeze_min）宽、headroom_min 高的通道。摆件把过道挤窄时报出挡路的东西。

原版做法：主路线全程站着能走，楼梯上盖一层 playerclip 斜坡，过道两侧摆件靠墙。

### 门（doors，G3 起）

- **D1 开门后门洞的净宽、净高不小于 route_door_w_min × route_door_h_min**（设计本身就窄的门，如 squeeze、窗洞，按设计尺寸减 door_leaf_fit_tol_u）。设计里每扇 state 为 open、event_open 的门：把它的门扇打开（两个方向都试，取宽的那个），量门洞平面上到路线门高度的最宽净空，以及门前后 0.9 m 内站立玩家高度以下的最宽净空，取两者都通的那一段。门洞按设计做，不为配门扇收窄；门扇按门洞选或放大、做成双扇；门两侧 0.9 m 内不放挡路的东西（format/structure.md 同一条）。报出挡住的东西。

原版做法：门扇宽度等于门洞，开门后贴墙。常见错误：先放小门扇，再把多出的宽度砌成墙垛，门洞看着对、实际过不去。

### 接线（logic，G4 起）

- **L1 输出的目标存在**。引擎找不到目标就什么也不做，也不报错。
- **L2 输出名、输入名在 FGD 里**。写错的名字被引擎静默忽略，只查目标名查不出来。
- **L3 每个设计事件都有自己的 relay**，有东西触发它、它触发后有事做（G4 第 1 条）。
- **L4 事件按设计的先后发生**。从每个事件的 relay 顺着接线往回找，链路的起点必须是设计里触发它的东西（fires 它的物件、then 它的事件、载具停车点、通道），起点是别的东西就是提前或错误触发；只能触发一次的输出（times 1、trigger_once、只触发一次的 relay）被两条不同的设计链路共用时，先发生的那条会把它用掉，后发生的那条到这里就断。常见错误：多步互动的第一步就触发了最后的结果、要等人上车的地方不等人、只触发一次的开锁被另一个按钮先用掉。
- **L5 事件类型做到了**：PanicEvent、ScriptedPanicEvent、Alarm 要接到 info_director 的 PanicEvent / ForcePanicEvent / ScriptedPanicEvent；UnlockDoor 要接到设计那扇门的 Unlock 或 Open。
- **L6 用到的实体类型原版战役用过**（提醒）。FGD 里有不等于在 L4D2 里正常工作。确实要用的写理由、加进 verify_allow_classes。

### 换关与终局（level，G4 起）

- **V1 换关不指回本图；两边的 landmark 同名都在**。目标是当前地图时引擎可能不生成实体，原版只有两张回程图这样做。
- **V2 已做出的最后一关是临时终局**：全员到达终点房的触发区接 trigger_finale；不能换关到还不存在的地图。

### 互动（interact，G4 起）

- **I1 必须互动的东西从玩家能站的位置按得到**。设计里 kind 为 button 的物件、电梯，以及带 fires 且没有 breakable:true 的 clutter_block：它的按钮（func_button、func_button_timed、point_prop_use_target）要有一个玩家走得到的站位，眼睛（站立 64、蹲伏 28）到按钮的距离不超过使用距离 96 单位（游戏 player_use_radius 的默认值），中间没有挡视线的东西（playerclip 不挡使用射线，实心的笔刷、置换地形（排除显式关闭射线碰撞或透明表面）、模型、阻挡体挡）。breakable:true 的堵路杂物按现有格式表示打坏触发，由 E1 查对应可破实体，不进 I1；不根据 what 的文字猜交互。报出盖住按钮的东西。常见错误：按钮做成贴地薄板，被它所在的物件和实心阻挡体盖住；按钮块放在门口挡路。
- **I2 锁着的门有开锁路径**，而且玩家走得到、按得到的东西能把它打开。

### 玩法实体（entities，G4 起）

- **A5 未覆盖对象要有逐个结论**（G9、G10 查）：`work/L<nn>/uncovered-conclusions.json` 里每个被 A5 记未覆盖的 key 一行，`conclusion` 取 `supported`（有证据）、`exempt`（写理由）、`gap`（还缺什么）。缺行、结论写错、豁免没理由、`gap` 还开着都报错；一句“支持边界”不算结论。
- **K1 每个要玩家知道怎么用的互动都有引导表**：`work/L<nn>/guidance.json` 里，每个按钮、事件门、警报、电梯、带 `fires`/`opened_by`/`enabled_by` 的物件各一行（`key`、`class`、`what`、`first_sight`、`how`、`text`、`evidence`；`how` 为 `none` 时必须有 `why`）。表里的 `class` 要和地图里的实体一致；`how` 为 `hint`、`locked`、`use_string`、`glow`、`arrow` 的，对应的提示实体、输出、`use_string`、发光或箭头必须真的在地图里。缺行记未覆盖（不算通过）；类名对不上、提示查不到、选了不提示却没写理由都报错。
- **E1 设计里的玩法实体在地图里是对应的类型**：按钮是 func_button 一类，事件门和安全屋门是 prop_door_rotating 一类，电梯是 func_elevator / func_movelinear 且有碰撞，载具是有碰撞的 func_tracktrain，能打坏的杂物是 func_breakable 或物理道具……静态模型、不带碰撞的 prop_dynamic、只有 relay 的都不算（G4 第 8 条）。常见错误：能乘坐的载具换成碰不到的模型加计时 relay。
- **E2 载具沿设计路线走**：path_track 链离设计路线每个点不超过 vehicle_path_tol_u。

### 补给（supply，G4 起）

- **S1 设计里写的基础补给点位在地图里有对应刷点**：`spec.json` 里每个 `item_spawn` 物件附近 `supply_match_r_u` 内有对应类名的补给实体（`weapon_*_spawn`、`weapon_spawn`、`weapon_item_spawn` 等），且实体 `count` 之和不少于设计数量。设计层面的安全屋和大事件前下限（`supply_base`）由 `kit spec` 核验。
- **S2 补给和武器刷点落在真实承载面上**：所有 `weapon_*_spawn`、`weapon_spawn`、`weapon_item_spawn`、`upgrade_*` 刷点读取其 `.mdl`（或 FGD 默认模型 / 标准包络）的可见底面，必须落在下方真实存在的可见承载面（地面、桌面、货架层板、箱顶）上，不得悬空或陷入承载面超过 `ground_snap_tol_u`。`weapon_melee_spawn` 按 melee_weapon 指定的近战脚本读取 playermodel 世界模型，缺键按实际 FGD 默认；随机、多名称、未知名称或脚本/世界模型网格无法解析的刷点明确记未覆盖，不回退消防斧或标准包络。L4D2 刷点在未开启物理下落（`spawnflags=1`）时进游戏会一直浮在半空；仅当实体在 FGD 支持物理下落且明确开启 `spawnflags=1`、并且下方 96 u 内有真实落点时才放宽，否则一律按静止摆放核查。

### 致死地面（hazard，G4 起）

- **H1 标为致死的地面上方被对应的伤害触发区盖满**：`decisions.json` 的 `ground_types` 里写了 `hazard`（`trigger`、`damage`、`damagetype`）的地面类型，设计里对应的每个地面分区上方都必须被未禁用的对应伤害触发区（如 `trigger_hurt`，且 `damage` 和 `damagetype` 符合设定）覆盖满（≥ 98%）。原版参考：`c3m1_plankcountry` 的 `death_trigger`（`damage 500`、`damagetype 16384`、`spawnflags 3`）。

### 资源（resources，G5 起）

- **R1 没有缺失或 0 字节的资源**：地图用到的模型、材质（笔刷面、覆盖、贴花、模型自带的）在 BSP 打包或游戏里都找得到；打包里没有 0 字节的文件。
- **R2 打包的贴图是 VTF 7.4、尺寸是 2 的幂，且符合 32 位引擎显存/体量预算与闭包打包**：① 单张自制 VTF 单边 ≤ `vtf_size_max`（默认 1024；Trim Sheet/大立面/天空盒 ≤ `vtf_trim_size_max` 默认 2048；严禁 ≥4096）；② 除 cubemap 与 ≤256 精细字牌外禁止未压缩大图（强制 DXT1/DXT5）；③ 边长 >64 非天空盒/UI 贴图必须含 Mipmap；④ 单关 BSP 内嵌自定义资源总字节 ≤ `bsp_custom_pack_max_mb`（默认 250 MB，预警 180 MB）、去重自制 VTF 估算显存 ≤ `vtf_vram_max_mb`（默认 220 MB，预警 150 MB）；⑤ **硬拦未引用孤儿 `.mdl`/`.vtf` 打包进 BSP**（须按本关闭包裁剪）。
- **R3 要素表的东西做像了**。设计侧有要素表的，每条须有当前画面的眼高比对记录（`ident-review.json`，见 [G9](steps/G9-delivery.md)）。`compare` 逐项作答，全部一样才计入 `complete`。不一样按 `visual_sha` 计失败轮，三轮仍不一样时单列并停止重试。放弃须有理由和负责人同意记录。`visual_sha` 和 R4 同口径，快速档和完整编译画面一致时可以沿用。没有设计侧要素表的关继续按 `work/L<nn>/ident.json` 旧台账核对，必做项写 `done: true` 并附当前画面的近景或几何复算证据。
  - 只有 `图案`、`比例` 可以答“不可比”。`kit ident` 和 R3 一起核对独立审阅记录，要求当前 `visual_sha`、全部设计参照和实际采用的补照、每张参照的物理原因及缺什么证据。任一参照可判、答错比较项、整条答不可比或缺依据均报错。照片的可见性由独立审阅者判读。
  - 合规不可比保留为未完成，既不计失败轮，也不计 `complete`。`verify.json` 和 `VERIFY.md` 分开列通过、不一样、不可比和放弃。同一条里有真差异和不可比时，两类问题都记录。全项不可比单列交负责人。正常 `kit verify` 还在设计侧 `ident.done.json` 的既有做法记录中附 `review_status`、`review_incomparable` 和 `review_visual_sha`。G9 可先出待拍板材料，全部不可比项经处置后才可登记。
  - 有 `颜色` 比较项时，盲审提示词须包含 [G9 第 8 条](steps/G9-delivery.md) 的三条颜色规则。对照图先归一化亮度，再比色相、色族和画面内各部位的相对明暗。整体偏亮或偏暗，以及光影、天空、雾霾、投影和反光造成的偏差，应在判读时排除。R3 读取逐项判读结果，色族或相对明暗关系确有差异的仍按“不一样”报错。

### 文字（text，G5 起）

带文字的材质由 text_materials（通配）列出。

- **T1 文字不镜像**。BSP 面的顶点按从正面看顺时针排，所以朝外法线是顶点绕向法线取反；贴图的 u 轴（向右）叉乘 v 轴（向下）和朝外法线反向才是正的。info_overlay 按原版的写法判（原版全部满足 basis_u × basis_v · normal 和 U、V 起止的符号一致）。自制打包模型的文字材质槽（匹配 `text_materials` 或 `work/models.json` 声明 `text_materials`）逐面按自身朝外法线判定 UV 镜像（双面牌正反面各自独立判定，不盲目剔除背片）。常见错误：检查的法线方向用反（srctools 的 Side.normal() 指向刷子里面），整批文字判反。原版：本机抽查的 5 张原版地图，全部文字覆盖都满足这一条。
- **T2 文字不超出承载面、不重复、不被截断**：显示文字的面上正好一张贴图；自制打包模型文字材质槽的单个 UV 岛跨度不得 > 1.05（防文字重复平铺，不设 < 0.95 裁切下限以兼容共享 Trim Sheet）；infodecal 的大小是贴图像素乘 \$decalscale，必须小于它落上的那个面；infodecal 贴不到模型上，会投到后面的墙上，所以不能对着模型做的牌子用。

### 模型和贴图（models，G5 起）

- **M1 三角面数、碰撞凸包复杂度与网格质量在档位内**（只查打包进地图的自制模型）：① 三角面数在 `model_tris_tiers` 档位内（离路线 25 m 以内按最高档，以外按最低档）；② `.phy` 碰撞凸包数 ≤ `phy_hulls_max`（默认 24；大构件 >128 u ≤ `phy_hulls_large_max` 默认 40），总碰撞三角 ≤ `phy_tris_max`（600）/ `phy_tris_large_max`（1000）；③ 同类前缀仅用 1 次的非复用唯一自制模型达到 `unique_model_family_warn`（默认 20）触发 WARN；④ 零容忍 NaN/Inf 顶点或法线，零面积退化三角容差 ≤ 1% 且 ≤ 20；⑤ 大面积硬边平滑法线误用硬拦（两面均 > 16 u²、夹角 > 75° 共享平滑法线按面积占比 > 25% 判 FAIL，≥ 82° 大直角面绝不因 `$bumpmap` 豁免）；⑥ 封闭水密连通分量整壳法线内翻硬拦（开放壳/双面纸/树叶自动跳过）；⑦ bodygroup 0 非透明、非触底孤立悬浮子部件（最近间距 > 2 u）报 WARN。
- **M2 贴图不拉伸**：一个面上横竖缩放比差不超过 texture_stretch_max。

### 外观（looks，G5 起）

- **Q1 看得见的面没有白盒材质**（whitebox_materials，通配）：G5 以后看得见的面都按外观规则取了材质。快速编译也要带外观：白盒的地图过得了走路、门、接线，外观、文字、贴图的问题全藏到完整编译以后。原版地图没有开发材质的可见面。

### 摆放（placement，G6 起）

全部在最终地图里算：主图和全部 func_instance 已经被 vbsp 合到同一个世界坐标系，整张图的模型两两比，主图和实例之间的穿插不会漏。

- **P1 模型和模型不相交**：两个模型的碰撞体（同一个模型自己的几块不算）侧向插进超过 model_overlap_max_u。放在另一个上面的（底面在它顶上 ground_snap_tol_u 以内）、放在家具外包盒顶面上的小物件不算。门扇不参加摆放检查（D1 量它）。常见错误：室内摆件按几套规则各自撒点，叠在同一片区域。
- **P2 模型不穿墙、不陷地**：插进结构超过 model_brush_intersect_max_u，或底面低于地面超过 ground_snap_tol_u。
- **P3 模型不悬空**：底面比下面最近的地面、台面或别的模型（碰撞体，或家具的外包盒顶面）高出 ground_snap_tol_u，且未贴附墙柱/顶棚可见实心刷（间距不超过 `max(2.0, ground_snap_tol_u)`）。贴墙、贴顶的模型本身就会按贴附判定放行；`hanging_models` 仅声明“按挂墙、吊顶或挂架方式安装（无需下方水平承托面）”，**不豁免贴附检查**：底部未落在下方承载面上的 `hanging_models` 模型仍必须紧贴墙面/柱面、顶棚/梁或相邻已落位/已贴附支撑模型（严禁把 `hanging_models` 当作屏蔽悬空报错的豁免列表，孤立悬浮半空照样报错）。运行时不会受重力掉落的非物理模型（`prop_static`、`prop_dynamic*` 等，不含 `prop_physics*`）若可见网格已落在承载面或已贴附墙/顶/支撑模型且没陷地，P3 不因 `.phy` 悬出而误判；`prop_physics*` 运行时会按 `.phy` 掉落；原版归档资源适用下段可见底判定及运行待验，自制资源照常查 P3。

P1、P2 量碰撞体（.phy），P3 一般量碰撞底。实际来源为游戏归档的原版模型，P3 按可见网格底部承托/贴附结果判断，可见底落位时不因 PHY 底差失败，底差超过容差记提醒；原版物理道具同时记 A7 运行待验，运行时按 PHY 沉降，可见部分可能陷地。原版可见底悬空仍失败，自制模型保持原规则。来源与支持边界见 [capabilities.md](capabilities.md)。玩家看到的是渲染网格（.vvd 顶点、.dx90.vtx 三角面），两者是分开做的：不做碰撞的装饰（prop_dynamic 的 solid 0、spawnflags 256）只有网格；有碰撞的模型，碰撞底面也可能比网格底面高（碰撞贴地，看得见的腿陷进地面）。P4、P5 按网格查，有没有碰撞都算。量法：沿竖直线和水平线穿过模型，一条线进出网格的交点两两配对就是线在网格里面的几段；承载面取看得见的笔刷（每个面都是工具材质的不算）、地形（位移面）和别的模型的网格。

- **P4 看得见的模型落在承载面上**：每个模型（门扇、超过 1024 单位的整栋建筑、薄片除外）的网格底面——
  - 悬空：下面最高的承载面比底面低 ground_snap_tol_u 以上，或 512 单位内没有承载面，且未紧贴墙柱/顶棚可见实心刷（容差 `max(2.0, ground_snap_tol_u)`）。贴墙、贴顶的模型本来就会按贴附判定放行；`hanging_models` 仅声明“按挂墙、吊顶或挂架方式安装（无需下方水平承托面）”，仍必须紧贴墙面、顶棚或相邻已落位/已贴附的支撑模型（不能两个未贴附挂件互相抱团悬空），孤立悬浮半空照样报 P4；严禁把 `hanging_models` 当作屏蔽悬空报错的豁免垃圾桶。
  - 陷进去：底面在地面、台面或地形里超过 ground_snap_tol_u。原版把树、灯杆、围栏的脚插进地里，这不算；算的是两种：模型站在自己的碰撞上、看得见的底面却在承载面以下（碰撞底比网格底高），小物件（最大边小于 48 单位）的底面插进家具。
  - 层板穿过：小物件身体中间有一块别的东西（层板、台面、结构）整块横穿过去，穿过的线占它竖直线的四分之一以上。东西放在两层层板之间、或支撑物挪了它没跟着挪，就是这样。
  常见错误：支撑它的家具被删了，上面的东西还在原来的高度；放在家具上的东西按手写的固定高度放，没按支撑物看得见的层板、台面算（[G6](steps/G6-dressing.md) 第 3 条）；只看碰撞体，碰撞贴地的模型看得见的部分陷进地面。
- **P5 不做碰撞的装饰不和墙、家具穿插**：不做碰撞的模型和有碰撞的模型侧向互相插进超过 model_overlap_max_u（三个方向上两个网格同时占着的最长一段，取最小的那个方向；上下方向的由 P4 量）；或它的中心在墙、结构里面。装饰和装饰之间（成丛的灌木、连成一排的围栏）原版就是叠着摆的，不查；装饰稍微插进墙里藏边（碎石堆、管子）原版也这样做，不查。常见错误：没碰撞就当作可以不对齐，装饰插进旁边的柜子、箱子。
- **P6 挂件高度**：按 [G6 的挂高声明](steps/G6-dressing.md) 量最终地图的可见底边和实际地面或踏步。`wall` 的底面离连续地面低于 `hang_min_clear_m` 报落地摆放，`bracket` 须接触已落位的挂架。旧条目缺 `mount` 只提醒补齐。
- **P7 朝向一致**：设计明确写了 `face_deg` 的物件，按 [物件坐标框架](format/structure.md) 换算成世界方向。核对最终地图模型的位姿与 G5 已核对的本地正面轴，夹角不超过 `placement_yaw_tol_deg`。不能唯一对应模型或缺正面轴时列静态未覆盖。

### 摆件（dressing，G6 起）

- **Q2 设计里的空间有模型**：地图里至少有模型；设计里 kind 为 room、hall、service 的空间（void、visible_only 除外），每个里面至少有一个模型（按看得见的网格中心落在空间里算）。快速编译也要带摆件：没有摆件就查不出悬空、陷进、穿插。设计本来就空的写进 verify_bare_keys 并在 manual-checks 写理由。

- **R4 室内盲审由 Kit 出题、Kit 判、Kit 重算**：`work/L<nn>/interior-review.json` 只记 `schema`、`level`、`round`、`visual_sha`、`geom_sha`。`kit verify` 按记录里的轮次重读 `work/L<nn>/blind/<轮次>/plan.json` 和 `handed/answers.json`，从设计重算每一间的 `use_ok`（答得出、落在 `accept` 里、不是读字或猜的）、`form_ok`（比对项全部 `same`）、`view_ok`（进门机位读不到字），并按题包版本重算 canary。新版从当轮进门图重算局部图和绑定，要求同一局部答 `same`、不同局部答 `diff`。旧版沿用正确照 `same`、错配照 `diff`。`visual_sha` 是几何加可见材质内容的指纹，不是 BSP 文件的 sha：快速档和完整编译画面一样就都认，换了图就要重审。缺记录、缺 `plan.json`、缺 `answers.json`、机位和设计对不上、`handed/` 出题后被改过、`answers` 的组或项 id 对不上、记录里的画面不是当前画面，都报错。记录里出现 `match` / `match_count` / `result` / `passed`，或者不是这一版的格式（没有原始答案，重算不了），直接失败：判定只由 Kit 写，会话写死不算。

- **R4 的补充画面**用于指定照片特征。重算时重新定位目标、检查整幅画面的视锥和遮挡、用本机渲染器从当前 BSP 重渲并核对匿名图像素及题目绑定。进门用途题和 `view_ok` 继续使用进门图。配置与操作见 [G6 补充机位](steps/G6-dressing.md#画幅外照片特征的补充机位)。

### 光照与音景（light，G7 起）

- **G1 跑过 vrad，补丁数不超 vrad_patch_max**（待完整编译：-fast 不细分补丁）。
- **G2 路线上和互动物附近有光**（提醒）：沿路线相邻两个光源的间距不超过 light_gap_max_u。只有这一套口径，生成线自查和 G7 的布光规则都按它，不另算一套。量法：把设计路线（结构体每层的 route_m、开放区的 main 和 alts）连成折线，抬到眼睛高度，每 light_gap_max_u / 8 取一点，每一点到最近光源不超过 light_gap_max_u 的一半——灯沿路线间距不超过上限时每一点都满足，有一段超了，那一段中间的点就离两边的灯都超过一半。连续超了的点报成一段（从哪个路线点起、多长、最暗处离灯多远）。只看路线点、不看两点之间是常见错误：灯正好放在路线点上，两点之间几十米黑着也查不出来。互动物 event_light_r_u 内有光源。设计本该暗的地方写进 verify_dark_keys 并在 manual-checks 写理由。
- **G3 光源附近有灯具**（提醒，light_fixture_models 为空时不查）。
- **G4 有音景**。

### 可见性（vis，G7 起）

- **X1 跑过 vvis，平均可见比例不超 vis_ratio_max**（待完整编译：-fast 的可见性是粗估）。
- **X2 完整 `vvis` 前 `.prt` 膨胀预警（G3 起，`compile` 组即可触发，`--build quick` 就查，提醒）**：读取地图同名的 `.prt` 文件（解析 cluster 数、portal 数、每个 portal 多边形面积与中心坐标、每簇相邻度），把摘要保存/对比于 `work/L<nn>/prt-baseline.json`。对比上一版基线若 `numportals`、最大 portal 面积或高连接度簇数明显上涨，或发现局部空间网格内聚集大量小/碎 world portal 时，发出 `WARN` 并在报告列出异常 portal 最集中的 Hammer 坐标和对应的设计结构体/元素，提示检查是否误切了 world brush 或漏转 `func_detail`。

### 场地外围与远景（scenery_plan / scenery_geo / scenery_view / scenery_visual，G6/G7 起）

要堵的是“往外是空的、设计里没写、也没人报”。四条账：**有出处**（画面上每个面都能归到设计登记的对象）、**建齐了**（设计登记的每一件都建出来了）、**不空**（没有未声明的虚空，地面有 detail 和 overlay）、**分级计量**（档位和距离对得上，面数在预算内）。全部只在 BSP 上量，不读生成线的中间数据，也不判断“像不像”（查不了的见下）。

几何来源：世界面（brush entity 按自身 origin/angles 搬到世界坐标）、位移（位移基面不重复算）、模型外包盒。天空面单独算“看到天”；3D 天空盒里的几何（`SKY_3D` 叶）既不挡视线也不算场地内容；`tools/` 工具面不算（`toolsblack`、`toolswhite` 是看得见的色块，照常算）。

设计侧的门在 `kit detail area`（开放区）和 `kit spec`（整关）；`kit scene audit <关号>` 出每个视点 12 个扇区的“这里应该看到什么”，给负责人看。

- **N1 看得见的面都有出处**：室外 12.5 m 网格采样点（多了均匀抽 600 个，不截前段）、眼高 1.6 m、方位 1° 打射线，命中面按设计登记体归属（结构体外轮廓 × 高度、`scenery` 占地 × 高度、`ground` 多边形 × 地面标高 −0.5～+3 m，0.6 m 容差，取最小包含对象）。画面里有设计里没有的面就报（世界面、位移，以及高过 `scene_near_band_min_h_m` 的模型——没登记的集装箱、广告牌围一圈也算；矿泉水瓶级的小模型不算；地面分区里竖着、高过 0.6 m 的面不算地面），报最差的视点；登记对象一律换到地图坐标（减去 layout 的 `origin_m`）再比；采样点少于 `scene_outdoor_min_samples` 或每 `scene_outdoor_sample_area_m2` 不到一个也报。设计还没写场地账的开放区记“未覆盖”，G9 的覆盖完整性拦住。
- **N2 不许未声明虚空，纵深每一段都有内容**：命中天空面或无命中的方位，只有在**采样点所在开放区自己的** `vista_sectors` 里才放过（扇区不加容差，开阔声明按并集算总量；不同开放区的声明不能叠加）；打在设计写的边界段（墙、围挡）上的视线**穿过去再看一次**：墙后面是天空、虚空或设计里没有的东西，照样算虚空，所以一圈墙后面到天边一片黄平地会报。每个采样点还要求 `scene_sector_cover_min` 的方位由 ≥`scene_near_band_min_h_m`、`scene_vertical_reach_m` 内的登记高物体撑住（本区声明过的开阔方位算已交代），最大连续缺口 ≤ `scene_sector_gap_max_deg`；纵深按 `scene_depth_bands_m`（默认 25/60/120/150 m）逐段要求有高物体，近两段只认楼、建筑列、树带（按景物真实 `type` 认，`boundary_kind` 不能顶替），单件角宽不够 `scene_near_band_min_deg`（近两段）/ `scene_segment_min_deg`（其余）的不算，这条不因 vista 豁免。
- **N3 设计写的视点真的看得到它写的东西**：每个 `views[].sees` 在 fov 内（±5° 余量）、角宽 ≥1°、至少 `scene_view_hit_share_min` 的方位第一命中是它（射线最远 `scene_view_reach_m`）；那个方向是空的报“账上有、几何里没有”；被更近的登记对象挡住报设计侧（不能靠删前面的东西解决，删了 N1 会报）；被未登记的几何挡住报生成线并给出挡住它的材质。`sees` 少于 3 件、少于 2 种类型在 `kit detail area` 就拦。
- **N4 档位与体量**：`tier` 与对象到主路线的距离对得上（≤ 第二段 near、≤ 最后一段 mid、再远 far，按 `scene_depth_bands_m`）；`play` 不能自报：只有可进入的楼、地标，或离主路线不超过第一段的对象才算 play；单对象笔刷面（按面中心归属，不按笔刷中心）不超过 `play/near/mid/far/sky_object_brushsides_max`——每一档都有上限，分级只管做法和面数，不豁免；`far` 组合计每 100 m 不超过 `far_group_brushsides_max`；材质种数不超过 `object_materials_max`；结构体实测高度、外包盒面积（米、m²）与设计偏差不超过 `scene_size_tol`、`scene_footprint_tol`；远景楼没写 `place`/`facade`/`color` 报错。
- **N5 全关三角面在预算内**（待完整编译）：可见模型三角面 ≤ `model_tris_total_max`、位移三角面 ≤ `displacement_tris_max`、静态道具三角面（按模型逐个累加，读不出模型的记未覆盖）≤ `static_prop_tris_max`（450 万硬上限不动）。报告同时拆出“植被/树木 vs 建筑与道具”占比与 Top 5 吃面模型；当静态道具总面数 > 上限 50% 且植被占比 > `n5_veg_share_warn`（默认 75%）时触发 WARN，防止原版高模树吃光配额挤压核心建筑立面 `prop_static`。全关笔刷、笔刷面的总量由 C4 按 `brush_cap`/`brushside_cap` × `map_budget_ratio` 判，不在 N5 重复。
- **N6 地面有 detail、overlay、植被，材质和天空盒对得上设计**：`planting`/`bare` 的格子 detail 覆盖 ≥ `detail_coverage_min`、`paved` ≥ `detail_grid_cover_paved`（每 `detail_grid_m2` 一格、每格 ≥ `detail_per_cell_min` 个）；整关一个 detail prop 都没有报错；overlay 数量 ≥ max(`overlay_min_count`, 室外面积 / `overlay_area_div_m2`)、材质 ≥ `overlay_material_min` 种、路线第一段距离外的比例 ≥ `overlay_beyond_25m`；地面顶面（朝上、严格落在该分区轮廓及顶面标高窄带内且未被上层遮挡的面）按面积加权统计，与设计写的 `material` 不符超过 `ground_material_mismatch_max` 报错；室外（含水面）≥ `outdoor_site_min_m2` 必须有 `sky_camera`，缩放 ≥ `sky_camera_min_scale`（官方全是 32），天空盒覆盖半径（`SKY_3D` 叶离相机最远距离 × 缩放）≥ `sky_camera_min_extent_m`，天空盒里一块几何都没有直接报错；不可走抬高种植台/树池/灌木带（`planting`/`shrub`/`bush`/`hedge` 或 `walkable=false` 的绿化区）植被模型冠幅覆盖 ≥ `planting_coverage_min`（计入 `scenery` 乔灌木及落入种植区/归属 `ground` 的真实植被模型，不认非植被杂物），可走开阔平整草坪（`grass`/`lawn` 且 `ground_types` 明确 `walkable=true`）免树冠硬闸但仍保留禁黄土、顶面草地材质对账与 detail 覆盖三道红线。
- **N8 设计写的都建出来了**（反向账）：每个结构体、景物（`sky` 档除外，它在天空盒里）在自己的占地范围内要有面或模型；写了 `count`（>1）的景物，模型件数不能比设计少超过 `scene_instances_tol`（一棵巨型树、一整块笔刷捏的“树带”都过不了：笔刷不算件）；`boundary_kind: fence` 且 `cross.sight: through` 的边界段，沿段每 1 m、0.6 m 和 1.4 m 两种眼高平视穿过去，被实心面挡住的比例超过 `fence_blocked_max` 就报“拿墙当栅栏”；结构体没写占地报错；远景楼写 `place: main` 却在主图里找不到报错。
- **N7 场地账拍过板**：`L<nn>/site` 单元（`grades.json` + 全部开放区文件 + 外立面/远景楼的结构体文件）的指纹与 `design/approvals.json` 一致才算；没拍板记未覆盖，拍板后改过直接报错，G9 的 `coverage_complete` 拦住。`kit approve L<nn>/site` 之前要求场地账写齐、`kit scene audit` 没有空扇区、文件都在版本控制里。

C7 的场地分支：设计写了场地账、室外 ≥ `outdoor_site_min_m2` 时，任何完整编译之前同一份 VMF 的快速档必须到 G7；快速档过没过按记录里逐项结果重算（任一项失败或有 FAIL finding 就算没过；“未覆盖”不算失败），不读顶层的 `passed`。

**查不了（单列，不硬写）**：材质、颜色“像不像”；真实帧率、draw call、PVS 可见叶；从每个机位都不露虚空（N2 是采样，过检不等于一个洞都没有）；3D 天空盒里的远景内容是不是设计写的那些（只查有没有、缩放、覆盖半径，天空盒本身要负责人看）；登记对象占地里建的东西是不是设计写的那种东西（一棵树的位置上放一个灰盒子，N8 会认为“建了”，只有材质对账和人看能抓）；overlay 铺在哪（只查数量、种数、离路线远近，不查是不是都堆在一个角）；detail 的族是不是设计写的那种（只查覆盖）；采样间隙。

## 机器查不了、留给试走的

手感（跳跃、攀爬、走位舒不舒服）、光照好不好看、电脑队友和感染者的寻路和行为、声音、导演节奏、提示措辞。G10 只列这些，不重查上面已经查过的。

## Kit 自测

`kit selftest` 用最小地图复现上面的常见错误（窄门、镜像门牌、按不到的按钮、被挡的电梯、细刺刷子、穿插的桌椅、自指换关、提前被消耗的一次性输出……），每个必须被对应的检查报出来；好样本必须全过。需要本机装有游戏和 Authoring Tools（vbsp）。
