# 核验状态与发布消费

每项规则区分 `pass`、`fail`、`not_applicable`（完整适用母表证据）、`unsupported`（缺输入/解析支持）与 `pending_runtime`。计数含 applicable、covered、uncovered、pending_runtime；原因、证据、相关规则/依赖版本和实际输入内容 SHA256 可查。混合已覆盖/未覆盖仍是 unsupported；零对象/零错误不能自动 pass。覆盖未完成不等于内容失败，但也不算覆盖完成；交付须在 `work/L<nn>/uncovered.json` 按对象逐个给结论，不得整组以支持范围放过。快速档的完整编译待办单列，不伪造通过，也不当内容失败。

`kit.verify/2.0` 保留旧字段，但 `passed` 只指已执行的静态项没有失败，不问还有多少对象没覆盖；覆盖是否做完单独用 `coverage_complete`（与 `static_uncovered` 一致）。`technical_passed` 要求 `passed`、`coverage_complete`、完整编译、无待办、无 --only；运行状态独立。旧总值 true 不转换为新增能力已验。发布按声明实际步骤消费必验静态规则 ID、相关规则/依赖版本、实际 BSP/VMF/实例/设计/日志/已读标准及资源内容指纹；缺失、过期、失败、未覆盖完成不算技术通过。

规则版本依相关函数与声明依赖，不依任意 Kit commit 或不相关 KB。G4 发布消费 G4 集合，不补仅 G6/G9 适用检查。测试发布仍需技术门槛，不要求 G9 拍板、所有关完成或运行全验；说明公开动态资源未知与运行待验。

运行记录留在已有 playtest/交付产物，含 package_sha256、bsp_sha256、nav_sha256（无 NAV 明确 null）、starting_conditions、operation、expected、actual、evidence、result，以及 dependencies 内容 hash 和 dependency_scope_evidence。编译日志不是游戏日志。`runtimeproof.validate` 核对完整性，`inherit` 只在范围证据和相关依赖集合完整且 hash 全未变时继承；共享脚本、模板、碰撞、触发链也是依赖，单个 key 不代证。范围不明待分析，已知改变定点重验，无证据旧 PASS 不迁移。

人工任务可另记 issue_id，填所回归的 issues.json / gaps.json 条目 id；常规试走可为 null。它是可选的条目关联字段，不改变运行证据的核验要求。
