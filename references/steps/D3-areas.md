# D3 开放区设计（逐段画；和 D2 一起，整关页交一次）

知识入口：`kit kb list --step D3` 查看紧凑索引；机制实施前 `kit kb search <机制/类名>`、`kit kb show <id>` 读完整前提、做法、变体、限制和证据。实际采用与接班追溯见 [kb.md](../kb.md)。

**目的**：把每段开放区的范围、地面、构件、封路、边界、刷怪口和衔接写成数据，并写清熟悉这里的人靠什么认出这一段（要素表）。

动手前读 [rules.md](../rules.md)。格式见 [format/area.md](../format/area.md)。
遇到载具、收集物、水体减速与致死地面等 L4D2 实体机制时，先按需渐进查询知识库：`kit kb list --step D3` 或 `kit kb search <词/类名>`，命中后再 `kit kb show <id>`；库里未覆盖的原版机制用 `kit game` 查实。

## 做

1. **先用脚本起稿**（[format/scaffold.md](../format/scaffold.md)）：
   - `kit detail scaffold corridor`：范围。
   - `ground`：地面分区，类型从项目的 `ground_types` 里选。
   - `close-roads`：在路和边界相交的地方封路。
   - `boundary`：沿结构体外墙生成边界段。

   你只改脚本猜错的地方。
2. 地面分区要铺满，每块写明类型和标高。
3. 写影响走位的构件。封路写五件事和翻越字段。边界首尾相接，每段写外面看得到什么。
4. 出口写明接到哪一段。出入口用 `links` 引用结构体文件里的门。刷怪口写什么时候用。场地物件跟着写，触发接到事件表。
5. **标线**：画在地面上的线和图案（车位线、跑道线、斑马线、格网）写 `markings`，带颜色和照片。
6. **要素表**：每段写 `ident`（[format/common.md](../format/common.md) 的“要素表”，写多少见 [rules.md](../rules.md) 的“外观”）。先跑 `kit sources find <对象> --use look`。成片的（树林、草坡、铺地）按片写范围、疏密、高低；看得到的楼只写朝向这段路线的那一面（`by` 写 `structure:<轮廓>`，`face` 写边号）；远景楼按 `look` 写，不写内部。
7. **场地账**（[format/area.md](../format/area.md) 的 `visible_extent`、`vista_sectors`、`scenery`、`views`、`ground.material`/`detail`、`boundary_kind`）：这段往外应该看到什么，由你写，不是由生成线看着补。
   - 先写 `visible_extent`：场地建到多大。默认至少 `scene_extent_min_m`；写小了，往外就是天空盒边上的虚空。
   - 沿边界逐个方位写 `scenery`（树带、路、车、楼、低矮平房、地形、围挡），带 `tier`、尺寸、材质、颜色、照片。贴着路线的用 `play`/`near`，三四十米外 `near`/`mid`，再远 `far`，整个天际线 `sky`。
   - 真的开阔（江面、广场尽头、田野）写 `vista_sectors`，带照片、方位、视场和 `why`。开阔有总量上限，不能整圈都写成“本来就开阔”。
   - 每段至少一个 `views`：站在这里往哪个方向、fov 多大、应该看到哪几件。写不出三件的，说明这段场地还没设计完。
   - 地面写 `ground[].material`（顶面实际材质）；种植区和裸土写 `detail`（种类、密度）。整片铺装超过 `scene_paved_empty_run_m` 的，要写标线或车位。
   - 不要用墙、横幅、围挡把视线挡掉来省事：`boundary_kind` 里没有 `wall`；牌子、杂物、栅栏也不能挂 `building_row`/`tree_line`/`terrain` 冒充边界。
   - `tier: play` 只给可进入的楼、地标、路线穿过的东西；远处的东西写 play 会被 N4 报。
8. 写完跑 `kit scene audit <关号>`：每个视点切 12 个扇区，列出“站在这里往这个方向应该看到什么”。没有账的扇区会单列；这份 `work/L<nn>/scene-audit.md` 要交负责人看，交付前扇区不能有空账。

## 命令

`kit detail area <文件>`，`kit detail layout <layout.json>`，`kit scene audit <关号>`（出扇区账表）。

## 拍板

不逐段停。所有开放区和 D2 的结构体都画完、核验全过后，用整关页（`kit page <n>`）一起交，消息按 [review.md](../review.md)，按段分节：

- 要你定的：路线和分支、封路和边界放在哪（熟悉这里的人走着自然不自然，哪里像空气墙）、玩法物件，每条附建议；画的过程中记下的 `questions` 一起问；
- 只是告诉你的：刷怪口、地面分区、场地构件、边界外看到什么。

## 完成

`kit detail area` 全部通过（连通、走不到、边界闭合、地面覆盖、封路不压路线、刷怪口位置、衔接点和门一致、场地账齐）。`kit scene audit` 没有空扇区。整关详设用户说可以后，跑 `kit approve L<nn>/detail`；场地账单独拍板：`kit approve L<nn>/site`（`kit scene audit` 的表要一起交）。

## 常见坑

- 只写了边界和封路，没写地面和构件，生成出来是一块平地。
- 地面、标线、构件资料里都有，却只在氛围里写一句：生成出来认不出是哪儿。要认出这里的东西写进要素表。
- 树林逐棵写进要素表：按片写范围、疏密、高低就够了。
- 刷怪口放在玩家看得见的地方，或者离路线太近。
- 边界只写一段墙。墙挡出来的不是“看不到”，是“墙后面全是空”：`boundary_kind` 要写墙外靠什么撑住视线。
- 地面只写“草地”不写材质。生成线只能猜，N6 会报顶面材质对不上。
- 把整圈都写成 vista 省事：合计超过上限就报，而且交付前 G9 会拦。
