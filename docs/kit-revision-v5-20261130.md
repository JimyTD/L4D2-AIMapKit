# Kit v5 修订交付对照（2026-11-30）

本批只实施冻结规格 W1、W2、W3。负责人已批准实施，原话“全部拍板同意”。保留在本地修订分支，交总控审核；不合入 main、不推送。

## 输入与隔离

- Kit main 基线：`bafeb4fa23bef0a5ca5d4d593823c606d28cefc6`；开工工作区干净。
- 冻结规格：关联项目的 `issues/KIT-REVISION-PROPOSAL-20261130-v5.md`，项目提交 `a93757d`。
- SHA256：`bcdbc667bc5b872521d20ca6d129c63b525db6a9de3aaa8daf724ca8e9097754`。开工文件与提交内文件的 SHA256 均一致。
- worktree：`C:/Users/jimygong/.codex/worktrees/kit-v5-verify-fixes/L4D2-AIMapKit`。
- 本地分支：`codex/kit-v5-verify-fixes`。
- 只修改 Kit 检查脚本、回归样本、selftest 接入与本交付文档。关联项目、游戏目录、依赖均不修改；没有启动游戏或专服。原有 selftest 的地图编译与新增 BSP 样本均使用临时目录。

## 规格、实现与样本

| 项 | 本地提交 | 文件与实现 | 正样本 | 坏样本 |
|---|---|---|---|---|
| W1 | `091289760d4636c0d1296d4dcc5874022360ebb6` | `scripts/kitlib/verify.py` 新增 `needs_use()`，I1 只接收 button、elevator 与非可破且带 fires 的 clutter_block；E1 原判定不改。`scripts/kitlib/verify_v5_tests.py` 添加回归，`selftest.py` 接入。 | 可破、带 fires 的杂物匹配 func_breakable 时，E1 通过且不进入 I1；使用杂物匹配 func_button 时 I1 通过。故意在 what 写相反交互描述，结果仍只由结构字段决定。 | 可破杂物缺实体、匹配 prop_static 或 func_button 时 E1 失败；使用杂物缺 USABLE 实体时 I1 失败。 |
| W2 | `627955f8106aae1dff9135794d840a820e5d88dd` | `verify.py` 删除近战消防斧固定映射，保留近战刷点在 S2 母表；从 melee_weapon 读取 `scripts/melee/<名称>.txt`，使用 playermodel 的真实可见网格。缺键读取实际 FGD 默认。新增 MeleeTests。 | crowbar、electric_guitar、frying_pan 分别读取原版脚本和模型，带角度旋转计算真实底面，贴地样本通过。 | 三种模型底面陷入 8u 均失败；未知、any、random、多名称、缺键（实际 FGD 默认 any）、缺脚本、坏脚本、缺 playermodel、模型/网格无法解析均记未覆盖并说明原因。 |
| W3 | `ce7210a32b08280cbdcee71bd747e3e0946df03d` | `build_region()` 使用同一个 needs_use() 选择物件，将其所属开放区明确 walkable 的 ground 并集裁到 area 边界后纳入走查范围；保留孔洞。Walker、use_from 与 BSP 碰撞算法不改。新增 InteractionRegionTests。 | 临时编译的真实 BSP：按钮远离主路线，需要绕过长墙、经过 must_reach 附近才能走到，I1 通过；同图结构体内 I1 样本通过。 | 同样 BSP 在按钮四周加真实实心封闭体后 I1 失败，结构体内对应样本也失败。孔洞、不可走水面、不含 I1 物件的其他开放区未扩大；缺 ground 或超扩展预算明确未覆盖。 |

## 支持边界

`references/verify.md` 的走查范围、I1 与 S2 说明同步上述三项行为，随交付文档提交；没有添加规格外规则。

W1 只使用现有 kind、breakable、fires 字段；what 仅参与错误说明，不参与判定。`breakable: true` 的 clutter_block 按现有格式表示打坏触发，非可破且带 fires 的 clutter_block 保留使用交互语义。本批不新增“同时使用和打坏”格式，也不猜文字中的交互意图。

W2 用地图实际资源读取链解析明文近战脚本和 playermodel，没有按模型名固定映射。随机、多值、未知名称、不能读取/解析的脚本及无可用可见网格均不回退消防斧或标准包络。实际安装的 FGD 默认 melee_weapon 为 any，所以缺键未覆盖。原有非近战补给判定、S1 数量/类别匹配与物理下落规则保持原实现；实际拾取与运行行为仍待运行验收。

W3 只扩展含 I1 物件的开放区，不自动纳入其他开放区或整图。使用 ground_types 的 walkable=true，不按地面名称猜水深；设计地面仅定义 XY 搜索范围，不提供碰撞面、不保证连通。真实 BSP 缺地面、实心堵路或遮挡仍能失败。扩展支持上限为每个相关开放区 150000 个 12u XY 网格列，按可走面面积估算；超过上限、缺明确可走地面、未知 surface 或无效几何记 I1 未覆盖。此上限是范围扩展的计算支持边界，不是地图设计硬规则。结构体仍沿用原空间外扩 48u 的范围。

## 命令与真实结果

以下命令中的 `$python` 为关联项目 `.venv/Scripts/python.exe` 的绝对路径，`$projectRoot` 为关联项目绝对路径。所有命令在上述 worktree 内运行，设置 `PYTHONDONTWRITEBYTECODE=1`、`PYTHONIOENCODING=utf-8`；单独运行新样本还设置 `KIT_PROJECT=$projectRoot`。

```powershell
& $python scripts/kitlib/verify_v5_tests.py
& $python scripts/kit.py --project $projectRoot selftest
& $python scripts/check_clean.py
git diff --check
& $python scripts/kit.py --project $projectRoot verify 2 --build quick --out "$env:TEMP/kit-v5-verify-20261130/L02"
& $python scripts/kit.py --project $projectRoot verify 3 --build quick --out "$env:TEMP/kit-v5-verify-20261130/L03"
```

- 新增回归：7 个 unittest 测试全部通过，含多组子样本；最终分项运行耗时 3.532 秒，退出码 0，无跳过。
- 原有全量 selftest：退出码 0，最终输出 `selftest: 全部通过`。完整执行原有地图、发布与导航样本；三个 unittest 套件分别为 33、11、7 个测试，全部通过，无 NOTE、FAIL、MISS 或跳过。新增套件在全量运行中耗时 3.398 秒。
- check_clean：分项提交前及最终交付暂存后均通过；最终为 21 个本地禁词及模型名、140 个文件，退出码 0。
- git diff --check 与 git diff --cached --check：分项及最终交付暂存后均通过，退出码 0。
- 开发中确有失败：W2 初次样本未声明 brush 元数据，正样本缺承载面；未覆盖对象曾使用不可哈希字典；坏脚本 KeyValError 未捕获。均已修正并重跑通过，没有把中间失败当作通过。

两关验收只把报告写到临时目录（含 prt-baseline、object-facts、verify.json、verify-quick.json、VERIFY.md），不写关联项目 work/L0n 默认报告。这两次核验使用修订代码 HEAD `ce7210a32b08280cbdcee71bd747e3e0946df03d`。

| 只读验收 | I1 | E1 | S2 | 整关实际结果 |
|---|---|---|---|---|
| L02 quick | 4 项，0 错，0 未覆盖，通过；可破挡路物已排除 | 11 项，0 错，通过 | 31 项，0 错，0 未覆盖，通过 | 退出码 1；829 错、2 提醒，待完整编译 C6/C7/G1/X1；报告计时 68.9 秒，命令墙钟 84 秒。 |
| L03 quick | 2 项，0 错，0 未覆盖，通过 | 4 项，0 错，通过 | 55 次检查，1 错、1 未覆盖 | 退出码 1；966 错、2 提醒，报告计时 48.3 秒，命令墙钟 60.5 秒。 |

L03 的 S2 错误是医疗包（weapon_first_aid_kit_spawn，Hammer ID 1483）底面陷进 monitor01a 可见模型 10.9u，允许 4u；属于非近战实际承载错误。未覆盖对象是近战刷点 Hammer ID 934，melee_weapon=any，无法确定世界模型。其余原有整关错误（含 A5/A6 等）不属于本批，不调整规则或关联项目来压掉错误。整关 quick 通过也不能替代完整编译和人工运行验收。

临时报告：`C:/Users/jimygong/AppData/Local/Temp/kit-v5-verify-20261130/`。全量日志：`C:/Users/jimygong/AppData/Local/Temp/kit-v5-selftest-20261130.log`。报告内记录所读输入指纹；关联项目有并行生成线，本批没有改其文件。

## 交接

回归和只读验收已经完成。最终 HEAD 由本交付文档与检查说明提交形成，交接消息同时给出精确完整 hash；本文件列出的三项代码提交是规格映射依据。交付时 worktree 干净，原 main 仍为上述基线且干净；冻结规格指纹复核一致。按关联项目 AGENTS.md 的负责人书面授权向总控回报，消息不替代本文件。审核、合入 main、推送仍分别处理。
