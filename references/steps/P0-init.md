# P0 开项目

**目的**：建好项目骨架，装齐依赖，定下 agent 配置。缺工具时流程走不完，所以先体检。

## 做

1. `kit init <目录> --name <项目名>`：复制项目骨架，资料库、待决定列表、`PROJECT.md`、`HUMAN.md`；生成项目 `AGENTS.md`。
2. `kit doctor --write`：体检依赖，把找到的游戏目录和 python 写进 `kit.local.json`（这个文件不提交）。
3. **请示并安装**：把 `kit doctor` 报缺的项整理成一张清单，一次请用户批准，批准后由你安装。清单就是批准范围；以后再要新依赖，改清单重新请示。游戏本体和 Authoring Tools 需要用户登录 Steam 自己装：写进 `HUMAN.md`，附上步骤。
   - **可选重型依赖：本地 3D 网格生成后端（`mesh_generator`）**（纯可选项，绝非 P0 必装项）：
     - **条件触发**：仅当项目确有复杂曲面/有机件需求、本机硬件体检达标（具备独立可计算 GPU 且显存 ≥ 12–16 GB、系统可用内存 ≥ 16–32 GB、空闲磁盘 ≥ 35–40 GB），且经负责人明确批准后，才在 P0（或首次需要前）一次性安装唯一后端并写进项目 `TOOLS.md` 与 `kit.local.json` 的 `mesh_generator`；
     - **低配/拒绝平滑回退**：若本机无合适独显、显存/磁盘空间吃紧或负责人不希望安装，直接写 `"mesh_generator": null`（或缺省不配），平滑回退到原版资源 + CC0 现成网格 + 完整 Blender 建模，**绝不阻塞 P0 过关**；
     - **不打断用户前台工作红线**：启用本地推理后端后，每次运行必须① 复用 `kit lock acquire mesh-gen` 全局串行互斥锁（严禁多关并发抢占显存）；② 推理前检查实时空闲显存，若空闲显存不足或检测到用户前台正在重度使用 GPU（如游戏、编辑器、渲染软件等）必须立即暂停让路、提示或跳过待空闲窗口；③ **严禁强杀、关闭或打断用户前台正在使用的任何软件**。
4. 再跑一次 `kit doctor`，直到全部通过。
5. **agent 与本地管线配置**：先查清当前环境能不能派子 agent、能不能给子 agent 指定模型、能不能新开会话、每个会话同时能派几个子 agent。再问用户四件事，一次问完：主模型档用什么；轻量档用什么；同时开发几关（一关从设计开工到成品交付占一个名额；开得越多，用户同一时间要审的越多）；允不允许会话按流程在固定接力点自动开下一段、开修订会话（见 [sessions.md](../sessions.md)；不允许的话，每到接力点会话把开场白写好，用户自己开）。写进 `kit.local.json` 的 `agents`；另写 `project_short`（项目简称，会话标题用，默认取项目目录名，不问用户）。如项目在 P0/G0 决定启用唯一外部网格生成后端，则在 `kit.local.json` 一次性写死 `mesh_generator`（`null` 表示全项目禁用；非空为固定可信命令列表，配合统一 `.glb` 入出参契约、同一套 Blender 后处理脚本与串行锁，严禁各关私换）：

   ```json
   "agents": {"subagents": true, "pick_model": true, "new_session": true, "max_subagents": 3,
              "main": "<模型名>", "light": "<模型名>", "max_parallel_lines": 2, "auto_handoff": true,
              "watchdog": true, "watchdog_interval_min": 30, "watchdog_stale_min": 30}
   ```

   `new_session` 记环境能力，`auto_handoff` 记用户的授权，两者分开；`watchdog` 默认跟 `auto_handoff` 走（默认每 `watchdog_interval_min=30` 分钟由总控自建心跳定时任务巡检一次，超过 `watchdog_stale_min=30` 分钟且无活跃编译/渲染进程记为停滞）。环境不支持子 agent 时写 `"subagents": false`：之后所有子 agent 任务都由你自己做，流程照走，只是慢。
6. 仓库：`git init` 和 `git lfs install`。骨架里的 `.gitattributes` 把图片等二进制交给 LFS，编译产物不提交。资料库里有网络照片的项目仓库不能公开。
7. 更新 `PROJECT.md` 的当前阶段。

## 拍板

文字即可，不需要网页：依赖清单是安装许可请求，一次列全请用户批准；agent 配置四问一次问完。依赖清单要包括生成线用的软件（如 Blender 和它的 Source 导出插件、标识用字体），批准过的写进项目的依赖清单，之后缺了直接装，不再请示。

## 完成

- 用户批准了依赖清单，`kit doctor` 全部通过。
- `kit status` 显示 P0 完成，下一步 P1。

## 常见坑

- 设计做到一半，或交给生成时才发现缺工具，整条线停下。
- 脚本里写死本机路径，换台机器就跑不了。路径只写进 `kit.local.json`。
