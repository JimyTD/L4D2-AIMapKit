# 通用字段

## 坐标

- **项目坐标**：米，x 向东，y 向北。真实地点的原点是 `campaign.json` 的 `geo.origin`，虚构地点直接用 `world.json` 的坐标。规划数据和开放区文件都用项目坐标。
- **局部坐标**：结构体内部用自己的 (u, v)，单位米。原点和 u 轴方向见 [structure.md](structure.md) 的 `frame`。
- **游戏单位**：1 单位 = 2.54 cm。核验时自动换算；搭建数据里带 `_u` 后缀的字段就是游戏单位。
- **轮廓 id**：结构体用 `outline` 指向地理数据里的轮廓。OSM 数据写 `way/123` 或 `relation/45`，虚构地点写 `world.json` 里的 id。

## 来源 `src`

每个空间、门、窗、竖向通道、外挑、封路、边界段和分级都要写 `src`。可以直接写对象，也可以在 `src_defs` 里命名一次，再用 `"@名字"` 引用。

```json
{"grade": "推断", "refs": ["S0123", "OSM way/217"], "why": "宽度放得下两排房间加走廊"}
```

| grade | 必须有 |
|---|---|
| 实测 | `refs`：资料编号、轮廓（`OSM ...` 或 `outline:...`）或游戏文件（`game:...`） |
| 确认 | `refs`：用户口述的资料编号（`sources/oral/`） |
| 推断 | `refs` 和 `why` |
| 假设 | `question`：对应的问题 id |
| 改动 | `why`：为什么和现实不同（玩法、游戏尺度、彩蛋） |

`refs` 里的资料编号必须能在 `sources/index.json` 里查到，而且那条资料的等级不能是“无关”。其他引用必须以 `OSM `、`outline:`、`game:`、`plan:`、`norm:` 开头。每个 `src_defs` 都必须至少被引用一次；没人引用的定义说明数据已经过期。

## 规划条目 `plan_refs`

规划里的每一样东西，在详设里都要有落点：`{"ref": "...", "at": "<本文件里的元素 id>", "how": "一句话"}`。

| 写法 | 指向 |
|---|---|
| `room:R0` | `rooms.json` 里的安全屋 |
| `section:A` | 本关的段落 |
| `event:<序号>`、`item:`、`block:`、`spawn:`、`hold:` | 本关对应列表里的第几项（从 0 起） |
| `play:<id>` | 本关 `plays` 里的玩法 id |

`play:`、`item:`、`event:`、`room:` 必须有物件点位落地。

详设发现规划在现实里做不到时，写进 `plan_deviations`：`{"id", "refs", "problem", "proposal"}`。有偏差的文件必须交用户拍板，不能自己改规划。用户拍板后补写 `decision`。

## 问题 `questions`

`{"id": "Q1", "text": "...", "judgment": "你的判断和理由"}`。只问查不到的事。每个问题都必须有判断，并且至少被一个 `src` 的 `question` 引用。

用户答了以后，把引用它的元素的来源从“假设”改成“确认”，附口述资料编号，**保留 `question` 字段**（核验要求每个问题都被引用）。问题本身留着。`kit spec` 写 `followups.json` 时：还有“假设”挂着的问题算待答，没有了就算已答。

## 五件事与翻越 `five` / `cross`

所有挡住去路的地方（封住的门、封路、围挡边界段、楼梯往上封堵、堵路杂物）都要写两样：

- `five`：用中文写五件事：`挡什么`、`玩家翻越`（能 / 不能）、`感染者翻越`、`视线`（能看穿 / 看不穿）、`理由`。
- `cross`：机器读的字段。

| 字段 | 取值 |
|---|---|
| `survivor` | `false` 幸存者翻不过；`true` 能翻 |
| `infected` | `no` 感染者也过不去；`ai` 只有 AI 感染者能翻；`all` 对抗模式的感染者玩家也能翻 |
| `sight` | `blocked` 看不穿；`through` 看得穿；`over` 从上面看得到 |
| `method` | `locked` 锁着的门；`clutter` 堆杂物；`wall` 墙；`fence` 栅栏或围挡 |

两样必须一致：中文写“不能”，字段就是 `false`；写“看不穿”，就是 `blocked`。幸存者翻不过的封堵，高度不能低于 `block_min_h_u`，除非 `method` 是 `locked` 或 `wall`。

## 要素表 `ident`

结构体文件和开放区文件的顶层字段：熟悉这里的人靠哪几样东西认出这是哪儿。写多少、怎么省，见 [rules.md](../rules.md) 的“外观”。确实没有能认出的东西，写 `"ident": []` 和 `"ident_why": "一句话"`。

```json
"ident": [{"id": "k_track", "what": "红色塑胶跑道，内外白边，蓝黄双线", "why": "环湖晨跑都走这条", "refs": ["S0412"],
           "compare": ["颜色", "图案", "相对位置"], "by": ["ground:G_track", "marking:m_track_lines"], "geometry": false}]
```

| 字段 | 含义 |
|---|---|
| `id` | 本文件里唯一 |
| `what` | 看到什么：颜色、图案、形状、文字，写到生成线照着能做 |
| `why` | 为什么靠它认出这里 |
| `refs` | 照片编号，至少一张；资料要存在、用途含 `look` |
| `compare` | 和照片比哪几项，只从固定词里选。单样东西：`颜色`、`图案`、`比例`、`文字`、`相对位置`；成片的：`疏密`、`高低`、`范围` |
| `by` | 做在哪个元素上：`<类别>:<id>`，见下表。不能指向 `atmosphere` |
| `face` | 只在一面墙上的写：结构体文件写外墙边号（主轮廓）或 `"<tier id>/<边号>"`；开放区写 `by` 里那个 `structure:<轮廓>` 的边号 |
| `geometry` | 做它要不要改几何（凸出、凹进、开洞、改高度）：`true` 的在 G3 编译前就要做到 |
| `at` + `size_m`、`line` + `width_m`、`poly` | 可选：`by` 盖不住时自带位置。结构体用局部坐标，开放区用项目坐标 |
| `density`、`h_m` | 自带 `poly` 又要比 `疏密`、`高低` 的必填：每 100 m² 几个、高度区间 `[低, 高]` 米 |
| `how` | 格式写不出来时，写打算怎么表示 |

`by` 能指向的元素：

| 文件 | 写法 |
|---|---|
| 结构体 | `shell`、`facade:<边号>` 或 `facade:<tier id>/<边号>`、`entrance:<id>`、`roof_box:<id>`、`core:<id>`、`space:<楼层>/<id>`、`fixture:<id>`、`object:<id>`、`interior:<id>` |
| 开放区 | `ground:<id>`、`marking:<id>`、`fixture:<id>`、`object:<id>`、`blocker:<id>`、`passage:<id>`、`boundary:<id>`、`structure:<轮廓>` |

外立面级的结构体不能指向 `core`、`space`、`fixture`、`object`、`interior`。

核验要求：每条有 `what`、`why`、照片、`compare`、`geometry`；有 `by`、自带位置或 `how` 之一；`by` 指向的元素存在；`face` 是轮廓上存在的边。整关的要求（每个文件都写了、地标有要素）由 `kit spec` 查，见 [level.md](level.md) 的“整关要素表”。
## 彩蛋

任何元素都可以加 `"easter_egg": true`（见 [D4](../steps/D4-easter-eggs.md)）。彩蛋不占规划条目，也不进规划统计。

