# NAV 任务绑定与收回

接口只流转 BSP/NAV，不解析、生成、写回连接或验证 AI。人工游戏内流程仍按 HUMAN.md/RELEASE-GUIDE.md；手工成功不推为无人值守生成/分析通过。

```
kit nav stage <关号> [--vpk <明确包>] [--nav-source repo|vpk|none] [--game-dir <游戏目录>]
kit nav collect <关号> [--keep-loose] [--game-dir <游戏目录>]
kit nav clean [--game-dir <游戏目录>]
```

显式 --vpk 决定地图身份/BSP来源，缺地图失败，不用旧 build 回退。无显式包才按既定本地来源；多个包必须明确选择。包与仓库都有 NAV 时必须 --nav-source，仓库输入标“仓库NAV”。

stage 写散装文件前检查同名 BSP/NAV 和任务归属，无绑定残留、未结束任务或其他项目占用拒绝接管。`work/L<nn>/nav-stage.json` 与游戏 maps/.kit-nav/<map>.json 绑定项目、关、map、session、绝对散装目录、来源/hash、输入 NAV/hash、原回收绝对目标及初始存在/hash。

collect 锁原目标，build 改名不影响。缺绑定、BSP替换、目标被他人改变先报错保留现场；NAV 编辑 hash 改变正常，保存输入/输出。先原子写入并复验，再持久化收回凭据，最后逐文件清理。

占锁/写入失败保留现场。部分删除失败保存“已收回、清理待完成”和每文件结果，clean 按确认输出 hash 重试剩余文件，不要求已删 BSP 再存在；NAV 再变立即保护，旧凭据不能删新内容。clean 不接管无绑定残留，不清其他项目或未成功收回 NAV。结果只称收回/清理成功，不称 NAV 验收通过。
