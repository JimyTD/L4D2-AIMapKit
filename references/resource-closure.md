# 发布资源闭包

`kit release` 先收集静态资源，再重新打开实际 VPK 和其中每张 BSP。复验只读该地图的内嵌资源、插件与锁定原版集合。开发散装目录只供收集，不参与复验。每张地图独立记录有效来源、SHA256、引用边、解析失败和动态未覆盖；不同 BSP 的同名内嵌文件属于各自地图，不合并为一个冲突。

项目 `kit.local.json` 的 `release` 配置：

```json
{
  "vanilla_layers": [
    {"id": "base", "path": "<原版 pak01_dir.vpk 的绝对路径>",
     "sha256": "<archive_layer 返回的 sha256>", "provenance": "<原版来源与版本证据>"}
  ],
  "precedence_evidence": "<多个原版层按优先级排列的核实依据>",
  "development_roots": ["<自制资源根目录>"],
  "entry_scripts": ["<相对 scripts/vscripts 的入口 .nut>"]
}
```

`development_roots` 不写时默认取项目根下存在的 `models/`、`materials/`、`scripts/`、`sound/`，见 [发布](release.md)。

锁定指纹用 Kit 的 Python 读取 `scripts/kitlib/closure.py` 的 `archive_layer(path, name).identity`：其 `sha256` 覆盖目录 VPK 及所有分片内容，`parts` 可定位变化文件。先核实来源，再登记，不能只因开发机存在就写“原版”。多层以配置顺序优先，必须记录覆盖证据；模型伴随文件不得自由跨来源拼接；MDL/PHY/VVD/VTX 的格式内 checksum 另行复验，同一已确认有效视图的官方覆盖可继承匹配的伴随版本。无法验证的跨层组合阻断。无法确认原版来源时，可将有使用许可的实际文件作为插件资源明确打包，不能默认为原版依赖。

支持 BSP 实体/static props/材质/overlay、MDL 默认文件格式的渲染伴随和各皮肤材质及 include model、VMT 常用纹理键与 include、VScript 字面量 IncludeScript/Precache 调用。缺 PHY 仅在已知物理/静态 vphysics 要求时失败，可选伴随不存在不误报。命名声音/音景、拼接路径、运行生成及脚本动态调用列未覆盖，不实现脚本解释器。

诊断在 `build/release/closure-collection.json` 与 `closure.json`。任何已知缺文件、解析失败、根 BSP 不同或模型伴随来源不一致均保留候选包并拒绝安装和登记版本；安装先复制并比对候选指纹，再替换旧包。存在动态未覆盖仅称“已覆盖静态依赖通过”，写进发布记录与更新说明。干净客户端挂载、加载和联机效果仍待运行验证。
