# 原版知识的读取与实际采用

当前步骤入口 `kit kb list --step <步>`；缺步骤不猜阶段，`kit kb list` 展示全索引。机制实施前 `kit kb search <机制/类名>`，再 `kit kb show <id>`。默认 show 含事实、前提、步骤、建议、合法变体、限制和证据关键参数；事实仅来自可定位原版/FGD 证据，实例不自动升为通用硬标准。

幕必须 parent、按钮必须复位、模板保留开局实体必错、关键物无限刷必错、完成后必须停刷均不是通用不变量。不同机关依已有机制和需求判断，接线存在也不证明运行成功。

已有本关实施/交付 JSON 产物完成后，记录实际采用：

```
kit kb adopt <id> --record work/L01/delivery.json --key <元素/机制key> --mode "<采用方式或变体>" --precondition "<已满足前提>" [--consumer L01] [--consumer L02]
kit kb show <id> --hash <采用hash> --record work/L01/delivery.json
```

记录在原产物的 `kb_adoptions`，完整不可变内容版本在 `kb_versions[hash]`；项目 `kit.local.json.kb_records` 只登记链接。再次采用/复核替换该元素与 ID 的采用行，旧内容版本仍能检索。共用实现的消费者必须写清。未采用 KB 的自写实现不伪造引用；记录不证明理解或运行通过。

兼容保留的 `rules` 字段按条件性建议读取，与 `facts` 分开；默认 show 明示其角色，须结合前提、变体、限制和证据，不能把案例拓扑变成通用硬检查。

status 每次独立比较实际采用 hash 与当前条目，包括删除/撤回及丢失产物；新增不相关条目不触发对象返工，ack 只确认读过更新。接班打开这些产物链接和未复核对象。生成线新证据先入项目；Kit 修订线审核通用性与原版/FGD 定位后才入库。旧无记录项目显示“未建立追溯”。
