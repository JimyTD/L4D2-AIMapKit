# D3 开放区设计（逐段画；和 D2 一起，整关页交一次）

知识入口：`kit kb list --step D3` 查看紧凑索引；机制实施前 `kit kb search <机制/类名>`、`kit kb show <id>` 读完整前提、做法、变体、限制和证据。实际采用与接班追溯见 [kb.md](../kb.md)。

**目的**：把每段开放区的范围、地面、构件、封路、边界、刷怪口和衔接写成数据。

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

## 命令

`kit detail area <文件>`，以及 `kit detail layout <layout.json>`。

## 拍板

不逐段停。所有开放区和 D2 的结构体都画完、核验全过后，用整关页（`kit page <n>`）一起交，消息按 [review.md](../review.md)，按段分节：

- 要你定的：路线和分支、封路和边界放在哪（熟悉这里的人走着自然不自然，哪里像空气墙）、玩法物件，每条附建议；画的过程中记下的 `questions` 一起问；
- 只是告诉你的：刷怪口、地面分区、场地构件、边界外看到什么。

## 完成

`kit detail area` 全部通过（连通、走不到、边界闭合、地面覆盖、封路不压路线、刷怪口位置、衔接点和门一致）。整关详设用户说可以后，跑 `kit approve L<nn>/detail`。

## 常见坑

- 只写了边界和封路，没写地面和构件，生成出来是一块平地。
- 刷怪口放在玩家看得见的地方，或者离路线太近。
