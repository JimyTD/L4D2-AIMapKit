# G7 环境与远景（每关一次）

**目的**：仅在 G6 落章通过后解锁。专做光照、雾效/色调、音景、3D 天空盒远景（`place: skybox`）、地面 detail/overlay（N6b）及完整编译面数与可见性预算（G1–G4、X1、N5、C6/C7、G7 交付细目 100%）。通过后自动落章解锁 G9 成品交付。

## 读

- 每关的时间和天气：读规划源文件 `design/plan/levels/L<n>.json` 的 time、weather（[format/plan.md](../format/plan.md)）。没有这两个字段的，读 DESIGN.md 本关一节，并在问题清单登记交给总控，把值补进源文件（这只是转写 P3 拍过板的内容，P3/L<n> 和 P4 因此显示的“拍板后已修改”按 [review.md](../review.md) 在下一次拍板时一并登记）。
- G6 的灯具位置清单；G2 的参照板；美术规范。
- 遇到雾效、天气、实体参数等原版机制时，先按需渐进查询知识库：`kit kb list --step G7` 或 `kit kb search <实体类名/关键词>`，命中后 `kit kb show <id>`；未覆盖的用 `kit game find/measure/model` 查实，材料先入本项目，Kit 修订线复审通用性与证据后才入库。实际采用与接班追溯见 [kb.md](../kb.md)。

## 做

1. **环境档案**：天空、月光或日光、雾、色调、后期。数值由生成线按美术规范的光色倾向定起始值，每项写 why；不在 G7 单独拍板，效果放到 G9 由负责人看新类型的视点，意见写回规范。
2. **布光规则**（可检查）：起点、终点安全屋各至少一个颜色取自美术规范光色表“暖”档的光源；每个事件触发物 event_light_r_u 以内有光源或发光面；沿路线相邻两个光源的间距不超过 light_gap_max_u（量法只有一套，见 [verify.md](../verify.md) 的 G2，由 kit verify 查，生成线不另写一套）；颜色按美术规范的光色表。目的是路线和互动物看得清：设计意图里本该暗的地方（断电、野外、写了黑的），可以靠月光、天光、手电和发光面看清，不为凑灯距补灯；这些地方在 manual-checks.md 写明理由，检查按理由放过。
3. **灯具和光源对得上**（脚本）：每个光源都有对应的灯具模型或发光面（G6 的灯具清单），没有“有光没灯”；布景文件里灯具组写 lit 为 true 的都有光源。设计数据里没有字段说明“亮着”的，不从中文推，登记进 fallbacks.json；格式缺这个字段的，在本段停顿点“只是告诉你的”里告诉负责人。
4. 设计案点名参照原版天气或雾时，用 `kit game find env_fog_controller --map <地图>` 取起始值，再由负责人看效果定。
5. **3D 天空盒和远景**：按设计写的账建，不是按生成线自己想的建。
   - 天空盒：`sky_camera` 必须有，缩放 ≥ `sky_camera_min_scale`，可玩范围到天空盒边界 ≥ `sky_camera_min_extent_m`（12 m 的旧值作废）。
   - `place: skybox` 的远景对象放进天空盒坐标；`place: main` 的按主图坐标建。`tier: sky` 的对象在主图坐标出现即算错。
   - 远景楼按设计写的 `facade` + `color` 建立面，不做窗洞、不做阳台；`far` 档单件笔刷面 ≤ `far_object_brushsides_max`，材质种数 ≤ `object_materials_max.far`。
   - **高密度林带与远景树配额**：`N5` 保持 450 万静态道具三角面硬上限不动；近中景高密度林带优先选低面原版树/带 LOD 树种并控密，严禁原版高模巨树吃光配额（静态道具 > 50% 上限且植被 > 75% 触发 `N5` WARN）反过来挤压核心建筑立面 `prop_static`；`> 150 m` 远景与 3D 天空盒林带豁免 Alpha Card 以防 Source 1 Overdraw。
   - 设计没写的远景、天际线、地面类型，不自己补、不用墙和横幅挡。`kit verify` 的 N1 会报“画面里有、账上没有”。
6. **光照密度**：室外大面 lightmapscale_out，室内 lightmapscale_in。
7. **音景**按美术规范的对照表：每种空间类型放对应的原版 soundscape。会响的物件：设计数据里没有声音字段的，同样不从中文推，登记进 fallbacks.json。
8. **不改设计几何**：环境、可见性或布光调优不得删改设计墙体、挖大块空洞或用 `modelscale` 缩放模型；可见性或光照确与设计冲突时登记 `gaps.json` 交回设计。

## 交给下一步

`build/L<nn>/report.json` 的 light 一节：补丁数、布光规则和灯具对应的错误数、没有音景的空间类型。

## 完成

`kit verify <关号> --step G7` 通过（[verify.md](../verify.md)）：跑过 vrad、补丁数 ≤ vrad_patch_max；跑过 vvis、可见比例 ≤ vis_ratio_max；有音景；N5/N6 过（全关三角面在预算内、地面 detail/overlay/植被/天空盒/地面材质对得上设计）；布光提醒（路线和互动物附近有光、光源附近有灯具）逐条处理，设计本该暗的写进 verify_dark_keys 并在 manual-checks.md 写理由。生成线自己写的检查只作自查，不作完成依据。先快速档后完整编译（[verify.md](../verify.md) 的“快速档和完整编译”）：带外观和摆件快速编译，`kit verify <关号> --step G7 --build quick` 除“待完整编译”的项以外全过，才开始完整编译；完整编译后再跑一次 `--build full`。G1 补丁数、X1 可见比例在快速档上标“待完整编译”，完整编译后才判。室外地面 ≥200 m² 的关，C7 要求快速档先跑到 G7：地面和远景的问题在快速档就能查，不留到完整编译之后。起点终点的暖光、每种空间类型对应的音景名，由本步 agent 按美术规范核对，结果写进 `work/L<nn>/manual-checks.md`。

## 常见坑

- 亮窗用 brush 做，面数顶爆。
- vrad 补丁数超上限直接退出（室外大面要降低光照密度）。
- 整关用 vrad -final 耗时过长。
- 从 what、text 这类中文里猜灯亮不亮、会不会响。

