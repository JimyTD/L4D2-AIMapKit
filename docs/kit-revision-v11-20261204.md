# Kit 修订 v11 交付对照：C7 与静态覆盖分开计（2026-12-04）

**工作区**：`<Kit 工作区>`
**分支**：`codex/kit-v11-c7`（基于 `main` `516c350`，即 v10 合入后的 main）
**问题来源**：负责人 2026-12-04 拍板 L01/L02 G9 时指出"硬标准不过，为什么？"

## 问题

改前 `kit verify` 把两件事算成一个布尔值：

```python
passed = not fails and not uncovered
```

`uncovered` 是"这项检查这次没覆盖到的对象/输入"（`unsupported`），不是内容错误。
结果是：只要有任何一项静态未覆盖（哪怕只是缺一个模型正面轴声明），
同一份 VMF 的快速档 `passed` 就是 false，完整编译的 C7 跟着连带 FAIL，
`technical_passed` 也是 false，`kit release` 也发布不了。

这等于把"没查完"当成"查出错"，一门关只要有一类对象进不了核验，
G9 就永远不可能合法完成，负责人在台账里看到的是"有失败，但没有可修的内容"。

## 改法

| 位置 | 改前 | 改后 |
|---|---|---|
| `scripts/kitlib/verify.py:3835` | `passed = not fails and not uncovered` | `passed = not fails`；新增 `coverage_complete = not uncovered` |
| `verify.json` | 只有 `passed`、`static_uncovered` | 增字段 `coverage_complete`（与 `static_uncovered` 同源） |
| `technical_passed` | `passed and full and not pending and not only` | 再加 `coverage_complete` |
| 终端输出 | `3 条错误，1 项静态未覆盖` 混在一句 | 错误与"覆盖未完成"分开报 |
| `VERIFY.md` 抬头 | 只写通过/没通过 | 覆盖未完成时追加"静态覆盖未完成：N 项未覆盖（…），交付前逐个给结论" |
| `scripts/kitlib/release.py:74` | 只查 `passed` | 再查 `coverage_complete`（旧报告无此字段时退回 `not static_uncovered`），未覆盖不能按技术通过发布 |

C7 自身判定（`verify.py:452–467`）没有改：它仍要求同 VMF 的快速档 `passed` 为 true、没加 `--only`、步骤不早于本次。
改的只是 `passed` 的含义——快速档内容有没有错，而不问覆盖到了哪里。

## 文档同步

- `references/verify.md:74`：C7 条目写明 `passed` 只看已执行静态项有没有错，覆盖另看 `coverage_complete` 与 `kit status`。
- `references/check-contract.md:3,5`：把"未覆盖不算通过"改成"覆盖未完成不等于内容失败，但也不算覆盖完成"；`passed` / `coverage_complete` / `technical_passed` 三者关系写清；发布消费仍要求覆盖完成。
- `references/steps/G9-delivery.md:42`：完成条件从"`passed` 为 true，或 passed 为 false 只因静态未覆盖"改成"`passed` 为 true 且 `coverage_complete` 为 true（`uncovered.json` 按对象逐个覆盖）"。

## 样本

| 样本 | 情形 | 期望 | 结果 |
|---|---|---|---|
| `full_without_quick` | 没跑快速档直接完整编译 | 报 C7 | OK → C7 |
| `full_after_quick` | 快速档全过再完整编译 | 全过 | OK |
| `full_after_quick_uncovered`（新增） | 快速档内容 0 错、P7 静态未覆盖；完整编译 | C7 不报、`passed` true、`coverage_complete` false、0 错 | OK |
| `verify_uncovered`（新增，kit release） | 完整编译通过但覆盖未完成 | A1 拦下，不按技术通过发布 | OK → `A1 … 静态覆盖未完成（未覆盖 P7）` |

新增样本的做法：设计里加一个写了 `face_deg`、地图里没有对应模型、`work/models.json` 也没有正面轴的物件，
P7 因此静态未覆盖；不改墙、不改几何，所以没有内容错误。

`scripts/kitlib/selftest.py` 增加 `coverage_incomplete` 分支，断言的正是这三个字段的组合，不是"没报错就算过"。

## 测试命令与真实结果

```
cd <Kit 工作区>
$env:PYTHONIOENCODING='utf-8'
<关联项目的 python> scripts\kit.py --project <关联项目> selftest
```

退出码 0；212 行 `OK`，0 行 `FAIL`/`MISS`，最后一行 `selftest: 全部通过`。日志 `C:/Users/jimygong/AppData/Local/Temp/kit-v11-selftest3.log`。
本机找到游戏目录，`vbsp`/`vvis`/`vrad`/`vpk` 样本全部真实跑过（含新增的两个样本），没有跳过项。

三个相关样本单跑结果（`verify_samples(only={...})` / `release_samples(only={...})`）：

- `full_without_quick` → OK，报 C7。
- `full_after_quick` → OK，全过。
- `full_after_quick_uncovered` → OK，`passed=true`、`coverage_complete=false`、`static_uncovered=[P7]`、0 FAIL、不报 C7。
- `verify_uncovered`（kit release）→ OK，`A1 … 静态覆盖未完成（未覆盖 P7）`，拒绝发布。

`python scripts/check_clean.py`：`clean: 21 keywords + model names, 152 files`，退出 0。
`git diff --check`：无输出，退出 0。

## 影响

- 已交付的旧 `verify.json` 没有 `coverage_complete`，`kit status`、`kit release` 按 `static_uncovered` 回退，不会因为缺字段突然放行。
- L01–L04 下一轮 `kit verify` 会得到 `passed=true`、`coverage_complete=false` 的组合：C7 不再连带失败，但 G9 完成条件仍要求 `uncovered.json` 逐对象给结论。
- 本改动不放松发布：`technical_passed` 和 `kit release` 都额外要求覆盖完成。
