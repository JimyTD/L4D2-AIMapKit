"""kit: the L4D2 AIMapKit command line. Run from inside a project, or pass --project <dir>.

Each step page (references/steps/) names the commands it uses. "kit <command> -h" shows the arguments.
Exit code 0 means the check passed; 1 means it failed and the step is not done.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "kitlib"))
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except AttributeError:
    pass


def _path(p) -> Path:
    """A file argument: absolute, relative to the current directory, or relative to the project root."""
    from project import root
    q = Path(p)
    if q.is_absolute() or q.exists():
        return q.resolve()
    return (root() / q).resolve()


def _many(run, paths, verbose):
    if verbose:
        sys.argv.append("-v")
    return 1 if sum(run(_path(p)) for p in paths) else 0


def cmd(a) -> int:
    import manage
    c = a.cmd
    if c == "init":
        return manage.init(Path(a.dir), a.name)
    if c == "agents":
        import agents
        return agents.agents()
    if c == "todo":
        import todo
        return todo.todo()
    if c == "doctor":
        return manage.doctor(a.write)
    if c == "status":
        return manage.ack() if a.ack else manage.status()
    if c == "approve":
        return manage.approve(a.unit, a.note, fix_of=a.fix_of, trivial_fix=a.trivial_fix)
    if c == "sources":
        if a.sub == "check":
            return manage.sources_check()
        if a.sub == "find":
            return manage.sources_find(a.subject, a.use)
        if a.sub == "add-oral":
            import pdtools
            return pdtools.sources_add_oral(a.level, a.subject, a.text)
        if getattr(a, "clean", False):
            import pdtools
            return pdtools.sources_add_clean(_path(a.inbox))
        return manage.sources_add(_path(a.inbox))
    if c == "sync-project":
        import pdtools
        return pdtools.sync_project()
    if c == "check":
        return manage.check_campaign()
    if c == "geo":
        import geo
        import imagery
        if a.sub == "fetch":
            print(geo.fetch_osm())
            return 0
        res = imagery.mirror_check()
        if not res:
            print("没有地标（campaign.json geo.landmarks）或没有影像：防镜像检查没有做")
            return 1
        for name, ok, detail in res:
            print(("PASS " if ok else "FAIL ") + name + " | " + detail)
        return 0 if all(ok for _, ok, _ in res) else 1
    if c == "plan":
        if a.sub == "build":
            import plan_build
            return plan_build.main()
        if a.sub == "verify":
            import plan_verify
            return plan_verify.main(check_render=not a.no_render)
        import plan_render
        return plan_render.main()
    if c == "game":
        import game
        if a.sub == "classes":
            names = sorted(n for n in game.classes() if not a.pattern or a.pattern in n)
            print("\n".join(names) if names else "没有匹配的类名")
            return 0
        if a.sub == "maps":
            print("\n".join(game.campaign_maps()))
            return 0
        if a.sub == "find":
            print(json.dumps(game.find(a.cls, a.map, a.limit), ensure_ascii=False, indent=1))
            return 0
        if a.sub == "model":
            print(json.dumps(game.model_info(a.path), ensure_ascii=False, indent=1))
            return 0
        print(json.dumps(game.measure(a.map, a.what), ensure_ascii=False, indent=1))
        return 0
    if c == "detail":
        if a.sub == "structure":
            import structure
            return _many(structure.run, a.files, a.verbose)
        if a.sub == "area":
            import area
            return _many(area.run, a.files, a.verbose)
        if a.sub == "layout":
            import layout
            return _many(layout.run, a.files, a.verbose)
        if a.sub == "compress":
            import compress
            return compress.run(_path(a.file))
        if a.sub == "estimate":
            import estimate
            return estimate.run(a.level)
        if a.sub == "describe":
            import ident
            return ident.describe(a.level)
        if a.sub == "auto-origin":
            import pdtools
            return pdtools.auto_origin(a.level, write_back=a.write)
        if a.sub == "split-gaps":
            import pdtools
            return pdtools.split_gaps(a.level)
        import scaffold_cli
        return scaffold_cli.run(a)
    if c == "spec":
        import spec
        from project import level_dir
        if a.verbose:
            sys.argv.append("-v")
        return 1 if spec.run(level_dir(a.level)) else 0
    if c == "page":
        import page
        from project import level_dir
        page.main(level_dir(a.level))
        return 0
    if c == "verify":
        import verify
        return verify.run(a.level, a)
    if c == "inputs":
        import verify
        return verify.write_inputs(a.level, _path(a.vmf), a.used)
    if c == "ident":
        import ident
        return ident.run_check(a.level, _path(a.vmf), a.step)
    if c == "scene":
        import scenery
        from project import level_dir, rd, root
        sp = level_dir(a.level) / "spec.json"
        if not sp.exists():
            raise SystemExit(f"没有 L{a.level:02d}/spec.json：先跑 kit spec {a.level}")
        return scenery.run_audit(a.level, rd(sp), root() / "work" / f"L{a.level:02d}")
    if c == "blind":
        import blind
        import vdesign
        import vmap
        from project import level_dir, rd
        lv = level_dir(a.level)
        spec_p, el_p = lv / "spec.json", lv / "elements.json"
        if not spec_p.exists():
            raise SystemExit(f"没有 {lv.name}/spec.json：先跑 kit spec {a.level}")
        design = vdesign.Design(rd(spec_p), rd(el_p)["elements"] if el_p.exists() else [])
        bsp = Path(a.bsp).resolve() if a.bsp else None
        if bsp is None:
            from project import root as get_root
            cands = sorted((get_root() / "build" / f"L{a.level:02d}").glob("*.bsp"))
            named = [p for p in cands if p.stem.endswith(f"m{a.level}")]
            cands = named or cands
            if len(cands) != 1:
                raise SystemExit(f"build/L{a.level:02d}/ 里没有唯一的一张 BSP：用 --bsp 指定")
            bsp = cands[0]
        md = vmap.MapData(bsp)
        visual = vmap.visual_sha(md)
        if a.sub == "poses":
            return blind.print_poses(design, visual)
        if a.sub == "plan":
            return blind.plan(a.level, _path(a.shots), a.round, design, md, visual)
        return blind.collect(a.level, a.round, design, md, visual)
    if c == "nav":
        import nav
        if a.sub == "stage":
            return nav.stage(a.level, a.game_dir, a.addons, a.vpk, a.nav_source)
        if a.sub == "collect":
            return nav.collect(a.level, a.game_dir, a.keep_loose)
        return nav.clean(a.game_dir)
    if c == "release":
        import release
        return release.run(a)
    if c == "kb":
        import kb
        if a.sub == "list":
            return kb.list_cmd(a.step)
        if a.sub == "search":
            return kb.search_cmd(a.query, a.step)
        if a.sub == "adopt":
            return kb.adopt_cmd(a.id, a.record, a.key, a.mode, a.precondition, a.consumer)
        return kb.show_cmd(a.ids, a.format, a.hash, a.record)
    if c == "health":
        import ops
        return ops.health(a.level, a.stale_minutes, a.json,
                          record_wake=a.record_wake, record_replace=a.record_replace,
                          reset_watchdog=a.reset_watchdog, note=a.note)
    if c == "brief":
        import ops
        return ops.brief(a.role, a.level)
    if c == "dashboard":
        import ops
        return ops.dashboard(a.level, a.json)
    if c == "impact":
        import stepgate
        return stepgate.impact(a.level, a.paths, apply=a.apply)
    if c == "prefilter":
        import prefilter
        bad = 0
        for p in a.images:
            fp = _path(p)
            errs = prefilter.check_image_health(fp)
            if errs:
                print(f"FAIL {fp.name}：{'；'.join(errs)}")
                bad += 1
            else:
                print(f"OK   {fp.name}")
        return 1 if bad else 0
    if c == "gtools":
        import gtools
        if a.sub == "art-check":
            return gtools.art_check()
        if a.sub == "refs-check":
            return gtools.refs_check(a.level)
        if a.sub == "model-check":
            return gtools.model_check(a.level)
        if a.sub == "invalidate":
            return gtools.invalidate(a.level)
        if a.sub == "delivery-draft":
            return gtools.delivery_draft(a.level)
        if a.sub == "locate":
            return gtools.locate(a.level, a.x, a.y, a.z)
        if a.sub == "handover-gen":
            return gtools.handover_gen(a.level)
    if c == "issue":
        import guard
        if a.sub == "add":
            return guard.issue_add(a.id, a.to, a.problem, element=a.element, ledger=a.ledger)
        return guard.issue_set(a.id, a.status, a.actor, evidence=a.evidence, bsp=a.bsp,
                               regress=a.regress, note=a.note, ledger=a.ledger)
    if c == "guard":
        import guard
        return guard.guard_commit(a.role, level=a.level, paths=a.paths or None)
    if c == "lock":
        import guard
        if a.sub == "acquire":
            return guard.lock_acquire(a.name, a.holder, ttl_minutes=a.ttl)
        if a.sub == "release":
            return guard.lock_release(a.name)
        return guard.lock_clean_stale()
    if c == "selftest":
        import selftest
        return selftest.run()
    raise SystemExit(f"unknown command {c}")


def parser():
    p = argparse.ArgumentParser(prog="kit", description=__doc__.splitlines()[0])
    p.add_argument("--project", help="项目目录（默认从当前目录向上找 PROJECT.md）")
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("init", help="P0 建项目骨架")
    x.add_argument("dir")
    x.add_argument("--name", required=True, help="项目名（写进 PROJECT.md）")
    s.add_parser("agents", help="按当前 Kit 重写 AGENTS.md 的 Kit 区；项目区不动")
    s.add_parser("todo", help="从 issues.json 和各关 gaps.json 生成 TODO.md；不覆盖手写文件")
    x = s.add_parser("doctor", help="P0 体检依赖")
    x.add_argument("--write", action="store_true", help="把找到的游戏目录和 python 写进 kit.local.json")
    x = s.add_parser("status", help="按项目文件算进度、过期和下一步；Kit 更新过会列出要重读的页面")
    x.add_argument("--ack", action="store_true", help="已重读改过的页面：记下当前 Kit 版本")
    x = s.add_parser("approve", help="记录用户拍板（单元名见 kit status，可一次写多个）")
    x.add_argument("unit", nargs="+")
    x.add_argument("--note", default="")
    x.add_argument("--fix-of", default="", help="受控授权纠错落章：填写已获用户批准的台账条目 ID（仅限已拍板单元且未触及核心设计红线）")
    x.add_argument("--trivial-fix", default="", help="极小机械白名单自动纠错落章（与 --fix-of 互斥）：仅限 5 类纯数据/格式笔误，自动写 [规则自动纠错] 并于 G9 汇总")
    x = s.add_parser("sources", help="P2 资料索引")
    ss = x.add_subparsers(dest="sub", required=True)
    ss.add_parser("check")
    y = ss.add_parser("find")
    y.add_argument("subject", nargs="?")
    y.add_argument("--use", choices=("geodata", "structure", "look", "game", "asset"))
    y = ss.add_parser("add", help="合并子 agent 的候选条目文件")
    y.add_argument("inbox")
    y.add_argument("--clean", action="store_true", help="按 URL/SHA256 自动去重并删除已合并的 inbox")
    y = ss.add_parser("add-oral", help="录入口述确认至 sources/oral/、更新 index.json 并写 FACTS.md 确认头")
    y.add_argument("--level", type=int, required=True)
    y.add_argument("--subject", required=True)
    y.add_argument("--text", required=True)
    s.add_parser("sync-project", help="从真实状态自动渲染 PROJECT.md 的 Kit 托管同步块")
    x = s.add_parser("check", help="P1 检查 campaign.json")
    x.add_argument("what", choices=("campaign",))
    x = s.add_parser("geo", help="P2/P3 地理数据")
    ss = x.add_subparsers(dest="sub", required=True)
    ss.add_parser("fetch", help="按 campaign.json geo.bbox 下载 OSM")
    ss.add_parser("check-mirror", help="地标像素级防镜像检查")
    x = s.add_parser("plan", help="P3/P4 规划数据")
    ss = x.add_subparsers(dest="sub", required=True)
    ss.add_parser("build")
    y = ss.add_parser("verify")
    y.add_argument("--no-render", action="store_true")
    ss.add_parser("render")
    x = s.add_parser("game", help="读游戏文件（不启动游戏）")
    ss = x.add_subparsers(dest="sub", required=True)
    y = ss.add_parser("classes")
    y.add_argument("pattern", nargs="?")
    ss.add_parser("maps")
    y = ss.add_parser("find", help="原版地图里某个实体类的用法和连线")
    y.add_argument("cls")
    y.add_argument("--map")
    y.add_argument("--limit", type=int, default=20)
    y = ss.add_parser("measure", help="量一张原版地图里的笔刷实体或模型")
    y.add_argument("map")
    y.add_argument("what", help="笔刷实体类名，或模型路径的一部分")
    y = ss.add_parser("model", help="一个模型的尺寸和能否做静态道具")
    y.add_argument("path")
    x = s.add_parser("detail", help="D1–D4 详设")
    ss = x.add_subparsers(dest="sub", required=True)
    for k in ("structure", "area", "layout"):
        y = ss.add_parser(k)
        y.add_argument("files", nargs="+")
        y.add_argument("-v", "--verbose", action="store_true")
    y = ss.add_parser("compress")
    y.add_argument("file")
    y = ss.add_parser("estimate", help="D1 按分级粗估整关面数")
    y.add_argument("level", type=int)
    y = ss.add_parser("describe", help="D6 按 preview.json 的视点从设计数据生成画面描述（不写地名），给生图对比用")
    y.add_argument("level", type=int)
    y = ss.add_parser("auto-origin", help="D5 自动计算居中整关的 layout.json origin_m")
    y.add_argument("level", type=int)
    y.add_argument("--write", action="store_true")
    y = ss.add_parser("split-gaps", help="D7 按 affects 闭集自动分流 gaps.json 至设计修订与生成自决")
    y.add_argument("level", type=int)
    y = ss.add_parser("scaffold", help="从地理数据起稿")
    y.add_argument("what", choices=("near", "corridor", "ground", "close-roads", "boundary", "facade"))
    y.add_argument("--in", dest="inp", required=True, help="参数 JSON 文件（字段见 references/format/scaffold.md）")
    y.add_argument("--out", required=True)
    x = s.add_parser("spec", help="D5 合成整关规格")
    x.add_argument("level", type=int)
    x.add_argument("-v", "--verbose", action="store_true")
    x = s.add_parser("page", help="D6 整关评审页")
    x.add_argument("level", type=int)
    x = s.add_parser("verify", help="G3–G9 通用验收：只读最终地图、设计数据和游戏文件，结果写 work/L<nn>/verify.json")
    x.add_argument("level", type=int)
    x.add_argument("--step", default=None, help="跑到哪一步的检查（G3 G4 G5 G6 G7 G9）；存在步骤状态机时默认取当前步，否则默认 G9")
    x.add_argument("--diagnose", action="store_true", help="只读诊断模式：跳过顺序闸门拦截，也不写 stamps")
    x.add_argument("--build", choices=("quick", "full"), help="这张图是快速编译（vvis、vrad -fast）还是完整编译；不写时按日志判断。"
                   "快速档上只有完整编译才能判的项标“待完整编译”，完整编译要求同一份 VMF 先在快速档上过")
    x.add_argument("--only", help="只跑这些组（逗号分隔：fresh,compile,geometry,walk,doors,logic,level,interact,entities,supply,hazard,resources,text,models,looks,placement,dressing,light,vis）")
    x.add_argument("--bsp", help="最终 BSP（默认 build/L<nn>/ 里唯一的那张）")
    x.add_argument("--vmf", help="编译它用的 VMF（默认和 BSP 同名）")
    x.add_argument("--log", help="编译日志（默认和 BSP 同名的 .log）")
    x.add_argument("--generator", action="append", help="生成器代码的目录或文件（默认 kit.local.json 的 verify.generator）")
    x.add_argument("--set", action="append", help="这次运行临时用的待决定值 id=json，不写回项目")
    x.add_argument("--out", help="结果目录（默认 work/L<nn>/）")
    x.add_argument("-v", "--verbose", action="store_true")
    x = s.add_parser("inputs", help="生成器写完 VMF 后记下这张图用到的标准值和 spec 指纹（<地图>.inputs.json，kit verify F1 读）")
    x.add_argument("level", type=int)
    x.add_argument("--vmf", required=True, help="刚写出的 VMF")
    x.add_argument("--used", action="append", required=True, help="这一关生成时读过的待决定项 id，逗号分隔，可重复")
    x = s.add_parser("ident", help="编译前核对要素表：ident.done.json 写的材质、模型、实体在 VMF 里并落在要素的位置上（结果 work/L<nn>/ident-check.json）")
    x.add_argument("level", type=int)
    x.add_argument("--vmf", required=True, help="要编译的 VMF")
    x.add_argument("--step", default="G5", help="G3、G4 只查 geometry 为 true 的条目；G5 起查全部（默认 G5）")
    x = s.add_parser("scene", help="场地外围与远景：按设计数据出扇区账表（work/L<nn>/scene-audit.md，给人看的）")
    ss = x.add_subparsers(dest="sub", required=True)
    y = ss.add_parser("audit", help="每个视点切 12 个扇区，列出这里应该看到什么、角宽、来源；没有账的扇区单列")
    y.add_argument("level", type=int)
    x = s.add_parser("blind", help="室内盲审：Kit 出机位、匿名交题、收回原始答案、自己判（G6 第 9 条）")
    ss = x.add_subparsers(dest="sub", required=True)
    y = ss.add_parser("poses", help="按设计算出这一关每一间要审的进门机位（交给会话去渲染）")
    y.add_argument("level", type=int)
    y.add_argument("--bsp", help="默认 build/L<nn>/ 里唯一的那张")
    y = ss.add_parser("plan", help="核对 shots.json 的机位，重编码成匿名图，写 task.json（映射只在 plan.json）")
    y.add_argument("level", type=int)
    y.add_argument("--shots", required=True, help="会话渲染的 [{\"room_key\", \"pose\", \"file\"}] 清单")
    y.add_argument("--round", required=True, help="这一轮的编号（同时是打乱顺序的种子）")
    y.add_argument("--bsp", help="默认 build/L<nn>/ 里唯一的那张")
    y = ss.add_parser("collect", help="读 answers.json，由 Kit 算出 each room 的判定，写 interior-review.json")
    y.add_argument("level", type=int)
    y.add_argument("--round", required=True)
    y.add_argument("--bsp", help="默认 build/L<nn>/ 里唯一的那张")
    x = s.add_parser("nav", help="导航网格流转：stage 放散装图进游戏生成/修补，collect 收回 nav/ 并清理散装，clean 清理残留")
    ss = x.add_subparsers(dest="sub", required=True)
    y = ss.add_parser("stage", help="把这一关的 .bsp（本地 build 或 VPK 解出）和已有 .nav 放到游戏 left4dead2/maps/")
    y.add_argument("--nav-source", choices=("repo", "vpk", "none"), help="多个 NAV 候选时明确选择输入来源")
    y.add_argument("level", type=int)
    y.add_argument("--game-dir", help="游戏根目录（默认 kit.local.json 的 game_dir）")
    y.add_argument("--addons", help="VPK 所在 addons 目录（默认 <游戏>/left4dead2/addons）")
    y.add_argument("--vpk", help="显式指定 VPK 文件（副机无 build/ 时从里面解出 .bsp）")
    y = ss.add_parser("collect", help="把游戏 left4dead2/maps/<map>.nav 收回仓库 nav/ 并默认删除散装 .bsp/.nav")
    y.add_argument("level", type=int)
    y.add_argument("--game-dir", help="游戏根目录（默认 kit.local.json 的 game_dir）")
    y.add_argument("--keep-loose", action="store_true", help="收回后保留散装 .bsp/.nav（注意：会遮蔽 addons/*.vpk）")
    y = ss.add_parser("clean", help="清理游戏 left4dead2/maps/ 下属于本项目的散装 .bsp/.nav 残留（若散装 .nav 更新则拒绝误删）")
    y.add_argument("--game-dir", help="游戏根目录（默认 kit.local.json 的 game_dir）")
    x = s.add_parser("release", help="发布（负责人要求时才做）：检查做出来的几关能连成战役，打包成插件装进游戏 addons（不启动游戏、不上传）")
    x.add_argument("--upto", type=int, help="发布到第几关（默认 build/ 里连续做出来的最后一关）")
    x.add_argument("--notes", help="这一版的更新说明（写进 release/CHANGELOG.md）")
    x.add_argument("--dry-run", action="store_true", help="只检查，不打包、不装、不改版本号")
    x.add_argument("--addons", help="装到哪个目录（默认 <游戏>/left4dead2/addons）")
    x = s.add_parser("kb", help="面向 AI 的 L4D2 知识库（渐进加载：list/search 看紧凑索引，show 看单条完整规则与原版证据）")
    ss = x.add_subparsers(dest="sub", required=True)
    y = ss.add_parser("list", help="列知识库紧凑索引（可按步骤过滤）")
    y.add_argument("--step", help="只列适用该步骤的条目（如 D2、G3、G4、G5、G6）")
    y = ss.add_parser("search", help="按查询词/实体类名/关键词检索匹配条目摘要")
    y.add_argument("query", nargs="+", help="查询词、实体类名或标签")
    y.add_argument("--step", help="限定适用步骤")
    y = ss.add_parser("show", help="输出一条或多条知识的完整结构化规则、反例、不变量与原版证据")
    y.add_argument("ids", nargs="+", help="条目 id（从 list 或 search 取得）")
    y.add_argument("--format", choices=("compact", "json"), default="compact", help="输出格式（默认紧凑可读，json 为完整机器结构）")
    y.add_argument("--hash", help="从已有采用记录检索旧内容 hash")
    y.add_argument("--record", help="含旧内容版本的实施/交付 JSON 路径")
    y = ss.add_parser("adopt", help="在已有实施/交付 JSON 中记录实际采用与可检索内容版本")
    y.add_argument("id")
    y.add_argument("--record", required=True)
    y.add_argument("--key", required=True)
    y.add_argument("--mode", required=True, help="采用方式/变体")
    y.add_argument("--precondition", action="append", required=True, help="已满足前提，重复传入")
    y.add_argument("--consumer", action="append", default=[], help="共用实现的受影响关/消费者")
    x = s.add_parser("health", help="总控定时看门狗心跳体检：活跃进程、当前步、推进耗时、锁与熔断")
    x.add_argument("--level", type=int)
    x.add_argument("--stale-minutes", type=int, default=None, help="空闲停滞阈值（分钟，默认读 kit.local.json 的 agents.watchdog_stale_min，缺省 30）")
    x.add_argument("--record-wake", action="store_true", help="为 --level 记录一次唤醒计数（满 2 次建议换班）")
    x.add_argument("--record-replace", action="store_true", help="为 --level 记录一次换班计数并清零唤醒计数（满 2 次触发熔断）")
    x.add_argument("--reset-watchdog", action="store_true", help="为 --level 清零看门狗唤醒与换班计数")
    x.add_argument("--note", default="")
    x.add_argument("--json", action="store_true")
    x = s.add_parser("brief", help="输出本线极简接班包（当前步、未关问题、KB 提醒、日志尾节）")
    x.add_argument("--role", choices=("controller", "design", "build", "revision"), required=True)
    x.add_argument("--level", type=int)
    x = s.add_parser("dashboard", help="按 G3→G4→G5→G6→G7→G9 严格排序展示各关分层状态与最早阻塞步")
    x.add_argument("--level", type=int)
    x.add_argument("--json", action="store_true")
    x = s.add_parser("impact", help="按依赖图计算改动影响的最早步骤，可选 --apply 自动回拨并标下游过期")
    x.add_argument("level", type=int)
    x.add_argument("paths", nargs="+")
    x.add_argument("--apply", action="store_true")
    x = s.add_parser("prefilter", help="盲审/预览图前置像素健康硬筛（拦截全黑、过曝、纯单色、品红缺材质）")
    x.add_argument("images", nargs="+")
    x = s.add_parser("gtools", help="生成与交付阶段确定性脚本工具（替代 manual-checks 纯数据核对）")
    ss = x.add_subparsers(dest="sub", required=True)
    ss.add_parser("art-check", help="G0 检查 art.md 引用与 G0 待决定项")
    y = ss.add_parser("refs-check", help="G2 检查 refs.json 引用存在性与地标来源等级")
    y.add_argument("level", type=int)
    y = ss.add_parser("model-check", help="G5 检查 models.json 粗品类与尺寸字段")
    y.add_argument("--level", type=int)
    y = ss.add_parser("invalidate", help="G9 自动比对新旧 parts.json 生成 invalidated.json")
    y.add_argument("level", type=int)
    y = ss.add_parser("delivery-draft", help="G9 自动汇总 verify.json 与交付细目销账生成交付草稿")
    y.add_argument("level", type=int)
    y = ss.add_parser("locate", help="G10 按 Hammer 坐标反查最近构件 key")
    y.add_argument("level", type=int)
    y.add_argument("x", type=float)
    y.add_argument("y", type=float)
    y.add_argument("z", type=float)
    y = ss.add_parser("handover-gen", help="G10 按 invalidated.json 自动生成 human-todo.json")
    y.add_argument("level", type=int)
    x = s.add_parser("issue", help="受控问题台账流转（强制证据绑定当前 BSP 与 3 次重开自动熔断）")
    ss = x.add_subparsers(dest="sub", required=True)
    y = ss.add_parser("add", help="新增问题条目（防同 key 重复开单）")
    y.add_argument("id")
    y.add_argument("--to", required=True)
    y.add_argument("--problem", required=True)
    y.add_argument("--element", default="")
    y.add_argument("--ledger", default="issues.json")
    y = ss.add_parser("set", help="按角色权限流转状态（receiver 标已修复/驳回，finder/user 关闭）")
    y.add_argument("id")
    y.add_argument("--status", required=True)
    y.add_argument("--actor", choices=("receiver", "finder", "user"), required=True)
    y.add_argument("--evidence", default="")
    y.add_argument("--bsp", default="")
    y.add_argument("--regress", action="append", default=[])
    y.add_argument("--note", default="")
    y.add_argument("--ledger", default="issues.json")
    x = s.add_parser("guard", help="按角色与文件归属白名单校验待提交改动")
    x.add_argument("--role", choices=("controller", "design", "build", "revision"), required=True)
    x.add_argument("--level", type=int)
    x.add_argument("paths", nargs="*")
    x = s.add_parser("lock", help="防死锁互斥锁（PID + TTL，支持自动清理残留锁）")
    ss = x.add_subparsers(dest="sub", required=True)
    y = ss.add_parser("acquire")
    y.add_argument("name")
    y.add_argument("--holder", required=True)
    y.add_argument("--ttl", type=int, default=120)
    y = ss.add_parser("release")
    y.add_argument("name")
    ss.add_parser("clean-stale")
    s.add_parser("selftest", help="Kit 自测（改脚本后跑）")
    return p


def main() -> int:
    a = parser().parse_args()
    if a.project:
        os.environ["KIT_PROJECT"] = str(Path(a.project).resolve())
    from project import KitError
    try:
        return cmd(a)
    except KitError as e:
        print(f"错误：{e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())

