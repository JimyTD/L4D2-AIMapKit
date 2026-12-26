"""Targeted self-tests for KIT-U01..KIT-U09 upgrade rules and deterministic scripts."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
from contextlib import redirect_stdout
from pathlib import Path


def _expect(bad: list[int], what: str, passed: bool, detail="") -> None:
    print(("OK   " if passed else "FAIL ") + what + ("" if passed else f"：{detail}"))
    if not passed:
        bad[0] += 1


def test_u02_ops() -> int:
    import ops
    import agents

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u02_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True)
        (tmp / "work" / "L01").mkdir(parents=True)
        (tmp / "logs").mkdir(parents=True)
        (tmp / "logs" / "L01-build.md").write_text("## 节1\n旧\n## 节2\n最新推进内容\n", encoding="utf-8")
        (tmp / "work" / "L01" / "step-state.json").write_text(
            json.dumps({"level": "L01", "current_step": "G5", "steps": {"G3": {"status": "passed"}, "G4": {"status": "passed"}, "G5": {"status": "active"}}}),
            encoding="utf-8",
        )
        (tmp / "work" / "L01" / "verify.json").write_text(
            json.dumps({"checks": [
                {"id": "W1", "group": "walk", "state": "pass"},
                {"id": "N8", "group": "scenery_geo", "state": "fail"},
                {"id": "R4", "group": "dressing", "state": "fail"},
            ]}),
            encoding="utf-8",
        )
        (tmp / "issues.json").write_text(
            json.dumps([{"id": "I-1", "to": "L01 生成", "status": "待处理", "problem": "测试项", "reopen_count": 3}]),
            encoding="utf-8",
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.health(level=1, as_json=True, project=tmp)
        h = json.loads(buf.getvalue())
        _expect(bad, "kit health：识别熔断状态并建议 escalate_user",
                h["levels"][0]["state"] == "circuit_breaker" and h["levels"][0]["action"] == "escalate_user", h)

        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.dashboard(level=1, as_json=True, project=tmp)
        d = json.loads(buf.getvalue())
        _expect(bad, "kit dashboard：严格定位最早阻塞步为 G5（先于 G6）",
                d["levels"][0]["first_blocking_step"] == "G5" and "N8" in d["levels"][0]["steps"]["G5"]["fail_ids"], d)

        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.brief("build", level=1, project=tmp)
        btext = buf.getvalue()
        _expect(bad, "kit brief：输出唯一当前步、相关条目与日志末节",
                "唯一当前步：G5" in btext and "I-1" in btext and "最新推进内容" in btext, btext)

        blk = agents.block()
        _expect(bad, "kit agents 同步写入第一原则与纯监工红线",
                "第一原则（用户角色）" in blk and "总控（纯监工）" in blk and "无放行权" in blk, blk[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u03_deliverables() -> int:
    import deliverables
    from types import SimpleNamespace

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u03_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        ld = tmp / "design" / "detail" / "L01"
        ld.mkdir(parents=True)
        (tmp / "standards").mkdir(parents=True)
        (tmp / "work" / "L01").mkdir(parents=True)

        # 1. Singleton group_tol rejected; excessive group_tol rejected
        errs = []
        def ok_fn(_g, msg, passed, _d=""):
            if not passed:
                errs.append(msg)
        bad_spec = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [{"id": "yard", "data": {"scenery": [
                {"id": "b1", "type": "building_row", "count": 1, "poly": [[0, 0], [10, 0], [10, 10], [0, 10]], "group_tol": {"min_ratio": 0.8}},
                {"id": "t1", "type": "tree_line", "count": 10, "poly": [[0, 0], [20, 0], [20, 20], [0, 20]], "group_tol": {"min_ratio": 0.5}},
            ]}}],
        }
        deliverables.derive(bad_spec, {"deliverable_group_tol_max": 0.25}, ok=ok_fn)
        _expect(bad, "交付细目：单体禁设 group_tol 且超上限群组允差报错",
                any("单体" in e for e in errs) and any("min_ratio" in e for e in errs), errs)

        # 2. Project-level standards/model-categories.json override works without editing Kit
        (tmp / "standards" / "model-categories.json").write_text(
            json.dumps({"models": {"models/custom/sample_tree.mdl": "tree"}}), encoding="utf-8")
        _expect(bad, "交付细目：项目级 model-categories.json 可扩展模型粗品类",
                deliverables.classify_model("models/custom/sample_tree.mdl", project=tmp) == "tree")

        # 3. Full BSP audit: gray crate != tree, piled trees fail coverage, 2F prop != 1F room, skybox scaled via sky_camera
        spec = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [{
                "id": "block_a", "z0_m": 0.0,
                "data": {
                    "name": "一号楼",
                    "frame": {"origin": [0.0, 0.0], "u_angle_deg": 0.0},
                    "storeys": [{"level": 1, "elevation_m": 0.0, "height_m": 3.0}, {"level": 2, "elevation_m": 3.0, "height_m": 3.0}],
                    "shell": {"edges": [{"from_m": [0, 0]}, {"from_m": [10, 0]}, {"from_m": [10, 10]}, {"from_m": [0, 10]}]},
                    "floors": [{"level": 1, "spaces": [{"id": "r1", "kind": "room", "rects": [[0, 0, 10, 10]]}]}],
                    "interiors": [{"id": "i_r1", "space": [1, "r1"], "is": "办公室", "must_props": [{"category": "furniture", "min": 1}]}],
                },
            }],
            "areas": [{"id": "yard", "data": {"scenery": [
                {"id": "trees", "type": "tree", "count": 4, "poly": [[20, 0], [40, 0], [40, 20], [20, 20]], "group_tol": {"min_ratio": 1.0, "min_area_cover": 0.5}},
                {"id": "sky_b", "type": "building_row", "tier": "sky", "place": "skybox", "count": 1, "poly": [[100, 100], [120, 100], [120, 120], [100, 120]]},
            ]}}],
        }
        deliverables.write(spec, ld, {"deliverable_group_tol_max": 0.25})
        U = deliverables.U
        # Bad map: crates in tree area, furniture only on 2F (z=4m), no sky_camera
        md_bad = SimpleNamespace(
            ents=[],
            props=[
                SimpleNamespace(model="models/props_crates/static_crate_40.mdl", origin=(30 / U, 10 / U, 0.5 / U), tris=12),
                SimpleNamespace(model="models/props_interiors/table_cafeteria.mdl", origin=(5 / U, 5 / U, 4.0 / U), tris=100),
            ],
            visible_face_points=[(5 / U, 5 / U, 1.0 / U)],
        )
        ctx = SimpleNamespace(level=1, spec=spec, out_dir=tmp / "work" / "L01", rep=None, dec=lambda k: [])
        res_bad = deliverables.check_bsp(ctx, md_bad, None, "G7", project=tmp)
        st_bad = {e["id"]: e["status"] for e in res_bad["entries"]}
        _expect(bad, "交付细目：箱子不能顶树、2F家具不串1F房间、缺天空盒报未销账",
                st_bad.get("V-yard-trees") == "missing" and st_bad.get("R-block_a-1-r1") == "missing" and st_bad.get("V-yard-sky_b") == "missing", st_bad)

        # Piled trees in one corner fail spatial coverage
        md_pile = SimpleNamespace(
            ents=[],
            props=[SimpleNamespace(model="models/custom/sample_tree.mdl", origin=(21 / U, 1 / U, 0.5 / U), tris=200) for _ in range(4)],
            visible_face_points=[(5 / U, 5 / U, 1.0 / U)],
        )
        res_pile = deliverables.check_bsp(ctx, md_pile, None, "G5", project=tmp)
        st_pile = {e["id"]: e for e in res_pile["entries"]}
        _expect(bad, "交付细目：树全堆在一角时覆盖不足报未销账",
                st_pile["V-yard-trees"]["status"] == "missing" and "覆盖不足" in st_pile["V-yard-trees"]["reason"], st_pile["V-yard-trees"])

        # Good map: spread trees + 1F furniture + sky_camera scaled skybox face
        sky_scale = 32.0
        md_good = SimpleNamespace(
            ents=[{"classname": "sky_camera", "origin": "1000 1000 0", "scale": "32"}],
            props=[
                SimpleNamespace(model="models/custom/sample_tree.mdl", origin=(23 / U, 3 / U, 0.5 / U), tris=200),
                SimpleNamespace(model="models/custom/sample_tree.mdl", origin=(37 / U, 3 / U, 0.5 / U), tris=200),
                SimpleNamespace(model="models/custom/sample_tree.mdl", origin=(23 / U, 17 / U, 0.5 / U), tris=200),
                SimpleNamespace(model="models/custom/sample_tree.mdl", origin=(37 / U, 17 / U, 0.5 / U), tris=200),
                SimpleNamespace(model="models/props_interiors/table_cafeteria.mdl", origin=(5 / U, 5 / U, 0.5 / U), tris=100),
            ],
            visible_face_points=[
                (5 / U, 5 / U, 1.0 / U),
                (1000.0 + (110 / U) / sky_scale, 1000.0 + (110 / U) / sky_scale, 1.0 / U / sky_scale),
            ],
        )
        res_good = deliverables.check_bsp(ctx, md_good, None, "G7", project=tmp)
        _expect(bad, "交付细目：分布达标树林+1F家具+天空盒换算后全部销账",
                res_good["missing"] == 0 and res_good["cleared"] == 4, res_good)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u04_stepgate() -> int:
    import stepgate

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u04_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        ld = tmp / "design" / "detail" / "L01"
        ld.mkdir(parents=True)
        (ld / "spec.json").write_text(json.dumps({"level": 1, "v": 1}), encoding="utf-8")
        (tmp / "work" / "L01").mkdir(parents=True)

        stepgate.record_stamp(1, "G3", True, vmf_sha="v1", bsp_sha="b1", project=tmp)
        _expect(bad, "步骤硬闸：G3 过章后放行 G4、硬拦跳步到 G5",
                not stepgate.check_gate(1, "G4", project=tmp) and bool(stepgate.check_gate(1, "G5", project=tmp)))

        stepgate.record_stamp(1, "G4", True, vmf_sha="v1", bsp_sha="b1", project=tmp)
        stepgate.record_stamp(1, "G5", True, vmf_sha="v1", bsp_sha="b1", project=tmp)
        (tmp / "work" / "L01" / "deliverables-check.json").write_text(
            json.dumps({"missing": 1, "entries": [{"id": "R-1", "status": "missing"}]}), encoding="utf-8")
        _expect(bad, "盲审硬闸：交付细目未 100% 销账时拒绝开启盲审",
                bool(stepgate.blind_gate(1, project=tmp)))

        (ld / "spec.json").write_text(json.dumps({"level": 1, "v": 2}), encoding="utf-8")
        st = stepgate.compute_state(1, project=tmp)
        _expect(bad, "步骤硬闸：上游设计变动自动回拨 current_step 至 G3 并标下游 stale",
                st["current_step"] == "G3" and st["steps"]["G3"]["status"] == "stale" and st["steps"]["G5"]["status"] == "stale", st)

        stepgate.record_stamp(1, "G3", True, project=tmp)
        stepgate.record_stamp(1, "G4", True, project=tmp)
        stepgate.record_stamp(1, "G5", True, project=tmp)
        stepgate.record_stamp(1, "G6", True, project=tmp)
        buf = io.StringIO()
        with redirect_stdout(buf):
            stepgate.impact(1, ["work/style.json", "dressing/room.json"], apply=True, project=tmp)
        st2 = stepgate.compute_state(1, project=tmp)
        _expect(bad, "kit impact：自动回拨最早受影响步 G5 并标 G5/G6 stale",
                st2["current_step"] == "G5" and st2["steps"]["G4"]["status"] == "passed"
                and st2["steps"]["G5"]["status"] == "stale" and st2["steps"]["G6"]["status"] == "stale", st2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u05_prefilter() -> int:
    import prefilter
    import numpy as np
    from PIL import Image

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u05_"))
    try:
        black = tmp / "black.png"
        Image.fromarray(np.zeros((64, 64, 3), dtype=np.uint8)).save(black)
        _expect(bad, "盲审前硬筛：拦截全黑图", bool(prefilter.check_image_health(black)))

        flat = tmp / "flat.png"
        Image.fromarray(np.full((64, 64, 3), 120, dtype=np.uint8)).save(flat)
        _expect(bad, "盲审前硬筛：拦截纯单色贴墙图", bool(prefilter.check_image_health(flat)))

        mag = tmp / "magenta.png"
        arr = np.zeros((64, 64, 3), dtype=np.uint8)
        arr[::2, ::2] = [255, 0, 255]
        arr[1::2, 1::2] = [255, 0, 255]
        Image.fromarray(arr).save(mag)
        _expect(bad, "盲审前硬筛：拦截品红缺材质棋盘格", bool(prefilter.check_image_health(mag)))

        ok_img = tmp / "good.png"
        grad = np.zeros((64, 64, 3), dtype=np.uint8)
        for x in range(64):
            grad[:, x] = [40 + x * 2, 50 + x, 60 + x]
        Image.fromarray(grad).save(ok_img)
        _expect(bad, "盲审前硬筛：放行正常渲染图", not prefilter.check_image_health(ok_img))

        _expect(bad, "R3 视锥校验：正前方目标入画、背后目标拒入画",
                prefilter.target_in_frustum((0, 0, 64), 0.0, 0.0, 90.0, [(200, 0, 64)])
                and not prefilter.target_in_frustum((0, 0, 64), 0.0, 0.0, 90.0, [(-200, 0, 64)]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u06_gtools() -> int:
    import gtools

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u06_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True)
        (tmp / "sources").mkdir(parents=True)
        (tmp / "work" / "L01" / "delivered").mkdir(parents=True)
        (tmp / "build" / "L01").mkdir(parents=True)
        (tmp / "sources" / "index.json").write_text(json.dumps([{"id": "S0001", "grade": "官方"}]), encoding="utf-8")
        (tmp / "standards" / "art.md").write_text("参考 S0001\n", encoding="utf-8")
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": [{"id": "d1", "step": "G0", "value": 1}]}), encoding="utf-8")
        _expect(bad, "gtools art-check：合法引用与已填 G0 项通过", gtools.art_check(project=tmp) == 0)

        (tmp / "work" / "L01" / "refs.json").write_text(json.dumps({"types": [{"id": "t1", "landmark": True, "refs": ["S0001"]}]}), encoding="utf-8")
        _expect(bad, "gtools refs-check：地标官方来源通过", gtools.refs_check(1, project=tmp) == 0)

        (tmp / "work" / "models.json").write_text(json.dumps([{"path": "models/custom/a.mdl", "category": "tree", "size_u": [10, 10, 100]}]), encoding="utf-8")
        _expect(bad, "gtools model-check：合法粗品类通过", gtools.model_check(1, project=tmp) == 0)

        (tmp / "work" / "L01" / "delivered" / "parts.json").write_text(json.dumps([{"key": "a/1", "bbox_u": [[0, 0, 0], [10, 10, 10]], "blocks": True}]), encoding="utf-8")
        (tmp / "build" / "L01" / "parts.json").write_text(json.dumps([{"key": "a/1", "bbox_u": [[0, 0, 0], [20, 10, 10]], "blocks": True}]), encoding="utf-8")
        _expect(bad, "gtools invalidate：几何变动自动标导航重做", gtools.invalidate(1, project=tmp) == 0
                and json.loads((tmp / "work" / "L01" / "invalidated.json").read_text(encoding="utf-8"))["nav_redo"] is True)

        buf = io.StringIO()
        with redirect_stdout(buf):
            gtools.locate(1, 5.0, 5.0, 5.0, project=tmp)
        _expect(bad, "gtools locate：坐标精准命中构件 key", "a/1" in buf.getvalue() and "命中" in buf.getvalue(), buf.getvalue())

        _expect(bad, "gtools handover-gen：自动生成人工任务清单", gtools.handover_gen(1, project=tmp) == 0
                and (tmp / "work" / "L01" / "human-todo.json").exists())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u07_guard() -> int:
    import guard
    from project import KitError

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u07_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "build" / "L01").mkdir(parents=True)
        (tmp / "work" / "L01").mkdir(parents=True)
        bsp = tmp / "build" / "L01" / "m1.bsp"
        bsp.write_bytes(b"BSP-BYTES")
        ev = tmp / "work" / "L01" / "shot.png"
        ev.write_bytes(b"PNG-BYTES")

        guard.issue_add("I-100", "L01 生成", "穿模测试", element="b1/fixture/-/f1", project=tmp)
        # Unauthorized finder cannot mark fixed
        denied = False
        try:
            guard.issue_set("I-100", "已修复", "finder", evidence="work/L01/shot.png", bsp="build/L01/m1.bsp", project=tmp)
        except KitError:
            denied = True
        _expect(bad, "kit issue：非接收方禁止标已修复", denied)

        # 3 reopens trigger automatic escalation to user
        for _ in range(3):
            guard.issue_set("I-100", "已修复", "receiver", evidence="work/L01/shot.png", bsp="build/L01/m1.bsp", project=tmp)
            guard.issue_set("I-100", "待处理", "finder", project=tmp)
        rows = json.loads((tmp / "issues.json").read_text(encoding="utf-8"))
        _expect(bad, "kit issue：同条目第 3 次重开自动熔断挂 to=user",
                rows[0]["reopen_count"] == 3 and rows[0]["to"] == "user", rows[0])

        # Guard commit blocks build role editing design/
        _expect(bad, "kit guard：拦截生成线越权修改 design/ 并放行 work/ 与 issues.json",
                guard.guard_commit("build", level=1, paths=["design/detail/L01/spec.json"], project=tmp) == 1
                and guard.guard_commit("build", level=1, paths=["work/L01/verify.json", "issues.json"], project=tmp) == 0)

        # Lock acquire / conflict / clean-stale / release
        guard.lock_acquire("full-compile", "L01", ttl_minutes=60, project=tmp)
        conflict = False
        try:
            guard.lock_acquire("full-compile", "L02", ttl_minutes=60, project=tmp)
        except KitError:
            conflict = True
        guard.lock_release("full-compile", project=tmp)
        _expect(bad, "kit lock：互斥锁拦截并发并可正常释放", conflict)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u08_u09_pdtools() -> int:
    import pdtools

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u08_"))
    try:
        (tmp / "PROJECT.md").write_text("# 项目\n", encoding="utf-8")
        (tmp / "sources").mkdir(parents=True)
        (tmp / "design" / "detail" / "L01" / "areas").mkdir(parents=True)
        (tmp / "design" / "detail" / "L01" / "structures").mkdir(parents=True)
        (tmp / "work" / "L01").mkdir(parents=True)
        (tmp / "design" / "detail" / "L01" / "FACTS.md").write_text("# 事实底稿\n", encoding="utf-8")
        (tmp / "sources" / "index.json").write_text("[]", encoding="utf-8")

        pdtools.sources_add_oral(1, "L01/facts", "二层为平屋顶", project=tmp)
        _expect(bad, "sources add-oral：自动分配 S0001 并给 FACTS.md 加确认头",
                "确认：" in (tmp / "design" / "detail" / "L01" / "FACTS.md").read_text(encoding="utf-8"))

        (tmp / "design" / "detail" / "L01" / "areas" / "a1.json").write_text(
            json.dumps({"area": [[100, 200], [300, 200], [300, 400], [100, 400]]}), encoding="utf-8")
        (tmp / "design" / "detail" / "L01" / "layout.json").write_text(json.dumps({"origin_m": [0, 0]}), encoding="utf-8")
        pdtools.auto_origin(1, write_back=True, project=tmp)
        lay = json.loads((tmp / "design" / "detail" / "L01" / "layout.json").read_text(encoding="utf-8"))
        _expect(bad, "detail auto-origin：自动算居中原点 [200.0, 300.0]", lay["origin_m"] == [200.0, 300.0], lay)

        (tmp / "work" / "L01" / "gaps.json").write_text(json.dumps([
            {"id": "G1", "affects": ["walk"], "problem": "窄门"},
            {"id": "G2", "affects": [], "problem": "贴图偏暗"},
        ]), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = pdtools.split_gaps(1, project=tmp)
        _expect(bad, "detail split-gaps：按 affects 自动分流设计修订与生成自决",
                rc == 0 and "交设计修订 1 条 | 生成线自决 1 条" in buf.getvalue(), buf.getvalue())

        # sync-project needs minimal plan dir for shared_structures()
        (tmp / "design" / "plan").mkdir(parents=True)
        old = os.environ.get("KIT_PROJECT")
        os.environ["KIT_PROJECT"] = str(tmp)
        from project import root as pr_root
        pr_root.cache_clear()
        try:
            pdtools.sync_project(project=tmp)
        finally:
            if old is None:
                os.environ.pop("KIT_PROJECT", None)
            else:
                os.environ["KIT_PROJECT"] = old
            pr_root.cache_clear()
        _expect(bad, "kit sync-project：向 PROJECT.md 写入托管状态块",
                pdtools.SYNC_BEGIN in (tmp / "PROJECT.md").read_text(encoding="utf-8"))

        # D6 blockers: catch invalid BLIND-REVIEW kind & stale PREVIEW prompt_sha
        import manage
        ld = tmp / "design" / "detail" / "L01"
        (ld / "spec.json").write_text("{}", encoding="utf-8")
        (ld / "spec.check.json").write_text(json.dumps({"failed": 0}), encoding="utf-8")
        (ld / "events.json").write_text(json.dumps({"events": []}), encoding="utf-8")
        (ld / "BLIND-REVIEW.json").write_text(json.dumps({"items": [{"kind": "dismissed", "reason": ""}]}), encoding="utf-8")
        (ld / "preview").mkdir(exist_ok=True)
        (ld / "preview" / "prompts.json").write_text(json.dumps({"views": [{"id": "v1", "prompt_sha": "newsha"}]}), encoding="utf-8")
        (ld / "PREVIEW-REVIEW.json").write_text(json.dumps({"views": [{"id": "v1", "prompt_sha": "oldsha"}]}), encoding="utf-8")
        old = os.environ.get("KIT_PROJECT")
        os.environ["KIT_PROJECT"] = str(tmp)
        pr_root.cache_clear()
        try:
            blks = manage.d6_blockers(ld)
        finally:
            if old is None:
                os.environ.pop("KIT_PROJECT", None)
            else:
                os.environ["KIT_PROJECT"] = old
            pr_root.cache_clear()
        _expect(bad, "D6 门禁：拦下缺理由 dismissed 与旧版 prompt_sha",
                any("dismissed" in b for b in blks) and any("prompt_sha" in b for b in blks), blks)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u10_u11_production_chain() -> int:
    """End-to-end production chain regression (structure->area->layout->spec->status/approve->deliverables)
    covering all 15 gaps of P-kit-deliverables-migration-20261221 + 3 hidden bugs."""
    import deliverables
    import manage
    import selftest
    import structure as st_mod
    from project import root as pr_root
    from shapely.geometry import Polygon
    from types import SimpleNamespace

    bad = [0]
    tmp, proj = selftest.fresh()
    old_env = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(proj)
        pr_root.cache_clear()
        ld = proj / "design" / "detail" / "L01"

        # Step 1: baseline chain + approve D6 and L01/structures/A + L01/areas/yard
        # Seed baseline with realistic string `empty` on i_h1 and multi-tree scenery on yard before baseline approval
        a_p = ld / "structures" / "A.json"
        a_base = json.loads(a_p.read_text(encoding="utf-8"))
        for it in a_base["interiors"]:
            if it["id"] == "i_h1":
                it["empty"] = "局部留通道，其余靠墙摆桌"
        a_p.write_text(json.dumps(a_base, ensure_ascii=False, indent=1), encoding="utf-8")

        y_p = ld / "areas" / "yard.json"
        y_base = json.loads(y_p.read_text(encoding="utf-8"))
        y_base["fixtures"] = [{
            "id": "fx_lamps", "what": "路灯列", "kind": "equipment",
            "at": [15, 15], "yaw_deg": 0, "size_m": [1.0, 1.0, 4.0], "count": 6,
            "blocks": False, "see_through": True, "vault": False,
            "src": {"grade": "实测", "refs": ["S0001"]},
        }]
        y_p.write_text(json.dumps(y_base, ensure_ascii=False, indent=1), encoding="utf-8")

        selftest.chain(proj)
        res0 = selftest.chain(proj)
        _expect(bad, "生产链基线：全链跑通", all(c == 0 for c, _ in res0.values()), {k: c for k, (c, _) in res0.items()})
        selftest.stamp_d6(proj)
        manage.approve(["L01/D6", "L01/detail"], "基线拍板")

        # Step 2: test extension shell_features allowed while shell remains forbidden
        ext_p = ld / "structures" / "A_ext.json"
        ext_p.write_text(json.dumps({
            "extends": "design/detail/L01/structures/A.json",
            "level": 2,
            "id": "A",
            "shell_features": [{"id": "ext_canopy", "what": "南入口雨棚", "category": "arch_prop"}],
        }, ensure_ascii=False), encoding="utf-8")
        merged_ext = st_mod.load_spec(ext_p)
        ext_p.unlink(missing_ok=True)
        _expect(bad, "共享扩展：允许顶层 shell_features 合并进 shell.features",
                any(f.get("id") == "ext_canopy" for f in (merged_ext.get("shell") or {}).get("features", [])))

        # Step 3: inject pure deliverables metadata into real source JSONs (B, R with string empty, P area.objects, E environment, group_tol + Q_DL)
        a_d = json.loads(a_p.read_text(encoding="utf-8"))
        a_d["shell"]["features"] = [{"id": "canopy_w", "what": "西入口雨棚", "category": "arch_prop"}]
        for it in a_d["interiors"]:
            if it["id"] == "i_h1":
                it["must_props"] = [{"category": "furniture", "min": 2}]
        a_p.write_text(json.dumps(a_d, ensure_ascii=False, indent=1), encoding="utf-8")

        y_d = json.loads(y_p.read_text(encoding="utf-8"))
        for obj in y_d["objects"]:
            if obj["id"] == "o_truck":
                obj["deliver_step"] = "G5"
                obj["category"] = "vehicle"
        y_d.setdefault("questions", []).append({"id": "Q_DL_1", "question": "树林允差按80%？", "judgment": "采用80%最低数"})
        y_d["fixtures"][0]["deliver_step"] = "G5"
        y_d["fixtures"][0]["category"] = "lamp"
        y_d["fixtures"][0]["group_tol"] = {"min_ratio": 0.8, "min_area_cover": 0.5, "src": {"question": "Q_DL_1"}}
        y_p.write_text(json.dumps(y_d, ensure_ascii=False, indent=1), encoding="utf-8")

        lay_p = ld / "layout.json"
        lay_d = json.loads(lay_p.read_text(encoding="utf-8"))
        lay_d["environment"] = {"soundscape": True, "skybox": False, "light": True}
        lay_p.write_text(json.dumps(lay_d, ensure_ascii=False, indent=1), encoding="utf-8")

        # Step 4: run real production chain structure -> area -> layout -> spec
        for step_name in ("structure", "area", "layout", "spec"):
            args = dict(selftest.CHAIN)[step_name]
            code, out = selftest.kit(proj, *args)
            _expect(bad, f"生产链重跑：{step_name} 通过", code == 0, out[-400:])

        dl = json.loads((ld / "deliverables.json").read_text(encoding="utf-8"))
        ids = {x["id"] for x in dl["items"]}
        _expect(bad, "生产链派生：B立面特征 / R室内(poly_m+字符串empty) / P(area.objects) / E环境全齐",
                "B-A-canopy_w" in ids and "R-A-1-h1" in ids and "P-yard-o_truck" in ids and "E-level-environment" in ids, sorted(ids))

        schk = json.loads((ld / "spec.check.json").read_text(encoding="utf-8"))
        _expect(bad, "spec.run 顺序：deliverables 校验行写入 spec.check.json 且 handoff 列出 deliverables.json",
                any(r["group"] == "交付细目" for r in schk["results"])
                and any("deliverables.json" in p for p in json.loads((ld / "handoff.json").read_text(encoding="utf-8"))["read"]))

        # Step 5: pure deliverables metadata must NOT break D6 / detail / blind-review freshness; D5 not stale when BSP newer
        u = manage.units()
        _expect(bad, "元数据兼容投影：D6 与 detail 仍为已拍板且不误报盲审过期",
                manage.approval_state("L01/D6", u["L01/D6"]) == "已拍板"
                and manage.approval_state("L01/structures/A", u["L01/structures/A"]) == "已拍板"
                and manage.approval_state("L01/areas/yard", u["L01/areas/yard"]) == "已拍板"
                and not manage.d6_blockers(ld),
                (manage.approval_state("L01/D6", u["L01/D6"]), manage.approval_state("L01/areas/yard", u["L01/areas/yard"]), manage.d6_blockers(ld)))
        manage.approve(["L01/deliverables"], "细目独立拍板")
        _expect(bad, "独立拍板：L01/deliverables 状态为已拍板",
                manage.approval_state("L01/deliverables", manage.units()["L01/deliverables"]) == "已拍板")

        # Touch newer build BSP + gaps.json and verify kit status does NOT falsely mark D5 stale
        import time as _t
        _t.sleep(0.05)
        (proj / "build" / "L01").mkdir(parents=True, exist_ok=True)
        (proj / "build" / "L01" / "kitsample_c1m1.bsp").write_bytes(b"BSP")
        (proj / "work" / "L01").mkdir(parents=True, exist_ok=True)
        (proj / "work" / "L01" / "gaps.json").write_text("[]", encoding="utf-8")
        _, st_out = selftest.kit(proj, "status")
        _expect(bad, "kit status：BSP/gaps/deliverables.json 更新后不误报 D5 过期",
                "L01 D5 合成" in st_out and "过期：跑 kit spec" not in st_out, st_out)

        # Step 6: genuine geometry change in area (adding new scenery object) MUST invalidate area approval (no loophole)
        # while NOT forcing a redo of indoor D6 blind review when structures/routes/gameplay are unchanged
        y_d2 = json.loads(y_p.read_text(encoding="utf-8"))
        y_d2.setdefault("scenery", []).append({
            "id": "new_wall", "what": "新增远景墙", "type": "building_row", "tier": "near",
            "poly": [[0, 0], [5, 0], [5, 5], [0, 5]], "size_m": [5, 5, 6],
            "material": "brick", "color": "灰", "count": 1, "refs": ["S0001"],
            "src": {"grade": "实测", "refs": ["S0001"]},
        })
        # Pure count annotation on existing outdoor fixture (same at/size_m/blocks/vault) must not force indoor D6 blind redo
        y_d2["fixtures"][0]["count"] = 8
        y_p.write_text(json.dumps(y_d2, ensure_ascii=False, indent=1), encoding="utf-8")
        _expect(bad, "防放水红线：真实新增 scenery 几何后区域拍板立即变为拍板后已修改",
                manage.approval_state("L01/areas/yard", manage.units()["L01/areas/yard"]) == "拍板后已修改")
        selftest.kit(proj, *dict(selftest.CHAIN)["area"])
        selftest.kit(proj, *dict(selftest.CHAIN)["spec"])
        _expect(bad, "KIT-U13 D6 减负：仅改室外 scenery 及既有 fixture.count 时不强迫重做室内盲审（但 site/area 仍须重拍）",
                not any("盲审过期" in b for b in manage.d6_blockers(ld)), manage.d6_blockers(ld))
        # Genuine gameplay/structure edit MUST still trigger blind-review staleness
        a_d2 = json.loads(a_p.read_text(encoding="utf-8"))
        a_d2["interiors"][0]["now"] = "改动后的室内叙事状态"
        a_p.write_text(json.dumps(a_d2, ensure_ascii=False, indent=1), encoding="utf-8")
        selftest.kit(proj, *dict(selftest.CHAIN)["structure"])
        selftest.kit(proj, *dict(selftest.CHAIN)["spec"])
        _expect(bad, "KIT-U13 防放水：改动室内设计时盲审仍正确判过期",
                any("盲审过期" in b for b in manage.d6_blockers(ld)), manage.d6_blockers(ld))

        # Step 7: _extract_regions faithful parsing ([dict], mixed [dict, ring]) + distant building dedup + shift_m alignment
        spec_mix = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [{
                "id": "shifted_b", "z0_m": 0.0, "shift_m": [100.0, -50.0],
                "data": {
                    "name": "压缩平移楼", "outline": "way/1",
                    "frame": {"origin": [0.0, 0.0], "u_angle_deg": 0.0},
                    "storeys": [{"level": 1, "elevation_m": 0.0, "height_m": 3.0}],
                    "shell": {"edges": [{"from_m": [0, 0]}, {"from_m": [10, 0]}, {"from_m": [10, 10]}, {"from_m": [0, 10]}]},
                    "floors": [{"level": 1, "spaces": [{"id": "s1", "kind": "room", "poly_m": [[0, 0], [10, 0], [10, 10], [0, 10]]}]}],
                    "interiors": [{"id": "i1", "space": [1, "s1"], "is": "大厅", "must_props": [{"category": "furniture", "min": 1}]}],
                },
            }],
            "areas": [
                {"id": "a1", "data": {
                    "ground": [
                        {"id": "g_dict", "surface": "road", "polys": [{"shell": [[0, 0], [20, 0], [20, 20], [0, 20]], "holes": [[[5, 5], [10, 5], [10, 10], [5, 10]]]}]},
                        {"id": "g_mix", "surface": "paving", "polys": [
                            {"shell": [[30, 0], [40, 0], [40, 10], [30, 10]], "holes": [[[32, 2], [35, 2], [35, 5], [32, 5]]]},
                            [[50, 0], [60, 0], [60, 10], [50, 10]],
                        ]},
                    ],
                    "scenery": [{"id": "out_999", "type": "building_row", "poly": [[200, 0], [220, 0], [220, 20], [200, 20]], "count": 1}],
                    "structures": [
                        {"outline": "way/888", "name": "远景甲", "grade": "远景", "height_m": 15.0, "footprint_m": [[300, 0], [320, 0], [320, 20], [300, 20]]},
                        {"outline": "way/999", "name": "与scenery重复", "grade": "远景", "height_m": 15.0, "footprint_m": [[200, 0], [220, 0], [220, 20], [200, 20]]},
                    ],
                }},
                {"id": "a2", "data": {
                    "structures": [
                        {"outline": "way/888", "name": "远景甲跨段复用", "grade": "远景", "height_m": 15.0, "footprint_m": [[300, 0], [320, 0], [320, 20], [300, 20]]},
                    ],
                }},
            ],
        }
        dl_m = deliverables.derive(spec_mix, {"deliverable_group_tol_max": 0.25})
        by_id = {x["id"]: x for x in dl_m["items"]}
        _expect(bad, "S类解析：[dict] 与混合带洞多面均派生且零自交",
                "S-a1-g_dict" in by_id and "S-a1-g_mix" in by_id and len(by_id["S-a1-g_mix"]["regions_m"]) == 2
                and all(Polygon(rg["shell"], rg.get("holes", [])).is_valid for rg in by_id["S-a1-g_mix"]["regions_m"]))
        _expect(bad, "远景去重防重：跨段 way/888 合并成 1 条且跳过与 scenery 重复的 way/999",
                "V-far-way_888" in by_id and len(by_id["V-far-way_888"]["source_keys"]) == 2 and "V-far-way_999" not in by_id, list(by_id))
        r_shift = by_id["R-shifted_b-1-s1"]
        xs_r = [pt[0] for pt in r_shift["region_m"]]
        ys_r = [pt[1] for pt in r_shift["region_m"]]
        _expect(bad, "压缩平移 shift_m：B/R 类世界坐标精准叠加 [100, -50]",
                min(xs_r) >= 99.9 and max(xs_r) <= 110.1 and min(ys_r) >= -50.1 and max(ys_r) <= -39.9, r_shift["region_m"])

        # Step 8 (KIT-U13 items 17 & 18): out-of-bounds far scenery -> auto skybox/G7; area.structures[].holes_m stripped in D6 projection
        spec_oob = {
            "level": 2,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [{"id": "a_far", "data": {
                "scenery": [
                    {"id": "far_in", "what": "界内远景楼", "type": "building_row", "tier": "far",
                     "poly": [[100, 100], [120, 100], [120, 120], [100, 120]], "count": 1},
                    {"id": "far_out", "what": "越界远景楼", "type": "building_row", "tier": "far",
                     "poly": [[450, 0], [480, 0], [480, 30], [450, 30]], "count": 1},
                ],
                "structures": [
                    {"outline": "relation/1", "name": "代表轮廓", "grade": "可进入",
                     "footprint_m": [[0, 0], [20, 0], [20, 20], [0, 20]],
                     "holes_m": [[[5, 5], [10, 5], [10, 10], [5, 10]]]},
                ],
            }}],
        }
        dl_oob = deliverables.derive(spec_oob, {"deliverable_group_tol_max": 0.25, "map_margin_u": 1024})
        oob_map = {x["id"]: x for x in dl_oob["items"]}
        _expect(bad, "KIT-U13 第17条：未写 place 但越出 ±15360u 的 far 景物自动归 skybox/G7，界内仍为 main/G5",
                oob_map["V-a_far-far_out"]["place"] == "skybox" and oob_map["V-a_far-far_out"]["step"] == "G7"
                and oob_map["V-a_far-far_in"]["place"] == "main" and oob_map["V-a_far-far_in"]["step"] == "G5",
                (oob_map.get("V-a_far-far_out"), oob_map.get("V-a_far-far_in")))

        spec_no_holes = json.loads(json.dumps(spec_oob))
        spec_no_holes["areas"][0]["data"]["structures"][0].pop("holes_m", None)
        _expect(bad, "KIT-U13 第18条：area.structures[] 派生 holes_m 被 D6 投影剥离（real shell.holes_m 仍保留）",
                manage._strip_deliverables_meta(spec_oob, "spec") == manage._strip_deliverables_meta(spec_no_holes, "spec"))
    finally:
        if old_env is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_env
        pr_root.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u14_real_bsp_deliverables() -> int:
    """KIT-U14: verify deliverables._bsp_visible_face_points and _bsp_props_inventory on a real compiled BSP + MapData."""
    import deliverables
    import selftest
    import vmap
    import vsamples
    from types import SimpleNamespace

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U14：本机无 vbsp，跳过真实 BSP 测例")
        return 0
    bad = [0]
    tmp, proj = selftest.fresh()
    try:
        selftest.chain(proj)
        selftest.chain(proj)
        bsp = vsamples.build(proj, "good", None, Path(g) / "bin" / "vbsp.exe", Path(g))
        md = vmap.MapData(bsp)
        pts = deliverables._bsp_visible_face_points(md, ["dev/*"])
        _expect(bad, "KIT-U14 真实 BSP：_bsp_visible_face_points 通过 md.faces() 读出非空真实世界面中心",
                len(pts) > 10, f"len={len(pts)}")
        inv = deliverables._bsp_props_inventory(md, proj, 1)
        _expect(bad, "KIT-U14 真实 BSP：_bsp_props_inventory 从 md.content.model 读出真实模型三角面数",
                bool(inv) and any(p.get("tris") is not None and p["tris"] > 0 for p in inv), inv[:3])
        spec = json.loads((proj / "design" / "detail" / "L01" / "spec.json").read_text(encoding="utf-8"))
        deliverables.write(spec, proj / "design" / "detail" / "L01", {"deliverable_group_tol_max": 0.25})
        ctx = SimpleNamespace(level=1, spec=spec, out_dir=proj / "work" / "L01", rep=None, dec=lambda k: ["dev/*"] if k == "whitebox_materials" else [])
        res = deliverables.check_bsp(ctx, md, None, "G5", project=proj)
        by_id = {e["id"]: e["status"] for e in res["entries"]}
        _expect(bad, "KIT-U14 真实 BSP：deliverables.check_bsp 在真实 MapData 上通过可见面正确销账 S-yard-G1",
                by_id.get("S-yard-G1") == "cleared", res)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u15_real_bsp_sky3d() -> int:
    """KIT-U15: real vbsp+vvis BSP with a sealed 3D skybox + outdoor main world (carrying VisLeafFlags.SKY_3D).
    Main-world faces must stay kind='face' while only sealed skybox faces are kind='skybox'."""
    import scenery
    import selftest
    import vmap
    import vsamples
    from srctools.bsp import VisLeafFlags

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U15：本机无 vbsp，跳过真实 BSP 测例")
        return 0
    bad = [0]
    tmp, proj = selftest.fresh()
    try:
        selftest.chain(proj)
        selftest.chain(proj)
        def add_skybox(m):
            m.box((500, 300, 0), (620, 420, 160), mat="brick/brick_ext_07")
            sx, sy, sz = 4096, 4096, 4096
            t = 16
            x0, x1, y0, y1, z0, z1 = sx - 128, sx + 128, sy - 128, sy + 128, sz - 64, sz + 128
            for lo, hi in (
                ((x0 - t, y0 - t, z0 - t), (x1 + t, y1 + t, z0)),
                ((x0 - t, y0 - t, z1), (x1 + t, y1 + t, z1 + t)),
                ((x0 - t, y0 - t, z0), (x0, y1 + t, z1)),
                ((x1, y0 - t, z0), (x1 + t, y1 + t, z1)),
                ((x0, y0 - t, z0), (x1, y0, z1)),
                ((x0, y1, z0), (x1, y1 + t, z1)),
            ):
                m.box(lo, hi, mat="tools/toolsskybox")
            m.box((sx - 32, sy - 32, sz - 64), (sx + 32, sy + 32, sz - 16), mat="concrete/wall_ext_01")
            m.ent("sky_camera", origin=f"{sx} {sy} {sz}", scale="32")
        bsp = vsamples.build(proj, "u15_sky3d", add_skybox, Path(g) / "bin" / "vbsp.exe", Path(g))
        vsamples.compile_rest(bsp, Path(g), fast=True)
        md = vmap.MapData(bsp)
        world = md.bsp.bmodels.get(md.bsp.ents.spawn)
        # Real large outdoor maps have VisLeafFlags.SKY_3D set on every outdoor main-world leaf;
        # ensure even when all main-world leafs carry SKY_3D, Tris & _sky_extent still isolate only the skybox room.
        for lf in world.node.iter_leafs():
            if lf.cluster_id >= 0:
                lf.flags |= VisLeafFlags.SKY_3D
        flag_faces = {id(f) for lf in world.node.iter_leafs() if lf.flags & VisLeafFlags.SKY_3D for f in lf.faces}
        sb_leafs = scenery._skybox_leafs(md)
        sb_faces = {id(f) for lf in sb_leafs for f in lf.faces}
        tris = scenery.Tris(md)
        main_faces = sum(1 for k in tris.kind if k == "face")
        sb_tris = sum(1 for k in tris.kind if k == "skybox")
        _expect(bad, "KIT-U15 真实 BSP：主世界含 SKY_3D 标志的面保持 face（不误标为 skybox）",
                len(flag_faces) > len(sb_faces) and len(sb_faces) > 0 and main_faces > 50 and sb_tris > 0,
                f"flag_faces={len(flag_faces)}, sb_faces={len(sb_faces)}, main_faces={main_faces}, sb_tris={sb_tris}")
        cam = next(e for e in md.ents if e["classname"] == "sky_camera")
        ext = scenery._sky_extent(md, cam, 32.0)
        _expect(bad, "KIT-U15 真实 BSP：_sky_extent 按真实天空盒叶计算而非主世界叶",
                ext is not None and 50.0 < ext < 500.0, f"ext={ext}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u16_n3_ground_and_area_ref() -> int:
    """KIT-U16: duplicate ground IDs across areas resolve to view's own area; ground uses FOV wedge + downward rays;
    flat ground below eye level never falsely blocks a building on horizontal sightline."""
    import scenery
    import selftest
    import vdesign
    import vmap
    import vsamples
    from types import SimpleNamespace

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U16：本机无 vbsp，跳过真实 BSP 测例")
        return 0
    bad = [0]
    tmp, proj = selftest.fresh()
    try:
        selftest.chain(proj)
        selftest.chain(proj)
        def add_bldg(m):
            # Large building in clear east yard x=[1000..1180] u, y=[420..620] u, z=[0..180] u, visible from x=600,y=520 looking east (yaw=0)
            m.box((1000, 420, 0), (1180, 620, 180), mat="brick/brick_ext_07")
        bsp = vsamples.build(proj, "u16_n3", add_bldg, Path(g) / "bin" / "vbsp.exe", Path(g))
        md = vmap.MapData(bsp)
        U = scenery.U
        # Two areas both define ground:G_road; view sits in area_b looking east at area_b's G_road and the building
        spec = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [
                {"id": "area_a", "data": {
                    "ground": [{"id": "G_road", "surface": "paved", "elev_m": 0.0, "polys": [[[-80, -80], [-40, -80], [-40, -40], [-80, -40]]]}],
                    "structures": [], "scenery": [], "views": [],
                }},
                {"id": "area_b", "data": {
                    "ground": [{"id": "G_road", "surface": "paved", "elev_m": 0.0, "polys": [[[0, 0], [38, 0], [38, 19], [0, 19]]]}],
                    "structures": [{"outline": "way/1", "name": "东楼", "grade": "外立面", "height_m": 4.5,
                                    "footprint_m": [[1000 / U, 420 / U], [1180 / U, 420 / U], [1180 / U, 620 / U], [1000 / U, 620 / U]]}],
                    "scenery": [],
                    "views": [{"id": "v_east", "at": [820 / U, 520 / U], "yaw_deg": 0.0, "fov_deg": 90.0,
                               "sees": ["ground:G_road", "structure:way/1"]}],
                }},
            ],
        }
        design = vdesign.Design(spec, [])
        reg = scenery.registry(design)
        tris = scenery.Tris(md, reg)
        idx = scenery.Index(tris)
        import numpy as np
        occl = np.flatnonzero(tris.hitmask)
        fails = []
        class Rep:
            notes = []
            def add(self, cid, msg, *a, **kw):
                if kw.get("severity", "FAIL") == "FAIL":
                    fails.append((cid, msg))
        dec = {"scene_view_reach_m": 150.0, "scene_view_hit_share_min": 0.1}
        scenery._views(SimpleNamespace(level=1, spec=spec, dec=lambda k: dec[k], rep=Rep()), Rep(), tris, idx, occl, reg, design, dec)
        _expect(bad, "KIT-U16 真实 BSP：同名地面命中本段开放区、俯角测地通过且平地不误挡东楼",
                not fails, fails)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u17_n4_far_structure_tier() -> int:
    """KIT-U17: grade=='远景' structures without explicit tier map automatically by distance to route
    (near/mid/far, skybox->sky) while still enforcing per-tier brushside/material caps."""
    import scenery
    import vdesign
    from shapely.geometry import LineString
    from types import SimpleNamespace

    bad = [0]
    spec = {
        "level": 1,
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [],
        "areas": [{"id": "a1", "data": {
            "route": {"main": [[0, 0], [0, 50]]},
            "structures": [
                {"outline": "way/near_far", "name": "近距远景楼", "grade": "远景", "height_m": 12.0,
                 "footprint_m": [[30, 0], [45, 0], [45, 15], [30, 15]]},
                {"outline": "way/mid_far", "name": "中距远景楼", "grade": "远景", "height_m": 12.0,
                 "footprint_m": [[80, 0], [95, 0], [95, 15], [80, 15]]},
                {"outline": "way/sky_far", "name": "越界远景楼", "grade": "远景", "height_m": 12.0,
                 "footprint_m": [[450, 0], [470, 0], [470, 20], [450, 20]]},
            ],
            "scenery": [], "ground": [],
        }}],
    }
    design = vdesign.Design(spec, [])
    reg = scenery.registry(design)
    route = LineString([(0, 0), (0, 50)])
    dec = {
        "scene_depth_bands_m": [25, 60, 120, 150],
        "near_object_brushsides_max": 150,
        "mid_object_brushsides_max": 40,
        "far_object_brushsides_max": 12,
        "object_materials_max": {"near": 12, "mid": 4, "far": 2},
        "scene_size_tol": 0.2,
        "scene_footprint_tol": 0.2,
        "far_group_brushsides_max": [100, 240],
    }
    import numpy as np
    empty_tris = SimpleNamespace(n=0, kind=[], ctr=np.zeros((0, 3)), lo=np.zeros((0, 3)), hi=np.zeros((0, 3)), fid=[], mat=[])
    fails = []
    class Rep:
        notes = []
        def add(self, cid, msg, *a, **kw):
            if kw.get("severity", "FAIL") == "FAIL":
                fails.append((cid, msg))
    scenery._tiers(SimpleNamespace(level=1, spec=spec, dec=lambda k: dec.get(k), rep=Rep()), Rep(), empty_tris, reg, route, dec)
    _expect(bad, "KIT-U17：无显式 tier 的远景结构体按距离自动定档（near/mid/sky）不再死锁报 N4",
            not fails, fails)
    # Verify explicit wrong tier on scenery still caught (no loophole)
    reg_bad = list(reg) + [{
        "id": "scenery:wrong_far", "kind": "scenery", "type": "building_row",
        "poly": reg[0]["poly"], "z0": -2.0, "z1": 10.0, "tier": "far", "place": "main",
        "count": 1, "area": reg[0]["area"], "pb": reg[0]["pb"],
    }]
    fails2 = []
    class Rep2:
        notes = []
        def add(self, cid, msg, *a, **kw):
            if kw.get("severity", "FAIL") == "FAIL":
                fails2.append((cid, msg))
    scenery._tiers(SimpleNamespace(level=1, spec=spec, dec=lambda k: dec.get(k), rep=Rep2()), Rep2(), empty_tris, reg_bad, route, dec)
    _expect(bad, "KIT-U17 防放水：scenery 显式写错档位仍报 N4",
            any("wrong_far" in m for _, m in fails2), fails2)
    return bad[0]


def test_u18_scenery_val_callable() -> int:
    """KIT-U18: scenery.val/_opt must call verify.Ctx.dec (callable) so project decisions.json & --set apply
    and c.used tracks every scenery decision key on a real compiled BSP."""
    import scenery
    import selftest
    import vdesign
    import verify
    import vmap
    import vsamples
    from shapely.geometry import LineString
    import project as pr_mod

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U18：本机无 vbsp，跳过真实 BSP 测例")
        return 0
    bad = [0]
    tmp, proj = selftest.fresh()
    old_env = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(proj)
        for fn in (pr_mod.root, pr_mod.decision_items, pr_mod.decisions, pr_mod.local, pr_mod.campaign, pr_mod.sources):
            fn.cache_clear()
        selftest.chain(proj)
        selftest.chain(proj)
        def add_two_mat_bldg(m):
            # Play-tier building with 2 distinct visible materials inside its footprint
            m.box((500, 300, 0), (620, 420, 96), mat="brick/brick_ext_07")
            m.box((500, 300, 96), (620, 420, 160), mat="concrete/wall_ext_01")
        bsp = vsamples.build(proj, "u18_dec", add_two_mat_bldg, Path(g) / "bin" / "vbsp.exe", Path(g))
        md = vmap.MapData(bsp)
        U = scenery.U
        spec = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [{"id": "a1", "data": {
                "route": {"main": [[400 / U, 360 / U], [500 / U, 360 / U]]},
                "structures": [{"outline": "way/play1", "name": "双材质楼", "grade": "可进入", "height_m": 4.06,
                                "footprint_m": [[500 / U, 300 / U], [620 / U, 300 / U], [620 / U, 420 / U], [500 / U, 420 / U]]}],
                "scenery": [], "ground": [],
            }}],
        }
        design = vdesign.Design(spec, [])
        reg = scenery.registry(design)
        tris = scenery.Tris(md, reg)
        route = LineString([(400 / U, 360 / U), (500 / U, 360 / U)])

        # Case 1: tight override play=1 via Ctx overrides (--set) MUST fail N4 and record object_materials_max in c.used
        c_tight = verify.Ctx(1, bsp, bsp.with_suffix(".vmf"), bsp.with_suffix(".log"),
                             {"object_materials_max": {"play": 1, "near": 12, "mid": 6, "far": 3}}, [])
        c_tight.spec = spec
        scenery._tiers(c_tight, c_tight.rep, tris, reg, route, scenery._dec(c_tight))
        tight_n4 = [f for f in c_tight.rep.findings if f["check"] == "N4" and "种材质" in f["what"]]
        _expect(bad, "KIT-U18 真实 BSP：scenery.val 调用 Ctx.dec 使 --set play=1 生效并登记 c.used",
                bool(tight_n4) and "object_materials_max" in c_tight.used, (tight_n4, sorted(c_tight.used)))

        # Case 2: project decisions.json play=1 (stricter than template=12) MUST fail N4, then play=64 MUST pass
        dec_p = proj / "standards" / "decisions.json"
        dec_data = json.loads(dec_p.read_text(encoding="utf-8"))
        found_it = next((i for i in dec_data["items"] if i.get("id") == "object_materials_max"), None)
        if found_it is not None:
            found_it["value"] = {"play": 1, "near": 12, "mid": 6, "far": 3}
        else:
            dec_data["items"].append({"id": "object_materials_max", "step": "G0",
                                      "value": {"play": 1, "near": 12, "mid": 6, "far": 3}})
        dec_p.write_text(json.dumps(dec_data, ensure_ascii=False, indent=1), encoding="utf-8")
        pr_mod.decision_items.cache_clear()
        pr_mod.decisions.cache_clear()
        c_proj_tight = verify.Ctx(1, bsp, bsp.with_suffix(".vmf"), bsp.with_suffix(".log"), {}, [])
        c_proj_tight.spec = spec
        scenery._tiers(c_proj_tight, c_proj_tight.rep, tris, reg, route, scenery._dec(c_proj_tight))
        proj_tight_n4 = [f for f in c_proj_tight.rep.findings if f["check"] == "N4" and "种材质" in f["what"]]
        _expect(bad, "KIT-U18 真实 BSP：项目 decisions.json 设 play=1（严于模板 12）真实生效并报 N4",
                bool(proj_tight_n4) and "object_materials_max" in c_proj_tight.used, (proj_tight_n4, sorted(c_proj_tight.used)))

        next(i for i in dec_data["items"] if i.get("id") == "object_materials_max")["value"] = {"play": 64, "near": 12, "mid": 6, "far": 3}
        dec_p.write_text(json.dumps(dec_data, ensure_ascii=False, indent=1), encoding="utf-8")
        pr_mod.decision_items.cache_clear()
        pr_mod.decisions.cache_clear()
        c_wide = verify.Ctx(1, bsp, bsp.with_suffix(".vmf"), bsp.with_suffix(".log"), {}, [])
        c_wide.spec = spec
        scenery._tiers(c_wide, c_wide.rep, tris, reg, route, scenery._dec(c_wide))
        wide_n4 = [f for f in c_wide.rep.findings if f["check"] == "N4" and "种材质" in f["what"]]
        _expect(bad, "KIT-U18 真实 BSP：项目 decisions.json 设 play=64 后 N4 材质检查通过且登记 c.used",
                not wide_n4 and "object_materials_max" in c_wide.used, (wide_n4, sorted(c_wide.used)))
    finally:
        if old_env is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_env
        for fn in (pr_mod.root, pr_mod.decision_items, pr_mod.decisions, pr_mod.local, pr_mod.campaign, pr_mod.sources):
            fn.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u19_scenery_owner_and_n3_labels() -> int:
    """KIT-U19: adjacent vegetation scenery never steals neighbor building brush faces via 0.6m buffer;
    ground slab faces beneath a building do not inflate N4 bbox area; N3 names blocking ground models explicitly."""
    import scenery
    import vdesign
    from shapely.geometry import LineString
    from types import SimpleNamespace
    import numpy as np

    bad = [0]
    U = scenery.U
    spec = {
        "level": 1,
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [],
        "areas": [{"id": "a1", "data": {
            "route": {"main": [[0, -10], [50, -10]]},
            "structures": [
                {"outline": "way/big_bldg", "name": "大楼", "grade": "可进入", "height_m": 10.0,
                 "footprint_m": [[0, 0], [40, 0], [40, 30], [0, 30]]},
            ],
            "scenery": [
                {"id": "wood_adj", "what": "紧邻树带", "type": "tree_line", "tier": "near", "count": 4,
                 "poly": [[40, 0], [50, 0], [50, 20], [40, 20]], "size_m": [10, 20, 8]},
            ],
            "ground": [
                {"id": "G_yard", "surface": "paving", "z_m": 0.0,
                 "poly": [[-10, -10], [60, -10], [60, 40], [-10, 40]]},
            ],
        }}],
    }
    design = vdesign.Design(spec, [])
    reg = scenery.registry(design)
    own_wall = scenery.owner(reg, 39.7, 10.0, 3.0, for_face=True)
    _expect(bad, "KIT-U19：相邻小树带不凭 0.6 m 缓冲抢占旁边大楼的笔刷墙面",
            own_wall is not None and own_wall["id"] == "structure:way/big_bldg", own_wall)
    own_edge = scenery.owner(reg, 0.0, 10.0, 2.5, for_face=True)
    _expect(bad, "KIT-U19：落在建筑轮廓边界上的外墙面仍归属建筑而非下方大地面",
            own_edge is not None and own_edge["id"] == "structure:way/big_bldg", own_edge)

    V = np.array([
        [[0, 0, 0], [40 * U, 0, 0], [40 * U, 0, 10 * U]],
        [[0, 30 * U, 0], [40 * U, 30 * U, 0], [40 * U, 30 * U, 10 * U]],
        [[-10 * U, -10 * U, 0.15 * U], [50 * U, -10 * U, 0.15 * U], [50 * U, 40 * U, 0.15 * U]],
    ], dtype=float)
    tris = SimpleNamespace(
        n=3, kind=["face", "face", "face"],
        mat=["brick/wall", "brick/wall", "site/soil"],
        fid=[1, 2, 3],
        nz=np.array([0.0, 0.0, -1.0]),
        ctr=V.mean(axis=1), lo=V.min(axis=1), hi=V.max(axis=1),
    )
    dec = {
        "scene_depth_bands_m": [25, 60, 120, 150],
        "play_object_brushsides_max": 2000, "near_object_brushsides_max": 150,
        "object_materials_max": {"play": 64, "near": 12, "mid": 6, "far": 3},
        "scene_size_tol": 0.2, "scene_footprint_tol": 0.2, "far_group_brushsides_max": [100, 240],
    }
    fails = []
    class Rep:
        notes = []
        def add(self, cid, msg, *a, **kw):
            if kw.get("severity", "FAIL") == "FAIL":
                fails.append((cid, msg))
    scenery._tiers(SimpleNamespace(level=1, spec=spec, dec=lambda k: dec.get(k), rep=Rep()), Rep(), tris, reg, LineString([(0, -10), (50, -10)]), dec)
    _expect(bad, "KIT-U19：N4 计算建筑外包盒时不被底部水平地基土面拉大面积",
            not any("外包盒" in m for _, m in fails), fails)
    return bad[0]


def test_u20_watchdog_config_and_counters() -> int:
    """KIT-U20: watchdog default/custom interval config, wake/replace persistence, auto-reset on step advance, and AGENTS sync."""
    import agents
    import ops
    import stepgate

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u20_"))
    orig_procs = ops.active_work_processes
    try:
        # Isolate unit test from concurrent vbsp/vrad/blender processes running elsewhere on host
        ops.active_work_processes = lambda: []
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True)
        (tmp / "work" / "L01").mkdir(parents=True)
        (tmp / "kit.local.json").write_text(
            json.dumps({"agents": {"auto_handoff": True, "watchdog_interval_min": 20, "watchdog_stale_min": 25}}),
            encoding="utf-8",
        )
        cfg = ops.watchdog_config(tmp)
        _expect(bad, "KIT-U20：正确读取 kit.local.json 看门狗自定义间隔与默认启用",
                cfg["enabled"] is True and cfg["interval_min"] == 20 and cfg["stale_min"] == 25, cfg)

        stepgate.record_stamp(1, "G3", True, project=tmp)
        # Two consecutive wakes -> health recommends replace_session
        ops.record_watchdog(1, "wake", project=tmp)
        ops.record_watchdog(1, "wake", project=tmp)
        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.health(level=1, as_json=True, project=tmp)
        h1 = json.loads(buf.getvalue())
        _expect(bad, "KIT-U20：连续唤醒 2 次后建议 replace_session 且保留计数",
                h1["levels"][0]["consecutive_wakes"] == 2 and h1["levels"][0]["action"] == "replace_session", h1)

        # Step recompute on same step keeps watchdog counters; advancing to next step clears them
        st_same = stepgate.compute_state(1, project=tmp, write_file=True)
        _expect(bad, "KIT-U20：同一步重算 step-state 不冲掉看门狗计数",
                (st_same.get("watchdog") or {}).get("consecutive_wakes") == 2, st_same)

        # Two replacements on same step -> circuit_breaker / escalate_user
        ops.record_watchdog(1, "replace", project=tmp)
        ops.record_watchdog(1, "replace", project=tmp)
        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.health(level=1, as_json=True, project=tmp)
        h2 = json.loads(buf.getvalue())
        _expect(bad, "KIT-U20：同一步连续换班 2 次自动触发熔断 escalate_user",
                h2["levels"][0]["state"] == "circuit_breaker" and h2["levels"][0]["action"] == "escalate_user", h2)

        # Passing G4 advances current_step to G5 and resets watchdog counters
        stepgate.record_stamp(1, "G4", True, project=tmp)
        st_next = stepgate.compute_state(1, project=tmp)
        _expect(bad, "KIT-U20：步骤向前推进后自动清零看门狗旧步计数",
                st_next["current_step"] == "G5" and not st_next.get("watchdog"), st_next)

        blk = agents.block()
        _expect(bad, "KIT-U20：kit agents 同步包含看门狗开工自启与 30 分钟默认间隔条文",
                "开工自启" in blk and "watchdog_interval_min=30" in blk and "--record-wake" in blk)
    finally:
        ops.active_work_processes = orig_procs
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u21_authorized_fix_approve() -> int:
    """KIT-U21: controlled `--fix-of <issue_id>` approval verifies user authorization, enforces core-design
    blacklist, logs compact diff to REVIEW-LOG, and excludes outdoor `views` from D6 indoor blind-review sha."""
    import manage
    import project
    import subprocess
    import time

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit-u21-"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        ld = tmp / "design" / "detail" / "L01"
        (ld / "areas").mkdir(parents=True, exist_ok=True)
        (ld / "structures").mkdir(parents=True, exist_ok=True)
        (tmp / "design" / "REVIEW-LOG.md").write_text("# 评审与拍板记录\n", encoding="utf-8")

        area_d = {
            "id": "yard",
            "route": {"main": [[0, 0], [40, 0]]},
            "exits": [{"id": "e1", "leads_to": "L02"}],
            "boundary": [{"id": "b1", "cross": "blocked"}],
            "views": [{"id": "v1", "at": [10, 0], "yaw": 90, "sees": ["structure:A"]}],
            "scenery": [],
        }
        struct_d = {
            "id": "A",
            "shell": {"outer": [[0, 10], [20, 10], [20, 30], [0, 30]], "height_m": 10.0},
            "route": ["r1"],
            "floors": [{"floor": 1, "spaces": [{"id": "r1", "kind": "room", "rect": [0, 10, 20, 30]}]}],
        }
        spec_d = {
            "level": 1,
            "standards": [],
            "events": [{"id": "ev1", "kind": "horde"}],
            "layout": {"origin_m": [0, 0], "structures": [{"id": "A", "file": "design/detail/L01/structures/A.json", "shift_m": [0, 0]}]},
            "structures": [{"id": "A", "data": struct_d}],
            "areas": [{"id": "yard", "data": area_d}],
        }
        (ld / "areas" / "yard.json").write_text(json.dumps(area_d, ensure_ascii=False, indent=2), encoding="utf-8")
        (ld / "structures" / "A.json").write_text(json.dumps(struct_d, ensure_ascii=False, indent=2), encoding="utf-8")
        (ld / "layout.json").write_text(json.dumps(spec_d["layout"], ensure_ascii=False, indent=2), encoding="utf-8")
        (ld / "events.json").write_text(json.dumps({"events": spec_d["events"]}, ensure_ascii=False, indent=2), encoding="utf-8")
        (ld / "spec.json").write_text(json.dumps(spec_d, ensure_ascii=False, indent=2), encoding="utf-8")
        (ld / "spec.check.json").write_text(json.dumps({"failed": 0, "checks": []}), encoding="utf-8")
        (ld / "BLIND-REVIEW.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (ld / "PREVIEW-REVIEW.json").write_text(json.dumps({"skipped": "test"}), encoding="utf-8")
        (tmp / "issues.json").write_text(json.dumps({"items": [
            {"id": "FIX-NOQUOTE", "to": "L01 修订", "status": "待处理", "problem": "无授权原话"},
            {"id": "FIX-OK", "to": "L01 修订", "status": "待处理", "problem": "微调视点", "quote": "同意微调视点"},
        ]}, ensure_ascii=False, indent=2), encoding="utf-8")

        def _git(*args):
            subprocess.run(["git", "-C", str(tmp), *args], check=True, capture_output=True)
        _git("init")
        _git("config", "user.email", "test@example.com")
        _git("config", "user.name", "Test")
        _git("add", "-A")
        _git("commit", "-m", "baseline")

        os.environ["KIT_PROJECT"] = str(tmp)
        # 1) Never-approved unit cannot use --fix-of
        try:
            manage.approve(["L01/areas/yard"], "try bypass", fix_of="FIX-OK")
            blocked_first = False
        except project.KitError as e:
            blocked_first = "首次拍板" in str(e)
        _expect(bad, "KIT-U21：未首次拍板的单元禁止使用 --fix-of 绕过首次拍板", blocked_first)

        # Record initial normal approvals and commit
        manage.approve(["L01/areas/yard", "L01/structures/A", "L01/D6"], "initial")
        _git("add", "-A")
        _git("commit", "-m", "approved baseline")

        # 2) Edit outdoor `views` only -> area changes, D6 indoor blind-review projection stays unchanged
        time.sleep(0.05)
        area_d["views"][0]["yaw"] = 95
        (ld / "areas" / "yard.json").write_text(json.dumps(area_d, ensure_ascii=False, indent=2), encoding="utf-8")
        spec_d["areas"][0]["data"] = area_d
        (ld / "spec.json").write_text(json.dumps(spec_d, ensure_ascii=False, indent=2), encoding="utf-8")
        (ld / "spec.check.json").write_text(json.dumps({"failed": 0, "checks": []}), encoding="utf-8")
        d6_b = manage.d6_blockers(ld)
        _expect(bad, "KIT-U21：仅调室外开放区 views 不误报 D6 室内盲审过期",
                not any("盲审过期" in x for x in d6_b), d6_b)
        _expect(bad, "KIT-U21：仅调室外 views 仍令 L01/areas/yard 变为拍板后已修改（不放水）",
                manage.approval_state("L01/areas/yard", manage.units()["L01/areas/yard"]) == "拍板后已修改")

        # 3) Missing user quote/REVIEW-LOG authorization rejected
        try:
            manage.approve(["L01/areas/yard"], "no quote", fix_of="FIX-NOQUOTE")
            blocked_noq = False
        except project.KitError as e:
            blocked_noq = "缺少用户授权依据" in str(e)
        _expect(bad, "KIT-U21：缺用户授权原话的条目被 --fix-of 拒绝", blocked_noq)

        # 4) Valid authorized fix on `views` succeeds and writes audit diff into approvals & REVIEW-LOG
        manage.approve(["L01/areas/yard", "L01/D6"], "视点右偏 5 度避树干", fix_of="FIX-OK")
        ap = manage.approvals()
        rlog = (tmp / "design" / "REVIEW-LOG.md").read_text(encoding="utf-8")
        _expect(bad, "KIT-U21：合法授权纠错用 --fix-of 落章并在 approvals 与 REVIEW-LOG 留痕",
                ap["L01/areas/yard"].get("mode") == "authorized_fix"
                and ap["L01/areas/yard"].get("fix_of") == "FIX-OK"
                and "[授权纠错] L01/areas/yard" in rlog
                and "views" in rlog, (ap.get("L01/areas/yard"), rlog[-200:]))
        _git("add", "-A")
        _git("commit", "-m", "after view fix")

        # 5) Blacklist violations: route.main / spaces / events must be rejected even with valid fix_of
        area_d["route"]["main"] = [[0, 0], [50, 10]]
        (ld / "areas" / "yard.json").write_text(json.dumps(area_d, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            manage.approve(["L01/areas/yard"], "sneaky route change", fix_of="FIX-OK")
            blocked_route = False
        except project.KitError as e:
            blocked_route = "route.main" in str(e)
        _expect(bad, "KIT-U21：触碰红线黑名单（route.main）时 --fix-of 硬拦截", blocked_route)

        struct_d["floors"][0]["spaces"].append({"id": "r2", "kind": "room", "rect": [20, 10, 30, 30]})
        (ld / "structures" / "A.json").write_text(json.dumps(struct_d, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            manage.approve(["L01/structures/A"], "sneaky space add", fix_of="FIX-OK")
            blocked_space = False
        except project.KitError as e:
            blocked_space = "spaces" in str(e)
        _expect(bad, "KIT-U21：触碰红线黑名单（spaces 增删）时 --fix-of 硬拦截", blocked_space)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u22_decisions_scope_and_guard() -> int:
    """KIT-U22: decisions-template carries 4-tier `scope` (`engine`/`engineering`/`experience`/`quality_floor`),
    guard allows controller to edit `standards/decisions.json`, and kit agents syncs the narrowed rules."""
    import agents
    import guard
    import project

    bad = [0]
    dt = json.loads((project.KIT / "assets" / "decisions-template.json").read_text(encoding="utf-8"))
    items = dt.get("items") or []
    valid_scopes = {"engine", "engineering", "experience", "quality_floor"}
    by_id = {it["id"]: it for it in items if isinstance(it, dict) and "id" in it}
    missing_scope = [it.get("id") for it in items if it.get("scope") not in valid_scopes]
    _expect(bad, "KIT-U22：decisions-template.json 全部条目均标注合法 scope（engine/engineering/experience/quality_floor）",
            len(items) >= 100 and not missing_scope, missing_scope[:10])
    _expect(bad, "KIT-U22：核心工程参数归 engineering、引擎事实归 engine、体验尺度归 experience、验收底线归 quality_floor",
            by_id["brushside_cap"]["scope"] == "engine"
            and by_id["object_materials_max"]["scope"] == "engineering"
            and by_id["near_object_brushsides_max"]["scope"] == "engineering"
            and by_id["corridor_min"]["scope"] == "experience"
            and by_id["supply_base"]["scope"] == "experience"
            and by_id["deliverable_group_tol_max"]["scope"] == "quality_floor"
            and by_id["scene_sector_cover_min"]["scope"] == "quality_floor"
            and by_id["map_budget_ratio"]["scope"] == "quality_floor")

    tmp = Path(tempfile.mkdtemp(prefix="kit-u22-"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        rc_ok = guard.guard_commit("controller", paths=["standards/decisions.json", "PROJECT.md"], project=tmp)
        rc_bad = guard.guard_commit("controller", paths=["design/detail/L01/spec.json"], project=tmp)
        _expect(bad, "KIT-U22：guard 允许总控提交 standards/decisions.json 且仍拦截越权改详设",
                rc_ok == 0 and rc_bad != 0, (rc_ok, rc_bad))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    blk = agents.block()
    _expect(bad, "KIT-U22：kit agents 同步包含收窄后的新方案边界与 decisions 四档权限规则",
            "纯工程参数微调与同步骤返工不属于新方案" in blk
            and "quality_floor" in blk
            and "严禁请示用户拍板" in blk)
    return bad[0]


def test_u23_owner_bands_and_real_rays() -> int:
    """KIT-U23 (P-kit-g5-structure-face-owner-and-view-rays-20261221):
    1) Tall narrow-trunk models split into trunk + crown proxies, while solid blocks stay 1 box;
    2) N2 _bands includes d == 0.0 (sample point inside tree_line) in band 0 without leaking to band 1;
    3) Real compiled BSP: N1 vertical building wall overlapping a smaller ground polygon falls back to
       structure (not None) while unregistered open-ground wall still returns None; N3 real-mesh 3D rays
       see past a foreground tall tree canopy to a registered building while still failing behind a solid wall."""
    import scenery
    import selftest
    import vdesign
    import vmap
    import vsamples
    from shapely.geometry import LineString
    from types import SimpleNamespace
    import numpy as np

    bad = [0]
    U = scenery.U

    # 1) _model_proxy_boxes: narrow trunk + wide crown splits into 2; solid cube stays 1
    trunk_v = np.array([
        [-0.25 * U, -0.25 * U, 0.0], [0.25 * U, -0.25 * U, 0.0], [0.25 * U, 0.25 * U, 0.0], [-0.25 * U, 0.25 * U, 0.0],
        [-0.25 * U, -0.25 * U, 2.0 * U], [0.25 * U, -0.25 * U, 2.0 * U], [0.25 * U, 0.25 * U, 2.0 * U], [-0.25 * U, 0.25 * U, 2.0 * U],
        [-2.0 * U, -2.0 * U, 2.5 * U], [2.0 * U, -2.0 * U, 2.5 * U], [2.0 * U, 2.0 * U, 2.5 * U], [-2.0 * U, 2.0 * U, 2.5 * U],
        [-2.0 * U, -2.0 * U, 7.0 * U], [2.0 * U, -2.0 * U, 7.0 * U], [2.0 * U, 2.0 * U, 7.0 * U], [-2.0 * U, 2.0 * U, 7.0 * U],
    ], float)
    trunk_t = np.array([[0, 1, 5], [0, 5, 4], [8, 9, 13], [8, 13, 12]], int)
    vm_tree = {"verts": trunk_v, "tris": trunk_t, "lo": trunk_v.min(0), "hi": trunk_v.max(0)}
    boxes_tree = scenery._model_proxy_boxes(vm_tree)
    _expect(bad, "KIT-U23：高树模型按 2.2 m 拆为树干+树冠两盒且树干宽度收紧",
            len(boxes_tree) == 2 and (boxes_tree[0][1][0] - boxes_tree[0][0][0]) / U < 1.0, boxes_tree)
    solid_v = np.array([
        [-2 * U, -2 * U, 0.0], [2 * U, -2 * U, 0.0], [2 * U, 2 * U, 0.0], [-2 * U, 2 * U, 0.0],
        [-2 * U, -2 * U, 5 * U], [2 * U, -2 * U, 5 * U], [2 * U, 2 * U, 5 * U], [-2 * U, 2 * U, 5 * U],
    ], float)
    vm_solid = {"verts": solid_v, "tris": np.array([[0, 1, 5], [0, 5, 4], [1, 2, 6]], int), "lo": solid_v.min(0), "hi": solid_v.max(0)}
    _expect(bad, "KIT-U23：上下等宽实心高柜保持单盒代理（不误拆）",
            len(scenery._model_proxy_boxes(vm_solid)) == 1)

    # 2) N2 _bands: sample inside registered tree_line (d == 0) satisfies 0-25m band, not 25-60m band
    spec_b = {
        "level": 1,
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [],
        "areas": [{"id": "a1", "data": {
            "route": {"main": [[0, 0], [40, 0]]},
            "structures": [],
            "scenery": [
                {"id": "grove", "what": "院内树林", "type": "tree_line", "tier": "play", "count": 6,
                 "poly": [[-10, -10], [10, -10], [10, 10], [-10, 10]], "size_m": [20, 20, 8]},
            ],
            "ground": [],
        }}],
    }
    reg_b = scenery.registry(vdesign.Design(spec_b, []))
    dec_b = {"scene_depth_bands_m": [25, 60], "scene_segment_min_deg": 3, "scene_near_band_min_deg": 10, "scene_near_band_min_h_m": 3.0}
    band_fails = []
    class _Rep:
        notes = []
        def add(self, cid, msg, *a, **kw):
            if kw.get("severity", "FAIL") == "FAIL":
                band_fails.append((cid, msg, kw.get("extra")))
        def object_checked(self, *a, **kw): pass
    scenery._bands(SimpleNamespace(level=1, spec=spec_b, dec=lambda k: dec_b.get(k)), _Rep(), reg_b,
                   [np.array([0.0, 0.0, 64.0])], [], LineString([(0, 0), (40, 0)]), dec_b)
    _expect(bad, "KIT-U23：N2 _bands 采样点身处树林内（d=0）满足 0–25 m 首段且不越权满足 25–60 m 段",
            not any(x[2] == {"band": [0.0, 25.0]} for x in band_fails)
            and any(x[2] == {"band": [25.0, 60.0]} for x in band_fails), band_fails)

    # 3) Real compiled BSP tests: N1 vertical wall fallback + N3 real-mesh sightline past foreground tree
    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U23：本机无 vbsp，跳过真实 BSP 测例")
        return bad[0]
    tmp, proj = selftest.fresh()
    try:
        selftest.chain(proj)
        def add_geom(m):
            # Registered target building at x=[1000..1240]u, y=[420..620]u, z=[0..240]u
            m.box((1000, 420, 0), (1240, 620, 240), mat="brick/brick_ext_07")
            # Unregistered concrete wall on open ground at x=[320..340]u, y=[460..580]u, z=[0..160]u
            m.box((320, 460, 0), (340, 580, 160), mat="concrete/wall_ext_01")
            # Solid blocker wall at y=[640..656]u blocking v_wall_blocked looking north from y=540 at way/blocked_bldg y=[690..750]u
            m.box((760, 640, 0), (920, 656, 180), mat="concrete/wall_ext_01")
            m.box((760, 690, 0), (920, 750, 180), mat="brick/brick_ext_07")
        bsp = vsamples.build(proj, "u23_rays", add_geom, Path(g) / "bin" / "vbsp.exe", Path(g))
        md = vmap.MapData(bsp)
        x0, x1 = 1000 / U, 1240 / U
        y0, y1 = 420 / U, 620 / U
        spec = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [{"id": "a1", "data": {
                "area": [[4, 4], [36, 4], [36, 22], [4, 22]],
                "route": {"main": [[12, 13], [24, 13]]},
                "structures": [
                    {"outline": "way/target_bldg", "name": "东楼", "grade": "可进入", "height_m": 6.1,
                     "footprint_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]},
                    {"outline": "way/blocked_bldg", "name": "北楼", "grade": "远景", "height_m": 4.6,
                     "footprint_m": [[760 / U, 690 / U], [920 / U, 690 / U], [920 / U, 750 / U], [760 / U, 750 / U]]},
                ],
                "scenery": [],
                "ground": [
                    # Smaller ground (3x3 = 9 m²) than target_bldg (6.1x5.1 = 31 m²) overlapping its west wall x=x0
                    {"id": "G_paving", "surface": "paved", "elev_m": 0.0,
                     "polys": [[[x0 - 2.5, (y0 + y1) / 2 - 1.5], [x0 + 0.5, (y0 + y1) / 2 - 1.5],
                                [x0 + 0.5, (y0 + y1) / 2 + 1.5], [x0 - 2.5, (y0 + y1) / 2 + 1.5]]]},
                    {"id": "G_open", "surface": "paved", "elev_m": 0.0,
                     "polys": [[[5.0, 8.0], [x0 - 2.5, 8.0], [x0 - 2.5, 18.0], [5.0, 18.0]]]},
                ],
                "views": [
                    {"id": "v_tree_clear", "at": [760 / U, (y0 + y1) / 2], "yaw_deg": 0, "fov_deg": 90,
                     "sees": ["structure:way/target_bldg"]},
                    {"id": "v_wall_blocked", "at": [840 / U, 540 / U], "yaw_deg": 90, "fov_deg": 90,
                     "sees": ["structure:way/blocked_bldg"]},
                ],
            }}],
        }
        design = vdesign.Design(spec, [])
        reg = scenery.registry(design)
        tris = scenery.Tris(md, reg)
        # Inject a foreground tall narrow-trunk tree at (880u=22.4m, mid_y) directly between v_tree_clear (19.3m) and east wall (25.4m)
        mid_y = (y0 + y1) / 2
        shift = np.array([880.0, mid_y * U, 0.0])
        tv_fg = trunk_v + shift
        vm_fg = {"verts": tv_fg, "tris": trunk_t, "lo": tv_fg.min(0), "hi": tv_fg.max(0),
                 "src": {"model": "models/props_foliage/urban_streettree01.mdl", "origin": [880.0, mid_y * U, 0.0]}}
        # Also append a full-width blocking AABB proxy into tris to confirm real-mesh fallback overrides coarse AABB
        box_fg = np.asarray(scenery._box_tris(vm_fg["lo"], vm_fg["hi"]), float)
        tris.V = np.concatenate([tris.V, box_fg], 0)
        tris.mat = list(tris.mat) + ["models/props_foliage/urban_streettree01.mdl"] * len(box_fg)
        tris.kind = list(tris.kind) + ["model"] * len(box_fg)
        own_fg = {"id": "ground:G_open", "origin": (880.0 / U, mid_y, 0.0)}
        tris.obj = list(tris.obj) + [own_fg] * len(box_fg)
        tris.fid = list(tris.fid) + [("model", id(vm_fg))] * len(box_fg)
        tris.n = len(tris.V)
        tris.ctr = tris.V.mean(1)
        tris.lo = tris.V.min(1)
        tris.hi = tris.V.max(1)
        tris.nz = np.concatenate([tris.nz, np.zeros(len(box_fg))])
        tris.vert = np.abs(tris.nz) < 0.5
        tris.solid = np.array([k in ("face", "model") for k in tris.kind], bool)
        tris.sky = np.array([k == "sky" for k in tris.kind], bool)
        tris.is_world = np.array([k in ("face", "sky") for k in tris.kind], bool)
        tris.hitmask = tris.solid | tris.sky
        tris.models.append({"vm": vm_fg, "mat": "models/props_foliage/urban_streettree01.mdl",
                            "own": own_fg, "lo": vm_fg["lo"], "hi": vm_fg["hi"]})
        tris.model_lo = np.stack([mm["lo"] for mm in tris.models], 0)
        tris.model_hi = np.stack([mm["hi"] for mm in tris.models], 0)
        tris.model_trans = np.array([False for _ in tris.models], bool)

        bldg_wall_idx = [j for j in range(tris.n) if tris.kind[j] == "face" and tris.vert[j]
                         and abs(tris.ctr[j, 0] / U - x0) < 0.2 and abs(tris.ctr[j, 1] / U - mid_y) < 1.2
                         and (tris.hi[j, 2] - tris.lo[j, 2]) / U > 0.6]
        stray_wall_idx = [j for j in range(tris.n) if tris.kind[j] == "face" and tris.vert[j]
                          and abs(tris.ctr[j, 0] / U - (340 / U)) < 0.2 and (tris.hi[j, 2] - tris.lo[j, 2]) / U > 0.6]
        bldg_owners = [scenery._owner_at(tris, reg, j) for j in bldg_wall_idx]
        stray_owners = [scenery._owner_at(tris, reg, j) for j in stray_wall_idx]
        _expect(bad, "KIT-U23 真实 BSP：重叠更小铺地的建筑竖墙回退归属 structure 而非 None",
                bool(bldg_owners) and all(o is not None and o["id"] == "structure:way/target_bldg" for o in bldg_owners), bldg_owners)
        _expect(bad, "KIT-U23 真实 BSP：空地未登记竖墙仍返回 None（保留 N1 防放水红线）",
                bool(stray_owners) and all(o is None for o in stray_owners), stray_owners)

        idx = scenery.Index(tris)
        occl = np.flatnonzero(tris.hitmask)
        dec_v = {"scene_view_reach_m": 400, "scene_view_hit_share_min": 0.4}
        v_fails = []
        class _VRep:
            notes = []
            def add(self, cid, msg, *a, **kw):
                if kw.get("severity", "FAIL") == "FAIL":
                    v_fails.append((cid, msg))
            def object_checked(self, *a, **kw): pass
        scenery._views(SimpleNamespace(level=1, spec=spec, dec=lambda k: dec_v.get(k)), _VRep(), tris, idx, occl, reg, design, dec_v)
        _expect(bad, "KIT-U23 真实 BSP：N3 真 3D 射线越过前景高冠树看到后方大楼通过，被实心墙挡住仍报错",
                not any("v_tree_clear" in m for _, m in v_fails) and any("v_wall_blocked" in m for _, m in v_fails), v_fails)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u24_n2_ground_models_and_sky3d() -> int:
    """KIT-U24 (P-kit-n2-ground-model-block-and-sky3d-20261222):
    1) `_is_n2_passable_ground_model` skips low (< near_h) ground-owned props and slender street lamps,
       while NEVER skipping unregistered (`own is None`) models or tall wide ground models;
    2) Real compiled BSP with 1:32 3D skybox + `sky_camera`: built registered skybox building clears N2
       skybox void along its azimuth, while empty skybox / unbuilt registered skybox still fails N2;
    3) Foreground low ground-owned hoarding model does not create false N2 sector gap in front of a
       registered building behind it."""
    import scenery
    import selftest
    import vdesign
    import vmap
    import vsamples
    from types import SimpleNamespace
    import numpy as np

    bad = [0]
    U = scenery.U
    near_h_u = 3.0 * U
    reg_by_id = {
        "ground:G1": {"id": "ground:G1", "kind": "ground"},
        "scenery:grove": {"id": "scenery:grove", "kind": "scenery"},
    }
    _expect(bad, "KIT-U24：归属 ground 且高 < 3m 的围挡道具允许 N2 穿透",
            scenery._is_n2_passable_ground_model(
                {"own": {"id": "ground:G1"}, "mat": "models/props_street/hoarding.mdl",
                 "lo": np.array([0.0, 0.0, 0.0]), "hi": np.array([3 * U, 0.5 * U, 2.4 * U])},
                reg_by_id, near_h_u))
    _expect(bad, "KIT-U24：归属 ground 的细柱路灯允许 N2 穿透",
            scenery._is_n2_passable_ground_model(
                {"own": {"id": "ground:G1"}, "mat": "models/props_street/street_lamp.mdl",
                 "lo": np.array([0.0, 0.0, 0.0]), "hi": np.array([0.5 * U, 0.9 * U, 4.1 * U])},
                reg_by_id, near_h_u))
    _expect(bad, "KIT-U24 防放水：未登记（own=None）的高大集装箱/模型绝不被 N2 跳过",
            not scenery._is_n2_passable_ground_model(
                {"own": {"id": None}, "mat": "models/props_junk/container.mdl",
                 "lo": np.array([0.0, 0.0, 0.0]), "hi": np.array([6 * U, 3 * U, 4 * U])},
                reg_by_id, near_h_u))
    _expect(bad, "KIT-U24 防放水：归属 ground 但高≥3m且宽>1.25m的越界大树不被跳过",
            not scenery._is_n2_passable_ground_model(
                {"own": {"id": "ground:G1"}, "mat": "models/props_foliage/urban_streettree01.mdl",
                 "lo": np.array([0.0, 0.0, 0.0]), "hi": np.array([3.9 * U, 3.7 * U, 7.3 * U])},
                reg_by_id, near_h_u))

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U24：本机无 vbsp，跳过真实 BSP 测例")
        return bad[0]

    def _run_sky_case(build_sky_tower: bool):
        tmp, proj = selftest.fresh()
        try:
            selftest.chain(proj)
            def mutate(m):
                # Sealed 1:32 3D skybox room around sky_camera (4096, 4096, 4096)
                m.box((3840, 3840, 3840), (4352, 4352, 3856), mat="tools/toolsskybox")
                m.box((3840, 3840, 4336), (4352, 4352, 4352), mat="tools/toolsskybox")
                m.box((3840, 3840, 3856), (3856, 4352, 4336), mat="tools/toolsskybox")
                m.box((4336, 3840, 3856), (4352, 4352, 4336), mat="tools/toolsskybox")
                m.box((3856, 3840, 3856), (4336, 3856, 4336), mat="tools/toolsskybox")
                m.box((3856, 4336, 3856), (4336, 4352, 4336), mat="tools/toolsskybox")
                cam = m.ent("sky_camera")
                cam["origin"] = "4096 4096 4096"
                cam["scale"] = "32"
                if build_sky_tower:
                    # World target: east tower spanning x=[180..220]m, y=[-120..120]m, z=[0..40]m
                    # In 1:32 skybox around (4096,4096,4096): dx=[221..271]u, dy=[-148..148]u, dz=[0..49]u
                    m.box((4096 + 221, 4096 - 148, 4096), (4096 + 271, 4096 + 148, 4096 + 50), mat="concrete/wall_ext_01")
            bsp = vsamples.build(proj, "u24_sky_" + ("built" if build_sky_tower else "empty"),
                                 mutate, Path(g) / "bin" / "vbsp.exe", Path(g))
            md = vmap.MapData(bsp)
            spec = {
                "level": 1,
                "layout": {"origin_m": [0.0, 0.0]},
                "structures": [],
                "areas": [{"id": "a1", "data": {
                    "area": [[15, 8], [32, 8], [32, 18], [15, 18]],
                    "route": {"main": [[18, 13], [28, 13]]},
                    "structures": [],
                    "scenery": [
                        {"id": "sky_east_tower", "what": "东侧天空盒高楼", "type": "building_row",
                         "tier": "sky", "place": "skybox",
                         "poly": [[175, -125], [225, -125], [225, 125], [175, 125]], "size_m": [50, 250, 40]},
                    ],
                    "ground": [{"id": "G1", "surface": "paved", "elev_m": 0.0,
                                "polys": [[[0, 0], [40, 0], [40, 20], [0, 20]]]}],
                }}],
            }
            design = vdesign.Design(spec, [])
            reg = scenery.registry(design)
            tris = scenery.Tris(md, reg)
            reg_by_id_loc = {r["id"]: r for r in reg}
            p = np.array([22.0 * U, 13.0 * U, 64.0], float)
            sd, so = scenery._ray_skybox(tris, p, np.array([1.0, 0.0, 0.0], float), 2000 * U, reg_by_id_loc)
            return len(tris.skybox_V), sd, so
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    n_sb_built, sd_built, so_built = _run_sky_case(True)
    _expect(bad, "KIT-U24 真实 BSP：已实建的 1:32 3D 天空盒楼经世界坐标投影后命中已登记 sky_east_tower",
            n_sb_built > 0 and so_built is not None and so_built["id"] == "scenery:sky_east_tower" and 140 < sd_built / U < 180,
            (n_sb_built, sd_built / U if sd_built < 1e9 else None, so_built))
    n_sb_empty, sd_empty, so_empty = _run_sky_case(False)
    _expect(bad, "KIT-U24 真实 BSP 防放水：仅写设计未实建天空盒楼时 _ray_skybox 不放行（返回 None）",
            n_sb_empty == 0 and so_empty is None, (n_sb_empty, so_empty))

    # End-to-end _n1_n2 check: foreground low ground hoarding in front of registered building does not trigger false gap
    tmp2, proj2 = selftest.fresh()
    try:
        selftest.chain(proj2)
        def add_ring(m):
            # Four registered buildings surrounding the courtyard sample at (22m, 13m) = (866u, 512u)
            m.box((1060, 260, 0), (1180, 760, 240), mat="brick/brick_ext_07")   # east
            m.box((540, 260, 0), (660, 760, 240), mat="brick/brick_ext_07")     # west
            m.box((660, 700, 0), (1060, 760, 240), mat="brick/brick_ext_07")    # north
            m.box((660, 260, 0), (1060, 320, 240), mat="brick/brick_ext_07")    # south
        bsp2 = vsamples.build(proj2, "u24_hoard", add_ring, Path(g) / "bin" / "vbsp.exe", Path(g))
        md2 = vmap.MapData(bsp2)
        spec2 = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [{"id": "a1", "data": {
                "area": [[17, 9], [26, 9], [26, 17], [17, 17]],
                "route": {"main": [[18, 13], [25, 13]]},
                "structures": [
                    {"outline": "way/e", "name": "东", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[1060/U, 260/U], [1180/U, 260/U], [1180/U, 760/U], [1060/U, 760/U]]},
                    {"outline": "way/w", "name": "西", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[540/U, 260/U], [660/U, 260/U], [660/U, 760/U], [540/U, 760/U]]},
                    {"outline": "way/n", "name": "北", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[660/U, 700/U], [1060/U, 700/U], [1060/U, 760/U], [660/U, 760/U]]},
                    {"outline": "way/s", "name": "南", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[660/U, 260/U], [1060/U, 260/U], [1060/U, 320/U], [660/U, 320/U]]},
                ],
                "scenery": [],
                "ground": [{"id": "G1", "surface": "paved", "elev_m": 0.0,
                            "polys": [[[14, 6], [30, 6], [30, 20], [14, 20]]]}],
            }}],
        }
        design2 = vdesign.Design(spec2, [])
        reg2 = scenery.registry(design2)
        tris2 = scenery.Tris(md2, reg2)
        # Place a low (2.4m) hoarding model owned by ground:G1 right in front of the east building
        hlo = np.array([940.0, 360.0, 0.0], float)
        hhi = np.array([960.0, 660.0, 2.4 * U], float)
        box_h = np.asarray(scenery._box_tris(hlo, hhi), float)
        hv = box_h.reshape(-1, 3)
        ht = np.arange(len(hv)).reshape(-1, 3)
        own_h = {"id": "ground:G1", "origin": (950.0 / U, 510.0 / U, 0.0)}
        tris2.V = np.concatenate([tris2.V, box_h], 0)
        tris2.mat = list(tris2.mat) + ["models/props_street/hoarding.mdl"] * len(box_h)
        tris2.kind = list(tris2.kind) + ["model"] * len(box_h)
        tris2.obj = list(tris2.obj) + [own_h] * len(box_h)
        tris2.fid = list(tris2.fid) + [("model", 99999)] * len(box_h)
        tris2.n = len(tris2.V)
        tris2.ctr, tris2.lo, tris2.hi = tris2.V.mean(1), tris2.V.min(1), tris2.V.max(1)
        tris2.nz = np.concatenate([tris2.nz, np.zeros(len(box_h))])
        tris2.vert = np.abs(tris2.nz) < 0.5
        tris2.solid = np.array([k in ("face", "model") for k in tris2.kind], bool)
        tris2.sky = np.array([k == "sky" for k in tris2.kind], bool)
        tris2.is_world = np.array([k in ("face", "sky") for k in tris2.kind], bool)
        tris2.hitmask = tris2.solid | tris2.sky
        tris2.models.append({"vm": {"verts": hv, "tris": ht, "lo": hlo, "hi": hhi},
                             "mat": "models/props_street/hoarding.mdl", "own": own_h, "lo": hlo, "hi": hhi})
        tris2.model_lo = np.stack([mm["lo"] for mm in tris2.models], 0)
        tris2.model_hi = np.stack([mm["hi"] for mm in tris2.models], 0)
        tris2.model_trans = np.array([False for _ in tris2.models], bool)
        idx2 = scenery.Index(tris2)
        occl2 = np.flatnonzero(tris2.hitmask)
        dec2 = {
            "scene_outdoor_min_samples": 1, "scene_outdoor_sample_area_m2": 2500,
            "scene_extent_min_m": 150, "scene_near_band_min_h_m": 3.0,
            "scene_vertical_reach_m": 150, "scene_sector_cover_min": 0.6, "scene_sector_gap_max_deg": 10.0,
        }
        n2_fails = []
        class _N2Rep:
            notes = []
            def add(self, cid, msg, *a, **kw):
                if kw.get("severity", "FAIL") == "FAIL":
                    n2_fails.append((cid, msg))
            def object_checked(self, *a, **kw): pass
        scenery._n1_n2(SimpleNamespace(level=1, spec=spec2, dec=lambda k: dec2.get(k)), _N2Rep(),
                       tris2, idx2, occl2, reg2, [], [np.array([866.0, 512.0, 64.0], float)], 100.0, dec2, design2)
        _expect(bad, "KIT-U24 真实 BSP：前景 2.4 m 地面围挡模型穿透看到后方东楼，N2 围合通过",
                not n2_fails, n2_fails)
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)
    return bad[0]


def test_u25_fixtures_pitch_and_diagonal_grid() -> int:
    """KIT-U25:
    1) `deliverables.derive` builds exact tilted `LineString.buffer(width_m/2)` for `scenery.line`, and
       `_spatial_coverage` uses OBB main-axis binning so uniform diagonal tree lines score 100% while
       clustered cheating at one end still fails (<50%);
    2) `scenery.registry()` includes `area.fixtures` (`kind='fixture'`), does not steal structure faces,
       does not interfere with N4/N8, and `_n1_n2` 3°/6° pitch rays verify tree canopies above trunk gaps
       and buildings behind low fixture brush bases while genuine void still fails."""
    import deliverables
    import scenery
    import selftest
    import vdesign
    import vmap
    import vsamples
    from shapely.geometry import Polygon
    from types import SimpleNamespace
    import numpy as np

    bad = [0]
    U = scenery.U

    # 1) Diagonal `line` derivation & OBB rotated spatial coverage (positive + anti-cheat negative)
    spec_dl = {
        "level": 1,
        "layout": {"origin_m": [170.0, 590.0]},
        "structures": [],
        "areas": [{"id": "e-alley", "data": {
            "elev_m": 0.0,
            "scenery": [{
                "id": "diag_lane", "what": "斜向树带", "type": "tree_line", "tier": "near",
                "place": "main", "line": [[152.0, 685.0], [174.0, 702.0]], "width_m": 4.0,
                "size_m": [27.8, 4.0, 6.0], "count": 6,
            }],
        }}],
    }
    dl = deliverables.derive(spec_dl, {"deliverable_group_tol_max": 0.25})
    it_d = next((x for x in dl["items"] if x["id"] == "V-e-alley-diag_lane"), None)
    _expect(bad, "KIT-U25：斜向 line 树带派生真实斜带多边形（面积约 111 m²，而非 546 m² 轴对齐 AABB）",
            it_d is not None and 95.0 <= Polygon(it_d["region_m"]).area <= 130.0,
            Polygon(it_d["region_m"]).area if it_d else None)
    poly_h, _, _ = deliverables._poly_hammer(it_d["region_m"], [170.0, 590.0], "main", None)
    # 6 uniform trees along line (t = 0.08..0.92)
    p_start = np.array([(152.0 - 170.0) * U, (685.0 - 590.0) * U])
    p_end = np.array([(174.0 - 170.0) * U, (702.0 - 590.0) * U])
    uniform_xy = [tuple(p_start + (p_end - p_start) * t) for t in (0.08, 0.25, 0.42, 0.58, 0.75, 0.92)]
    cov_ok = deliverables._spatial_coverage(poly_h, uniform_xy, target_count=6)
    _expect(bad, "KIT-U25：沿斜向树带均匀摆满 6 棵树时 OBB 切格覆盖率为 100%",
            cov_ok >= 0.99, cov_ok)
    # Anti-cheat: all 6 trees clustered at one end (t = 0.05..0.15)
    clumped_xy = [tuple(p_start + (p_end - p_start) * t) for t in (0.05, 0.07, 0.09, 0.11, 0.13, 0.15)]
    cov_bad = deliverables._spatial_coverage(poly_h, clumped_xy, target_count=6)
    _expect(bad, "KIT-U25 防放水：6 棵树全堆在斜向树带一端时 OBB 切格仍拦下（< 50%）",
            cov_bad < 0.5, cov_bad)

    # 2) Fixture registration & owner priority (does not steal structure wall, wins over larger ground)
    spec_fx = {
        "level": 1,
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [],
        "areas": [{"id": "plaza", "data": {
            "elev_m": 0.0,
            "route": {"main": [[0, 0], [30, 0]]},
            "structures": [{"outline": "way/b1", "name": "大楼", "grade": "外立面", "height_m": 12.0,
                            "footprint_m": [[20, -10], [30, -10], [30, 10], [20, 10]]}],
            "scenery": [],
            "ground": [{"id": "G1", "surface": "paved", "elev_m": 0.0,
                        "polys": [[[-10, -10], [25, -10], [25, 10], [-10, 10]]]}],
            "fixtures": [
                {"id": "F_statue", "what": "雕像", "at": [10.0, 0.0], "size_m": [4.0, 4.0, 3.0]},
                {"id": "F_edge", "what": "靠墙牌", "at": [19.8, 0.0], "size_m": [1.0, 1.0, 2.0]},
            ],
        }}],
    }
    reg_fx = scenery.registry(vdesign.Design(spec_fx, []))
    o_st = scenery.owner(reg_fx, 10.0, 0.0, 1.2, for_face=True, exclude_ground=True)
    o_wl = scenery.owner(reg_fx, 20.0, 0.0, 1.5, for_face=True, exclude_ground=True)
    _expect(bad, "KIT-U25：area.fixtures 进入 scenery 注册表且靠墙 fixture 不抢 structure 墙面",
            o_st is not None and o_st["id"] == "fixture:plaza/F_statue"
            and o_wl is not None and o_wl["id"] == "structure:way/b1", (o_st, o_wl))

    # 3) Real compiled BSP: 3°/6° pitch clears tree-trunk gap & low fixture boulder base; genuine sky gap still fails
    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U25：本机无 vbsp，跳过真实 BSP 测例")
        return bad[0]
    tmp, proj = selftest.fresh()
    try:
        selftest.chain(proj)
        def add_scene(m):
            # Four walls enclosing courtyard sample (22m, 13m) = (866u, 512u), except east wall has a
            # 0°-eye-height under-canopy gap [0..82u] with canopy/overhang [88..240u] (tests 3°/6° pitch),
            # and west side has a low 1.9m fixture boulder at x=[760..780]u in front of west building x=[540..660]u.
            m.box((1060, 260, 88), (1180, 760, 240), mat="brick/brick_ext_07")   # east upper canopy/overhang
            m.box((540, 260, 0), (660, 760, 240), mat="brick/brick_ext_07")      # west building
            m.box((760, 460, 0), (780, 560, 75), mat="concrete/wall_ext_01")     # low 1.9m registered fixture boulder
            m.box((660, 700, 0), (1060, 760, 240), mat="brick/brick_ext_07")     # north building
            m.box((660, 260, 0), (1060, 320, 240), mat="brick/brick_ext_07")     # south building
        bsp = vsamples.build(proj, "u25_pitch_fx", add_scene, Path(g) / "bin" / "vbsp.exe", Path(g))
        md = vmap.MapData(bsp)
        spec_p = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [{"id": "a1", "data": {
                "elev_m": 0.0,
                "area": [[17, 9], [26, 9], [26, 17], [17, 17]],
                "route": {"main": [[18, 13], [25, 13]]},
                "structures": [
                    {"outline": "way/e", "name": "东", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[1060/U, 260/U], [1180/U, 260/U], [1180/U, 760/U], [1060/U, 760/U]]},
                    {"outline": "way/w", "name": "西", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[540/U, 260/U], [660/U, 260/U], [660/U, 760/U], [540/U, 760/U]]},
                    {"outline": "way/n", "name": "北", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[660/U, 700/U], [1060/U, 700/U], [1060/U, 760/U], [660/U, 760/U]]},
                    {"outline": "way/s", "name": "南", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[660/U, 260/U], [1060/U, 260/U], [1060/U, 320/U], [660/U, 320/U]]},
                ],
                "scenery": [],
                "fixtures": [
                    {"id": "F_boulder", "what": "方程石", "at": [770/U, 510/U], "size_m": [1.0, 2.8, 3.0]},
                ],
                "ground": [{"id": "G1", "surface": "paved", "elev_m": 0.0,
                            "polys": [[[14, 6], [30, 6], [30, 20], [14, 20]]]}],
            }}],
        }
        design_p = vdesign.Design(spec_p, [])
        reg_p = scenery.registry(design_p)
        tris_p = scenery.Tris(md, reg_p)
        idx_p = scenery.Index(tris_p)
        occl_p = np.flatnonzero(tris_p.hitmask)
        dec_p = {
            "scene_outdoor_min_samples": 1, "scene_outdoor_sample_area_m2": 2500,
            "scene_extent_min_m": 150, "scene_near_band_min_h_m": 3.0,
            "scene_vertical_reach_m": 150, "scene_sector_cover_min": 0.6, "scene_sector_gap_max_deg": 10.0,
        }
        n2_fails = []
        class _N2Rep:
            notes = []
            def add(self, cid, msg, *a, **kw):
                if kw.get("severity", "FAIL") == "FAIL":
                    n2_fails.append((cid, msg))
            def object_checked(self, *a, **kw): pass
        scenery._n1_n2(SimpleNamespace(level=1, spec=spec_p, dec=lambda k: dec_p.get(k)), _N2Rep(),
                       tris_p, idx_p, occl_p, reg_p, [], [np.array([866.0, 512.0, 64.0], float)], 100.0, dec_p, design_p)
        _expect(bad, "KIT-U25 真实 BSP：N2 经 3°/6° 微仰角命中树冠高度及越过低矮 fixture 底座看到后方楼墙，全过",
                not n2_fails, n2_fails)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u26_g5_defers_g7_skybox() -> int:
    """KIT-U26: N2 defers unbuilt registered `place=skybox`/`tier=sky` directions ONLY during G5/G6
    (noting pending G7 verification), while still blocking unregistered void at G5 and strictly
    requiring real compiled 3D skybox geometry at G7/G9."""
    import scenery
    import selftest
    import vdesign
    import vmap
    import vsamples
    from types import SimpleNamespace
    import numpy as np

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U26：本机无 vbsp，跳过真实 BSP 测例")
        return 0
    bad = [0]
    U = scenery.U
    tmp, proj = selftest.fresh()
    try:
        selftest.chain(proj)
        def add_three_walls(m):
            # Three main-world walls (west/north/south) enclosing courtyard (866u, 512u),
            # leaving EAST open toward a G7-registered `place=skybox` building not yet built in G5.
            m.box((540, 260, 0), (660, 760, 240), mat="brick/brick_ext_07")      # west
            m.box((660, 700, 0), (1060, 760, 240), mat="brick/brick_ext_07")     # north
            m.box((660, 260, 0), (1060, 320, 240), mat="brick/brick_ext_07")     # south
        bsp = vsamples.build(proj, "u26_sky_defer", add_three_walls, Path(g) / "bin" / "vbsp.exe", Path(g))
        md = vmap.MapData(bsp)
        spec = {
            "level": 1,
            "layout": {"origin_m": [0.0, 0.0]},
            "structures": [],
            "areas": [{"id": "a1", "data": {
                "elev_m": 0.0,
                "area": [[17, 9], [26, 9], [26, 17], [17, 17]],
                "route": {"main": [[18, 13], [25, 13]]},
                "structures": [
                    {"outline": "way/w", "name": "西", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[540/U, 260/U], [660/U, 260/U], [660/U, 760/U], [540/U, 760/U]]},
                    {"outline": "way/n", "name": "北", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[660/U, 700/U], [1060/U, 700/U], [1060/U, 760/U], [660/U, 760/U]]},
                    {"outline": "way/s", "name": "南", "grade": "外立面", "height_m": 6.1,
                     "footprint_m": [[660/U, 260/U], [1060/U, 260/U], [1060/U, 320/U], [660/U, 320/U]]},
                ],
                "scenery": [
                    {"id": "sky_east_g7", "what": "东侧 G7 天空盒远景", "type": "building_row",
                     "tier": "sky", "place": "skybox",
                     "poly": [[80, -200], [110, -200], [110, 200], [80, 200]], "size_m": [30, 400, 30]},
                ],
                "ground": [{"id": "G1", "surface": "paved", "elev_m": 0.0,
                            "polys": [[[14, 6], [30, 6], [30, 20], [14, 20]]]}],
            }}],
        }
        design = vdesign.Design(spec, [])
        reg = scenery.registry(design)
        tris = scenery.Tris(md, reg)
        idx = scenery.Index(tris)
        occl = np.flatnonzero(tris.hitmask)
        dec = {
            "scene_outdoor_min_samples": 1, "scene_outdoor_sample_area_m2": 2500,
            "scene_extent_min_m": 150, "scene_near_band_min_h_m": 3.0,
            "scene_vertical_reach_m": 150, "scene_sector_cover_min": 0.6, "scene_sector_gap_max_deg": 10.0,
        }
        def _run_step(step_str, design_obj, reg_obj):
            fails, notes = [], []
            class _R:
                def __init__(self): self.notes = notes
                def add(self, cid, msg, *a, **kw):
                    if kw.get("severity", "FAIL") == "FAIL":
                        fails.append((cid, msg))
                def object_checked(self, *a, **kw): pass
            scenery._n1_n2(SimpleNamespace(level=1, step=step_str, spec=spec, dec=lambda k: dec.get(k)), _R(),
                           tris, idx, occl, reg_obj, [], [np.array([866.0, 512.0, 64.0], float)], 100.0, dec, design_obj)
            return fails, notes

        f_g5, n_g5 = _run_step("G5", design, reg)
        _expect(bad, "KIT-U26 真实 BSP：--step G5 对已登记 G7 skybox 方位暂放行并记录待 G7 天空盒复验",
                not f_g5 and any("待 G7 天空盒复验" in s and "sky_east_g7" in s for s in n_g5), (f_g5, n_g5))

        f_g7, _ = _run_step("G7", design, reg)
        _expect(bad, "KIT-U26 真实 BSP 防放水：--step G7 立即关闭暂放、对未实建 3D 天空盒硬报 N2 虚空",
                any("天空盒/虚空" in m for _, m in f_g7), f_g7)

        # Unregistered void still fails even at G5
        spec_no_sb = json.loads(json.dumps(spec))
        spec_no_sb["areas"][0]["data"]["scenery"] = []
        design_no = vdesign.Design(spec_no_sb, [])
        reg_no = scenery.registry(design_no)
        f_g5_unreg, _ = _run_step("G5", design_no, reg_no)
        _expect(bad, "KIT-U26 真实 BSP 防放水：未登记 skybox 的真实虚空在 --step G5 照常硬报 N2",
                any("天空盒/虚空" in m for _, m in f_g5_unreg), f_g5_unreg)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u27_n1_n2_full_list_and_brief_denoise() -> int:
    """KIT-U27: N1/N2 list all failing viewpoints (capped at 30) with azimuth extra instead of only bad[0];
    `kit brief` folds `已修复` items, prioritizes `待处理`->`已答复`->`已驳回`, and prints current-step fail summary."""
    import ops
    import scenery
    import selftest
    import vdesign
    import vmap
    import vsamples
    from types import SimpleNamespace
    import numpy as np

    bad = [0]
    U = scenery.U

    # 1) kit brief denoising & current-step failure summary
    tmp = Path(tempfile.mkdtemp(prefix="kit_u27_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (tmp / "design" / "detail" / "L02").mkdir(parents=True, exist_ok=True)
        (tmp / "work" / "L02").mkdir(parents=True, exist_ok=True)
        (tmp / "logs").mkdir(parents=True, exist_ok=True)
        (tmp / "work" / "L02" / "step-state.json").write_text(
            json.dumps({"level": "L02", "current_step": "G5", "steps": {"G3": {"status": "passed"}, "G4": {"status": "passed"}, "G5": {"status": "active"}}}),
            encoding="utf-8",
        )
        (tmp / "work" / "L02" / "verify.json").write_text(
            json.dumps({
                "checks": [
                    {"id": "R3", "group": "looks", "state": "fail"},
                    {"id": "N2", "group": "scenery_view", "state": "fail"},
                    {"id": "R4", "group": "dressing", "state": "fail"},
                ],
                "findings": [
                    {"check": "R3", "severity": "FAIL", "what": "a"},
                    {"check": "R3", "severity": "FAIL", "what": "b"},
                    {"check": "N2", "severity": "FAIL", "what": "c"},
                ],
            }),
            encoding="utf-8",
        )
        items = [{"id": f"OLD-FIX-{i:02d}", "to": "L02 生成", "status": "已修复", "problem": "旧已修复"} for i in range(20)]
        items.append({"id": "ACT-REPLY", "to": "L02 生成", "status": "已答复", "problem": "已答复项"})
        items.append({"id": "ACT-TODO", "to": "L02 生成", "status": "待处理", "problem": "当前待办项"})
        (tmp / "issues.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.brief("build", level=2, project=tmp)
        out = buf.getvalue()
        _expect(bad, "KIT-U27：kit brief 折叠 20 条已修复、优先显示待处理再显示已答复，且输出当前步 G5 失败摘要",
                "OLD-FIX-00" not in out
                and "另已修复待关闭 20 条" in out
                and "ACT-TODO" in out and "ACT-REPLY" in out
                and out.index("ACT-TODO") < out.index("ACT-REPLY")
                and "当前步（G5）失败摘要：R3(2)、N2(1)" in out, out)
        # Verify _open_issues_for keeps original semantics for kit health
        _expect(bad, "KIT-U27：_open_issues_for 仍保留原有口径不影响 kit health",
                len(ops._open_issues_for(tmp, "L02", "build")) == 22)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 2) N1/N2 full-list reporting on real BSP with multiple failing sample points
    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U27：本机无 vbsp，跳过真实 BSP 测例")
        return bad[0]
    tmp2, proj2 = selftest.fresh()
    try:
        selftest.chain(proj2)
        def add_stray(m):
            # An unregistered wall visible from multiple sample points + open east sky visible from multiple points
            m.box((660, 400, 0), (680, 620, 200), mat="concrete/wall_ext_01")
        bsp2 = vsamples.build(proj2, "u27_list", add_stray, Path(g) / "bin" / "vbsp.exe", Path(g))
        md2 = vmap.MapData(bsp2)
        spec2 = {
            "level": 1, "layout": {"origin_m": [0.0, 0.0]}, "structures": [],
            "areas": [{"id": "a1", "data": {
                "elev_m": 0.0, "area": [[15, 8], [30, 8], [30, 18], [15, 18]],
                "route": {"main": [[18, 13], [28, 13]]}, "structures": [], "scenery": [],
                "ground": [{"id": "G1", "surface": "paved", "elev_m": 0.0,
                            "polys": [[[14, 6], [30, 6], [30, 20], [14, 20]]]}],
            }}],
        }
        design2 = vdesign.Design(spec2, [])
        reg2 = scenery.registry(design2)
        tris2 = scenery.Tris(md2, reg2)
        idx2 = scenery.Index(tris2)
        occl2 = np.flatnonzero(tris2.hitmask)
        dec2 = {
            "scene_outdoor_min_samples": 1, "scene_outdoor_sample_area_m2": 2500,
            "scene_extent_min_m": 150, "scene_near_band_min_h_m": 3.0,
            "scene_vertical_reach_m": 150, "scene_sector_cover_min": 0.6, "scene_sector_gap_max_deg": 10.0,
        }
        fails = []
        class _Rep:
            notes = []
            def add(self, cid, msg, *a, **kw):
                if kw.get("severity", "FAIL") == "FAIL":
                    fails.append((cid, msg, kw.get("extra")))
            def object_checked(self, *a, **kw): pass
        pts_two = [np.array([760.0, 480.0, 64.0], float), np.array([800.0, 520.0, 64.0], float)]
        scenery._n1_n2(SimpleNamespace(level=1, step="G5", spec=spec2, dec=lambda k: dec2.get(k)), _Rep(),
                       tris2, idx2, occl2, reg2, [], pts_two, 100.0, dec2, design2)
        n1_rows = [f for f in fails if f[0] == "N1"]
        n2_void_rows = [f for f in fails if f[0] == "N2" and "天空盒/虚空" in f[1]]
        _expect(bad, "KIT-U27 真实 BSP：N1 与 N2 虚空均一次列出全部失败视点并附方位 extra（不再只报 bad[0]）",
                len(n1_rows) == 2 and len(n2_void_rows) == 2
                and all(isinstance(r[2], dict) and "at_deg" in r[2] and "degs" in r[2] for r in n1_rows + n2_void_rows),
                (len(n1_rows), len(n2_void_rows), n1_rows[:1], n2_void_rows[:1]))
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)
    return bad[0]


def test_u28_r3_image_dedup_reuse_and_deferred_g9() -> int:
    """KIT-U28:
    1) Per-entry image_sha256/review_pair_sha256 deduplicates failed_rounds (unchanged image does not burn rounds);
    2) `images_substantially_same` detects byte-identical and <0.5% / <2 mean-abs near-identical PNGs while
       rejecting real visual changes;
    3) `check_ident_table` reuses previous PASSED entry when freshly rendered current image is unchanged,
       NEVER reuses previous FAILED entry, keeps 3-round `stopped` as FAIL, and supports owner-approved
       `deferred_to_g9` (unblocks G5/G6/G7 with note, still flags uncovered at G9 & blocks G9 approve)."""
    import ident
    import project
    import verify
    import numpy as np
    from PIL import Image
    from types import SimpleNamespace

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u28_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (tmp / "sources").mkdir(parents=True, exist_ok=True)
        (tmp / "sources" / "index.json").write_text(json.dumps([]), encoding="utf-8")
        (tmp / "design").mkdir(parents=True, exist_ok=True)
        (tmp / "design" / "REVIEW-LOG.md").write_text("# 评审与拍板记录\n- [拍板] k_defer 授权 deferred_to_g9：负责人同意带入 G9 终验\n", encoding="utf-8")
        ld = tmp / "design" / "detail" / "L01"
        wd = tmp / "work" / "L01"
        img_dir = wd / "ident-review"
        ld.mkdir(parents=True, exist_ok=True)
        img_dir.mkdir(parents=True, exist_ok=True)
        bsp_fake = tmp / "build" / "L01" / "m.bsp"
        bsp_fake.parent.mkdir(parents=True, exist_ok=True)
        bsp_fake.write_bytes(b"fakebsp")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        # 1) Image similarity helper
        arr = np.full((64, 64, 3), 120, dtype=np.uint8)
        p_base = img_dir / "base.png"
        p_same = img_dir / "same.png"
        p_tiny = img_dir / "tiny.png"
        p_diff = img_dir / "diff.png"
        Image.fromarray(arr).save(p_base)
        Image.fromarray(arr).save(p_same)
        arr_tiny = arr.copy()
        arr_tiny[0, 0] = [140, 140, 140]  # 1/4096 = 0.024% < 0.5%
        Image.fromarray(arr_tiny).save(p_tiny)
        arr_diff = arr.copy()
        arr_diff[:32, :] = 200
        Image.fromarray(arr_diff).save(p_diff)
        _expect(bad, "KIT-U28：images_substantially_same 识别字节相同与微小噪点图，并拒绝实质变化图",
                ident.images_substantially_same(p_base, p_same)[0]
                and ident.images_substantially_same(p_base, p_tiny)[0]
                and not ident.images_substantially_same(p_base, p_diff)[0])

        # 2) failed_rounds deduplicates by review_pair_sha256 / image_sha256
        dup_rows = [
            {"id": "k1", "visual_sha": "v1", "review_pair_sha256": "imgA", "result": {"颜色": "不一样：偏灰"}},
            {"id": "k1", "visual_sha": "v2", "review_pair_sha256": "imgA", "result": {"颜色": "不一样：偏灰"}},
            {"id": "k1", "visual_sha": "v3", "review_pair_sha256": "imgB", "result": {"颜色": "不一样：偏暗"}},
        ]
        _expect(bad, "KIT-U28：failed_rounds 按单项图指纹去重（2 张重复图 + 1 张新图计 2 轮而非 3 轮假熔断）",
                len(ident.failed_rounds(dup_rows, "k1", ["颜色"])) == 2)

        # 3) check_ident_table: reuse passed unchanged image, block failed unchanged image,
        #    and verify deferred_to_g9 unblocks G5 while staying uncovered at G9
        sha_base = ident.file_sha256(p_base)
        summary = {
            "sha": "s1",
            "entries": [
                {"key": "k_pass", "what": "已通过项", "compare": ["颜色"], "refs": []},
                {"key": "k_fail", "what": "上轮失败项", "compare": ["颜色"], "refs": []},
                {"key": "k_stop", "what": "三轮熔断项", "compare": ["颜色"], "refs": []},
                {"key": "k_defer", "what": "带入G9项", "compare": ["颜色"], "refs": []},
            ],
        }
        (ld / "ident.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
        reviews = [
            {"id": "k_pass", "visual_sha": "old_vis", "image": "work/L01/ident-review/base.png",
             "image_sha256": sha_base, "compare": ["颜色"], "result": {"颜色": "一样"}},
            {"id": "k_fail", "visual_sha": "old_vis", "image": "work/L01/ident-review/base.png",
             "image_sha256": sha_base, "compare": ["颜色"], "result": {"颜色": "不一样：偏暗"}},
            {"id": "k_stop", "visual_sha": "v1", "image_sha256": "s_a", "compare": ["颜色"], "result": {"颜色": "不一样：1"}},
            {"id": "k_stop", "visual_sha": "v2", "image_sha256": "s_b", "compare": ["颜色"], "result": {"颜色": "不一样：2"}},
            {"id": "k_stop", "visual_sha": "CUR_VIS", "image_sha256": "s_c", "compare": ["颜色"], "result": {"颜色": "不一样：3"}},
            {"id": "k_defer", "visual_sha": "v1", "image_sha256": "d_a", "compare": ["颜色"], "result": {"颜色": "不一样：1"}},
            {"id": "k_defer", "visual_sha": "v2", "image_sha256": "d_b", "compare": ["颜色"], "result": {"颜色": "不一样：2"}},
            {"id": "k_defer", "visual_sha": "v3", "image_sha256": "d_c", "compare": ["颜色"], "result": {"颜色": "不一样：3"}},
        ]
        (wd / "ident-review.json").write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
        done_rows = [
            {"id": "k_pass", "done": True, "image": "work/L01/ident-review/same.png", "image_visual_sha": "CUR_VIS", "made_with": [{"material": "m1"}]},
            {"id": "k_fail", "done": True, "image": "work/L01/ident-review/same.png", "image_visual_sha": "CUR_VIS", "made_with": [{"material": "m2"}]},
            {"id": "k_stop", "done": True, "made_with": [{"material": "m3"}]},
            {"id": "k_defer", "done": "deferred_to_g9", "reason": "远景窗框比例留 G9 终验看实图", "approval": "负责人 2026-12-23：同意带入 G9 终验"},
        ]
        (wd / "ident.done.json").write_text(json.dumps(done_rows, ensure_ascii=False), encoding="utf-8")

        def _run_ident_check(step_str: str):
            findings, uncov, notes = [], [], []
            class _Rep:
                def __init__(self): self.notes = notes
                def object_checked(self, *a, **kw): pass
                def add(self, cid, what, why, fix, **kw):
                    findings.append((cid, kw.get("key"), what, fix))
                def uncovered(self, cid, key, why):
                    uncov.append((cid, key, why))
            ctx = SimpleNamespace(level=1, step=step_str, bsp_p=bsp_fake, bsp_path=bsp_fake, md=None, rep=_Rep())
            # Patch file_hash via a custom bsp_path whose sha equals CUR_VIS? Easier: pass md stub? Let's write matching bsp hash!
            return ctx, findings, uncov, notes

        # Use real file_hash of bsp_fake so map_hash matches `CUR_VIS`
        from checkcontract import file_hash
        cur_h = file_hash(bsp_fake)
        reviews[4]["visual_sha"] = cur_h
        (wd / "ident-review.json").write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
        done_rows[0]["image_visual_sha"] = cur_h
        done_rows[1]["image_visual_sha"] = cur_h
        (wd / "ident.done.json").write_text(json.dumps(done_rows, ensure_ascii=False), encoding="utf-8")

        ctx5, f5, u5, n5 = _run_ident_check("G5")
        verify.check_ident_table(ctx5, summary)
        f5_keys = {x[1] for x in f5}
        _expect(bad, "KIT-U28：G5 复用上轮已通过且未变图项 k_pass，绝不复用上轮失败项 k_fail（并提示画面无实质变化）",
                "k_pass" not in f5_keys and "k_pass" in ctx5.ident.get("reused", [])
                and "k_fail" in f5_keys
                and any(x[1] == "k_fail" and "无实质变化" in x[3] for x in f5), (f5, ctx5.ident))
        _expect(bad, "KIT-U28：3 轮不同图熔断项 k_stop 仍判 FAIL 硬停，获批 deferred_to_g9 项 k_defer 在 G5 放行并记 note",
                "k_stop" in f5_keys and any(x["id"] == "k_stop" for x in ctx5.ident["stopped"])
                and "k_defer" not in f5_keys and not any(u[1] == "k_defer" for u in u5)
                and any("带入 G9 终验" in s for s in n5), (f5_keys, u5, n5))

        ctx9, f9, u9, _ = _run_ident_check("G9")
        verify.check_ident_table(ctx9, summary)
        _expect(bad, "KIT-U28 防放水：deferred_to_g9 项到达 G9 时强制标 uncovered 并留在 ident.deferred_to_g9 拦 G9 拍板",
                any(u[1] == "k_defer" for u in u9) and any(x["id"] == "k_defer" for x in ctx9.ident["deferred_to_g9"]), (u9, ctx9.ident))
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u29_r4_per_room_incremental_reuse() -> int:
    """KIT-U29: R4 per-room incremental blind review reuse:
    1) Round 2 after a map visual_sha change rejects an unchanged FAILED room (anti-idle gate);
    2) Once the failed room's image genuinely changes, Round 2 reuses all previously PASSED unchanged rooms
       (only putting the changed/failed room + mandatory canary into handed/task.json), collects cleanly,
       and passes independent `blind.evaluate()` with full room coverage;
    3) When all rooms passed in Round 2 and Round 3 has unchanged images on a new visual_sha, Round 3
       reuses 100% of rooms (0 pending) and collects cleanly;
    4) Tampering with a reused room's entry image breaks `blind.evaluate()` (anti-cheat)."""
    import blind
    import project
    import selftest
    import stepgate
    import vdesign
    import vmap
    import vsamples
    from PIL import Image
    import numpy as np

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U29：本机无 vbsp，跳过真实 BSP 测例")
        return 0
    bad = [0]
    tmp, proj = selftest.fresh()
    old_root = os.environ.get("KIT_PROJECT")
    try:
        selftest.chain(proj)
        dec_p = proj / "standards" / "decisions.json"
        dec_d = json.loads(dec_p.read_text(encoding="utf-8"))
        dec_d["items"] = [it for it in (dec_d.get("items") or []) if it.get("id") != "text_materials"]
        dec_d["items"].append({"id": "text_materials", "value": [], "status": "暂定", "step": "G5"})
        dec_p.write_text(json.dumps(dec_d, ensure_ascii=False, indent=1), encoding="utf-8")
        loc_p = proj / "kit.local.json"
        loc_d = json.loads(loc_p.read_text(encoding="utf-8")) if loc_p.exists() else {}
        loc_d["game_dir"] = str(g)
        loc_p.write_text(json.dumps(loc_d, ensure_ascii=False, indent=1), encoding="utf-8")
        bsp = vsamples.build(proj, "u29_r4", None, Path(g) / "bin" / "vbsp.exe", Path(g))
        os.environ["KIT_PROJECT"] = str(proj)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        md = vmap.MapData(bsp)
        rd_ = proj / "design" / "detail" / "L01"
        spec_raw = json.loads((rd_ / "spec.json").read_text(encoding="utf-8"))
        for st in spec_raw.get("structures") or []:
            for it in (st.get("data") or {}).get("interiors") or []:
                for q in it.get("items") or []:
                    if isinstance(q.get("ask"), str):
                        q["ask"] = q["ask"].replace("走廊", "这处空间")
        (rd_ / "spec.json").write_text(json.dumps(spec_raw, ensure_ascii=False), encoding="utf-8")
        (rd_ / "deliverables.json").unlink(missing_ok=True)
        stepgate.record_stamp(1, "G3", True, project=proj)
        stepgate.record_stamp(1, "G4", True, project=proj)
        stepgate.record_stamp(1, "G5", True, project=proj)
        design = vdesign.Design(spec_raw, json.loads((rd_ / "elements.json").read_text(encoding="utf-8"))["elements"])
        vis1 = vmap.visual_sha(md)
        vis2 = {**vis1, "visual_sha": "2222222222222222222222222222222222222222222222222222222222222222"}
        vis3 = {**vis1, "visual_sha": "3333333333333333333333333333333333333333333333333333333333333333"}
        want = blind.poses(design)
        all_keys = sorted(want)
        fail_key = all_keys[0]
        shots_dir = proj / "work" / "L01" / "shots_u29"
        shots_dir.mkdir(parents=True, exist_ok=True)

        def _write_shots(vis_sha: str, changed_key: str | None = None) -> Path:
            rows = []
            for idx_k, k in enumerate(all_keys, 1):
                f = shots_dir / f"s{idx_k:03d}_{'mod' if k == changed_key else 'base'}.png"
                im = selftest._canary_fixture_shot()
                if k == changed_key:
                    arr = np.asarray(im.convert("RGB"), dtype=np.uint8).copy()
                    arr[:120, :160, 0] = 255 - arr[:120, :160, 0]
                    im = Image.fromarray(arr)
                im.save(f)
                rows.append({"room_key": k, "pose": want[k], "file": str(f)})
            sp = shots_dir / f"shots_{vis_sha[:8]}.json"
            sp.write_text(json.dumps({"visual_sha": vis_sha, "shots": rows}, ensure_ascii=False), encoding="utf-8")
            return sp

        def _answer_round(rnd_name: str, fail_room: str | None = None):
            rdir = proj / "work" / "L01" / "blind" / rnd_name
            pl = json.loads((rdir / "plan.json").read_text(encoding="utf-8"))
            reused_map = pl.get("reused_rooms") or {}
            lay = blind.layout(design, pl["seed"], schema=pl["schema"],
                               image_for=lambda g: (rdir / reused_map[g["key"]]["entry_png"]) if g["key"] in reused_map else (rdir / "handed/img" / g["image"]))
            proj_d = blind.review_projection(design)
            groups = []
            for g in lay["groups"]:
                if g["key"] in reused_map:
                    continue
                if g["key"] is None:
                    items = [{"id": q["id"], "result": q["correct"], "note": "canary"} for q in g["questions"]]
                    groups.append({"group": g["group"], "identified_as": "", "basis": "see", "items": items})
                    continue
                acc = proj_d[g["key"]]["accept"]
                if g["key"] == fail_room:
                    items = [{"id": q["id"], "result": "diff", "note": "差"} for q in g["questions"]]
                    groups.append({"group": g["group"], "identified_as": "完全不对的屋子", "basis": "see", "items": items})
                else:
                    items = [{"id": q["id"], "result": "same", "note": ""} for q in g["questions"]]
                    groups.append({"group": g["group"], "identified_as": acc[0], "basis": "see", "items": items})
            (rdir / "handed" / "answers.json").write_text(json.dumps({"round": rnd_name, "groups": groups}, ensure_ascii=False), encoding="utf-8")

        # Round 1: all rooms judged, 1 room (`fail_key`) fails, rest pass
        sp1 = _write_shots(vis1["visual_sha"])
        blind.plan(1, sp1, "r1", design, md, vis1)
        _answer_round("r1", fail_room=fail_key)
        blind.collect(1, "r1", design, md, vis1)

        # Round 2a (anti-idle): fail_key image unchanged -> plan MUST reject
        sp2_same = _write_shots(vis2["visual_sha"], changed_key=None)
        try:
            blind.plan(1, sp2_same, "r2_idle", design, md, vis2)
            blocked_idle = False
        except Exception as e:
            blocked_idle = "未通过的房间进门图无实质变化" in str(e) and fail_key in str(e)
        _expect(bad, "KIT-U29：上轮失败房间进门图未实质变化时 blind plan 硬拦防空转", blocked_idle)

        # Round 2b: fail_key image genuinely changed -> other passed rooms reused, task.json has only fail_key + canary
        sp2_fix = _write_shots(vis2["visual_sha"], changed_key=fail_key)
        blind.plan(1, sp2_fix, "r2", design, md, vis2)
        r2_dir = proj / "work" / "L01" / "blind" / "r2"
        r2_pl = json.loads((r2_dir / "plan.json").read_text(encoding="utf-8"))
        r2_task = json.loads((r2_dir / "handed" / "task.json").read_text(encoding="utf-8"))
        _expect(bad, "KIT-U29：仅重修 1 间失败房时，其余已过房间自动复用且当轮 handed 必留 canary（共 2 组）",
                len(r2_pl.get("reused_rooms", {})) == len(all_keys) - 1
                and fail_key not in r2_pl.get("reused_rooms", {})
                and len(r2_task["groups"]) == 2, (len(r2_pl.get("reused_rooms", {})), len(r2_task["groups"])))
        _answer_round("r2", fail_room=None)
        blind.collect(1, "r2", design, md, vis2)
        ev2 = blind.evaluate(1, "r2", design, vis2, md)
        _expect(bad, "KIT-U29：r2 增量收卷后 evaluate 独立重算全房间通过且保留复用列表",
                not ev2["problems"] and not ev2["stale"]
                and len(ev2["rooms"]) == len(all_keys)
                and all(blind.room_ok(r) for r in ev2["rooms"].values()), ev2)

        # Round 3: all rooms passed in r2 and unchanged on new visual_sha -> 100% reused, 0 pending, auto answers.json
        sp3 = _write_shots(vis3["visual_sha"], changed_key=fail_key)
        blind.plan(1, sp3, "r3", design, md, vis3)
        blind.collect(1, "r3", design, md, vis3)
        ev3 = blind.evaluate(1, "r3", design, vis3, md)
        _expect(bad, "KIT-U29：全房间已过且图未变时 r3 100% 复用（0 间待审）并独立核验通过",
                not ev3["problems"] and len(ev3.get("reused_rooms", [])) == len(all_keys)
                and all(blind.room_ok(r) for r in ev3["rooms"].values()), ev3)

        # Anti-cheat: tamper with a reused entry image in r2 -> evaluate MUST reject
        rk0 = sorted(r2_pl["reused_rooms"])[0]
        tamper_p = r2_dir / r2_pl["reused_rooms"][rk0]["entry_png"]
        tamper_p.write_bytes(tamper_p.read_bytes() + b"\x00")
        ev2_bad = blind.evaluate(1, "r2", design, vis2, md)
        _expect(bad, "KIT-U29 防放水：篡改 reused 进门图文件时 evaluate 立即拦截",
                any("出题后被改过" in m for m in ev2_bad["problems"]), ev2_bad["problems"])

        fv_list = [
            {"room_key": fail_key, "item": "win", "pose": want[fail_key], "bounds": [0, 0, 1, 1], "pixels_sha256": "abc"},
            {"room_key": "other/room", "item": "door", "pose": want[fail_key], "bounds": [0, 0, 1, 1], "pixels_sha256": "def"},
        ]
        fv_hit = blind._room_feature_views(fv_list, fail_key)
        _expect(bad, "KIT-U29：_room_feature_views 正确按 room_key 解析 _feature_records 的 list[dict] 补图记录",
                len(fv_hit) == 1 and fv_hit[0]["pixels_sha256"] == "abc", fv_hit)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u30_full_dump_batch_rules_and_brief_latest() -> int:
    """KIT-U30:
    1) G5-look.md and G6-dressing.md include the cautious-compile / batch-fix rule;
    2) Q1 whitebox (>12 materials), M2 stretch (>30 materials), and N2 _bands (>10 viewpoints) emit
       full untruncated findings with location data;
    3) `kit brief` orders active items newest-first within status priority and prints core step FAIL lines."""
    import ops
    import project
    import scenery
    import verify
    from shapely.geometry import LineString
    from types import SimpleNamespace
    import numpy as np

    bad = [0]
    g5_txt = (project.KIT / "references" / "steps" / "G5-look.md").read_text(encoding="utf-8")
    g6_txt = (project.KIT / "references" / "steps" / "G6-dressing.md").read_text(encoding="utf-8")
    _expect(bad, "KIT-U30：G5-look.md 与 G6-dressing.md 均补齐谨慎编译/攒批修闭规则",
            "谨慎编译、攒批修闭" in g5_txt and "build/tmp/" in g5_txt
            and "谨慎编译、攒批修闭" in g6_txt and "build/tmp/" in g6_txt)

    class _Rep:
        def __init__(self):
            self.findings, self.notes = [], []
        def ran(self, *a, **kw): pass
        def inapplicable(self, *a, **kw): pass
        def add(self, cid, what, why, fix, **kw):
            self.findings.append((cid, what, kw.get("extra")))

    rep_q1 = _Rep()
    fake_faces = [
        (None, np.array([[i * 10.0, 0.0, 0.0], [i * 10.0 + 1.0, 0.0, 0.0], [i * 10.0, 1.0, 0.0]]),
         np.array([0.0, 0.0, 1.0]), SimpleNamespace(mat=f"dev/wb_{i:02d}"))
        for i in range(18)
    ]
    md_q1 = SimpleNamespace(faces=lambda: fake_faces)
    verify.check_looks(SimpleNamespace(rep=rep_q1, dec=lambda k: ["dev/*"]), md_q1, None)
    _expect(bad, "KIT-U30：Q1 白盒超 12 种材质时全量写入 18 条并附 sample_points（不截断）",
            len(rep_q1.findings) == 18 and all("sample_points" in (r[2] or {}) for r in rep_q1.findings), len(rep_q1.findings))

    rep_m2 = _Rep()
    m2_faces = [
        SimpleNamespace(
            texinfo=SimpleNamespace(mat=f"wall/st_{i:02d}", s_off=SimpleNamespace(x=2.0, y=0.0, z=0.0),
                                    t_off=SimpleNamespace(x=0.5, y=0.0, z=0.0), tex_size=(256, 256)),
            edges=[SimpleNamespace(a=SimpleNamespace(x=float(i), y=0.0, z=0.0))],
        )
        for i in range(36)
    ]
    md_m2 = SimpleNamespace(bsp=SimpleNamespace(props=[], faces=m2_faces), ents=[], content=SimpleNamespace(pak=set()))
    verify.check_models(SimpleNamespace(rep=rep_m2, dec=lambda k: 0.25 if k == "texture_stretch_max" else {}), md_m2, None)
    _expect(bad, "KIT-U30：M2 贴图拉伸超 30 种材质时全量写入 36 条并附超标面数与坐标（不截断）",
            len(rep_m2.findings) == 36 and all((r[2] or {}).get("faces") == 1 for r in rep_m2.findings), len(rep_m2.findings))

    rep_b = _Rep()
    dec_b = {"scene_depth_bands_m": [25], "scene_segment_min_deg": 3, "scene_near_band_min_deg": 10, "scene_near_band_min_h_m": 3.0}
    pts_15 = [np.array([i * 100.0, 0.0, 64.0]) for i in range(15)]
    scenery._bands(SimpleNamespace(level=1, spec={}, dec=lambda k: dec_b[k]), rep_b, [], pts_15, [], LineString([(0, 0), (10, 0)]), dec_b)
    _expect(bad, "KIT-U30：N2 _bands 超 10 个视点时全量写入 15 条（不再截断为 10）",
            len(rep_b.findings) == 15, len(rep_b.findings))

    tmp = Path(tempfile.mkdtemp(prefix="kit_u30_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True, exist_ok=True)
        (tmp / "work" / "L01").mkdir(parents=True, exist_ok=True)
        (tmp / "logs").mkdir(parents=True, exist_ok=True)
        (tmp / "work" / "L01" / "step-state.json").write_text(
            json.dumps({"level": "L01", "current_step": "G5", "steps": {"G3": {"status": "passed"}, "G4": {"status": "passed"}, "G5": {"status": "active"}}}),
            encoding="utf-8",
        )
        (tmp / "work" / "L01" / "verify.json").write_text(
            json.dumps({
                "checks": [{"id": "N2", "group": "scenery_view", "state": "fail"}],
                "findings": [{"check": "N2", "severity": "FAIL", "title": "视点(-33,-88)缺口18度"}],
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        (tmp / "issues.json").write_text(json.dumps([
            {"id": "L01-OLD", "to": "L01 生成", "status": "待处理", "created_at": "2026-12-20", "problem": "旧待办"},
            {"id": "L01-NEW", "to": "L01 生成", "status": "待处理", "created_at": "2026-12-23", "problem": "新待办"},
        ], ensure_ascii=False), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.brief("build", level=1, project=tmp)
        out = buf.getvalue()
        _expect(bad, "KIT-U30：kit brief 同状态内按最新优先排序，并打印当前步核心 FAIL 条目",
                "L01-NEW" in out and "L01-OLD" in out and out.index("L01-NEW") < out.index("L01-OLD")
                and "[N2] 视点(-33,-88)缺口18度" in out, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u31_hardening_dual_feature_snapshot_and_auth() -> int:
    """KIT-U31:
    1) Dual-feature render-side comparison tolerates AA micro-jitter (<=5/255) yet catches small 16x16 local sign edits
       (even on side-by-side images where the left reference half never changes);
    2) R3 pose-lock requires `reframe_reason`, in-place overwrite without archive is flagged, `dropped`/`deferred_to_g9`
       must cross-check `design/REVIEW-LOG.md`, and `deferred_to_g9` requires >=3 failed rounds;
    3) `stepgate.record_stamp` at G9 forces failed when `coverage_complete=False`;
    4) R4 `plan.json` frozen projection snapshot prevents 1 edited room from invalidating all other rooms' reuse."""
    import blind
    import ident
    import project
    import selftest
    import stepgate
    import vdesign
    import verify
    import vmap
    import vsamples
    from PIL import Image
    from types import SimpleNamespace
    import numpy as np

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u31_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (tmp / "sources").mkdir(parents=True, exist_ok=True)
        (tmp / "sources" / "index.json").write_text(json.dumps([]), encoding="utf-8")
        (tmp / "design").mkdir(parents=True, exist_ok=True)
        (tmp / "design" / "REVIEW-LOG.md").write_text("# 评审与拍板记录\n- [拍板] k_auth 授权 deferred_to_g9\n", encoding="utf-8")
        img_d = tmp / "work" / "L01" / "ident-review"
        img_d.mkdir(parents=True, exist_ok=True)
        bsp_fake = tmp / "build" / "L01" / "m.bsp"
        bsp_fake.parent.mkdir(parents=True, exist_ok=True)
        bsp_fake.write_bytes(b"u31bsp")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        base = np.full((256, 512, 3), 100, dtype=np.uint8)
        jitter = base.copy()
        jitter[:, 256:] = 104
        small_sign = base.copy()
        small_sign[64:80, 320:336] = 180
        p_base, p_jit, p_sign = img_d / "b.png", img_d / "j.png", img_d / "s.png"
        Image.fromarray(base).save(p_base)
        Image.fromarray(jitter).save(p_jit)
        Image.fromarray(small_sign).save(p_sign)
        same_j, _, _ = ident.images_substantially_same(p_base, p_jit, side_by_side=True)
        same_s, _, blk_s = ident.images_substantially_same(p_base, p_sign, side_by_side=True)
        _expect(bad, "KIT-U31：双特征图比对容忍全图 <=5 灰阶 AA 微抖，且能识别 16×16 局部小招牌真修改",
                same_j and (not same_s) and blk_s > 12.0, (same_j, same_s, blk_s))

        from checkcontract import file_hash
        cur_h = file_hash(bsp_fake)
        summary = {"sha": "s1", "entries": [
            {"key": "k_pose", "what": "机位锁", "compare": ["颜色"], "refs": []},
            {"key": "k_no_rlog", "what": "无留痕放弃", "compare": ["颜色"], "refs": []},
            {"key": "k_early", "what": "未满三轮带入", "compare": ["颜色"], "refs": []},
            {"key": "k_auth", "what": "合规带入", "compare": ["颜色"], "refs": []},
        ]}
        reviews = [
            {"id": "k_pose", "visual_sha": "old", "image_sha256": "p1", "pose": {"pos": [0, 0, 64], "yaw": 0, "pitch": 0, "fov": 90},
             "compare": ["颜色"], "result": {"颜色": "不一样：暗"}},
            {"id": "k_pose", "visual_sha": cur_h, "image_sha256": "p2", "pose": {"pos": [200, 0, 64], "yaw": 90, "pitch": 0, "fov": 90},
             "compare": ["颜色"], "result": {"颜色": "一样"}},
            {"id": "k_early", "visual_sha": "v1", "image_sha256": "e1", "compare": ["颜色"], "result": {"颜色": "不一样：1"}},
            {"id": "k_early", "visual_sha": "v2", "image_sha256": "e2", "compare": ["颜色"], "result": {"颜色": "不一样：2"}},
            {"id": "k_auth", "visual_sha": "v1", "image_sha256": "a1", "compare": ["颜色"], "result": {"颜色": "不一样：1"}},
            {"id": "k_auth", "visual_sha": "v2", "image_sha256": "a2", "compare": ["颜色"], "result": {"颜色": "不一样：2"}},
            {"id": "k_auth", "visual_sha": "v3", "image_sha256": "a3", "compare": ["颜色"], "result": {"颜色": "不一样：3"}},
        ]
        done_rows = [
            {"id": "k_pose", "done": True, "made_with": [{"material": "m1"}]},
            {"id": "k_no_rlog", "done": "dropped", "reason": "自填放弃", "approval": "假装同意"},
            {"id": "k_early", "done": "deferred_to_g9", "reason": "两轮就想推G9", "approval": "假装同意"},
            {"id": "k_auth", "done": "deferred_to_g9", "reason": "三轮后获批带入", "approval": "负责人2026-12-23选项A"},
        ]
        (tmp / "work" / "L01" / "ident-review.json").write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
        (tmp / "work" / "L01" / "ident.done.json").write_text(json.dumps(done_rows, ensure_ascii=False), encoding="utf-8")
        findings = []
        class _Rep:
            notes = []
            def object_checked(self, *a, **kw): pass
            def add(self, cid, what, why, fix, **kw): findings.append((kw.get("key"), what))
            def uncovered(self, *a, **kw): pass
        ctx = SimpleNamespace(level=1, step="G5", bsp_p=bsp_fake, bsp_path=bsp_fake, md=None, rep=_Rep())
        verify.check_ident_table(ctx, summary)
        _expect(bad, "KIT-U31：R3 拦截暗改机位、无 REVIEW-LOG 的 dropped 与未满 3 轮的 deferred_to_g9，放行合规 3 轮留痕项",
                any(k == "k_pose" and "reframe_reason" in m for k, m in findings)
                and any(k == "k_no_rlog" and "REVIEW-LOG" in m for k, m in findings)
                and any(k == "k_early" and "未满 3 轮" in m for k, m in findings)
                and not any(k == "k_auth" for k, _ in findings), findings)

        (tmp / "design" / "detail" / "L01").mkdir(parents=True, exist_ok=True)
        stepgate.record_stamp(1, "G3", True, project=tmp)
        st_g9 = stepgate.record_stamp(1, "G9", True, project=tmp, coverage_complete=False)
        _expect(bad, "KIT-U31：stepgate 在 G9 落章时 coverage_complete=False 强制记 failed",
                st_g9.get("passed") is False and st_g9.get("status") == "failed", st_g9)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        return bad[0]
    tmp2, proj2 = selftest.fresh()
    try:
        selftest.chain(proj2)
        dec_p = proj2 / "standards" / "decisions.json"
        dec_d = json.loads(dec_p.read_text(encoding="utf-8"))
        dec_d["items"] = [it for it in (dec_d.get("items") or []) if it.get("id") != "text_materials"]
        dec_d["items"].append({"id": "text_materials", "value": [], "status": "暂定", "step": "G5"})
        dec_p.write_text(json.dumps(dec_d, ensure_ascii=False, indent=1), encoding="utf-8")
        loc_p = proj2 / "kit.local.json"
        loc_d = json.loads(loc_p.read_text(encoding="utf-8")) if loc_p.exists() else {}
        loc_d["game_dir"] = str(g)
        loc_p.write_text(json.dumps(loc_d, ensure_ascii=False, indent=1), encoding="utf-8")
        bsp2 = vsamples.build(proj2, "u31_freeze", None, Path(g) / "bin" / "vbsp.exe", Path(g))
        os.environ["KIT_PROJECT"] = str(proj2)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        md2 = vmap.MapData(bsp2)
        rd2 = proj2 / "design" / "detail" / "L01"
        spec2 = json.loads((rd2 / "spec.json").read_text(encoding="utf-8"))
        for st in spec2.get("structures") or []:
            for it in (st.get("data") or {}).get("interiors") or []:
                for q in it.get("items") or []:
                    if isinstance(q.get("ask"), str):
                        q["ask"] = q["ask"].replace("走廊", "这处空间")
        (rd2 / "spec.json").write_text(json.dumps(spec2, ensure_ascii=False), encoding="utf-8")
        (rd2 / "deliverables.json").unlink(missing_ok=True)
        stepgate.record_stamp(1, "G3", True, project=proj2)
        stepgate.record_stamp(1, "G4", True, project=proj2)
        stepgate.record_stamp(1, "G5", True, project=proj2)
        els2 = json.loads((rd2 / "elements.json").read_text(encoding="utf-8"))["elements"]
        design1 = vdesign.Design(spec2, els2)
        vis1 = vmap.visual_sha(md2)
        vis2 = {**vis1, "visual_sha": "4444444444444444444444444444444444444444444444444444444444444444"}
        want2 = blind.poses(design1)
        sdir = proj2 / "work" / "L01" / "shots_u31"
        sdir.mkdir(parents=True, exist_ok=True)
        shot_rows = []
        for i_k, k in enumerate(sorted(want2), 1):
            fp = sdir / f"s{i_k:03d}.png"
            selftest._canary_fixture_shot().save(fp)
            shot_rows.append({"room_key": k, "pose": want2[k], "file": str(fp)})
        sp1 = sdir / "s1.json"
        sp1.write_text(json.dumps({"visual_sha": vis1["visual_sha"], "shots": shot_rows}), encoding="utf-8")
        blind.plan(1, sp1, "r1", design1, md2, vis1)
        r1_dir = proj2 / "work" / "L01" / "blind" / "r1"
        pl1 = json.loads((r1_dir / "plan.json").read_text(encoding="utf-8"))
        lay1 = blind.layout(design1, pl1["seed"], schema=pl1["schema"], image_for=lambda g0: r1_dir / "handed/img" / g0["image"])
        p1_proj = blind.review_projection(design1)
        g_ans = []
        for g0 in lay1["groups"]:
            if g0["key"] is None:
                g_ans.append({"group": g0["group"], "identified_as": "", "basis": "see",
                              "items": [{"id": q["id"], "result": q["correct"], "note": "c"} for q in g0["questions"]]})
            else:
                g_ans.append({"group": g0["group"], "identified_as": p1_proj[g0["key"]]["accept"][0], "basis": "see",
                              "items": [{"id": q["id"], "result": "same", "note": ""} for q in g0["questions"]]})
        (r1_dir / "handed" / "answers.json").write_text(json.dumps({"round": "r1", "groups": g_ans}, ensure_ascii=False), encoding="utf-8")
        blind.collect(1, "r1", design1, md2, vis1)

        spec2_mod = json.loads(json.dumps(spec2))
        spec2_mod["structures"][0]["data"]["interiors"][0]["accept"].append("测试新增别称")
        (rd2 / "spec.json").write_text(json.dumps(spec2_mod, ensure_ascii=False), encoding="utf-8")
        stepgate.record_stamp(1, "G3", True, project=proj2)
        stepgate.record_stamp(1, "G4", True, project=proj2)
        stepgate.record_stamp(1, "G5", True, project=proj2)
        design2 = vdesign.Design(spec2_mod, els2)
        sp2 = sdir / "s2.json"
        sp2.write_text(json.dumps({"visual_sha": vis2["visual_sha"], "shots": shot_rows}), encoding="utf-8")
        blind.plan(1, sp2, "r2", design2, md2, vis2)
        pl2 = json.loads((proj2 / "work" / "L01" / "blind" / "r2" / "plan.json").read_text(encoding="utf-8"))
        _expect(bad, "KIT-U31：改 1 间房设计 accept 后，靠冻结快照保住其余 4 间复用不雪崩",
                len(pl2.get("reused_rooms", {})) == len(want2) - 1, pl2.get("reused_rooms"))
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp2, ignore_errors=True)
    return bad[0]


def test_u32_bucket_waivers_and_r4_contract() -> int:
    """KIT-U32:
    1) R3 `failed_rounds()` buckets by `(key, entry_design_sha)` so updating design/refs resets prior failures;
    2) R4 `blind/history.json` deduplicates per-room failed pics, `blind/waivers.json` forbids waiving
       `view_ok=False` (doorway text) and cross-checks `REVIEW-LOG.md` + >=3 rounds for `deferred_to_g9`;
    3) `ops.health` & `ops.dashboard` surface R3/R4 circuit-breaker counts;
    4) `checkcontract.rule_version('R4')` covers `check_interior_review`, `blind.py`, `blind_feature.py`."""
    import blind
    import checkcontract
    import ident
    import ops
    import project

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u32_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True, exist_ok=True)
        (tmp / "design" / "REVIEW-LOG.md").write_text("# 评审\n- [拍板] room/1/a 授权 deferred_to_g9\n", encoding="utf-8")
        (tmp / "work" / "L01" / "blind").mkdir(parents=True, exist_ok=True)
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        # 1) R3 design-sha bucketing resets failure count when refs/compare change
        e_old = {"key": "k1", "what": "门厅", "compare": ["颜色"], "refs": ["S0001"]}
        e_new = {"key": "k1", "what": "门厅", "compare": ["颜色"], "refs": ["S0001", "S0099"]}
        sha_old = ident.entry_design_sha(e_old)
        rows = [
            {"id": "k1", "entry_design_sha": sha_old, "image_sha256": f"i{x}", "compare": ["颜色"], "result": {"颜色": "不一样：差"}}
            for x in range(3)
        ]
        _expect(bad, "KIT-U32：R3 按 (key, entry_design_sha) 分桶——旧设计 3 轮熔断，更新参照后自动清零重考",
                len(ident.failed_rounds(rows, "k1", ["颜色"], entry=e_old)) == 3
                and len(ident.failed_rounds(rows, "k1", ["颜色"], entry=e_new)) == 0)

        # 2) R4 history dedup & waivers.json anti-cheat (forbid view_ok=False, enforce REVIEW-LOG & >=3 rounds)
        hist = {"room/1/a": [
            {"pic_sha": "p1", "room_design_sha": "d1", "round": "r1"},
            {"pic_sha": "p1", "room_design_sha": "d1", "round": "r2"},
            {"pic_sha": "p2", "room_design_sha": "d1", "round": "r3"},
            {"pic_sha": "p3", "room_design_sha": "d1", "round": "r4"},
        ]}
        (tmp / "work" / "L01" / "blind" / "history.json").write_text(json.dumps(hist), encoding="utf-8")
        _expect(bad, "KIT-U32：R4 history 按单间去重失败画面记轮，且房间设计变更后自动清零",
                len(blind.room_failed_rounds(1, "room/1/a", "d1")) == 3
                and len(blind.room_failed_rounds(1, "room/1/a", "d_new")) == 0)
        wv = {"mode": "deferred_to_g9", "reason": "三轮不过留G9", "approval": "负责人同意"}
        ok_text, _, err_text = blind.check_waiver("room/1/a", wv, {"view_ok": False}, 3)
        ok_early, _, err_early = blind.check_waiver("room/1/a", wv, {"view_ok": True}, 2)
        ok_good, mode_good, _ = blind.check_waiver("room/1/a", wv, {"view_ok": True}, 3)
        _expect(bad, "KIT-U32：R4 waivers 严禁豁免进门读字(view_ok=False)及未满3轮，放行合规留痕项",
                (not ok_text) and ("view_ok=False" in err_text)
                and (not ok_early) and ("未满 3 轮" in err_early)
                and ok_good and mode_good == "deferred_to_g9", (err_text, err_early, ok_good))

        # 3) ops.health & ops.dashboard surface R3/R4 circuit breakers
        (tmp / "work" / "L01" / "step-state.json").write_text(
            json.dumps({"level": "L01", "current_step": "G6", "steps": {"G3": {"status": "passed"}, "G4": {"status": "passed"}, "G5": {"status": "passed"}, "G6": {"status": "active"}}}),
            encoding="utf-8",
        )
        (tmp / "work" / "L01" / "verify.json").write_text(json.dumps({
            "checks": [{"id": "R4", "group": "dressing", "state": "fail"}],
            "ident": {"stopped": [{"id": "k_r3"}]},
            "blind_summary": {"stopped": [{"id": "room/1/a"}, {"id": "room/1/b"}]},
        }), encoding="utf-8")
        orig_p = ops.active_work_processes
        try:
            ops.active_work_processes = lambda: []
            bh, bd = io.StringIO(), io.StringIO()
            with redirect_stdout(bh):
                ops.health(level=1, as_json=True, project=tmp)
            with redirect_stdout(bd):
                ops.dashboard(level=1, as_json=True, project=tmp)
            hj = json.loads(bh.getvalue())
            dj = json.loads(bd.getvalue())
            _expect(bad, "KIT-U32：ops.health 与 ops.dashboard 准确识别并展示 R3/R4 熔断计数",
                    hj["levels"][0]["state"] == "circuit_breaker"
                    and hj["levels"][0]["r3_stopped"] == 1 and hj["levels"][0]["r4_stopped"] == 2
                    and dj["levels"][0]["r3_stopped"] == 1 and dj["levels"][0]["r4_stopped"] == 2, (hj["levels"][0], dj["levels"][0]))
        finally:
            ops.active_work_processes = orig_p

        # 4) checkcontract R4 dependency coverage
        rv_r4 = checkcontract.rule_version("R4")
        deps = rv_r4.get("dependencies") or {}
        _expect(bad, "KIT-U32：checkcontract R4 规则版本纳入 check_interior_review、blind.py 与 blind_feature.py",
                "check_interior_review" in checkcontract.GROUP_FUNCTIONS["dressing"]
                and "blind.py" in deps and deps["blind.py"] is not None
                and "blind_feature.py" in deps and deps["blind_feature.py"] is not None, deps)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u33_role_rules_and_round2_advisor() -> int:
    """KIT-U33: role iron rules in sessions.md/AGENTS.md & kit brief, plus round-2 agents.main advisor reminders."""
    import io
    from contextlib import redirect_stdout
    import agents
    import blind
    import ops
    import project
    import verify

    bad = [0]
    kit_root = project.KIT

    # 1) sessions.md + agents.block() short iron laws
    blk = agents.block()
    _expect(bad, "KIT-U33：sessions.md 与 agents.block() 同步注入各角色核心短铁律",
            all(tok in blk for tok in [
                "只靠 `kit health`/`kit dashboard` 监工",
                "绝不填虚假 vista/假照片",
                "谨慎编译、攒批修闭",
                "第 2 轮视觉失败先派 `agents.main`",
                "严守已批准条目边界",
                "未经负责人单独“改 Kit”命令严禁改文件",
            ]))

    # 2) subagents.md / G5-look.md / G6-dressing.md round-2 advisor & handed/ isolation
    for rel in ("references/subagents.md", "references/steps/G5-look.md", "references/steps/G6-dressing.md"):
        txt = (kit_root / rel).read_text(encoding="utf-8")
        _expect(bad, f"KIT-U33：{rel} 包含第 2 轮 agents.main 整改单与 handed/ 隔离规则",
                ("agents.main" in txt or "第 2 轮" in txt) and "像素级整改单" in txt and "handed/" in txt)

    tmp = Path(tempfile.mkdtemp(prefix="kit_u33_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True)
        (tmp / "work" / "L01" / "blind").mkdir(parents=True)
        (tmp / "sources").mkdir(parents=True)
        (tmp / "sources" / "index.json").write_text("[]", encoding="utf-8")
        (tmp / "design" / "detail" / "L01" / "ident.json").write_text("{}", encoding="utf-8")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        # 3) ops.brief prints 3-4 role-specific iron rules at the very top for every role
        for role, expected_tok in [
            ("controller", "零放行权"),
            ("design", "唯一真源"),
            ("build", "agents.main"),
            ("revision", "严守批准边界"),
        ]:
            buf = io.StringIO()
            with redirect_stdout(buf):
                ops.brief(role, level=1, project=tmp)
            out = buf.getvalue()
            lines = out.splitlines()
            header_ok = len(lines) >= 2 and lines[0].startswith(f"# 接班包：{role}") and lines[1] == f"## 角色铁律（{role}）"
            rule_cnt = len(ops.ROLE_IRON_RULES[role])
            _expect(bad, f"KIT-U33：kit brief --role {role} 顶部高亮打印 3–4 条专属铁律",
                    header_ok and 3 <= rule_cnt <= 4 and expected_tok in out, lines[:6])

        # 4) R3 check_ident_table triggers round-2 reminder ONLY when failed_rounds == 2
        e1 = {"key": "k_r2", "what": "南门招牌", "compare": ["颜色"], "refs": ["S0001"]}
        e2 = {"key": "k_r1", "what": "东侧花坛", "compare": ["颜色"], "refs": ["S0002"]}
        bsp_dummy = tmp / "work" / "L01" / "dummy.bsp"
        bsp_dummy.write_bytes(b"bsp-u33")
        from checkcontract import file_hash
        map_sha = file_hash(bsp_dummy)
        reviews = [
            {"id": "k_r2", "visual_sha": "old_sha", "image_sha256": "img1", "compare": ["颜色"], "result": {"颜色": "不一样：偏暗"}},
            {"id": "k_r2", "visual_sha": map_sha, "image_sha256": "img2", "compare": ["颜色"], "result": {"颜色": "不一样：字小"}},
            {"id": "k_r1", "visual_sha": map_sha, "image_sha256": "img3", "compare": ["颜色"], "result": {"颜色": "不一样：偏灰"}},
        ]
        (tmp / "work" / "L01" / "ident-review.json").write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
        (tmp / "work" / "L01" / "ident.done.json").write_text("[]", encoding="utf-8")
        rep = verify.Report()
        ctx = type("CtxStub", (), {"rep": rep, "level": 1, "bsp_path": bsp_dummy, "bsp_p": bsp_dummy, "md": None, "step": "G5"})()
        verify.check_ident_table(ctx, {"entries": [e1, e2]})
        f_r2 = [f for f in rep.findings if f.get("key") == "k_r2"]
        f_r1 = [f for f in rep.findings if f.get("key") == "k_r1"]
        _expect(bad, "KIT-U33：R3 连续第 2 轮失败在修复建议与 rep.notes 打印 agents.main 提醒，第 1 轮不误报",
                bool(f_r2) and "agents.main" in str(f_r2[0].get("fix", "")) and "handed/" in str(f_r2[0].get("fix", ""))
                and any("R3 第 2 轮失败提醒" in n and "k_r2" in n for n in rep.notes)
                and bool(f_r1) and "第2轮失败提醒" not in str(f_r1[0].get("fix", "")), (f_r2, f_r1, rep.notes))

        # 5) R4 blind.collect prints round-2 reminder on 2nd distinct failed picture
        hist_init = {"room/1/a": [{"pic_sha": "pic_r1", "room_design_sha": "rd_a", "round": "r1", "visual_sha": "v1"}]}
        (tmp / "work" / "L01" / "blind" / "history.json").write_text(json.dumps(hist_init), encoding="utf-8")
        orig_eval = blind.evaluate
        orig_proj = blind.review_projection
        orig_rdsha = blind._room_design_sha
        try:
            blind.review_projection = lambda _d: {}
            blind._room_design_sha = lambda _p, _k: "rd_a"
            blind.evaluate = lambda *_a, **_kw: {
                "problems": [],
                "stale": [],
                "plan": {
                    "shots": {"room/1/a": {"entry_png_sha256": "pic_r2"}, "room/1/b": {"entry_png_sha256": "pic_b1"}},
                    "room_design_shas": {"room/1/a": "rd_a", "room/1/b": "rd_b"},
                },
                "rooms": {
                    "room/1/a": {"use_ok": False, "form_ok": True, "view_ok": True, "reasons": ["像不像差"]},
                    "room/1/b": {"use_ok": False, "form_ok": True, "view_ok": True, "reasons": ["空"]},
                },
            }
            cbuf = io.StringIO()
            with redirect_stdout(cbuf):
                blind.collect(1, "r2", None, None, {"visual_sha": "v2", "geom_sha": "g2"})
            cout = cbuf.getvalue()
            _expect(bad, "KIT-U33：kit blind collect 在房间累计第 2 轮不同画面失败时即时打印 agents.main 提醒",
                    "【第2轮失败提醒】" in cout and "room/1/a" in cout and "room/1/b" not in cout.split("【第2轮失败提醒】")[1]
                    and "agents.main" in cout and "handed/" in cout, cout)
        finally:
            blind.evaluate = orig_eval
            blind.review_projection = orig_proj
            blind._room_design_sha = orig_rdsha
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u34_bsp_props_entity_whitelist() -> int:
    """KIT-U34: _bsp_props_inventory explicit whitelist covers prop_door_rotating/car_alarm/health_cabinet/etc.
    while strictly excluding prop_car_glass, prop_ragdoll, prop_detail, weapon_* spawners, and brush *submodels."""
    import deliverables
    import project

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u34_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# u34\n", encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True)
        (tmp / "work" / "L01").mkdir(parents=True)
        (tmp / "work" / "models.json").write_text(json.dumps([
            {"path": "models/custom/door_double.mdl", "category": "door_win"},
            {"path": "models/custom/saferoom_door.mdl", "category": "door_win"},
            {"path": "models/custom/alarm_sedan.mdl", "category": "vehicle"},
            {"path": "models/custom/alarm_sedan_glass.mdl", "category": "vehicle"},
            {"path": "models/custom/med_cabinet.mdl", "category": "furniture"},
            {"path": "models/custom/fuel_barrel.mdl", "category": "equipment"},
            {"path": "models/custom/minigun.mdl", "category": "equipment"},
            {"path": "models/custom/break_wall.mdl", "category": "arch_prop"},
            {"path": "models/custom/ammo_stack.mdl", "category": "equipment"},
            {"path": "models/custom/corpse.mdl", "category": "furniture"},
        ], ensure_ascii=False), encoding="utf-8")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        class _ContentStub:
            def model(self, _p):
                return {"mesh": (None, [(0, 1, 2)] * 48)}

        ents = [
            # Positive whitelist classes
            {"classname": "prop_door_rotating", "model": "models/custom/door_double.mdl", "origin": "100 100 50"},
            {"classname": "prop_door_rotating_checkpoint", "model": "models/custom/saferoom_door.mdl", "origin": "110 100 50"},
            {"classname": "prop_car_alarm", "model": "models/custom/alarm_sedan.mdl", "origin": "500 500 10"},
            {"classname": "prop_health_cabinet", "model": "models/custom/med_cabinet.mdl", "origin": "120 120 60"},
            {"classname": "prop_fuel_barrel", "model": "models/custom/fuel_barrel.mdl", "origin": "520 500 10"},
            {"classname": "prop_mounted_machine_gun", "model": "models/custom/minigun.mdl", "origin": "530 500 20"},
            {"classname": "prop_minigun_l4d1", "model": "models/custom/minigun.mdl", "origin": "540 500 20"},
            {"classname": "prop_wall_breakable", "model": "models/custom/break_wall.mdl", "origin": "550 500 20"},
            # Negative / anti-cheat excluded classes & non-.mdl
            {"classname": "prop_car_glass", "model": "models/custom/alarm_sedan_glass.mdl", "origin": "500 500 20"},
            {"classname": "prop_ragdoll", "model": "models/custom/corpse.mdl", "origin": "130 120 10"},
            {"classname": "prop_detail", "model": "models/custom/med_cabinet.mdl", "origin": "135 120 10"},
            {"classname": "weapon_ammo_spawn", "model": "models/custom/ammo_stack.mdl", "origin": "140 120 10"},
            {"classname": "upgrade_ammo_incendiary", "model": "models/custom/ammo_stack.mdl", "origin": "145 120 10"},
            {"classname": "item_ammo_pack", "model": "models/custom/ammo_stack.mdl", "origin": "150 120 10"},
            {"classname": "prop_dynamic", "model": "*12", "origin": "100 100 50"},
            {"classname": "prop_dynamic", "model": "sprites/glow01.spr", "origin": "100 100 50"},
        ]
        md_stub = type("MdStub", (), {"props": [], "ents": ents, "content": _ContentStub(), "visible_face_points": []})()
        inv = deliverables._bsp_props_inventory(md_stub, tmp, 1)
        models_seen = [p["model"] for p in inv]
        _expect(bad, "KIT-U34：显式白名单纳入 prop_door_rotating*/car_alarm/health_cabinet/fuel_barrel/minigun/wall_breakable 并读出真实三角面数",
                len(inv) == 8
                and "models/custom/door_double.mdl" in models_seen
                and "models/custom/saferoom_door.mdl" in models_seen
                and "models/custom/alarm_sedan.mdl" in models_seen
                and "models/custom/med_cabinet.mdl" in models_seen
                and "models/custom/fuel_barrel.mdl" in models_seen
                and "models/custom/minigun.mdl" in models_seen
                and "models/custom/break_wall.mdl" in models_seen
                and all(p.get("tris") == 48 for p in inv), inv)
        _expect(bad, "KIT-U34 防放水：排除 prop_car_glass、prop_ragdoll、prop_detail、weapon_*/upgrade_*/item_* 与 *submodel/非.mdl",
                "models/custom/alarm_sedan_glass.mdl" not in models_seen
                and "models/custom/corpse.mdl" not in models_seen
                and "models/custom/ammo_stack.mdl" not in models_seen
                and "*12" not in models_seen
                and "sprites/glow01.spr" not in models_seen, models_seen)

        # End-to-end check_bsp: room requiring door_win>=1 clears via prop_door_rotating;
        # vehicle group requiring count=2 does NOT pass with 1 prop_car_alarm + 1 prop_car_glass
        dl_doc = {
            "schema": "kit.deliverables/1",
            "level": 1,
            "items": [
                {
                    "id": "R-cold-door",
                    "step": "G6",
                    "kind": "room_dressing",
                    "place": "main",
                    "region_m": [[0.0, 0.0], [6.0, 0.0], [6.0, 6.0], [0.0, 6.0]],
                    "z_band_m": [0.0, 4.0],
                    "count": 1,
                    "done_criteria": {"must_props": [{"category": "door_win", "min": 1}]},
                },
                {
                    "id": "P-cars-2",
                    "step": "G5",
                    "kind": "prop_group",
                    "place": "main",
                    "region_m": [[10.0, 10.0], [18.0, 10.0], [18.0, 18.0], [10.0, 18.0]],
                    "z_band_m": [0.0, 4.0],
                    "count": 2,
                    "done_criteria": {"required_category": "vehicle", "forbid_single_box": True},
                },
            ],
        }
        (tmp / "design" / "detail" / "L01" / "deliverables.json").write_text(json.dumps(dl_doc, ensure_ascii=False), encoding="utf-8")
        ctx = type("CtxU34", (), {"level": 1, "spec": {"layout": {"origin_m": [0.0, 0.0]}}, "out_dir": tmp / "work" / "L01"})()
        res = deliverables.check_bsp(ctx, md_stub, None, step="G6", project=tmp)
        by_id = {e["id"]: e for e in res["entries"]}
        _expect(bad, "KIT-U34：check_bsp 让 prop_door_rotating 销账 door_win，且 prop_car_glass 不能冒充第 2 辆车",
                by_id["R-cold-door"]["status"] == "cleared" and by_id["P-cars-2"]["status"] == "missing", by_id)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u35_shallow_pose_waived_plan_and_feature_boundary() -> int:
    """KIT-U35:
    1) Shallow rooms (< 2 m depth) use adaptive entry camera depth so look·inward_normal > 0 (never 180° flipped);
    2) P-kit-blind-waived-anti-idle-20261224: valid waived rooms skip unchanged_failed via waived_rooms (never
       laundered into reused/passed, still flagged uncovered at G9), while invalid waivers stay blocked;
    3) blind_feature.cameras() allows partially-out-of-frame or occluded targets while still rejecting targets
       that are already fully visible and unobstructed in the entry shot."""
    import blind
    import blind_feature
    import math
    import project
    import selftest
    import stepgate
    import vdesign
    import verify
    import vmap
    import vsamples
    from PIL import Image
    from shapely.geometry import Point
    import numpy as np

    bad = [0]

    # 1) Shallow room adaptive pose (1.7 m deep balcony, door on y=0 facing +y)
    shallow_spec = {
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [{
            "id": "S1",
            "origin_hammer": [0.0, 0.0, 0.0],
            "angles_hammer": [0.0, 0.0, 0.0],
            "yaw_deg": 0.0,
            "data": {
                "frame": {"origin_m": [0.0, 0.0], "yaw_deg": 0.0},
                "floors": [{
                    "level": 1,
                    "elevation_m": 0.0,
                    "height_m": 3.0,
                    "spaces": [{"id": "balc", "kind": "room", "rects_m": [[0.0, 0.0, 3.0, 1.7]]}],
                    "doors": [{"id": "d_balc", "between": ["balc", "outside"], "segment_m": [[1.0, 0.0], [2.0, 0.0]], "height_m": 2.1, "sill_m": 0.0}],
                }],
                "interiors": [{"id": "i_balc", "space": [1, "balc"], "is": "阳台", "accept": ["阳台"], "items": []}],
                "route": {"path": []},
            },
        }],
        "areas": [],
    }
    ds_shallow = vdesign.Design(shallow_spec, [])
    ps_sh = blind.poses(ds_shallow)
    sp_poly = ds_shallow.spaces()[0][1]
    pose_sh = ps_sh["S1/space/1/balc"]
    yaw_rad = math.radians(pose_sh["yaw"])
    inward_dot = math.sin(yaw_rad)  # door inward normal is +y (0, 1)
    _expect(bad, "KIT-U35：浅房（进深 1.7 m）自适应入室深度，相机严格在房内且朝室内拍（不反拍门板）",
            sp_poly.contains(Point(pose_sh["pos"][0], pose_sh["pos"][1])) and inward_dot > 0.5,
            (pose_sh, inward_dot))

    # 2) blind_feature.cameras() boundary: partial out-of-frame allowed, occluded allowed, clearly visible rejected
    room_spec = {
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [{
            "id": "S2",
            "origin_hammer": [0.0, 0.0, 0.0],
            "angles_hammer": [0.0, 0.0, 0.0],
            "yaw_deg": 0.0,
            "data": {
                "frame": {"origin_m": [0.0, 0.0], "yaw_deg": 0.0},
                "floors": [{
                    "level": 1,
                    "elevation_m": 0.0,
                    "height_m": 3.5,
                    "spaces": [{"id": "r1", "kind": "room", "rects_m": [[0.0, 0.0, 8.0, 8.0]]}],
                    "doors": [{"id": "d0", "between": ["r1", "outside"], "segment_m": [[3.5, 0.0], [4.5, 0.0]], "height_m": 2.2, "sill_m": 0.0}],
                }],
                "interiors": [{"id": "i1", "space": [1, "r1"], "is": "大厅", "accept": ["大厅"], "items": []}],
                "route": {"path": []},
            },
        }],
        "areas": [],
    }
    ds_feat = vdesign.Design(room_spec, [])
    entry_feat = blind.poses(ds_feat)
    rkey = "S2/space/1/r1"
    sizes_feat = {rkey: (960, 600)}
    empty_t = np.empty((0, 3, 3))

    # 2a) Clearly visible & unobstructed box right in front of camera -> MUST reject
    proj_vis = {rkey: {"accept": ["大厅"], "items": [{"id": "q_vis", "feature_target": {"box_m": [[3.5, 4.5, 0.5], [4.5, 5.5, 2.2]]}}]}}
    vis_rejected = False
    try:
        blind_feature.cameras(ds_feat, entry_feat, sizes_feat, proj_vis, (empty_t, empty_t, []))
    except project.KitError as exc:
        vis_rejected = "清晰可见" in str(exc)
    _expect(bad, "KIT-U35：目标已在进门图完整清晰可见且无遮挡时拒绝补图（防滥用）", vis_rejected)

    # 2b) Partially crossing entry camera frustum (y from 0.4 m behind cam to 2.5 m ahead) -> MUST allow
    proj_part = {rkey: {"accept": ["大厅"], "items": [{"id": "q_part", "feature_target": {"box_m": [[0.2, 0.4, 0.5], [1.2, 2.5, 2.2]]}}]}}
    cams_part = blind_feature.cameras(ds_feat, entry_feat, sizes_feat, proj_part, (empty_t, empty_t, []))
    _expect(bad, "KIT-U35：目标部分出画时允许合法触发补充机位", (rkey, "q_part") in cams_part)

    # 2c) Fully inside entry frustum but blocked from entry camera by an opaque pillar/screen -> MUST allow
    # Entry camera is at (4.0m, 1.0m, 64u); target is at (3.5..4.5m, 5.5..6.5m); put an opaque screen at y=2.8m, x=3.0..5.0m
    U_f = 1.0 / 0.0254
    p0 = [3.0 * U_f, 2.8 * U_f, 0.0]
    p1 = [5.0 * U_f, 2.8 * U_f, 0.0]
    p2 = [5.0 * U_f, 2.8 * U_f, 3.0 * U_f]
    p3 = [3.0 * U_f, 2.8 * U_f, 3.0 * U_f]
    occ_screen = np.array([[p0, p1, p2], [p0, p2, p3]], float)
    proj_occ = {rkey: {"accept": ["大厅"], "items": [{"id": "q_occ", "feature_target": {"box_m": [[3.5, 5.5, 0.5], [4.5, 6.5, 2.2]]}}]}}
    cams_occ = blind_feature.cameras(ds_feat, entry_feat, sizes_feat, proj_occ, (empty_t, occ_screen, []))
    _expect(bad, "KIT-U35：目标在进门画幅内但被障碍遮挡时允许绕开障碍出补充机位", (rkey, "q_occ") in cams_occ)

    # 3) Real BSP round-trip for P-kit-blind-waived-anti-idle-20261224
    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        return bad[0]
    tmp2, proj2 = selftest.fresh()
    old_root = os.environ.get("KIT_PROJECT")
    try:
        selftest.chain(proj2)
        dec_p = proj2 / "standards" / "decisions.json"
        dec_d = json.loads(dec_p.read_text(encoding="utf-8"))
        dec_d["items"] = [it for it in (dec_d.get("items") or []) if it.get("id") != "text_materials"]
        dec_d["items"].append({"id": "text_materials", "value": [], "status": "暂定", "step": "G5"})
        dec_p.write_text(json.dumps(dec_d, ensure_ascii=False, indent=1), encoding="utf-8")
        loc_p = proj2 / "kit.local.json"
        loc_d = json.loads(loc_p.read_text(encoding="utf-8")) if loc_p.exists() else {}
        loc_d["game_dir"] = str(g)
        loc_p.write_text(json.dumps(loc_d, ensure_ascii=False, indent=1), encoding="utf-8")
        bsp2 = vsamples.build(proj2, "u35_waive", None, Path(g) / "bin" / "vbsp.exe", Path(g))
        os.environ["KIT_PROJECT"] = str(proj2)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        md2 = vmap.MapData(bsp2)
        rd2 = proj2 / "design" / "detail" / "L01"
        spec2 = json.loads((rd2 / "spec.json").read_text(encoding="utf-8"))
        for st in spec2.get("structures") or []:
            for it in (st.get("data") or {}).get("interiors") or []:
                for q in it.get("items") or []:
                    if isinstance(q.get("ask"), str):
                        q["ask"] = q["ask"].replace("走廊", "这处空间")
        (rd2 / "spec.json").write_text(json.dumps(spec2, ensure_ascii=False), encoding="utf-8")
        (rd2 / "deliverables.json").unlink(missing_ok=True)
        stepgate.record_stamp(1, "G3", True, project=proj2)
        stepgate.record_stamp(1, "G4", True, project=proj2)
        stepgate.record_stamp(1, "G5", True, project=proj2)
        els2 = json.loads((rd2 / "elements.json").read_text(encoding="utf-8"))["elements"]
        design2 = vdesign.Design(spec2, els2)
        vis1 = vmap.visual_sha(md2)
        vis2 = {**vis1, "visual_sha": "5555555555555555555555555555555555555555555555555555555555555555"}
        want2 = blind.poses(design2)
        keys_sorted = sorted(want2)
        k_waive, k_fix = keys_sorted[0], keys_sorted[1]
        sdir = proj2 / "work" / "L01" / "shots_u35"
        sdir.mkdir(parents=True, exist_ok=True)
        shot_rows = []
        for i_k, k in enumerate(keys_sorted, 1):
            fp = sdir / f"s{i_k:03d}.png"
            selftest._canary_fixture_shot().save(fp)
            shot_rows.append({"room_key": k, "pose": want2[k], "file": str(fp)})
        sp1 = sdir / "s1.json"
        sp1.write_text(json.dumps({"visual_sha": vis1["visual_sha"], "shots": shot_rows}), encoding="utf-8")
        blind.plan(1, sp1, "r1", design2, md2, vis1)
        r1_dir = proj2 / "work" / "L01" / "blind" / "r1"
        pl1 = json.loads((r1_dir / "plan.json").read_text(encoding="utf-8"))
        lay1 = blind.layout(design2, pl1["seed"], schema=pl1["schema"], image_for=lambda g0: r1_dir / "handed/img" / g0["image"])
        p2_proj = blind.review_projection(design2)
        g_ans = []
        for g0 in lay1["groups"]:
            if g0["key"] is None:
                g_ans.append({"group": g0["group"], "identified_as": "", "basis": "see",
                              "items": [{"id": q["id"], "result": q["correct"], "note": "c"} for q in g0["questions"]]})
            elif g0["key"] in (k_waive, k_fix):
                g_ans.append({"group": g0["group"], "identified_as": "错认的屋子", "basis": "see",
                              "items": [{"id": q["id"], "result": "diff", "note": "差"} for q in g0["questions"]]})
            else:
                g_ans.append({"group": g0["group"], "identified_as": p2_proj[g0["key"]]["accept"][0], "basis": "see",
                              "items": [{"id": q["id"], "result": "same", "note": ""} for q in g0["questions"]]})
        (r1_dir / "handed" / "answers.json").write_text(json.dumps({"round": "r1", "groups": g_ans}, ensure_ascii=False), encoding="utf-8")
        blind.collect(1, "r1", design2, md2, vis1)

        # Change only k_fix image; keep k_waive image unchanged
        fp_fix = Path(shot_rows[1]["file"])
        arr_fix = np.array(Image.open(fp_fix).convert("RGB"))
        arr_fix[:160, :160, :] = 255 - arr_fix[:160, :160, :]
        Image.fromarray(arr_fix).save(fp_fix)
        sp2 = sdir / "s2.json"
        sp2.write_text(json.dumps({"visual_sha": vis2["visual_sha"], "shots": shot_rows}), encoding="utf-8")

        # 3a) Without valid waiver (only 1 round failed, no REVIEW-LOG), k_waive MUST still be blocked
        blocked_no_wv = False
        try:
            blind.plan(1, sp2, "r2_bad", design2, md2, vis2)
        except project.KitError as exc:
            blocked_no_wv = k_waive in str(exc) and "无实质变化" in str(exc)
        _expect(bad, "KIT-U35 防放水：未满 3 轮无有效豁免的失败房仍被防空转闸拦截", blocked_no_wv)

        # 3b) Grant 3 distinct failed rounds + REVIEW-LOG + waivers.json for k_waive
        dsha_w = blind._room_design_sha(p2_proj, k_waive)
        hist_p = blind._history_path(1)
        hist_d = json.loads(hist_p.read_text(encoding="utf-8"))
        hist_d[k_waive] = [
            {"pic_sha": "old1", "room_design_sha": dsha_w, "round": "r0a"},
            {"pic_sha": "old2", "room_design_sha": dsha_w, "round": "r0b"},
            *hist_d.get(k_waive, []),
        ]
        hist_p.write_text(json.dumps(hist_d, ensure_ascii=False), encoding="utf-8")
        (proj2 / "design" / "REVIEW-LOG.md").write_text(
            f"# REVIEW-LOG\n- [拍板] L01/G6 2026-12-24：批准 {k_waive} deferred_to_g9（负责人明确同意带入G9）\n",
            encoding="utf-8",
        )
        blind._waivers_path(1).write_text(
            json.dumps({k_waive: {"mode": "deferred_to_g9", "reason": "三轮不过留G9", "approval": "负责人明确同意带入G9"}}, ensure_ascii=False),
            encoding="utf-8",
        )
        blind.plan(1, sp2, "r2", design2, md2, vis2)
        r2_dir = proj2 / "work" / "L01" / "blind" / "r2"
        pl2 = json.loads((r2_dir / "plan.json").read_text(encoding="utf-8"))
        tsk2 = json.loads((r2_dir / "handed" / "task.json").read_text(encoding="utf-8"))
        _expect(bad, "KIT-U35：合法豁免房进入 waived_rooms（不进 reused_rooms），不阻挡剩余失败房出题",
                k_waive in (pl2.get("waived_rooms") or {})
                and k_waive not in (pl2.get("reused_rooms") or {})
                and len(tsk2["groups"]) == 2, (pl2.get("waived_rooms"), len(tsk2["groups"])))

        # Answer k_fix as PASSED and collect r2
        lay2 = blind.layout(design2, pl2["seed"], schema=pl2["schema"],
                            image_for=lambda g0: blind._group_entry_path(r2_dir, pl2, g0))
        g_ans2 = []
        for g0 in lay2["groups"]:
            if g0["key"] is None:
                g_ans2.append({"group": g0["group"], "identified_as": "", "basis": "see",
                               "items": [{"id": q["id"], "result": q["correct"], "note": "c"} for q in g0["questions"]]})
            elif g0["key"] == k_fix:
                g_ans2.append({"group": g0["group"], "identified_as": p2_proj[k_fix]["accept"][0], "basis": "see",
                               "items": [{"id": q["id"], "result": "same", "note": ""} for q in g0["questions"]]})
        (r2_dir / "handed" / "answers.json").write_text(json.dumps({"round": "r2", "groups": g_ans2}, ensure_ascii=False), encoding="utf-8")
        blind.collect(1, "r2", design2, md2, vis2)
        ev2 = blind.evaluate(1, "r2", design2, vis2, md2)
        _expect(bad, "KIT-U35 防放水：收卷重算后豁免房仍保持 room_ok=False（绝不洗白为通过），且无轮次报错",
                not ev2["problems"] and not ev2["stale"]
                and not blind.room_ok(ev2["rooms"][k_waive])
                and blind.room_ok(ev2["rooms"][k_fix]), (ev2["problems"], ev2["rooms"][k_waive]))

        # Verify R4 at G6 (passes with deferred note) vs G9 (marks uncovered)
        # Patch interior-review.json visual_sha to real vis1 and plan to vis1? Use evaluate via md=None stub matching vis2
        bsp_fake = proj2 / "work" / "L01" / "fake_u35.bsp"
        bsp_fake.write_bytes(b"u35")
        orig_vsha = vmap.visual_sha
        try:
            vmap.visual_sha = lambda _m: vis2
            rep_g6 = verify.Report()
            ctx_g6 = type("CtxG6", (), {"rep": rep_g6, "level": 1, "bsp_path": bsp_fake, "md": md2, "step": "G6"})()
            verify.check_interior_review(ctx_g6, design2)
            rep_g9 = verify.Report()
            ctx_g9 = type("CtxG9", (), {"rep": rep_g9, "level": 1, "bsp_path": bsp_fake, "md": md2, "step": "G9"})()
            verify.check_interior_review(ctx_g9, design2)
            _expect(bad, "KIT-U35：waived_rooms 在 G6 放行并记 deferred_to_g9，在 G9 强制单列 uncovered",
                    not rep_g6.findings
                    and any(x["id"] == k_waive for x in ctx_g6.blind_summary["deferred_to_g9"])
                    and any(u.get("object") == k_waive for u in rep_g9.coverage.get("R4", [])),
                    (rep_g6.findings, getattr(ctx_g6, "blind_summary", None), rep_g9.coverage.get("R4", [])))
        finally:
            vmap.visual_sha = orig_vsha
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp2, ignore_errors=True)
    return bad[0]


def test_u36_accept_morphemes_rubric_and_oob_gates() -> int:
    """KIT-U36:
    1) Deterministic accept matcher ('+' unordered morphemes + <=6 non-negated infix on >=3-char suffix compounds),
       plus expanded SUPER & 1-8 accept limit in structure.py;
    2) Bilateral Source/L4D2 game-style & anti-cheat rubric in blind.PROMPT & G9-delivery.md;
    3) D2 out-of-bounds ask gate (dynamic people / real-time reflections) and aerial-only ident compare/incomparable."""
    import blind
    import ident
    import project
    import structure

    bad = [0]

    # 1) Deterministic accept matcher positive & negative cases
    _expect(bad, "KIT-U36：accept 后缀插字匹配救回“值班登记室”与“活动中心大厅”，不误放“办公大厅”或否定句",
            blind._accept_matches(blind._norm("值班登记室"), ["值班室", "宿管"])
            and blind._accept_matches(blind._norm("用于举办展位活动的室内大厅"), ["活动大厅"])
            and not blind._accept_matches(blind._norm("办公大厅，用于日常办公与资料存放"), ["门卫值班室", "值班室", "门卫室"])
            and not blind._accept_matches(blind._norm("只有门洞和盆栽的空房间，用途不明"), ["科研楼出口门厅", "出口大厅", "门厅"])
            and not blind._accept_matches(blind._norm("不是值班登记室而是仓库"), ["值班室"]))

    _expect(bad, "KIT-U36：accept '+' 无序共现词素精准匹配“会堂前厅，供集合检票”与“设成排闸机供人员通行的入口大厅”，拒空泛词素组合",
            blind._accept_matches(blind._norm("设签到桌与展板的会堂前厅，供集合检票"), ["检票+厅"])
            and blind._accept_matches(blind._norm("设成排闸机供人员通行的入口大厅"), ["闸机+大厅"])
            and not blind._accept_matches(blind._norm("普通室内大厅，无闸机"), ["闸机+大厅"])
            and not blind._accept_matches(blind._norm("普通室内大厅"), ["大厅+房间"]))

    # 2) structure.check_interior_items: 1-8 accept limit, SUPER ban on 大厅/通道/过道, '+' validation, OOB ask gate
    checks_log: list[tuple[str, str, bool, str]] = []

    def _ok(grp, msg, cond, detail=""):
        checks_log.append((grp, msg, bool(cond), str(detail)))

    srcs_stub = {
        "S0001": {"id": "S0001", "grade": "确认", "use": ["look"], "type": "photo", "title": "室内近景"},
        "S0002": {"id": "S0002", "grade": "确认", "use": ["look"], "type": "panorama", "title": "校园航拍全景"},
    }
    base_m = {"floors": {1: {"spaces": [{"id": "r1", "kind": "room"}]}}}
    targets_stub = {(1, "r1"): ("room", {"id": "r1", "kind": "room"})}
    seen_stub = {(1, "r1"): "i_r1"}

    tmp = Path(tempfile.mkdtemp(prefix="kit_u36_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# u36\n", encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True)
        (tmp / "sources").mkdir(parents=True)
        (tmp / "sources" / "index.json").write_text(json.dumps(list(srcs_stub.values()), ensure_ascii=False), encoding="utf-8")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        # 2a) 6 valid accept words including '+' morpheme + clean ask -> PASS
        checks_log.clear()
        spec_good = {
            "level": 1, "id": "S1",
            "interiors": [{
                "id": "i_r1", "space": [1, "r1"], "is": "门禁大厅", "now": "保留闸机",
                "accept": ["门禁大厅", "闸机大厅", "闸机+大厅", "门禁厅", "刷卡大厅", "检票+大厅"],
                "items": [{"id": "q1", "ask": "成排闸机通道有几列？", "type": "数量",
                           "photo": {"ref": "S0001", "box": [0.1, 0.1, 0.8, 0.8]}, "expect": 4, "tolerance": 0}],
            }]
        }
        structure.check_interior_items(_ok, spec_good, targets_stub, seen_stub, base_m, srcs_stub)
        _expect(bad, "KIT-U36：structure 接受 1–8 条合规 accept（含 '+' 词素）与合规 ask",
                all(c[2] for c in checks_log), [c for c in checks_log if not c[2]])

        # 2b) Ban superclass "大厅" + invalid '+' combo "大厅+房间" + OOB asks ("操作人员" / "倒影")
        checks_log.clear()
        spec_bad = {
            "level": 1, "id": "S1",
            "interiors": [{
                "id": "i_r1", "space": [1, "r1"], "is": "打印店", "now": "乱",
                "accept": ["大厅", "大厅+房间"],
                "items": [
                    {"id": "q_ppl", "ask": "桌面纸叠相对操作人员在什么位置？", "type": "相对位置",
                     "photo": {"ref": "S0001", "box": [0.1, 0.1, 0.5, 0.5]}, "expect": "左侧", "tolerance": 0},
                    {"id": "q_ref", "ask": "靠窗地面上映出哪一侧亮面倒影？", "type": "图案",
                     "photo": {"ref": "S0001", "box": [0.2, 0.2, 0.6, 0.6]}, "expect": "左侧", "tolerance": 0},
                    {"id": "q_num", "ask": "柜台后货架有几组？", "type": "数量",
                     "photo": {"ref": "S0001", "box": [0.3, 0.3, 0.8, 0.8]}, "expect": 3, "tolerance": 0},
                ],
            }]
        }
        structure.check_interior_items(_ok, spec_bad, targets_stub, seen_stub, base_m, srcs_stub)
        fails_bad = [c[1] + "|" + c[3] for c in checks_log if not c[2]]
        _expect(bad, "KIT-U36 防放水：D2 硬拦空泛超类 accept('大厅')、非法'+'组合及含操作人员/倒影的越界 ask",
                any("超类词" in x and "大厅" in x for x in fails_bad)
                and any("共现词素" in x and "大厅+房间" in x for x in fails_bad)
                and any("动态人物" in x and "操作人员" in x for x in fails_bad)
                and any("动态人物" in x and ("倒影" in x or "映出" in x) for x in fails_bad), fails_bad)

        # 3) Bilateral prompt & G9-delivery.md rubric check
        g9_txt = (project.KIT / "references/steps/G9-delivery.md").read_text(encoding="utf-8")
        _expect(bad, "KIT-U36：blind.PROMPT 与 G9-delivery.md 同步写明 Source/L4D2 游戏风格与防放水双边红线",
                "Source/L4D2" in blind.PROMPT and "防放水红线" in blind.PROMPT and "粗糙几何方块" in blind.PROMPT
                and "Source/L4D2" in g9_txt and "防放水红线" in g9_txt and "粗糙几何方块" in g9_txt)

        # 4) ident.check_entries D2 aerial-only compare gate & assess_review aerial-only incomparable (文字/高低/疏密)
        checks_log.clear()
        ident.check_entries(
            _ok,
            {"ident": [{"id": "k_air", "what": "远楼", "why": "标志", "refs": ["S0002"], "compare": ["文字", "颜色"], "geometry": False, "by": ["shell"]}]},
            {"shell"}, srcs_stub, {"": 4},
        )
        _expect(bad, "KIT-U36：ident D2 核验拦截全高空航拍参照考文字/图案",
                any((not c[2]) and "航拍参照" in c[1] and "文字" in c[3] for c in checks_log), checks_log)

        # 4a) All-aerial refs + 文字/高低/疏密 -> compliant incomparable (NOT complete, still uncovered at G9)
        entry_air = {"key": "A/ident/-/k_air", "refs": ["S0002"], "compare": ["颜色", "高低", "疏密", "文字"]}
        row_air = {
            "id": "A/ident/-/k_air", "visual_sha": "sha1",
            "result": {
                "颜色": "一样",
                "高低": "不可比：S0002：高空俯角压缩无法判高低；缺：地面平视照",
                "疏密": "不可比：S0002：航拍分辨率像素不足无法数疏密；缺：近景照",
                "文字": "不可比：S0002：航拍拍摄距离过远字迹仅数像素；缺：正面近景照",
            },
        }
        ev_air = {("A/ident/-/k_air", "sha1"): {
            "高低": {"S0002": "航拍"}, "疏密": {"S0002": "航拍"}, "文字": {"S0002": "航拍"},
        }}
        ass_air = ident.assess_review(row_air, entry_air, ev_air)
        _expect(bad, "KIT-U36：全航拍物理受限时允许文字/高低/疏密合规留证答不可比（status=incomparable，不免考）",
                not ass_air.errors and ass_air.status == "incomparable"
                and set(ass_air.incomparable) == {"高低", "疏密", "文字"}, (ass_air.errors, ass_air.incomparable))

        # 4b) Non-aerial ref trying to answer 文字/高低 as incomparable -> MUST FAIL (anti-cheat)
        entry_gnd = {"key": "A/ident/-/k_gnd", "refs": ["S0001"], "compare": ["颜色", "文字"]}
        row_gnd = {
            "id": "A/ident/-/k_gnd", "visual_sha": "sha1",
            "result": {"颜色": "一样", "文字": "不可比：S0001：被遮挡；缺：无遮挡照"},
        }
        ev_gnd = {("A/ident/-/k_gnd", "sha1"): {"文字": {"S0001": "遮挡"}}}
        ass_gnd = ident.assess_review(row_gnd, entry_gnd, ev_gnd)
        _expect(bad, "KIT-U36 防放水：非航拍参照禁止对文字/高低/疏密答不可比",
                bool(ass_gnd.errors) and ass_gnd.status == "pending", ass_gnd.errors)

        # 4c) 颜色 remains strictly forbidden from incomparable even on aerial refs
        row_col = {
            "id": "A/ident/-/k_air", "visual_sha": "sha1",
            "result": {"颜色": "不可比：S0002：俯角；缺：近景照", "高低": "一样", "疏密": "一样", "文字": "一样"},
        }
        ass_col = ident.assess_review(row_col, entry_air, {("A/ident/-/k_air", "sha1"): {"颜色": {"S0002": "航拍"}}})
        _expect(bad, "KIT-U36 防放水：颜色即使全航拍仍严禁答不可比",
                bool(ass_col.errors) and ass_col.status == "pending", ass_col.errors)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u37_area_omitted_and_compressed_outdoor_saferoom() -> int:
    """KIT-U37:
    1) area.py:255 allows grade=='省略' for a building <25 m from route ONLY when area.structures marks
       grade=='省略' with a non-empty note AND grades.json marks the same outline grade=='省略';
    2) spec.py:165/292/414 applies compress.result.json rigid-block vector to outdoor safe rooms (outline: null)
       for room_node(), 15 m supply checks, and exported spec.json start_room/end_room (used by vdesign.room_point)."""
    import area as area_mod
    import geo
    import project
    import selftest
    import spec as spec_mod
    import vdesign

    bad = [0]
    tmp, proj = selftest.fresh()
    old_root = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(proj)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        selftest.chain(proj)
        ld = proj / "design" / "detail" / "L01"
        yard_p = ld / "areas" / "yard.json"
        grades_p = ld / "grades.json"
        yard_orig = json.loads(yard_p.read_text(encoding="utf-8"))
        grades_orig = json.loads(grades_p.read_text(encoding="utf-8"))
        world = geo.load()

        near_b = yard_orig["structures"][0]["outline"]

        def _near_25m_pass(yard_d, grades_d) -> tuple[bool, str]:
            grades_p.write_text(json.dumps(grades_d, ensure_ascii=False), encoding="utf-8")
            res = area_mod.check(yard_d, world, project.decisions(), project.sources(), project.plan_level(yard_d["level"]))
            hits = [r for r in res if r["group"] == "分级" and "离路线 25 m 内的楼" in r["check"] and (near_b in r["check"] or yard_d["structures"][0].get("name", "") in r["check"])]
            if not hits:
                hits = [r for r in res if r["group"] == "分级" and "离路线 25 m 内的楼" in r["check"]]
            return bool(hits and all(h["pass"] for h in hits)), " | ".join(f"{h['check']}:{h['pass']}:{h['detail']}" for h in hits)

        # 1a) Positive: both grades.json and area.structures mark 省略 + non-empty note
        y_pos = json.loads(json.dumps(yard_orig))
        g_pos = json.loads(json.dumps(grades_orig))
        for s in y_pos["structures"]:
            if s["outline"] == near_b:
                s["grade"] = "省略"
                s["note"] = "已拆分子区轮廓，不重复建模"
        for s in g_pos["structures"]:
            if s["outline"] == near_b:
                s["grade"] = "省略"
        ok_pos, det_pos = _near_25m_pass(y_pos, g_pos)
        _expect(bad, "KIT-U37：近路 25 m 楼在 grades.json 与 area 同步标省略且写 note 时放行", ok_pos, det_pos)

        # 1b) Anti-cheat: only area marks 省略, grades.json does NOT -> MUST FAIL
        ok_no_gr, det_no_gr = _near_25m_pass(y_pos, grades_orig)
        _expect(bad, "KIT-U37 防放水：仅单开放区私标省略、grades.json 未标省略时仍硬拦",
                (not ok_no_gr) and ("未在 grades.json 同步标省略" in det_no_gr), det_no_gr)

        # 1c) Anti-cheat: both mark 省略 but area lacks note -> MUST FAIL
        y_no_note = json.loads(json.dumps(y_pos))
        for s in y_no_note["structures"]:
            if s["outline"] == near_b:
                s.pop("note", None)
        ok_no_note, det_no_note = _near_25m_pass(y_no_note, g_pos)
        _expect(bad, "KIT-U37 防放水：双方标省略但缺 note 说明理由时仍硬拦",
                (not ok_no_note) and ("缺 note" in det_no_note), det_no_note)

        # 1d) Anti-cheat: near-route building completely missing from area.structures -> MUST FAIL
        y_miss = json.loads(json.dumps(yard_orig))
        y_miss["structures"] = [s for s in y_miss["structures"] if s["outline"] != near_b]
        ok_miss, det_miss = _near_25m_pass(y_miss, g_pos)
        _expect(bad, "KIT-U37 防放水：近路楼漏登记于 area.structures 时仍硬拦", not ok_miss, det_miss)

        grades_p.write_text(json.dumps(grades_orig, ensure_ascii=False), encoding="utf-8")

        # 2) spec.py compressed outdoor safe room (outline: null) + uncompressed zero-drift check
        spec_uncomp = json.loads((ld / "spec.json").read_text(encoding="utf-8"))
        _expect(bad, "KIT-U37：无压缩关卡 spec.json 的 start_room/end_room 不含 shift_m（零漂移）",
                "shift_m" not in spec_uncomp["start_room"] and "shift_m" not in spec_uncomp["end_room"])

        lvls_p = proj / "design" / "plan" / "data" / "levels.json"
        lvls_d = json.loads(lvls_p.read_text(encoding="utf-8"))
        yard_poly = yard_orig["area"]
        cx = sum(p[0] for p in yard_poly) / len(yard_poly)
        cy = sum(p[1] for p in yard_poly) / len(yard_poly)
        vx, vy = 100.0, -50.0
        raw_pt = [round(cx - vx, 2), round(cy - vy, 2)]
        shifted_pt = [round(cx, 2), round(cy, 2)]
        lvls_d["rooms"]["R1"] = {
            "name": "室外压缩终点安全屋",
            "outline": None,
            "room": raw_pt,
            "entry": raw_pt,
            "exit": None,
            "outline_name": "",
        }
        lvls_p.write_text(json.dumps(lvls_d, ensure_ascii=False), encoding="utf-8")
        if hasattr(project.plan, "cache_clear"):
            project.plan.cache_clear()

        comp_doc = {
            "title": "U37 测试压缩",
            "blocks": [{
                "id": "W",
                "label": "室外安全屋块",
                "anchor": {"vector": [vx, vy]},
                "region": [
                    [raw_pt[0] - 10, raw_pt[1] - 10],
                    [raw_pt[0] + 10, raw_pt[1] - 10],
                    [raw_pt[0] + 10, raw_pt[1] + 10],
                    [raw_pt[0] - 10, raw_pt[1] + 10],
                ],
                "structures": [],
            }],
        }
        (ld / "compress.json").write_text(json.dumps(comp_doc, ensure_ascii=False), encoding="utf-8")
        (ld / "compress.result.json").write_text(json.dumps({"vectors_m": {"W": [vx, vy]}, "route_after": []}), encoding="utf-8")

        lay_p = ld / "layout.json"
        layb_p = ld / "layout.build.json"
        lay_d = json.loads(lay_p.read_text(encoding="utf-8"))
        layb_d = json.loads(layb_p.read_text(encoding="utf-8"))
        comp_meta = {"used": True, "file": "design/detail/L01/compress.json", "why": "u37"}
        lay_d["compression"] = comp_meta
        layb_d["compression"] = comp_meta
        lay_p.write_text(json.dumps(lay_d, ensure_ascii=False), encoding="utf-8")
        layb_p.write_text(json.dumps(layb_d, ensure_ascii=False), encoding="utf-8")

        y_sup = json.loads(json.dumps(yard_orig))
        y_sup.setdefault("objects", []).append({
            "id": "o_r1_sup", "kind": "item_spawn", "at": shifted_pt,
            "items": [
                {"entity": "weapon_smg_spawn", "count": 2},
                {"entity": "weapon_first_aid_kit_spawn", "count": 4},
                {"entity": "weapon_ammo_spawn", "count": 1},
            ],
        })
        yard_p.write_text(json.dumps(y_sup, ensure_ascii=False), encoding="utf-8")

        far_pt, far_vec = spec_mod._compressed_point([9999.0, 9999.0], lay_d, ld)
        _expect(bad, "KIT-U37 防放水：不在任何刚性块内的坐标不瞎猜、原样返回",
                far_pt == [9999.0, 9999.0] and far_vec == (0.0, 0.0), (far_pt, far_vec))

        spec_mod.run(ld)
        sc = json.loads((ld / "spec.check.json").read_text(encoding="utf-8"))
        sp_out = json.loads((ld / "spec.json").read_text(encoding="utf-8"))
        r1_conn = [r for r in sc["results"] if r["group"] == "连通" and ("R1" in r["check"] or "和起点连在一起" in r["check"])]
        r1_sup = [r for r in sc["results"] if r["group"] == "补给" and "终点安全屋 R1" in r["check"]]
        _expect(bad, "KIT-U37：压缩关卡室外安全屋 R1（outline=null）经刚性块平移后连通全过、15 m 补给检查全过",
                bool(r1_conn) and all(r["pass"] for r in r1_conn)
                and all(r["pass"] for r in r1_sup),
                ([r for r in r1_conn if not r["pass"]], [r for r in r1_sup if not r["pass"]]))

        er = sp_out["end_room"]
        els_out = json.loads((ld / "elements.json").read_text(encoding="utf-8"))["elements"]
        ds_out = vdesign.Design(sp_out, els_out)
        rp_end = ds_out.room_point("end_room")
        ox, oy = sp_out["layout"]["origin_m"]
        want_u = [(shifted_pt[0] - ox) / 0.0254, (shifted_pt[1] - oy) / 0.0254]
        _expect(bad, "KIT-U37：spec.json 写出平移后的 end_room 坐标与 shift_m，vdesign.room_point() 精准命中压缩后位置",
                er.get("piece") == "yard"
                and abs(er["room"][0] - shifted_pt[0]) < 0.05 and abs(er["room"][1] - shifted_pt[1]) < 0.05
                and er.get("shift_m") == [100.0, -50.0]
                and rp_end is not None
                and abs(rp_end[1][0] - want_u[0]) < 2.0 and abs(rp_end[1][1] - want_u[1]) < 2.0,
                (er, rp_end, want_u))
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        if hasattr(project.plan, "cache_clear"):
            project.plan.cache_clear()
        geo.load.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u38_footprint_shift_and_n4_ground_skybox() -> int:
    """KIT-U38 (P-kit-area-footprint-shift, P-kit-room-point-shift, P-kit-n4-skybox-ground-20261224):
    1) area.export shifts structure footprint_m by layout.structures[].shift_m and tags shifted_m;
    2) scenery.registry shifts legacy un-shifted footprint_m without double-shifting tagged ones;
    3) vdesign.room_point shifts legacy start_room/end_room without double-shifting KIT-U37+ specs;
    4) scenery.owner(exclude_skybox=True) stops place=='skybox' from stealing main-world faces;
    5) scenery._tiers excludes z<=0.5m horizontal ground slabs for both structure and scenery while still
       catching vertical / elevated brush faces (brushtrees anti-cheat)."""
    import area as area_mod
    import geo
    import numpy as np
    import project
    import scenery
    import selftest
    import vdesign
    import verify
    from shapely.geometry import LineString, Polygon

    bad = [0]
    tmp, proj = selftest.fresh()
    old_root = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(proj)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        if hasattr(project.plan, "cache_clear"):
            project.plan.cache_clear()

        selftest.chain(proj)
        ld = proj / "design" / "detail" / "L01"
        lay_p = ld / "layout.json"
        lay_d = json.loads(lay_p.read_text(encoding="utf-8"))
        yard_d = json.loads((ld / "areas" / "yard.json").read_text(encoding="utf-8"))
        world = geo.load()
        b0_id = lay_d["structures"][0]["id"]
        b0_file = lay_d["structures"][0]["file"]
        b0_outline = json.loads((proj / b0_file).read_text(encoding="utf-8"))["outline"]
        raw_geom = world.by_id()[b0_outline].geom
        dx, dy = -40.0, 15.0
        lay_d["structures"][0]["shift_m"] = [dx, dy]
        lay_p.write_text(json.dumps(lay_d, ensure_ascii=False), encoding="utf-8")

        # 1) area.export applies shift_m & writes shifted_m
        exp_area = area_mod.export(yard_d, world)
        st_exp = next(s for s in exp_area["structures"] if s["outline"] == b0_outline)
        exp_poly = Polygon(st_exp["footprint_m"])
        _expect(bad, "KIT-U38：area.export 对有 shift_m 的结构体平移 footprint_m 并标 shifted_m",
                st_exp.get("shifted_m") == [dx, dy]
                and abs(exp_poly.bounds[0] - (raw_geom.bounds[0] + dx)) < 0.05
                and abs(exp_poly.bounds[1] - (raw_geom.bounds[1] + dy)) < 0.05,
                (st_exp.get("shifted_m"), exp_poly.bounds, raw_geom.bounds))

        # 2) scenery.registry: legacy un-shifted spec auto-shifts once; new shifted_m spec does NOT double-shift
        sp_legacy = json.loads((ld / "spec.json").read_text(encoding="utf-8"))
        for s in sp_legacy["structures"]:
            if s["id"] == b0_id:
                s["shift_m"] = [dx, dy]
        els = json.loads((ld / "elements.json").read_text(encoding="utf-8"))["elements"]
        reg_legacy = scenery.registry(vdesign.Design(sp_legacy, els))
        r_leg = next(r for r in reg_legacy if r["id"] == f"structure:{b0_outline}")
        ox, oy = sp_legacy["layout"]["origin_m"]
        want_x0 = raw_geom.bounds[0] + dx - ox
        want_y0 = raw_geom.bounds[1] + dy - oy
        _expect(bad, "KIT-U38：scenery.registry 对未带 shifted_m 的旧 spec.json 自动补齐 shift_m 平移",
                abs(r_leg["poly"].bounds[0] - want_x0) < 0.1 and abs(r_leg["poly"].bounds[1] - want_y0) < 0.1,
                (r_leg["poly"].bounds, (want_x0, want_y0)))

        sp_new = json.loads(json.dumps(sp_legacy))
        sp_new["areas"][0]["data"] = exp_area
        reg_new = scenery.registry(vdesign.Design(sp_new, els))
        r_new = next(r for r in reg_new if r["id"] == f"structure:{b0_outline}")
        _expect(bad, "KIT-U38：scenery.registry 对已带 shifted_m 的新导出绝不二次平移",
                abs(r_new["poly"].bounds[0] - want_x0) < 0.1 and abs(r_new["poly"].bounds[1] - want_y0) < 0.1,
                (r_new["poly"].bounds, (want_x0, want_y0)))

        # 3) vdesign.room_point: legacy un-shifted start_room auto-shifts; KIT-U37 shifted start_room no double-shift
        st0 = sp_legacy["structures"][0]
        oh = st0["origin_hammer"]
        st0_sh = json.loads(json.dumps(sp_legacy))
        st0_sh["structures"][0]["origin_hammer"] = [oh[0] + dx / 0.0254, oh[1] + dy / 0.0254, oh[2]]
        st0_sh["structures"][0]["shift_m"] = [dx, dy]
        raw_rm = list(st0_sh["start_room"]["room"])
        ds_leg_rm = vdesign.Design(st0_sh, els)
        rp_leg = ds_leg_rm.room_point("start_room")
        st0_u37 = json.loads(json.dumps(st0_sh))
        st0_u37["start_room"]["room"] = [raw_rm[0] + dx, raw_rm[1] + dy]
        st0_u37["start_room"]["shift_m"] = [dx, dy]
        rp_u37 = vdesign.Design(st0_u37, els).room_point("start_room")
        _expect(bad, "KIT-U38 (P-kit-room-point-shift)：vdesign.room_point 兼容旧 spec 平移且对新 spec 不重复平移",
                rp_leg is not None and rp_u37 is not None
                and rp_leg[0] == rp_u37[0]
                and float(np.linalg.norm(rp_leg[1] - rp_u37[1])) < 1.0, (rp_leg, rp_u37))

        # 4) owner(exclude_skybox=True) vs False & _tiers ground-slab exclusion + brushtrees anti-cheat
        from shapely.prepared import prep
        p_sky = Polygon([(100, 100), (140, 100), (140, 140), (100, 140)])
        p_far = Polygon([(0, 100), (30, 100), (30, 130), (0, 130)])
        p_veg = Polygon([(50, 100), (70, 100), (70, 120), (50, 120)])
        reg_t = [
            {"id": "scenery:wood_sky", "kind": "scenery", "type": "tree_line", "tier": "sky", "place": "skybox",
             "poly": p_sky, "pb": prep(p_sky.buffer(0.6)), "area": p_sky.area, "z0": -2.0, "z1": 14.0},
            {"id": "scenery:bldg_far", "kind": "scenery", "type": "building_row", "tier": "far", "place": "main",
             "poly": p_far, "pb": prep(p_far.buffer(0.6)), "area": p_far.area, "z0": -2.0, "z1": 22.0},
            {"id": "scenery:brush_trees", "kind": "scenery", "type": "tree_line", "tier": "far", "place": "main",
             "poly": p_veg, "pb": prep(p_veg.buffer(0.6)), "area": p_veg.area, "z0": -2.0, "z1": 10.0},
        ]
        _expect(bad, "KIT-U38：owner(exclude_skybox=True) 阻止 place=='skybox' 抢占主图面，exclude_skybox=False 仍可命中天空盒",
                scenery.owner(reg_t, 120, 120, 0.15, for_face=True, exclude_skybox=True) is None
                and (scenery.owner(reg_t, 120, 120, 5.0, for_face=True, exclude_skybox=False) or {}).get("id") == "scenery:wood_sky")

        U_s = scenery.U
        kinds, fids, mats, ctrs, nzs, los, his = [], [], [], [], [], [], []
        def _add_face(fid, x_m, y_m, z_m, nz_v, mat):
            kinds.append("face")
            fids.append(fid)
            mats.append(mat)
            pt = np.array([x_m * U_s, y_m * U_s, z_m * U_s])
            ctrs.append(pt)
            nzs.append(nz_v)
            los.append(pt - np.array([16.0, 16.0, 0.0]))
            his.append(pt + np.array([16.0, 16.0, 16.0]))

        # 20 horizontal soil faces under skybox wood -> must be ignored (skybox + ground slab)
        for i in range(20):
            _add_face(100 + i, 120.0, 120.0, 0.15, 1.0, "custom/site/soil")
        # 15 horizontal soil faces + 6 vertical wall faces under far building -> only 6 wall faces count (<=12 PASS)
        for i in range(15):
            _add_face(200 + i, 15.0, 115.0, 0.15, 1.0, "custom/site/soil")
        for i in range(6):
            _add_face(250 + i, 15.0, 115.0, 8.0, 0.0, "custom/lab/wall")
        # 16 vertical/elevated brush faces inside brush_trees (z=4.0m) -> MUST still trigger N4 (>12)
        for i in range(16):
            _add_face(300 + i, 60.0, 110.0, 4.0, 0.0, "custom/foliage/box")

        tris_stub = type("TrisStub", (), {
            "n": len(kinds), "kind": kinds, "fid": np.array(fids), "mat": mats,
            "ctr": np.array(ctrs), "nz": np.array(nzs), "lo": np.array(los), "hi": np.array(his),
        })()
        rep = verify.Report()
        dec_stub = {
            "scene_depth_bands_m": [25, 60, 120],
            "far_object_brushsides_max": 12,
            "sky_object_brushsides_max": 12,
            "object_materials_max": {"far": 6, "sky": 4},
            "scene_size_tol": 0.25,
            "scene_footprint_tol": 0.30,
            "far_group_brushsides_max": [100, 240],
        }
        route_t = LineString([(0, -40), (150, -40)])  # dist=140 m (>120 m) -> want="far"
        scenery._tiers(None, rep, tris_stub, reg_t, route_t, dec_stub)
        n4_msgs = [f["what"] for f in rep.findings if f["check"] == "N4"]
        _expect(bad, "KIT-U38：_tiers 排除 skybox 抢面与 z<=0.5m 水平底板，同时严抓 z>0.5m/竖直笔刷树超面（防放水）",
                not any("wood_sky" in m for m in n4_msgs)
                and not any("bldg_far" in m for m in n4_msgs)
                and any("brush_trees" in m and "16" in m for m in n4_msgs), n4_msgs)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        if hasattr(project.plan, "cache_clear"):
            project.plan.cache_clear()
        geo.load.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u39_blind_feature_text_boundaries() -> int:
    """KIT-U39 (P-kit-blind-feature-text-distance-20261224):
    1) _text_in_frame culls back-facing text triangles;
    2) _text_in_frame filters unreadable tiny projections (<12 px or <144 px^2);
    3) _text_in_frame filters cross-building distant outdoor signs (>20 m AND outside room+8 m) while
       strictly catching readable indoor/same-room signs (<=20 m or inside room+8 m);
    4) cameras() uses expanded closer/reverse/orthogonal candidates and separates text-vs-blocked errors."""
    import blind_feature
    import numpy as np
    import project
    import vdesign
    from shapely.geometry import Polygon

    bad = [0]
    U_f = blind_feature.U
    pose = {"pos": [0.0, 0.0, 64.0], "yaw": 0.0, "pitch": 0.0, "fov": 90.0}
    empty = np.empty((0, 3, 3))
    room_small = Polygon([(-2 * U_f, -2 * U_f), (4 * U_f, -2 * U_f), (4 * U_f, 2 * U_f), (-2 * U_f, 2 * U_f)])

    def _quad_cw(dist_m: float, w_m: float, h_m: float, z_m: float = 1.6, flip: bool = False):
        x = dist_m * U_f
        hw, hh = (w_m / 2.0) * U_f, (h_m / 2.0) * U_f
        zc = z_m * U_f
        # Facing -x (toward camera at origin): CW from front is (-y, -z) -> (+y, -z) -> (+y, +z) -> (-y, +z)
        q0 = [x, -hw, zc - hh]
        q1 = [x, +hw, zc - hh]
        q2 = [x, +hw, zc + hh]
        q3 = [x, -hw, zc + hh]
        if flip:
            return np.array([[q0, q2, q1], [q0, q3, q2]], float)
        return np.array([[q0, q1, q2], [q0, q2, q3]], float)

    # 1) Back-facing text quad at 3 m -> culled; front-facing at 3 m -> caught
    t_front_3m = _quad_cw(3.0, 1.0, 0.5, flip=False)
    t_back_3m = _quad_cw(3.0, 1.0, 0.5, flip=True)
    _expect(bad, "KIT-U39：背面文字面被正确剔除，正面近距室内文字面严格拦截",
            (not blind_feature._text_in_frame(pose, t_back_3m, empty, room_poly=room_small))
            and blind_feature._text_in_frame(pose, t_front_3m, empty, room_poly=room_small))

    # 2) Tiny unreadable speck at 10 m (0.15m x 0.15m -> ~7x7 px < 12 px) -> filtered;
    #    Readable indoor sign at 10 m (1.2m x 0.5m -> ~57x24 px) -> strictly caught!
    t_tiny = _quad_cw(10.0, 0.15, 0.15)
    t_indoor_10m = _quad_cw(10.0, 1.2, 0.5)
    _expect(bad, "KIT-U39：不可辨识微斑(<12px)放行，室内 10 m 可读标牌严格拦截（守住防放水红线）",
            (not blind_feature._text_in_frame(pose, t_tiny, empty, room_poly=room_small))
            and blind_feature._text_in_frame(pose, t_indoor_10m, empty, room_poly=room_small))

    # 3) Cross-building outdoor sign at 28 m (3.0m x 1.5m) outside room+8m -> filtered;
    #    Same large sign at 28 m INSIDE a 35 m long hall -> strictly caught!
    t_far_28m = _quad_cw(28.0, 3.0, 1.5)
    room_huge_hall = Polygon([(-2 * U_f, -5 * U_f), (35 * U_f, -5 * U_f), (35 * U_f, 5 * U_f), (-2 * U_f, 5 * U_f)])
    _expect(bad, "KIT-U39：跨楼 >20m 室外远牌放行，但同房间内 >20m 巨牌与 <=20m 室内牌仍严格拦截",
            (not blind_feature._text_in_frame(pose, t_far_28m, empty, room_poly=room_small))
            and blind_feature._text_in_frame(pose, t_far_28m, empty, room_poly=room_huge_hall)
            and blind_feature._text_in_frame(pose, _quad_cw(16.0, 1.5, 0.6), empty, room_poly=room_small))

    # 4) cameras() error aggregation distinguishes text rejection from occlusion
    room_spec = {
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [{
            "id": "S9",
            "origin_hammer": [0.0, 0.0, 0.0],
            "angles_hammer": [0.0, 0.0, 0.0],
            "yaw_deg": 0.0,
            "data": {
                "frame": {"origin_m": [0.0, 0.0], "yaw_deg": 0.0},
                "floors": [{
                    "level": 1, "elevation_m": 0.0, "height_m": 3.5,
                    "spaces": [{"id": "r1", "kind": "room", "rects_m": [[0.0, 0.0, 6.0, 6.0]]}],
                    "doors": [{"id": "d0", "between": ["r1", "outside"], "segment_m": [[2.5, 0.0], [3.5, 0.0]], "height_m": 2.2, "sill_m": 0.0}],
                }],
                "interiors": [{"id": "i1", "space": [1, "r1"], "is": "实验间", "accept": ["实验间"], "items": []}],
                "route": {"path": []},
            },
        }],
        "areas": [],
    }
    ds = vdesign.Design(room_spec, [])
    rkey = "S9/space/1/r1"
    entry = {rkey: {"pos": [3.0 * U_f, 1.0 * U_f, 64.0], "yaw": 90.0, "pitch": 0.0, "fov": 90.0}}
    # Target behind entry camera (at y=0.2..0.4 m) surrounded by front-facing text quads on all sides inside the room
    proj_t = {rkey: {"accept": ["实验间"], "items": [{"id": "q1", "feature_target": {"box_m": [[2.5, 0.1, 0.8], [3.5, 0.4, 2.0]]}}]}}
    # 4a) Single text sign on the west side of the room (x=0.1m facing +x): orthogonal/front candidates avoid it
    def _orient_quad(q0, q1, q2, q3, n_want):
        a, b, c, d = [np.array(p, float) for p in (q0, q1, q2, q3)]
        return [
            blind_feature._orient_cw(a, b, c, np.array(n_want, float)),
            blind_feature._orient_cw(a, c, d, np.array(n_want, float)),
        ]

    x_lo, x_hi, y_w, y_hi = 0.05 * U_f, 5.95 * U_f, 0.05 * U_f, 5.95 * U_f
    t_west = np.array(_orient_quad(
        [x_lo, 0.5 * U_f, 0.5 * U_f], [x_lo, 2.5 * U_f, 0.5 * U_f],
        [x_lo, 2.5 * U_f, 2.5 * U_f], [x_lo, 0.5 * U_f, 2.5 * U_f], [1.0, 0.0, 0.0]
    ), float)
    cams_avoid = blind_feature.cameras(ds, entry, {rkey: (960, 600)}, proj_t, (t_west, empty, []))
    _expect(bad, "KIT-U39：cameras() 通过扩展正交/近距候选绕开单侧文字墙找到干净补充机位",
            (rkey, "q1") in cams_avoid)

    # 4b) Text directly surrounding the target on all 4 sides (no clean angle exists) -> MUST report 可见文字, NOT 视线被遮挡
    t_all4 = np.array(
        _orient_quad([x_lo, y_w, 0.2 * U_f], [x_hi, y_w, 0.2 * U_f], [x_hi, y_w, 3.0 * U_f], [x_lo, y_w, 3.0 * U_f], [0.0, 1.0, 0.0])
        + _orient_quad([x_lo, y_hi, 0.2 * U_f], [x_hi, y_hi, 0.2 * U_f], [x_hi, y_hi, 3.0 * U_f], [x_lo, y_hi, 3.0 * U_f], [0.0, -1.0, 0.0])
        + _orient_quad([x_lo, y_w, 0.2 * U_f], [x_lo, y_hi, 0.2 * U_f], [x_lo, y_hi, 3.0 * U_f], [x_lo, y_w, 3.0 * U_f], [1.0, 0.0, 0.0])
        + _orient_quad([x_hi, y_w, 0.2 * U_f], [x_hi, y_hi, 0.2 * U_f], [x_hi, y_hi, 3.0 * U_f], [x_hi, y_w, 3.0 * U_f], [-1.0, 0.0, 0.0]),
        float,
    )
    err_msg = ""
    try:
        blind_feature.cameras(ds, entry, {rkey: (960, 600)}, proj_t, (t_all4, empty, []))
    except project.KitError as exc:
        err_msg = str(exc)
    _expect(bad, "KIT-U39：cameras() 全部清晰机位因可见文字被拒时明确报告“可见文字”而非误报“视线被遮挡”",
            "可见文字" in err_msg and "视线被遮挡" not in err_msg, err_msg)
    return bad[0]


def test_u40_ident_area_structure_shift() -> int:
    """KIT-U40 (P-kit-ident-area-structure-shift-20261224):
    1) ident.level() shifts area ident entries referencing `by: structure:<outline>` by that structure's
       layout shift_m and tags `shifted_m` (without affecting unshifted structures);
    2) ident.run_check() applies fallback shift on legacy un-shifted ident.json (no `shifted_m`) so
       compressed levels pass `kit ident` without forcing a `kit spec` rerun, and never double-shifts
       entries that already carry `shifted_m`;
    3) Anti-cheat: a VMF brush left at the un-shifted raw OSM position fails `kit ident`."""
    import geo
    import ident
    import project
    import selftest
    from shapely.geometry import Polygon

    bad = [0]
    tmp, proj = selftest.fresh()
    old_root = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(proj)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        if hasattr(project.plan, "cache_clear"):
            project.plan.cache_clear()

        selftest.chain(proj)
        ld = proj / "design" / "detail" / "L01"
        lay = json.loads((ld / "layout.json").read_text(encoding="utf-8"))
        world = geo.load()
        b0 = lay["structures"][0]
        a0 = lay["areas"][0]
        b_spec = json.loads((proj / b0["file"]).read_text(encoding="utf-8"))
        a_spec = json.loads((proj / a0["file"]).read_text(encoding="utf-8"))
        oid = b_spec["outline"]
        raw_bounds = world.by_id()[oid].geom.bounds
        dx, dy = -36.5, 64.0

        # Add an area ident entry referencing by: ["structure:<oid>"]
        a_spec_mod = json.loads(json.dumps(a_spec))
        a_spec_mod["ident"] = [{
            "id": "k_area_bldg", "what": "平移楼外观", "why": "标志",
            "refs": ["S0002"], "compare": ["颜色"], "geometry": False,
            "by": [f"structure:{oid}"],
        }]
        b_spec_mod = json.loads(json.dumps(b_spec))
        b_spec_mod["ident"] = [{
            "id": "k_self_bldg", "what": "本楼外观", "why": "标志",
            "refs": ["S0002"], "compare": ["颜色"], "geometry": False,
            "by": ["shell"],
        }]

        # 1a) Unshifted level -> zero shift, no shifted_m tag
        src_m = {b0["id"]: b_spec_mod, a0["id"]: a_spec_mod}
        kinds_m = {b0["id"]: "structure", a0["id"]: "area"}
        _, lvl_plan = project.plan_level(1)
        body_unsh = ident.level(1, lay, src_m, kinds_m, {b0["id"]: (0.0, 0.0)}, lvl_plan, lambda *a: None, lambda *a: None)
        ent_unsh = next(e for e in body_unsh["entries"] if e["id"] == "k_area_bldg")
        unsh_b = Polygon(ent_unsh["region_m"][0]).bounds
        _expect(bad, "KIT-U40：无 shift 关卡开放区 structure 要素保持原位且不写 shifted_m",
                "shifted_m" not in ent_unsh and abs(unsh_b[0] - raw_bounds[0]) < 0.05 and abs(unsh_b[1] - raw_bounds[1]) < 0.05,
                (ent_unsh.get("shifted_m"), unsh_b, raw_bounds))

        # 1b) Shifted level -> area entry aligns with structure's own shifted ident and carries shifted_m
        body_sh = ident.level(1, lay, src_m, kinds_m, {b0["id"]: (dx, dy)}, lvl_plan, lambda *a: None, lambda *a: None)
        ent_area = next(e for e in body_sh["entries"] if e["id"] == "k_area_bldg")
        ent_self = next(e for e in body_sh["entries"] if e["id"] == "k_self_bldg")
        ab = Polygon(ent_area["region_m"][0]).bounds
        sb = Polygon(ent_self["region_m"][0]).bounds
        _expect(bad, "KIT-U40：ident.level 对开放区 by:structure:<outline> 叠加结构体 shift_m 并标 shifted_m，与楼体自身要素完全重合",
                ent_area.get("shifted_m") == [dx, dy]
                and all(abs(ab[i] - sb[i]) < 0.05 for i in range(4))
                and abs(ab[0] - (raw_bounds[0] + dx)) < 0.05 and abs(ab[1] - (raw_bounds[1] + dy)) < 0.05,
                (ent_area.get("shifted_m"), ab, sb))

        # 2) run_check() fallback on legacy un-shifted ident.json + no double-shift on new ident.json + anti-cheat
        sp_d = json.loads((ld / "spec.json").read_text(encoding="utf-8"))
        for s in sp_d["structures"]:
            if s["id"] == b0["id"]:
                s["shift_m"] = [dx, dy]
        (ld / "spec.json").write_text(json.dumps(sp_d, ensure_ascii=False), encoding="utf-8")
        ox, oy = sp_d["layout"]["origin_m"]
        (proj / "work" / "L01").mkdir(parents=True, exist_ok=True)
        (proj / "work" / "L01" / "ident.done.json").write_text(json.dumps([
            {"id": ent_area["key"], "done": True, "made_with": [{"material": "CUSTOM/WALL"}]},
            {"id": ent_self["key"], "done": True, "made_with": [{"material": "CUSTOM/WALL"}]},
        ], ensure_ascii=False), encoding="utf-8")
        vmf_dummy = proj / "work" / "L01" / "u40.vmf"
        vmf_dummy.write_text("world\n{\n}\n", encoding="utf-8")

        # Brush placed at the SHIFTED Hammer position
        sh_cx = ((ab[0] + ab[2]) / 2.0 - ox) / ident.U
        sh_cy = ((ab[1] + ab[3]) / 2.0 - oy) / ident.U
        raw_cx = ((raw_bounds[0] + raw_bounds[2]) / 2.0 - ox) / ident.U
        raw_cy = ((raw_bounds[1] + raw_bounds[3]) / 2.0 - oy) / ident.U
        brush_shifted = Polygon([(sh_cx - 32, sh_cy - 32), (sh_cx + 32, sh_cy - 32), (sh_cx + 32, sh_cy + 32), (sh_cx - 32, sh_cy + 32)])
        brush_raw = Polygon([(raw_cx - 32, raw_cy - 32), (raw_cx + 32, raw_cy - 32), (raw_cx + 32, raw_cy + 32), (raw_cx - 32, raw_cy + 32)])

        orig_vmf_c = ident._vmf_contents
        try:
            # 2a) Legacy ident.json (unshifted region_m, no shifted_m) + brush at shifted pos -> PASS
            legacy_body = {
                "level": 1,
                "entries": [{**ent_unsh, "key": ent_area["key"]}, ent_self],
                "landmarks": [],
                "sha": "legacy_u40",
            }
            ident.write_summary(1, legacy_body)
            ident._vmf_contents = lambda _p: {"brushes": [({"custom/wall"}, brush_shifted, 0.0, 128.0)], "props": [], "entities": []}
            rc_leg = ident.run_check(1, vmf_dummy, "G5")
            _expect(bad, "KIT-U40：run_check 对旧未平移 ident.json 自动兜底平移，平移后位置笔刷直接通过 kit ident", rc_leg == 0, rc_leg)

            # 2b) New ident.json (already shifted with shifted_m) + brush at shifted pos -> PASS (no double-shift!)
            ident.write_summary(1, body_sh)
            rc_new = ident.run_check(1, vmf_dummy, "G5")
            _expect(bad, "KIT-U40：run_check 对已标 shifted_m 的新 ident.json 绝不二次平移，正常通过", rc_new == 0, rc_new)

            # 2c) Anti-cheat: brush placed at un-shifted raw OSM pos -> MUST FAIL
            ident._vmf_contents = lambda _p: {"brushes": [({"custom/wall"}, brush_raw, 0.0, 128.0)], "props": [], "entities": []}
            rc_bad = ident.run_check(1, vmf_dummy, "G5")
            _expect(bad, "KIT-U40 防放水：笔刷留在未平移原位时 kit ident 严格拦下", rc_bad != 0, rc_bad)
        finally:
            ident._vmf_contents = orig_vmf_c

        # 3) ident.describe() exercises outline_shifts in describe() (including distant area.structures)
        sp_desc = json.loads((ld / "spec.json").read_text(encoding="utf-8"))
        if sp_desc.get("areas") and sp_desc["areas"][0].get("data"):
            sp_desc["areas"][0]["data"].setdefault("structures", []).append({
                "outline": oid, "grade": "远景", "height_m": 15, "look": "浅色教学楼",
            })
            (ld / "spec.json").write_text(json.dumps(sp_desc, ensure_ascii=False), encoding="utf-8")
        (ld / "preview.json").write_text(json.dumps({
            "views": [{"id": "v1", "at": [ab[0] - 5.0, ab[1] - 5.0], "yaw_deg": 45.0, "fov_deg": 90.0, "photo": "S0002"}]
        }, ensure_ascii=False), encoding="utf-8")
        desc_rc = ident.describe(1)
        desc_p = ld / "preview" / "prompts.json"
        _expect(bad, "KIT-U40：ident.describe() 正常执行并写出 preview/prompts.json（含 outline_shifts 远景与要素平移）",
                desc_rc == 0 and desc_p.is_file(), (desc_rc, desc_p.is_file()))
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        if hasattr(project.plan, "cache_clear"):
            project.plan.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u41_owner_strict_water_samples_and_band_rings() -> int:
    """KIT-U41 (P-kit-scenery-owner-water-bands-20261224):
    1) scenery.owner() prefers strict interior hits (dist<=1e-3) before falling back to tol=0.6 buffer,
       so an adjacent smaller building never steals faces strictly inside a larger neighbor (while unowned stays None);
    2) scenery.samples() excludes unwalkable deep/hazardous water while preserving walkable bridges/shallow water/land;
    3) scenery._bands() tests true intersection with [near, far] rings so a large building spanning 22-80 m
       satisfies both 0-25 m and 25-60 m, while a tiny sliver or genuinely missing band still fails."""
    import scenery
    import vdesign
    import verify
    from shapely.geometry import LineString, Polygon
    from shapely.prepared import prep

    bad = [0]

    # 1) Adjacent non-overlapping buildings (inter area = 0): strict interior hit beats smaller neighbor's 0.6 m buffer
    p_main = Polygon([(0, 0), (60, 0), (60, 40), (0, 40)])       # area 2400
    p_gate = Polygon([(60, 10), (70, 10), (70, 25), (60, 25)])   # area 150, touches at x=60 (inter area = 0)
    reg_adj = [
        {"id": "structure:main_hall", "kind": "structure", "place": "main",
         "poly": p_main, "pb": prep(p_main.buffer(0.6)), "area": p_main.area, "z0": -8.0, "z1": 25.0},
        {"id": "structure:gate_small", "kind": "structure", "place": "main",
         "poly": p_gate, "pb": prep(p_gate.buffer(0.6)), "area": p_gate.area, "z0": -8.0, "z1": 12.0},
    ]
    # Point at x=59.7 (0.3 m inside main_hall, 0.3 m outside gate_small within 0.6 m buffer) -> MUST belong to main_hall
    o_in_main = scenery.owner(reg_adj, 59.7, 17.5, 5.0, for_face=True, exclude_skybox=True)
    # Point at x=60.3 (strictly inside gate_small) -> MUST belong to gate_small
    o_in_gate = scenery.owner(reg_adj, 60.3, 17.5, 5.0, for_face=True, exclude_skybox=True)
    # Point at x=70.4 (outside both, within 0.6 m buffer of gate_small) -> buffer fallback still resolves to gate_small
    o_buf = scenery.owner(reg_adj, 70.4, 17.5, 5.0, for_face=True, exclude_skybox=True)
    # Point at x=90.0 (unregistered empty ground) -> MUST stay None (N1 anti-cheat)
    o_none = scenery.owner(reg_adj, 90.0, 17.5, 5.0, for_face=True, exclude_skybox=True)
    _expect(bad, "KIT-U41：邻接无重叠双建筑严格命中优先（小门楼不靠 0.6 m 缓冲抢主馆内部面），外墙缓冲回退与无主 None 保持不变",
            (o_in_main or {}).get("id") == "structure:main_hall"
            and (o_in_gate or {}).get("id") == "structure:gate_small"
            and (o_buf or {}).get("id") == "structure:gate_small"
            and o_none is None,
            (o_in_main, o_in_gate, o_buf, o_none))

    # 2) samples() excludes unwalkable deep_water while preserving walkable bridge, paving, and shallow_water
    spec_water = {
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [],
        "areas": [{
            "id": "lake_area",
            "data": {
                "area": [[0, 0], [100, 0], [100, 40], [0, 40]],
                "elev_m": 0.0,
                "ground": [
                    {"id": "g_deep", "surface": "deep_water", "polys": [[[0, 0], [50, 0], [50, 40], [0, 40]]]},
                    {"id": "g_bridge", "surface": "paving", "polys": [[[20, 14], [36, 14], [36, 26], [20, 26]]]},
                    {"id": "g_shallow", "surface": "shallow_water", "polys": [[[50, 0], [75, 0], [75, 40], [50, 40]]]},
                    {"id": "g_land", "surface": "paving", "polys": [[[75, 0], [100, 0], [100, 40], [75, 40]]]},
                ],
            },
        }],
    }
    ds_w = vdesign.Design(spec_water, [])
    md_empty = type("MdEmpty", (), {"solids": lambda self: []})()
    dec_w = {
        "scene_ray_step_m": 10.0,
        "scene_shelter_m": 6.0,
        "ground_types": [
            {"id": "deep_water", "walkable": False, "hazard": {"trigger": "trigger_hurt", "damage": 200, "damagetype": 16384}},
            {"id": "shallow_water", "walkable": True},
            {"id": "paving", "walkable": True},
        ],
    }
    pts_w, _ = scenery.samples(md_empty, ds_w, dec_w)
    pts_m = [(p[0] / scenery.U, p[1] / scenery.U) for p in pts_w]
    has_deep_only = any(x < 50.0 and not (20.0 <= x <= 36.0 and 14.0 <= y <= 26.0) for x, y in pts_m)
    has_bridge = any(20.0 <= x <= 36.0 and 14.0 <= y <= 26.0 for x, y in pts_m)
    has_shallow = any(50.0 <= x <= 75.0 for x, y in pts_m)
    has_land = any(x > 75.0 for x, y in pts_m)
    _expect(bad, "KIT-U41：室外采样跳过不可站立深水（walkable=False），严格保留桥面、浅水与铺装采样点",
            (not has_deep_only) and has_bridge and has_shallow and has_land, pts_m)

    # 3) _bands() ring intersection: building spanning 20-80 m satisfies BOTH 0-25 m and 25-60 m;
    #    tiny 0.4 m poke past 25 m does NOT satisfy 25-60 m; genuinely missing 60-120 m still fails.
    p_span = Polygon([(20, -25), (80, -25), (80, 25), (20, 25)])     # spans 20..80 m from origin (0, 0)
    p_far = Polygon([(130, -30), (160, -30), (160, 30), (130, 30)])  # in 120..150 m
    reg_span = [
        {"id": "structure:big_span", "kind": "structure", "type": "building", "poly": p_span, "z0": 0.0, "z1": 16.0},
        {"id": "structure:far_bldg", "kind": "structure", "type": "building", "poly": p_far, "z0": 0.0, "z1": 20.0},
    ]
    dec_b = {
        "scene_depth_bands_m": [25, 60, 120, 150],
        "scene_segment_min_deg": 3,
        "scene_near_band_min_deg": 10,
        "scene_near_band_min_h_m": 3.0,
    }
    rep_b = verify.Report()
    scenery._bands(None, rep_b, reg_span, [[0.0, 0.0, 64.0]], [], LineString([(0, 0), (10, 0)]), dec_b)
    miss_bands = [f.get("band") or f["what"] for f in rep_b.findings if f["check"] == "N2"]
    _expect(bad, "KIT-U41：_bands 按环带交集判段——横跨 20–80 m 大楼覆盖 0–25/25–60/60–120 m，全 4 段通过",
            miss_bands == [], miss_bands)

    # Anti-cheat: building from 10..25.4 m (tiny 0.4 m sliver in 25-60 m, width 2 m -> deg < 10°) MUST fail 25-60 m
    p_sliver = Polygon([(10, -1), (25.4, -1), (25.4, 1), (10, 1)])
    reg_sliver = [
        {"id": "structure:sliver_bldg", "kind": "structure", "type": "building", "poly": p_sliver, "z0": 0.0, "z1": 12.0},
    ]
    rep_sl = verify.Report()
    scenery._bands(None, rep_sl, reg_sliver, [[0.0, 0.0, 64.0]], [], LineString([(0, 0), (10, 0)]), dec_b)
    sl_msgs = [f["what"] for f in rep_sl.findings if f["check"] == "N2"]
    _expect(bad, "KIT-U41 防放水：仅伸进 25–60 m 环带 0.4 m 边角（角宽不足）与真缺环带仍照报 N2",
            any("25–60 m" in m for m in sl_msgs) and any("60–120 m" in m for m in sl_msgs), sl_msgs)
    return bad[0]


def test_u42_elevated_ground_and_broad_plaza_band() -> int:
    """KIT-U42 (P-kit-elevated-ground-and-plaza-band-20261224):
    1) Elevated ground (elev_m > area_min_elev + 0.6) claims its own solid support side faces up to elev_m + 0.6,
       while unregistered walls rising above the deck or on flat ground STILL return None (N1 anti-cheat);
    2) Broad open plaza/lawn (>=2000 m^2, inscribed diameter >=40 m, with material) defers 0-25 m ONLY when
       the 25-60 m band has real enclosing buildings/tree_lines; narrow streets and unenclosed plazas still fail."""
    import numpy as np
    import scenery
    import vdesign
    import verify
    from shapely.geometry import LineString, Polygon
    from shapely.prepared import prep

    bad = [0]
    U_s = scenery.U

    # 1) Elevated steps / deck support side face ownership & anti-cheat
    spec_el = {
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [],
        "areas": [{
            "id": "a_steps",
            "data": {
                "area": [[0, 0], [40, 0], [40, 40], [0, 40]],
                "elev_m": 0.15,
                "ground": [
                    {"id": "g_low", "surface": "paving", "material": "custom/paving", "elev_m": 0.15,
                     "polys": [[[0, 0], [20, 0], [20, 40], [0, 40]]]},
                    {"id": "g_deck", "surface": "paving", "material": "custom/paving", "elev_m": 4.95,
                     "polys": [[[20, 0], [40, 0], [40, 40], [20, 40]]]},
                ],
            },
        }],
    }
    ds_el = vdesign.Design(spec_el, [])
    reg_el = scenery.registry(ds_el)
    r_low = next(r for r in reg_el if r["id"] == "ground:g_low")
    r_deck = next(r for r in reg_el if r["id"] == "ground:g_deck")
    _expect(bad, "KIT-U42：仅高出基准地面 >0.6 m 的高台标 is_elevated=True 并记录 support_z0，平地保持 False",
            (not r_low["is_elevated"]) and r_deck["is_elevated"] and r_deck["support_z0"] <= 0.0, (r_low, r_deck))

    # Build 3 vertical world faces:
    # f0: solid support side wall of g_deck from z=0.15..4.95 m -> MUST belong to ground:g_deck
    # f1: unregistered tall wall ON TOP of g_deck from z=4.95..8.0 m -> MUST return None (N1 anti-cheat!)
    # f2: unregistered tall fence ON FLAT g_low from z=0.15..3.0 m -> MUST return None (N1 anti-cheat!)
    ctrs = np.array([
        [20.2 * U_s, 20.0 * U_s, 2.5 * U_s],
        [25.0 * U_s, 20.0 * U_s, 6.5 * U_s],
        [10.0 * U_s, 20.0 * U_s, 1.6 * U_s],
    ])
    los = np.array([
        [20.2 * U_s, 18.0 * U_s, 0.15 * U_s],
        [25.0 * U_s, 18.0 * U_s, 4.95 * U_s],
        [10.0 * U_s, 18.0 * U_s, 0.15 * U_s],
    ])
    his = np.array([
        [20.2 * U_s, 22.0 * U_s, 4.95 * U_s],
        [25.0 * U_s, 22.0 * U_s, 8.0 * U_s],
        [10.0 * U_s, 22.0 * U_s, 3.0 * U_s],
    ])
    tris_el = type("TrisEl", (), {
        "obj": [None, None, None],
        "ctr": ctrs, "lo": los, "hi": his,
        "vert": np.array([True, True, True]),
        "kind": ["face", "face", "face"],
    })()
    own_side = scenery._owner_at(tris_el, reg_el, 0)
    own_above = scenery._owner_at(tris_el, reg_el, 1)
    own_flat = scenery._owner_at(tris_el, reg_el, 2)
    _expect(bad, "KIT-U42：高台支撑侧壁归属抬高地面，高出台面的违建挡墙与平地未登记围挡仍返回 None（零放水）",
            (own_side or {}).get("id") == "ground:g_deck" and own_above is None and own_flat is None,
            (own_side, own_above, own_flat))

    # 2) Broad open plaza 0-25 m rule + anti-cheat (narrow street & unenclosed plaza)
    dec_b = {
        "scene_depth_bands_m": [25, 60, 120, 150],
        "scene_segment_min_deg": 3,
        "scene_near_band_min_deg": 10,
        "scene_near_band_min_h_m": 3.0,
    }
    p_plaza = Polygon([(-35, -35), (35, -35), (35, 35), (-35, 35)])  # 70x70 = 4900 m^2, inscribed diam = 70 m
    p_bldg_ring1 = Polygon([(36, -30), (65, -30), (65, 30), (36, 30)])  # in 25..60 m
    p_bldg_ring2 = Polygon([(70, -40), (110, -40), (110, 40), (70, 40)])  # in 60..120 m
    p_bldg_ring3 = Polygon([(125, -40), (145, -40), (145, 40), (125, 40)])  # in 120..150 m
    reg_plaza_ok = [
        {"id": "ground:plaza", "kind": "ground", "area_id": "plaza_a", "surface": "paved", "material": "custom/plaza",
         "poly": p_plaza, "pb": prep(p_plaza.buffer(0.6)), "area": p_plaza.area, "z0": -0.5, "z1": 3.0},
        {"id": "structure:b1", "kind": "structure", "type": "building", "poly": p_bldg_ring1, "z0": 0.0, "z1": 16.0},
        {"id": "structure:b2", "kind": "structure", "type": "building", "poly": p_bldg_ring2, "z0": 0.0, "z1": 16.0},
        {"id": "structure:b3", "kind": "structure", "type": "building", "poly": p_bldg_ring3, "z0": 0.0, "z1": 16.0},
    ]
    rep_ok = verify.Report()
    scenery._bands(None, rep_ok, reg_plaza_ok, [[0.0, 0.0, 64.0]], [], LineString([(0, 0), (10, 0)]), dec_b)
    _expect(bad, "KIT-U42：宽大开阔广场（>=2000m², 内切径>=40m）且 25–60m 已围合时放行 0–25m 首段",
            not [f for f in rep_ok.findings if f["check"] == "N2"], rep_ok.findings)

    # Anti-cheat A: Same 70x70 plaza, but NO 25-60 m enclosure -> MUST fail BOTH 0-25 m and 25-60 m
    reg_plaza_empty = [r for r in reg_plaza_ok if r["id"] != "structure:b1"]
    rep_emp = verify.Report()
    scenery._bands(None, rep_emp, reg_plaza_empty, [[0.0, 0.0, 64.0]], [], LineString([(0, 0), (10, 0)]), dec_b)
    emp_msgs = [f["what"] for f in rep_emp.findings if f["check"] == "N2"]
    _expect(bad, "KIT-U42 防放水：四周无 25–60 m 围合的空广场绝不豁免 0–25 m",
            any("0–25 m" in m for m in emp_msgs) and any("25–60 m" in m for m in emp_msgs), emp_msgs)

    # Anti-cheat B: Long narrow street (24 m wide x 150 m long = 3600 m^2, inscribed diam 24 m < 40 m) -> MUST fail 0-25 m
    p_street = Polygon([(-75, -12), (75, -12), (75, 12), (-75, 12)])
    reg_street = [
        {"id": "ground:street", "kind": "ground", "area_id": "st_a", "surface": "paved", "material": "custom/road",
         "poly": p_street, "pb": prep(p_street.buffer(0.6)), "area": p_street.area, "z0": -0.5, "z1": 3.0},
        *reg_plaza_ok[1:],
    ]
    rep_st = verify.Report()
    scenery._bands(None, rep_st, reg_street, [[0.0, 0.0, 64.0]], [], LineString([(0, 0), (10, 0)]), dec_b)
    st_msgs = [f["what"] for f in rep_st.findings if f["check"] == "N2"]
    _expect(bad, "KIT-U42 防放水：面积虽大但宽度不足 40 m 的狭长街道不按大广场豁免，照报 0–25 m",
            any("0–25 m" in m for m in st_msgs), st_msgs)
    return bad[0]


def test_u44_scenery_elev_cover_omitted_facade_and_sibling_ref() -> int:
    """KIT-U44 (P-kit-scenery-elev-omitted-facade-ref-20261225):
    1) _is_vertical_cover allows registered elevated ground with elev_rel >= near_h (3 m) while rejecting
       flat ground and low platforms (< 3 m);
    2) _registry_design skips grade=='省略' outlines so split parent footprints never trip sky<=12 N4;
    3) _tiers auto-maps un-tiered grade=='外立面' structures by route distance (mid/far) while still
       enforcing brushside/material caps and catching explicit wrong tier;
    4) _ref_exists resolves scenery:<id> registered in sibling areas of the same level (and rejects unknown)."""
    import numpy as np
    import project
    import scenery
    import vdesign
    import verify
    from shapely.geometry import LineString

    bad = [0]

    # 1) _is_vertical_cover positive & anti-cheat
    _expect(bad, "KIT-U44：_is_vertical_cover 放行高出基准 >=3m 的抬高大台阶，拒平地与 <3m 低台",
            scenery._is_vertical_cover({"kind": "ground", "is_elevated": True, "elev_rel": 4.95}, 3.0)
            and not scenery._is_vertical_cover({"kind": "ground", "is_elevated": True, "elev_rel": 2.1}, 3.0)
            and not scenery._is_vertical_cover({"kind": "ground", "is_elevated": False, "elev_rel": 0.0}, 3.0)
            and scenery._is_vertical_cover({"kind": "structure", "z0": 0.0, "z1": 12.0}, 3.0))

    # 2) _registry_design skips grade=='省略' & records elev_rel
    spec_u44 = {
        "layout": {"origin_m": [0.0, 0.0]},
        "structures": [],
        "areas": [{
            "id": "a1",
            "data": {
                "area": [[0, 0], [100, 0], [100, 100], [0, 100]],
                "elev_m": 0.15,
                "structures": [
                    {"outline": "way/parent_omit", "name": "合并总框", "grade": "省略", "note": "已拆分子区",
                     "footprint_m": [[0, 70], [40, 70], [40, 100], [0, 100]]},
                    {"outline": "way/wing_mid", "name": "翼楼中景", "grade": "外立面", "height_m": 18.0,
                     "footprint_m": [[0, 75], [20, 75], [20, 95], [0, 95]]},
                    {"outline": "way/wing_explicit_bad", "name": "错标档位楼", "grade": "外立面", "tier": "near", "height_m": 18.0,
                     "footprint_m": [[30, 75], [50, 75], [50, 95], [30, 95]]},
                ],
                "ground": [
                    {"id": "g_base", "surface": "paving", "material": "custom/p", "elev_m": 0.15,
                     "polys": [[[0, 0], [50, 0], [50, 50], [0, 50]]]},
                    {"id": "g_high", "surface": "paving", "material": "custom/p", "elev_m": 5.10,
                     "polys": [[[50, 0], [80, 0], [80, 50], [50, 50]]]},
                ],
            },
        }],
    }
    reg_u44 = scenery.registry(vdesign.Design(spec_u44, []))
    ids_u44 = {r["id"] for r in reg_u44}
    r_high = next(r for r in reg_u44 if r["id"] == "ground:g_high")
    _expect(bad, "KIT-U44：_registry_design 跳过 grade=='省略' 合并轮廓并准确记录高台 elev_rel",
            "structure:way/parent_omit" not in ids_u44
            and "structure:way/wing_mid" in ids_u44
            and abs(r_high["elev_rel"] - 4.95) < 0.01, (ids_u44, r_high.get("elev_rel")))

    # 3) _tiers auto-maps un-tiered grade=='外立面' at 75 m to mid (PASS with 25 faces),
    #    while catching explicit wrong tier ('near' at 75 m)
    U_s = scenery.U
    kinds, fids, mats, ctrs, nzs, los, his = [], [], [], [], [], [], []
    for i in range(25):
        kinds.append("face"); fids.append(i); mats.append("custom/wall")
        pt = np.array([10.0 * U_s, 85.0 * U_s, (2.0 + i * 0.6) * U_s])
        ctrs.append(pt); nzs.append(0.0)
        los.append(np.array([0.0, 75.0 * U_s, 0.0])); his.append(np.array([20.0 * U_s, 95.0 * U_s, 18.0 * U_s]))
    tris_t = type("TrisU44", (), {
        "n": len(kinds), "kind": kinds, "fid": np.array(fids), "mat": mats,
        "ctr": np.array(ctrs), "nz": np.array(nzs), "lo": np.array(los), "hi": np.array(his),
    })()
    dec_t = {
        "scene_depth_bands_m": [25, 60, 120],
        "near_object_brushsides_max": 260,
        "mid_object_brushsides_max": 120,
        "far_object_brushsides_max": 12,
        "object_materials_max": {"near": 12, "mid": 6, "far": 4},
        "scene_size_tol": 0.25,
        "scene_footprint_tol": 0.30,
        "far_group_brushsides_max": [100, 240],
    }
    rep_t = verify.Report()
    scenery._tiers(None, rep_t, tris_t, reg_u44, LineString([(0, 0), (100, 0)]), dec_t)
    n4_t = [f["what"] for f in rep_t.findings if f["check"] == "N4"]
    _expect(bad, "KIT-U44：未显式写 tier 的外立面按距自动定档 mid 通过（25 面 <= 120），显式写错 tier='near' 仍报 N4",
            not any("way/wing_mid" in m for m in n4_t)
            and any("way/wing_explicit_bad" in m and "应当是 mid" in m for m in n4_t), n4_t)

    # 4) _ref_exists resolves sibling area scenery:<id> within same level, rejects unknown
    tmp = Path(tempfile.mkdtemp(prefix="kit_u44_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# u44\n", encoding="utf-8")
        adir = tmp / "design" / "detail" / "L05" / "areas"
        adir.mkdir(parents=True)
        (adir / "a-north.json").write_text(json.dumps({
            "id": "a-north", "level": 5,
            "scenery": [{"id": "sc_shared_forest", "type": "tree_line"}],
        }, ensure_ascii=False), encoding="utf-8")
        cur_spec = {"id": "b-bridge", "level": 5, "scenery": [{"id": "sc_local_bush"}], "structures": [], "ground": []}
        (adir / "b-bridge.json").write_text(json.dumps(cur_spec, ensure_ascii=False), encoding="utf-8")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        _expect(bad, "KIT-U44：_ref_exists 允许 views.sees 引用同关兄弟开放区 scenery:<id>，且仍拦截不存在的引用",
                scenery._ref_exists(cur_spec, "scenery:sc_local_bush")
                and scenery._ref_exists(cur_spec, "scenery:sc_shared_forest")
                and not scenery._ref_exists(cur_spec, "scenery:sc_nonexistent"))
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u43_trivial_fix_whitelist() -> int:
    """KIT-U43: --trivial-fix mechanical field-level whitelist, anti-cheat guards, REVIEW-LOG & dashboard/brief audit."""
    import contextlib
    import io
    import subprocess
    import time
    import manage
    import ops
    import project

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u43_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        _wr = project.wr

        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp, check=True)

        ld = tmp / "design" / "detail" / "L01"
        (ld / "structures").mkdir(parents=True, exist_ok=True)
        (ld / "areas").mkdir(parents=True, exist_ok=True)
        (tmp / "design" / "plan" / "levels").mkdir(parents=True, exist_ok=True)
        (tmp / "work" / "L01").mkdir(parents=True, exist_ok=True)
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")

        _wr(tmp / "design" / "plan" / "levels" / "L01.json", {"level": 1, "name": "TestL01"})
        _wr(tmp / "design" / "plan" / "campaign.json", {"levels": [{"id": "L01", "name": "TestL01"}]})
        (tmp / "design" / "REVIEW-LOG.md").write_text("# 评审与拍板记录\n", encoding="utf-8")
        _wr(tmp / "issues.json", [
            {"id": "G-triv-01", "status": "待开修订", "what": "五类极小机械白名单纠错测试"},
            {"id": "G-closed-01", "status": "已修复", "what": "已关闭条目测试"},
            {"id": "G-auth-01", "status": "待开修订", "quote": "同意修改"},
        ])

        base_struct = {
            "id": "b_hall",
            "grade": "完整",
            "interiors": [
                {
                    "id": "in_guard",
                    "space": "s_guard",
                    "is": "值班室",
                    "accept": ["值班室", "保安室"],
                    "must": ["监控台"],
                    "items": [
                        {
                            "id": "chk_desk",
                            "type": "feature",
                            "ask": "画面里能看到值班监控台吗？",
                            "expect": "yes",
                        }
                    ],
                }
            ],
            "objects": [
                {
                    "id": "obj_tank",
                    "kind": "item_spawn",
                    "what": "空钢瓶摆件",
                    "items": [],
                    "at_m": [2.0, 3.0, 0.0],
                },
                {
                    "id": "obj_med",
                    "kind": "item_spawn",
                    "what": "医疗包补给点",
                    "items": ["first_aid_kit"],
                    "at_m": [4.0, 3.0, 0.0],
                },
            ],
            "note": "初始备注",
        }
        base_area = {
            "id": "a_yard",
            "structures": [
                {"outline": "o_far_a", "grade": "远景"},
                {"outline": "o_far_b", "grade": "远景", "height_m": 12.0},
            ],
            "scenery": [
                {"id": "sc_hedge", "kind": "hedge", "h_m": 0},
            ],
            "vista_sectors": [{"id": "vs_1", "bearing": [0, 90], "sees": ["scenery:sc_hedge"]}],
            "note": "开放区初稿",
        }
        sp = ld / "structures" / "b_hall.json"
        ap = ld / "areas" / "a_yard.json"
        spec_p = ld / "spec.json"
        _wr(sp, base_struct)
        _wr(ap, base_area)
        _wr(spec_p, {
            "level": 1,
            "structures": [{"id": "b_hall", "data": base_struct}],
            "areas": [{"id": "a_yard", "data": base_area}],
        })
        time.sleep(0.05)
        _wr(ld / "structures" / "b_hall.check.json", {"failed": 0, "passed": 5})
        _wr(ld / "areas" / "a_yard.check.json", {"failed": 0, "passed": 5})
        _wr(ld / "spec.check.json", {"failed": 0, "passed": 5})
        _wr(ld / "BLIND-REVIEW.json", {"ok": True, "summary": "pass"})
        _wr(ld / "PREVIEW-REVIEW.json", {"skipped": "fixture preview skipped"})

        subprocess.run(["git", "add", "."], cwd=tmp, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=tmp, check=True)

        # Negative 1: unapproved unit must reject --trivial-fix
        rejected_unapproved = False
        try:
            manage.approve(["L01/structures/b_hall"], "未拍板测试", trivial_fix="G-triv-01")
        except project.KitError as err:
            rejected_unapproved = "尚未首次拍板" in str(err)
        _expect(bad, "KIT-U43：尚未首次拍板的单元禁用 --trivial-fix", rejected_unapproved)

        # Initial regular approvals
        manage.approve(["L01/structures/b_hall", "L01/areas/a_yard", "L01/D6"], "首次拍板")
        subprocess.run(["git", "add", "."], cwd=tmp, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "approved"], cwd=tmp, check=True)

        # Negative 2: mutual exclusion with --fix-of & closed issue rejected
        rejected_mutex = False
        try:
            manage.approve(["L01/structures/b_hall"], "互斥", fix_of="G-auth-01", trivial_fix="G-triv-01")
        except project.KitError as err:
            rejected_mutex = "互斥" in str(err)
        _expect(bad, "KIT-U43：--fix-of 与 --trivial-fix 互斥拦截", rejected_mutex)

        rejected_closed = False
        try:
            manage.approve(["L01/structures/b_hall"], "已关条目", trivial_fix="G-closed-01")
        except project.KitError as err:
            rejected_closed = "未关闭" in str(err)
        _expect(bad, "KIT-U43：已关闭条目禁止用于 --trivial-fix", rejected_closed)

        # Helper to touch clean checks
        def _refresh_checks(failed_struct: int = 0) -> None:
            time.sleep(0.05)
            _wr(ld / "structures" / "b_hall.check.json", {"failed": failed_struct, "passed": 5})
            _wr(ld / "areas" / "a_yard.check.json", {"failed": 0, "passed": 5})
            _wr(ld / "spec.check.json", {"failed": 0, "passed": 5})

        # Positive: all 5 allowed categories together across structure + area + D6
        mod_struct = json.loads(json.dumps(base_struct))
        # Cat 2: ask rewrite + valid feature_target
        mod_struct["interiors"][0]["items"][0]["ask"] = "画面中是否可见带监控屏的控制台？"
        mod_struct["interiors"][0]["items"][0]["feature_target"] = {"box_m": [[1.0, 1.0, 0.5], [2.5, 2.0, 1.8]]}
        # Cat 3: controlled accept additions (1 compound stem + 1 valid + morpheme)
        mod_struct["interiors"][0]["accept"] = ["值班室", "保安室", "值班登记室", "保安+门卫"]
        # Cat 4: static objects[].kind item_spawn -> prop when items empty
        mod_struct["objects"][0]["kind"] = "prop"
        mod_struct["objects"][0].pop("items", None)
        mod_struct["objects"][0]["what"] = "静态空钢瓶摆件"
        # Cat 5: note / src metadata
        mod_struct["note"] = "补充审图来源"
        mod_struct["src"] = "ref:site_photo_01"

        mod_area = json.loads(json.dumps(base_area))
        # Cat 1: empty/0 height_m and h_m filled with positive value
        mod_area["structures"][0]["height_m"] = 18.0
        mod_area["scenery"][0]["h_m"] = 2.4
        mod_area["note"] = "补齐漏填远景建筑与灌木高度"

        _wr(sp, mod_struct)
        _wr(ap, mod_area)
        _wr(spec_p, {
            "level": 1,
            "structures": [{"id": "b_hall", "data": mod_struct}],
            "areas": [{"id": "a_yard", "data": mod_area}],
        })

        # Negative 3: stale or failing .check.json must block --trivial-fix
        _refresh_checks(failed_struct=1)
        rejected_fail_chk = False
        try:
            manage.approve(["L01/structures/b_hall"], "失败核验拦截", trivial_fix="G-triv-01")
        except project.KitError as err:
            rejected_fail_chk = "核验未通过" in str(err)
        _expect(bad, "KIT-U43：核验报告 failed > 0 时禁止 --trivial-fix", rejected_fail_chk)

        # Now refresh clean checks and approve all 3 units (including L01/D6 without redoing BLIND-REVIEW)
        _refresh_checks(failed_struct=0)
        manage.approve(["L01/structures/b_hall", "L01/areas/a_yard", "L01/D6"], "5类白名单联测", trivial_fix="G-triv-01")
        apprs = manage.approvals()
        _expect(bad, "KIT-U43：5 类合法极小纠错全部放行落章且 mode=trivial_fix",
                all(apprs.get(u, {}).get("mode") == "trivial_fix" for u in ("L01/structures/b_hall", "L01/areas/a_yard", "L01/D6")))
        rlog_txt = (tmp / "design" / "REVIEW-LOG.md").read_text(encoding="utf-8")
        _expect(bad, "KIT-U43：REVIEW-LOG.md 自动写入 [规则自动纠错] 与改动摘要",
                "[规则自动纠错] L01/structures/b_hall" in rlog_txt
                and "[规则自动纠错] L01/areas/a_yard" in rlog_txt
                and "trivial_fix:G-triv-01" in rlog_txt)

        # Verify ops.trivial_fixes_for + dashboard + brief audit surfacing
        tf_items = ops.trivial_fixes_for(tmp, "L01")
        _expect(bad, "KIT-U43：ops.trivial_fixes_for 收集到本关 3 条规则自动纠错记录", len(tf_items) == 3)
        buf_dash = io.StringIO()
        with contextlib.redirect_stdout(buf_dash):
            ops.dashboard(as_json=True)
        dash_data = json.loads(buf_dash.getvalue())
        _expect(bad, "KIT-U43：dashboard JSON 暴露本关 trivial_fixes 审计清单",
                len((dash_data.get("levels") or [{}])[0].get("trivial_fixes") or []) == 3)
        buf_brief = io.StringIO()
        with contextlib.redirect_stdout(buf_brief):
            ops.brief("controller", 1)
        _expect(bad, "KIT-U43：brief(controller, L01) 提醒 G9 交付汇总规则自动纠错",
                "规则自动纠错汇总" in buf_brief.getvalue() and "G-triv-01" in buf_brief.getvalue())

        # Commit the clean state so subsequent negative tests diff against it
        subprocess.run(["git", "add", "."], cwd=tmp, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "after_trivial_ok"], cwd=tmp, check=True)

        def _expect_rejected(desc: str, unit: str, path_to_write: Path, mutated: dict, orig: dict) -> None:
            _wr(path_to_write, mutated)
            _refresh_checks(failed_struct=0)
            blocked = False
            try:
                manage.approve([unit], desc, trivial_fix="G-triv-01")
            except project.KitError:
                blocked = True
            _wr(path_to_write, orig)
            _refresh_checks(failed_struct=0)
            _expect(bad, f"KIT-U43 反例拦截：{desc}", blocked)

        # Negative 4: changing an already-filled non-empty height_m (12 -> 30)
        bad_h = json.loads(json.dumps(mod_area))
        bad_h["structures"][1]["height_m"] = 30.0
        _expect_rejected("禁止修改已有非空 height_m（12->30）", "L01/areas/a_yard", ap, bad_h, mod_area)

        # Negative 5: accept adding unrelated generic word ("办公室" for "值班室")
        bad_acc_gen = json.loads(json.dumps(mod_struct))
        bad_acc_gen["interiors"][0]["accept"].append("办公室")
        _expect_rejected("禁止向 accept 塞入异根泛词", "L01/structures/b_hall", sp, bad_acc_gen, mod_struct)

        # Negative 6: accept deleting original word or adding >2 words
        bad_acc_del = json.loads(json.dumps(mod_struct))
        bad_acc_del["interiors"][0]["accept"].remove("保安室")
        _expect_rejected("禁止删除原 accept 词", "L01/structures/b_hall", sp, bad_acc_del, mod_struct)

        bad_acc_many = json.loads(json.dumps(mod_struct))
        bad_acc_many["interiors"][0]["accept"].extend(["值班小室", "保安值班室", "值班岗亭"])
        _expect_rejected("禁止单次向 accept 追加超过 2 条", "L01/structures/b_hall", sp, bad_acc_many, mod_struct)

        # Negative 7: touching vista_sectors / items.expect / objects[].at_m / non-empty item_spawn / adding element
        bad_vista = json.loads(json.dumps(mod_area))
        bad_vista["vista_sectors"][0]["sees"].append("structure:b_hall")
        _expect_rejected("禁止修改 vista_sectors", "L01/areas/a_yard", ap, bad_vista, mod_area)

        bad_exp = json.loads(json.dumps(mod_struct))
        bad_exp["interiors"][0]["items"][0]["expect"] = "no"
        _expect_rejected("禁止修改 interiors.items.expect", "L01/structures/b_hall", sp, bad_exp, mod_struct)

        bad_med = json.loads(json.dumps(mod_struct))
        bad_med["objects"][1]["kind"] = "prop"
        _expect_rejected("禁止改带实质 items 补给点的 kind", "L01/structures/b_hall", sp, bad_med, mod_struct)

        bad_pos = json.loads(json.dumps(mod_struct))
        bad_pos["objects"][0]["at_m"] = [9.0, 3.0, 0.0]
        _expect_rejected("禁止修改 objects[].at_m 坐标", "L01/structures/b_hall", sp, bad_pos, mod_struct)

        bad_add = json.loads(json.dumps(mod_struct))
        bad_add["objects"].append({"id": "obj_new", "kind": "prop", "at_m": [1, 1, 0]})
        _expect_rejected("禁止新增 objects 集合元素", "L01/structures/b_hall", sp, bad_add, mod_struct)
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def _make_vtf_bytes(w: int, h: int, hi_fmt: int = 13, mips: int = 6, flags: int = 0,
                    v1: int = 7, v2: int = 4, pad_bytes: int = 0) -> bytes:
    hdr = bytearray(64)
    hdr[0:4] = b"VTF\0"
    hdr[4:8] = int(v1).to_bytes(4, "little")
    hdr[8:12] = int(v2).to_bytes(4, "little")
    hdr[12:16] = (64).to_bytes(4, "little")
    hdr[16:18] = int(w).to_bytes(2, "little")
    hdr[18:20] = int(h).to_bytes(2, "little")
    hdr[20:24] = int(flags).to_bytes(4, "little")
    hdr[52:56] = int(hi_fmt).to_bytes(4, "little", signed=True)
    hdr[56] = int(mips) & 0xFF
    if pad_bytes > 0:
        hdr.extend(b"\x00" * pad_bytes)
    return bytes(hdr)


def test_u45_engine_budget_gates() -> int:
    """KIT-U45: R2 VTF/pack/VRAM/orphan, C4 entity warn & prop_dynamic misuse, M1 .phy hulls & unique family, N5 veg breakdown."""
    import io, zipfile
    import numpy as np
    import scenery, verify

    bad = [0]

    def _mk_ctx(overrides=None):
        ov = dict(overrides or {})
        starts = verify.starts()
        def dec(k):
            if k in ov:
                return ov[k]
            return starts[k]["start"] if "start" in starts[k] else starts[k].get("value")
        return type("CtxU45", (), {"rep": verify.Report(), "dec": staticmethod(dec), "level": 1, "vmf_path": None})()

    class _FakeEnt(dict):
        def __init__(self, d, outputs=None):
            super().__init__(d)
            self.outputs = list(outputs or [])
        def __getitem__(self, k):
            return self.get(k, "")

    def _mk_zip(files: dict):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
            for k, v in files.items():
                zf.writestr(k, v)
        buf.seek(0)
        zf = zipfile.ZipFile(buf, "r")
        pak = {i.filename.lower().replace("\\", "/"): i for i in zf.infolist()}
        return zf, pak

    # 1. R2: VTF size / format / mipmap + pack/VRAM + orphan pak assets
    files_bad = {
        "materials/custom/wall_ok.vmt": b'LightmappedGeneric { "$basetexture" "custom/wall_ok" }',
        "materials/custom/wall_ok.vtf": _make_vtf_bytes(1024, 1024, hi_fmt=13, mips=11),
        "materials/custom/trim_ok.vmt": b'LightmappedGeneric { "$basetexture" "custom/trim_ok" }',
        "materials/custom/trim_ok.vtf": _make_vtf_bytes(2048, 2048, hi_fmt=15, mips=12),
        "materials/custom/sign_small.vmt": b'LightmappedGeneric { "$basetexture" "custom/sign_small" }',
        "materials/custom/sign_small.vtf": _make_vtf_bytes(256, 256, hi_fmt=12, mips=9),
        "materials/custom/too_big.vmt": b'LightmappedGeneric { "$basetexture" "custom/too_big" }',
        "materials/custom/too_big.vtf": _make_vtf_bytes(2048, 2048, hi_fmt=13, mips=12),
        "materials/custom/uncomp.vmt": b'LightmappedGeneric { "$basetexture" "custom/uncomp" }',
        "materials/custom/uncomp.vtf": _make_vtf_bytes(512, 512, hi_fmt=12, mips=10),
        "materials/custom/nomip.vmt": b'LightmappedGeneric { "$basetexture" "custom/nomip" }',
        "materials/custom/nomip.vtf": _make_vtf_bytes(512, 512, hi_fmt=13, mips=1, flags=0x0100),
        "materials/custom/orphan_unused.vtf": _make_vtf_bytes(512, 512, hi_fmt=13, mips=10),
        "models/custom/orphan_prop.mdl": b"IDST" + b"\x00" * 60,
    }
    zf, pak = _mk_zip(files_bad)
    class _FakeContent:
        def __init__(self, z, p, models_map=None):
            self.zip, self.pak, self._mm = z, p, dict(models_map or {})
        def read(self, path):
            k = path.lower().replace("\\", "/")
            return self.zip.read(self.pak[k]) if k in self.pak else None
        def where(self, path):
            k = path.lower().replace("\\", "/")
            return "pak" if k in self.pak else None
        def model(self, path):
            return self._mm.get(path.lower().replace("\\", "/"))

    ct = _FakeContent(zf, pak)
    md = type("MdU45", (), {
        "content": ct,
        "ents": [_FakeEnt({"classname": "worldspawn", "skyname": ""})],
        "bsp": type("BspU45", (), {"props": [], "textures": [], "overlays": []})(),
    })()
    c = _mk_ctx({"vtf_vram_max_mb": 4.0, "bsp_custom_pack_max_mb": 50.0})
    used_mats = {
        "custom/wall_ok": "笔刷面", "custom/trim_ok": "笔刷面", "custom/sign_small": "笔刷面",
        "custom/too_big": "笔刷面", "custom/uncomp": "笔刷面", "custom/nomip": "笔刷面",
    }
    verify._check_vtf_and_pack_budget(c, md, {}, used_mats, [n for n in pak if n.endswith(".vtf")])
    r2_fails = [f["what"] for f in c.rep.findings if f["check"] == "R2" and f["severity"] == "FAIL"]
    _expect(bad, "KIT-U45 R2：放行 1024 普通贴图、2048 trim 图与 ≤256 字牌，精准拦截超尺寸/未压缩/缺Mipmap/孤儿资源/超显存",
            (not any("wall_ok" in w or "trim_ok" in w or "sign_small" in w for w in r2_fails))
            and any("too_big" in w and "超过上限 1024" in w for w in r2_fails)
            and any("uncomp" in w and "未压缩格式 BGRA8888" in w for w in r2_fails)
            and any("nomip" in w and "缺少 Mipmap" in w for w in r2_fails)
            and any("孤儿资源（1 个 .mdl、1 张 .vtf" in w for w in r2_fails)
            and any("估算显存" in w and "超过硬上限" in w for w in r2_fails),
            str(r2_fails))

    # Clean pack passes with 0 findings
    zf_ok, pak_ok = _mk_zip({
        "materials/custom/wall_ok.vmt": b'LightmappedGeneric { "$basetexture" "custom/wall_ok" }',
        "materials/custom/wall_ok.vtf": _make_vtf_bytes(1024, 1024, hi_fmt=13, mips=11),
    })
    md_ok = type("MdU45Ok", (), {
        "content": _FakeContent(zf_ok, pak_ok),
        "ents": [_FakeEnt({"classname": "worldspawn", "skyname": ""})],
        "bsp": type("BspU45Ok", (), {"props": [], "textures": [], "overlays": []})(),
    })()
    c_ok = _mk_ctx()
    verify._check_vtf_and_pack_budget(c_ok, md_ok, {}, {"custom/wall_ok": "笔刷面"}, ["materials/custom/wall_ok.vtf"])
    _expect(bad, "KIT-U45 R2 正例：合法闭包 DXT1 1024+Mipmap 零报错", len(c_ok.rep.findings) == 0, str(c_ok.rep.findings))

    # 2. C4: prop_dynamic misuse vs legal exemptions (I/O, parent, anim, vanilla NOT_static_ok)
    zf_c4, pak_c4 = _mk_zip({"models/custom/fence.mdl": b"IDST"})
    mm_c4 = {
        "models/vanilla/static_crate.mdl": {"static_ok": True},
        "models/vanilla/phys_box.mdl": {"static_ok": False},
        "models/custom/fence.mdl": {"static_ok": False},
    }
    out_ref = type("OutU45", (), {"target": "io_prop_*"})()
    ents_c4 = [
        _FakeEnt({"classname": "logic_relay", "origin": "0 0 0"}, outputs=[out_ref]),
        # Should FAIL: vanilla static_ok misused as prop_dynamic
        _FakeEnt({"classname": "prop_dynamic", "model": "models/vanilla/static_crate.mdl", "origin": "10 0 0"}),
        # Should FAIL: custom model missing $staticprop used as prop_dynamic_override
        _FakeEnt({"classname": "prop_dynamic_override", "model": "models/custom/fence.mdl", "origin": "20 0 0"}),
        # Should PASS: vanilla NOT_static_ok exempted (avoid C5 deadlock)
        _FakeEnt({"classname": "prop_dynamic_override", "model": "models/vanilla/phys_box.mdl", "origin": "30 0 0"}),
        # Should PASS: targeted by wildcard I/O
        _FakeEnt({"classname": "prop_dynamic", "targetname": "io_prop_01", "model": "models/vanilla/static_crate.mdl", "origin": "40 0 0"}),
        # Should PASS: has parentname
        _FakeEnt({"classname": "prop_dynamic", "parentname": "lift_01", "model": "models/vanilla/static_crate.mdl", "origin": "50 0 0"}),
        # Should PASS: has non-idle animation
        _FakeEnt({"classname": "prop_dynamic", "defaultanim": "spin", "model": "models/vanilla/static_crate.mdl", "origin": "60 0 0"}),
        # Should PASS: has glowstate
        _FakeEnt({"classname": "prop_dynamic", "glowstate": "3", "model": "models/vanilla/static_crate.mdl", "origin": "70 0 0"}),
        # KIT-U49 Should PASS: referenced by func_button.glow
        _FakeEnt({"classname": "func_button", "targetname": "btn_lift", "glow": "lift_btn_panel", "origin": "80 0 0"}),
        _FakeEnt({"classname": "prop_dynamic", "targetname": "lift_btn_panel", "model": "models/vanilla/static_crate.mdl", "origin": "80 0 0"}),
        # KIT-U49 Should PASS: referenced by point_script_use_target.model
        _FakeEnt({"classname": "point_script_use_target", "targetname": "use_t", "model": "script_use_prop", "origin": "90 0 0"}),
        _FakeEnt({"classname": "prop_dynamic", "targetname": "script_use_prop", "model": "models/vanilla/static_crate.mdl", "origin": "90 0 0"}),
        # KIT-U49 Should FAIL: orphan targetname (and self-glow spoofing) MUST NOT be exempted
        _FakeEnt({"classname": "prop_dynamic", "targetname": "orphan_named_prop", "glow": "orphan_named_prop",
                  "model": "models/vanilla/static_crate.mdl", "origin": "100 0 0"}),
    ]
    md_c4 = type("MdC4", (), {"content": _FakeContent(zf_c4, pak_c4, mm_c4), "ents": ents_c4})()
    c_c4 = _mk_ctx()
    verify._check_static_prop_dynamic_misuse(c_c4, md_c4)
    c4_fails = [f["what"] for f in c_c4.rep.findings if f["check"] == "C4" and f["severity"] == "FAIL"]
    _expect(bad, "KIT-U45/U49 C4：拦截纯静态与孤立 targetname 的 prop_dynamic，严格豁免 I/O/glow/script_use_target/parent/动画/发光/原版 NOT_static_ok",
            len(c4_fails) == 2
            and any("static_crate.mdl" in w and "共 2 个" in w for w in c4_fails)
            and any("fence.mdl" in w and "缺 $staticprop" in w for w in c4_fails),
            str(c4_fails))

    # 3. M1: .phy hull/tris limits & unique model family WARN
    uniq_pak = {f"models/custom/rail_edge_{i:04x}.mdl": b"IDST" for i in range(22)}
    uniq_pak["models/custom/bad_phy.mdl"] = b"IDST"
    uniq_pak["models/custom/large_ok_phy.mdl"] = b"IDST"
    zf_m1, pak_m1 = _mk_zip(uniq_pak)
    mm_m1 = {
        "models/custom/bad_phy.mdl": {
            "tris": 500, "hull_lo": np.array([0.0, 0.0, 0.0]), "hull_hi": np.array([40.0, 40.0, 40.0]),
            "phy_stats": {"hull_count": 30, "max_hull_tris": 24, "total_phy_tris": 400},
        },
        "models/custom/large_ok_phy.mdl": {
            "tris": 800, "hull_lo": np.array([0.0, 0.0, 0.0]), "hull_hi": np.array([200.0, 40.0, 40.0]),
            "phy_stats": {"hull_count": 32, "max_hull_tris": 30, "total_phy_tris": 700},
        },
    }
    for i in range(22):
        mm_m1[f"models/custom/rail_edge_{i:04x}.mdl"] = {
            "tris": 60, "hull_lo": np.array([0.0, 0.0, 0.0]), "hull_hi": np.array([32.0, 8.0, 32.0]),
            "phy_stats": {"hull_count": 1, "max_hull_tris": 12, "total_phy_tris": 12},
        }
    props_m1 = [type("P", (), {"model": k, "origin": type("V", (), {"x": 0.0, "y": 0.0, "z": 0.0})()})() for k in uniq_pak]
    md_m1 = type("MdM1", (), {
        "content": _FakeContent(zf_m1, pak_m1, mm_m1),
        "ents": [],
        "bsp": type("BspM1", (), {"props": props_m1, "faces": []})(),
    })()
    c_m1 = _mk_ctx()
    verify.check_models(c_m1, md_m1, None)
    m1_fails = [f["what"] for f in c_m1.rep.findings if f["check"] == "M1" and f["severity"] == "FAIL"]
    m1_warns = [f["what"] for f in c_m1.rep.findings if f["check"] == "M1" and f["severity"] == "WARN"]
    _expect(bad, "KIT-U45 M1：拦截普通模型 30 凸包(>24)，放行大构件 32 凸包(<=40)，并对 22 个同类唯一模型报 WARN",
            len(m1_fails) == 1 and "bad_phy.mdl" in m1_fails[0]
            and len(m1_warns) == 1 and "rail_edge_*" in m1_warns[0],
            f"fails={m1_fails} warns={m1_warns}")

    # 4. N5: vegetation breakdown + >50% cap & >75% veg WARN (and no WARN when <=50% cap)
    mm_n5 = {
        "models/props_foliage/urban_tree_giant01.mdl": {"tris": 10000},
        "models/custom/facade_arch.mdl": {"tris": 2000},
    }
    props_hi = (
        [type("P", (), {"model": "models/props_foliage/urban_tree_giant01.mdl"})() for _ in range(250)]
        + [type("P", (), {"model": "models/custom/facade_arch.mdl"})() for _ in range(100)]
    )
    md_n5 = type("MdN5", (), {
        "content": _FakeContent(zf_ok, pak_ok, mm_n5),
        "bsp": type("BspN5", (), {"props": props_hi})(),
        "visible_models": staticmethod(lambda: []),
        "displacements": staticmethod(lambda: []),
    })()
    rep_n5 = verify.Report()
    scenery._budget(None, rep_n5, md_n5, {"static_prop_tris_max": 4500000, "n5_veg_share_warn": 0.75})
    n5_warns = [f for f in rep_n5.findings if f["check"] == "N5" and f["severity"] == "WARN"]
    _expect(bad, "KIT-U45 N5：静态道具 >50% 上限且植被占 93%(>75%) 触发 WARN 并输出 Top5",
            len(n5_warns) == 1 and n5_warns[0]["veg_share"] > 0.9
            and len(n5_warns[0]["top5_models"]) == 2
            and any("植被/树木" in n for n in rep_n5.notes),
            f"warns={n5_warns} notes={rep_n5.notes}")

    props_lo = [type("P", (), {"model": "models/props_foliage/urban_tree_giant01.mdl"})() for _ in range(20)]
    md_n5_lo = type("MdN5Lo", (), {
        "content": _FakeContent(zf_ok, pak_ok, mm_n5),
        "bsp": type("BspN5Lo", (), {"props": props_lo})(),
        "visible_models": staticmethod(lambda: []),
        "displacements": staticmethod(lambda: []),
    })()
    rep_n5_lo = verify.Report()
    scenery._budget(None, rep_n5_lo, md_n5_lo, {"static_prop_tris_max": 4500000, "n5_veg_share_warn": 0.75})
    _expect(bad, "KIT-U45 N5 防误报：小图总面数未超上限 50% 时即使 100% 是树也不触发 WARN", len(rep_n5_lo.findings) == 0, str(rep_n5_lo.findings))
    # Over-cap N5 FAIL must directly carry vegetation share & Top models in what
    props_over = [type("P", (), {"model": "models/props_foliage/urban_tree_giant01.mdl"})() for _ in range(500)]
    md_n5_over = type("MdN5Over", (), {
        "content": _FakeContent(zf_ok, pak_ok, mm_n5),
        "bsp": type("BspN5Over", (), {"props": props_over})(),
        "visible_models": staticmethod(lambda: []),
        "displacements": staticmethod(lambda: []),
    })()
    rep_n5_over = verify.Report()
    scenery._budget(None, rep_n5_over, md_n5_over, {"static_prop_tris_max": 4500000, "n5_veg_share_warn": 0.75})
    n5_fails = [f for f in rep_n5_over.findings if f["check"] == "N5" and f["severity"] == "FAIL"]
    _expect(bad, "KIT-U45 N5 超上限 FAIL：文案直接附带植被占比与 Top 模型归因（不叠重复 WARN）",
            len(n5_fails) == 1 and "植被/树木占比 100%" in n5_fails[0]["what"] and "Top:" in n5_fails[0]["what"]
            and not any(f["severity"] == "WARN" for f in rep_n5_over.findings),
            str(rep_n5_over.findings))
    return bad[0]


def _make_box_mesh(lo, hi, smooth: bool = False, invert: bool = False):
    """Build a closed box mesh (V, N, UV, T) in Source DX90 CW-from-outside winding."""
    import numpy as np
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    # 6 faces, each quad ordered CW when viewed from outside -> (a, b, c), (a, c, d)
    faces = [
        ([(x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (x1, y0, z1)], (0, 0, 1)),   # +z
        ([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], (0, 0, -1)),  # -z
        ([(x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0)], (1, 0, 0)),   # +x
        ([(x0, y1, z0), (x0, y1, z1), (x0, y0, z1), (x0, y0, z0)], (-1, 0, 0)),  # -x
        ([(x1, y1, z0), (x1, y1, z1), (x0, y1, z1), (x0, y1, z0)], (0, 1, 0)),   # +y
        ([(x0, y0, z0), (x0, y0, z1), (x1, y0, z1), (x1, y0, z0)], (0, -1, 0)),  # -y
    ]
    ctr = np.array([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2], float)
    verts, norms, uvs, tris = [], [], [], []
    for quad, fn in faces:
        base = len(verts)
        for (px, py, pz), (uu, vv) in zip(quad, [(0.0, 1.0), (0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]):
            verts.append([px, py, pz])
            if smooth:
                d = np.array([px, py, pz], float) - ctr
                d /= np.linalg.norm(d) or 1.0
                norms.append(d.tolist())
            else:
                norms.append(list(fn))
            uvs.append([uu, vv])
        if invert:
            tris.append([base, base + 2, base + 1])
            tris.append([base, base + 3, base + 2])
        else:
            tris.append([base, base + 1, base + 2])
            tris.append([base, base + 2, base + 3])
    return (np.array(verts, float), np.array(norms, float), np.array(uvs, float), np.array(tris, np.int64))


def test_u46_model_mesh_quality_and_facade_owner() -> int:
    """KIT-U46: hard-edge smooth, inverted shell, NaN/deg, text UV mirror/repeat, floating WARN, N1 facade cantilever."""
    import io, zipfile
    import numpy as np
    from shapely.geometry import Polygon
    import scenery, verify

    bad = [0]

    class _FakeContent:
        def __init__(self, pak_files, models_map):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
                for k, v in pak_files.items():
                    zf.writestr(k, v)
            buf.seek(0)
            self.zip = zipfile.ZipFile(buf, "r")
            self.pak = {i.filename.lower().replace("\\", "/"): i for i in self.zip.infolist()}
            self._mm = dict(models_map)
        def read(self, path):
            k = path.lower().replace("\\", "/")
            return self.zip.read(self.pak[k]) if k in self.pak else None
        def where(self, path):
            k = path.lower().replace("\\", "/")
            return "pak" if k in self.pak else None
        def model(self, path):
            return self._mm.get(path.lower().replace("\\", "/"))

    def _mk_ctx():
        starts = verify.starts()
        def dec(k):
            return starts[k]["start"] if "start" in starts[k] else starts[k].get("value")
        return type("CtxU46", (), {"rep": verify.Report(), "dec": staticmethod(dec), "level": 1, "vmf_path": None})()

    # Build test meshes
    v_ok, n_ok, uv_ok, t_ok = _make_box_mesh((0, 0, 0), (20, 20, 20), smooth=False, invert=False)
    v_sm, n_sm, uv_sm, t_sm = _make_box_mesh((0, 0, 0), (20, 20, 20), smooth=True, invert=False)
    v_inv, n_inv, uv_inv, t_inv = _make_box_mesh((0, 0, 0), (20, 20, 20), smooth=False, invert=True)
    v_nan = v_ok.copy()
    v_nan[0, 0] = np.nan
    # Degenerate >20 tris
    v_deg = np.vstack([v_ok, np.zeros((3, 3))])
    n_deg = np.vstack([n_ok, np.tile([0.0, 0.0, 1.0], (3, 1))])
    t_deg = np.vstack([t_ok, np.tile([len(v_ok), len(v_ok), len(v_ok) + 1], (25, 1))])
    # Floating non-alpha subpart (base box at z=0..10 + floating box at z=20..30)
    v_b1, n_b1, uv_b1, t_b1 = _make_box_mesh((0, 0, 0), (10, 10, 10), smooth=False)
    v_b2, n_b2, uv_b2, t_b2 = _make_box_mesh((0, 0, 20), (10, 10, 30), smooth=False)
    v_fl = np.vstack([v_b1, v_b2])
    n_fl = np.vstack([n_b1, n_b2])
    t_fl = np.vstack([t_b1, t_b2 + len(v_b1)])
    s_fl = np.zeros(len(t_fl), dtype=np.int64)
    # Alpha leaf subpart at z=20..30 (should NOT trigger floating WARN)
    s_leaf = np.concatenate([np.zeros(len(t_b1), dtype=np.int64), np.ones(len(t_b2), dtype=np.int64)])
    # Long horizontal beam (100 u wide at z=0..4) + vertical picket (z=4..40 at x=22..24, 26 u from beam midpoint/ends)
    # Real geometric distance is 0.0 u -> MUST NOT trigger floating WARN!
    v_beam, n_beam, _, t_beam = _make_box_mesh((0, 0, 0), (100, 4, 4), smooth=False)
    v_pick, n_pick, _, t_pick = _make_box_mesh((22, 1, 4), (24, 3, 40), smooth=False)
    v_fenc = np.vstack([v_beam, v_pick])
    n_fenc = np.vstack([n_beam, n_pick])
    t_fenc = np.vstack([t_beam, t_pick + len(v_beam)])
    s_fenc = np.zeros(len(t_fenc), dtype=np.int64)

    # Text UV: ok Trim Sheet sub-rect [0.1, 0.4]x[0.2, 0.5] (should PASS - no <0.95 clip fail!),
    # mirrored quad (should FAIL T1), tiled quad u in [0, 3] (should FAIL T2)
    v_q = np.array([[0, 0, 0], [0, 0, 20], [20, 0, 20], [20, 0, 0]], float)
    t_q = np.array([[0, 1, 2], [0, 2, 3]], np.int64)
    s_q = np.zeros(2, dtype=np.int64)
    uv_trim_ok = np.array([[0.1, 0.5], [0.1, 0.2], [0.4, 0.2], [0.4, 0.5]], float)
    uv_mirror = np.array([[0.9, 1.0], [0.9, 0.0], [0.1, 0.0], [0.1, 1.0]], float)
    uv_repeat = np.array([[0.0, 1.0], [0.0, 0.0], [3.0, 0.0], [3.0, 1.0]], float)

    pak_files = {
        "models/custom/ok_box.mdl": b"IDST",
        "models/custom/smooth_box_bump.mdl": b"IDST",
        "models/custom/inv_box.mdl": b"IDST",
        "models/custom/nan_box.mdl": b"IDST",
        "models/custom/deg_box.mdl": b"IDST",
        "models/custom/float_box.mdl": b"IDST",
        "models/custom/alpha_tree.mdl": b"IDST",
        "models/custom/fence_beam_picket.mdl": b"IDST",
        "models/custom/sign_trim_ok.mdl": b"IDST",
        "models/custom/sign_mirror.mdl": b"IDST",
        "models/custom/sign_repeat.mdl": b"IDST",
        "materials/custom/bump_mat.vmt": b'VertexLitGeneric { "$basetexture" "custom/a" "$bumpmap" "custom/n" }',
        "materials/custom/leaf_mat.vmt": b'VertexLitGeneric { "$basetexture" "custom/leaf" "$alphatest" "1" }',
        "materials/custom/sign_board.vmt": b'VertexLitGeneric { "$basetexture" "custom/sign_board" }',
    }
    mm = {
        "models/custom/ok_box.mdl": {"tris": len(t_ok), "mesh": (v_ok, t_ok), "mesh_normals": n_ok, "mesh_uvs": uv_ok,
                                     "mesh_material_slots": np.zeros(len(t_ok), dtype=np.int64), "material_skins": [["plain"]], "material_folders": ["custom"]},
        "models/custom/smooth_box_bump.mdl": {"tris": len(t_sm), "mesh": (v_sm, t_sm), "mesh_normals": n_sm, "mesh_uvs": uv_sm,
                                              "mesh_material_slots": np.zeros(len(t_sm), dtype=np.int64), "material_skins": [["bump_mat"]], "material_folders": ["custom"]},
        "models/custom/inv_box.mdl": {"tris": len(t_inv), "mesh": (v_inv, t_inv), "mesh_normals": n_inv, "mesh_uvs": uv_inv,
                                      "mesh_material_slots": np.zeros(len(t_inv), dtype=np.int64), "material_skins": [["plain"]], "material_folders": ["custom"]},
        "models/custom/nan_box.mdl": {"tris": len(t_ok), "mesh": (v_nan, t_ok), "mesh_normals": n_ok, "mesh_uvs": uv_ok,
                                      "mesh_material_slots": np.zeros(len(t_ok), dtype=np.int64), "material_skins": [["plain"]], "material_folders": ["custom"]},
        "models/custom/deg_box.mdl": {"tris": len(t_deg), "mesh": (v_deg, t_deg), "mesh_normals": n_deg, "mesh_uvs": uv_ok,
                                      "mesh_material_slots": np.zeros(len(t_deg), dtype=np.int64), "material_skins": [["plain"]], "material_folders": ["custom"]},
        "models/custom/float_box.mdl": {"tris": len(t_fl), "mesh": (v_fl, t_fl), "mesh_normals": n_fl,
                                        "mesh_material_slots": s_fl, "material_skins": [["plain"]], "material_folders": ["custom"]},
        "models/custom/alpha_tree.mdl": {"tris": len(t_fl), "mesh": (v_fl, t_fl), "mesh_normals": n_fl,
                                         "mesh_material_slots": s_leaf, "material_skins": [["plain", "leaf_mat"]], "material_folders": ["custom"]},
        "models/custom/fence_beam_picket.mdl": {"tris": len(t_fenc), "mesh": (v_fenc, t_fenc), "mesh_normals": n_fenc,
                                                "mesh_material_slots": s_fenc, "material_skins": [["plain"]], "material_folders": ["custom"]},
        "models/custom/sign_trim_ok.mdl": {"tris": 2, "mesh": (v_q, t_q), "mesh_normals": None, "mesh_uvs": uv_trim_ok,
                                           "mesh_material_slots": s_q, "material_skins": [["sign_board"]], "material_folders": ["custom"]},
        "models/custom/sign_mirror.mdl": {"tris": 2, "mesh": (v_q, t_q), "mesh_normals": None, "mesh_uvs": uv_mirror,
                                          "mesh_material_slots": s_q, "material_skins": [["sign_board"]], "material_folders": ["custom"]},
        "models/custom/sign_repeat.mdl": {"tris": 2, "mesh": (v_q, t_q), "mesh_normals": None, "mesh_uvs": uv_repeat,
                                          "mesh_material_slots": s_q, "material_skins": [["sign_board"]], "material_folders": ["custom"]},
    }
    ct = _FakeContent(pak_files, mm)
    props = [type("P", (), {"model": k, "origin": type("V", (), {"x": 0.0, "y": 0.0, "z": 0.0})()})() for k in mm]
    md = type("MdU46", (), {"content": ct, "ents": [], "bsp": type("B", (), {"props": props, "faces": [], "overlays": []})()})()
    c = _mk_ctx()
    seen = {k: [np.zeros(3)] for k in mm}
    verify._check_custom_model_mesh_quality(c, md, seen)
    m1_fails = [f["what"] for f in c.rep.findings if f["check"] == "M1" and f["severity"] == "FAIL"]
    m1_warns = [f["what"] for f in c.rep.findings if f["check"] == "M1" and f["severity"] == "WARN"]
    _expect(bad, "KIT-U46 M1：放行硬边盒/alpha树叶/长横梁插竖杆，拦截 90°平滑(即使有$bumpmap)/内翻水密壳/NaN/退化面，真悬空子件报 WARN",
            (not any("ok_box" in w or "alpha_tree" in w or "fence_beam_picket" in w for w in m1_fails + m1_warns))
            and any("smooth_box_bump" in w and "全局平滑法线" in w for w in m1_fails)
            and any("inv_box" in w and "法线整壳内翻" in w for w in m1_fails)
            and any("nan_box" in w and "NaN/Inf" in w for w in m1_fails)
            and any("deg_box" in w and "零面积退化" in w for w in m1_fails)
            and any("float_box" in w and "孤立悬空" in w for w in m1_warns),
            f"fails={m1_fails} warns={m1_warns}")

    # Text UV checks
    c_uv = _mk_ctx()
    verify._check_model_text_uv(c_uv, md, None, lambda mat: "sign" in mat)
    t1_fails = [f["what"] for f in c_uv.rep.findings if f["check"] == "T1" and f["severity"] == "FAIL"]
    t2_fails = [f["what"] for f in c_uv.rep.findings if f["check"] == "T2" and f["severity"] == "FAIL"]
    _expect(bad, "KIT-U46 T1/T2：兼容 Trim Sheet 子区 [0.1,0.4] 正字牌，精准拦截镜像与跨度 >1.05 重复平铺",
            (not any("sign_trim_ok" in w for w in t1_fails + t2_fails))
            and any("sign_mirror" in w and "UV 镜像" in w for w in t1_fails)
            and any("sign_repeat" in w and "重复平铺" in w for w in t2_fails),
            f"t1={t1_fails} t2={t2_fails}")

    # N1 facade prop_static narrow cantilever owner
    U = scenery.U
    bldg = {"id": "structure:b_main", "kind": "structure", "place": "main",
            "poly": Polygon([(0, 0), (20, 0), (20, 10), (0, 10)]), "area": 200.0, "z0": 0.0, "z1": 12.0}
    reg = [bldg]
    # Canopy protruding 2.5 m south (y in [-2.5, 0.2], z in [3.0, 4.0]) -> should attach to b_main
    own_ok = scenery._structure_facade_owner(reg, np.array([5 * U, -2.5 * U, 3.0 * U]), np.array([10 * U, 0.2 * U, 4.0 * U]))
    # Illegal 10 m corridor touching corner (y in [-10.0, 0.0]) -> >3.5 m cantilever, MUST be rejected!
    own_far = scenery._structure_facade_owner(reg, np.array([5 * U, -10.0 * U, 0.0 * U]), np.array([10 * U, 0.0 * U, 3.0 * U]))
    # Detached prop 2 m away (y in [-3.0, -2.0]) -> attach dist 2.0 > 0.6 m, MUST be rejected!
    own_det = scenery._structure_facade_owner(reg, np.array([5 * U, -3.0 * U, 0.0 * U]), np.array([10 * U, -2.0 * U, 3.0 * U]))
    _expect(bad, "KIT-U46 N1 外挑兜底：放行紧贴且外挑 ≤3.5 m 雨棚，拒绝 10 m 蹭边长廊与脱离 2 m 杂物",
            (own_ok is bldg) and (own_far is None) and (own_det is None),
            f"ok={own_ok is not None} far={own_far is not None} det={own_det is not None}")

    # Check blind_feature_blender single-process batch code syntax
    bf_path = Path(__file__).resolve().parents[1] / "blind_feature_blender.py"
    bf_src = bf_path.read_text(encoding="utf-8")
    compile(bf_src, str(bf_path), "exec")
    _expect(bad, "KIT-U46 blind_feature_blender：已升级为单进程批渲且语法有效",
            "batch.json" in bf_src and "workbench_batch.py" in bf_src and bf_src.count("subprocess.run(") == 1)
    return bad[0]


def test_u47_asset_routing_mesh_generator_and_docs() -> int:
    """KIT-U47: G0/G2/G3/G5/G7 routing & visual closure docs + mesh_generator unique-lock contract validation."""
    import project, gtools
    from project import KIT, KitError

    bad = [0]
    g0 = (KIT / "references/steps/G0-art-standard.md").read_text(encoding="utf-8")
    g2 = (KIT / "references/steps/G2-references.md").read_text(encoding="utf-8")
    g3 = (KIT / "references/steps/G3-geometry.md").read_text(encoding="utf-8")
    g5 = (KIT / "references/steps/G5-look.md").read_text(encoding="utf-8")
    g7 = (KIT / "references/steps/G7-environment.md").read_text(encoding="utf-8")
    sub = (KIT / "references/subagents.md").read_text(encoding="utf-8")

    _expect(bad, "KIT-U47 G0：已废除一维瀑布、写入 A/B/C/D 默认路由及 mesh_generator 唯一锁定契约",
            "前一层够用就不往后走" not in g0
            and "A 类" in g0 and "B 类" in g0 and "C 类" in g0 and "D 类" in g0
            and "mesh_generator" in g0 and "严禁不同关卡" in g0 and "单进程串行锁" in g0
            and "Brush 不挖洞 ≠ 禁止立体层次" in g0)
    _expect(bad, "KIT-U47 G2/G3：同步改为四类资产路由并破除平面贴纸立面诱导",
            "A/B/C/D" in g2 and "Brush 不挖洞 ≠ 平面贴纸楼" in g3 and "prop_static" in g3)
    _expect(bad, "KIT-U47 G5：包含模块化立面 4 条规范、100% 非 D 类带光 Asset QC 与首关可选 G5a 切片",
            "solid=0" in g5 and "min(2 u, ground_snap_tol_u)" in g5 and "hanging_models" in g5
            and "Asset QC" in g5 and "中性三点光" in g5 and "Standard/sRGB" in g5
            and "FLAT + WORLD cavity + Standard sRGB" in g5 and "G5a" in g5 and "不挂 `stepgate` 全关硬锁" in g5)
    _expect(bad, "KIT-U47 G7/subagents：包含 N5 植被配额/远景豁免 Alpha Card 及 Asset QC 子 agent 隔离",
            "Overdraw" in g7 and "75%" in g7 and "Asset QC" in sub)

    tmp = Path(tempfile.mkdtemp(prefix="kit_u47_"))
    try:
        (tmp / "kit.local.json").write_text(json.dumps({"mesh_generator": None}), encoding="utf-8")
        _expect(bad, "KIT-U47 mesh_generator：null 合法表示全项目禁用", project.mesh_generator_config(tmp) is None)
        (tmp / "kit.local.json").write_text(json.dumps({"mesh_generator": ["python", "adapter.py"]}), encoding="utf-8")
        _expect(bad, "KIT-U47 mesh_generator：非空字符串列表合法返回", project.mesh_generator_config(tmp) == ["python", "adapter.py"])
        for bad_val in ("python adapter.py", [], ["python", ""]):
            (tmp / "kit.local.json").write_text(json.dumps({"mesh_generator": bad_val}), encoding="utf-8")
            rejected = False
            try:
                project.mesh_generator_config(tmp)
            except KitError:
                rejected = True
            _expect(bad, f"KIT-U47 mesh_generator 防放水：拒绝非法值 {bad_val!r}", rejected)
        (tmp / "work").mkdir(parents=True, exist_ok=True)
        (tmp / "work" / "models.json").write_text(json.dumps([
            {"path": "models/custom/sign_ok.mdl", "category": "sign", "size_u": [32, 8, 24], "text_materials": ["custom/sign_*"]},
        ]), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_ok = gtools.model_check(project=tmp)
        _expect(bad, "KIT-U47 gtools model-check：合法 text_materials 列表通过", rc_ok == 0, buf.getvalue())
        (tmp / "work" / "models.json").write_text(json.dumps([
            {"path": "models/custom/sign_bad.mdl", "category": "sign", "size_u": [32, 8, 24], "text_materials": "not_a_list"},
        ]), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_bad = gtools.model_check(project=tmp)
        _expect(bad, "KIT-U47 gtools model-check：非法 text_materials 类型被拦截", rc_bad == 1, buf.getvalue())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u48_optional_mesh_gen_p0_and_doctor() -> int:
    """KIT-U48: P0/G0 conditional mesh_generator guardrails & doctor OPT/INFO non-blocking probe."""
    import manage
    from project import KIT

    bad = [0]
    p0 = (KIT / "references/steps/P0-init.md").read_text(encoding="utf-8")
    g0 = (KIT / "references/steps/G0-art-standard.md").read_text(encoding="utf-8")
    _expect(bad, "KIT-U48 P0：包含可选重型依赖条件触发、硬件门槛、低配平滑回退与不打断前台工作红线",
            "可选重型依赖" in p0 and "12–16 GB" in p0 and "35–40 GB" in p0
            and "平滑回退" in p0 and "绝不阻塞 P0" in p0
            and "kit lock acquire mesh-gen" in p0 and "实时空闲显存" in p0 and "严禁强杀" in p0)
    _expect(bad, "KIT-U48 G0：mesh_generator 契约已回指 P0 硬件前提与不打断前台工作红线",
            "P0-init.md" in g0 and "kit lock acquire mesh-gen" in g0 and "实时空闲显存" in g0 and "严禁强杀" in g0)

    tmp = Path(tempfile.mkdtemp(prefix="kit_u48_"))
    try:
        # 1. No GPU + mesh_generator=null -> zero error, non-blocking
        (tmp / "kit.local.json").write_text(json.dumps({"mesh_generator": None}), encoding="utf-8")
        res_no_gpu = manage._probe_optional_mesh_gen_env(tmp, gpu_query=lambda: None)
        _expect(bad, "KIT-U48 doctor 探测：无独显且 mesh_generator=null 返回零报错",
                res_no_gpu["gpu"] is None and res_no_gpu["mesh_generator_error"] is None
                and res_no_gpu["disk_free_gb"] is not None and "未启用" in res_no_gpu["mesh_generator"],
                str(res_no_gpu))

        # 2. With GPU + locked command list -> reports GPU and locked state
        (tmp / "kit.local.json").write_text(json.dumps({"mesh_generator": ["python", "adapter.py"]}), encoding="utf-8")
        res_gpu = manage._probe_optional_mesh_gen_env(
            tmp, gpu_query=lambda: {"name": "Sample GPU", "total_gb": 16.0, "free_gb": 14.5}
        )
        _expect(bad, "KIT-U48 doctor 探测：有独显且已锁定后端准确回传硬件与状态",
                res_gpu["gpu"]["total_gb"] == 16.0 and res_gpu["mesh_generator_error"] is None
                and "已锁定" in res_gpu["mesh_generator"],
                str(res_gpu))

        # 3. Invalid mesh_generator format -> surfaces error prompt without raising
        (tmp / "kit.local.json").write_text(json.dumps({"mesh_generator": "bad_raw_string"}), encoding="utf-8")
        res_bad = manage._probe_optional_mesh_gen_env(tmp, gpu_query=lambda: None)
        _expect(bad, "KIT-U48 doctor 探测：mesh_generator 格式非法时返回提示且不崩溃",
                res_bad["mesh_generator"] == "格式非法" and bool(res_bad["mesh_generator_error"]),
                str(res_bad))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u50_nested_facade_prop_owner() -> int:
    """KIT-U50: nested inner structure prop_static facade attribution without touching owner() brush faces."""
    import numpy as np
    from shapely.geometry import Polygon
    import scenery

    bad = [0]
    U = scenery.U
    p_out = Polygon([(0, 0), (40, 0), (40, 40), (0, 40)])
    p_in = Polygon([(8, 8), (32, 8), (32, 32), (8, 32)])
    p_adj = Polygon([(40, 0), (50, 0), (50, 20), (40, 20)])  # adjacent non-nested smaller wing
    r_out = {"id": "structure:base", "kind": "structure", "place": "main",
             "poly": p_out, "pb": p_out.buffer(0.6), "area": p_out.area, "z0": 0.0, "z1": 28.0}
    r_in = {"id": "structure:tower", "kind": "structure", "place": "main",
            "poly": p_in, "pb": p_in.buffer(0.6), "area": p_in.area, "z0": 0.0, "z1": 24.0}
    r_adj = {"id": "structure:wing", "kind": "structure", "place": "main",
             "poly": p_adj, "pb": p_adj.buffer(0.6), "area": p_adj.area, "z0": 0.0, "z1": 12.0}
    reg = [r_out, r_in, r_adj]

    # 1. Positive: 3D pilaster prop_static mounted 0.02 m outside tower south wall (y=7.98, 7.98 m inside base)
    #    owner() returns r_out (strictly contains point), _nested_facade_owner refines to r_in
    o_ok = (20.0, 7.98, 4.0)
    own0 = scenery.owner(reg, *o_ok, exclude_ground=True)
    lo_ok = np.array([19.5 * U, 7.4 * U, 1.0 * U])
    hi_ok = np.array([20.5 * U, 8.0 * U, 18.0 * U])
    own_ref = scenery._nested_facade_owner(reg, own0, o_ok, lo_ok, hi_ok)
    _expect(bad, "KIT-U50 正例：贴附内嵌主体外壁 0.02 m 的 3D prop_static 挂件精准归属内嵌主体（不被外包基底抢走）",
            own0 is r_out and own_ref is r_in, f"own0={own0 and own0['id']} own_ref={own_ref and own_ref['id']}")

    # 2. Negative: brush face (for_face=True) at same point MUST keep owner() unchanged (protects KIT-U41 / N4)
    own_face = scenery.owner(reg, *o_ok, for_face=True, exclude_ground=True)
    _expect(bad, "KIT-U50 反例（笔刷面不串归）：owner(for_face=True) 保持严格命中优先，绝不破坏 N4/KIT-U41",
            own_face is r_out, f"own_face={own_face and own_face['id']}")

    # 3. Negative: excessive cantilever (>3.5 m beyond inner wall) MUST be rejected
    lo_far = np.array([19.5 * U, 3.0 * U, 1.0 * U])  # protrudes 5.0 m south of tower wall y=8
    hi_far = np.array([20.5 * U, 8.0 * U, 6.0 * U])
    own_far = scenery._nested_facade_owner(reg, r_out, o_ok, lo_far, hi_far)
    _expect(bad, "KIT-U50 反例（越界外挑）：超出内嵌主体外壁 >3.5 m 的长挑件不予归属内嵌主体",
            own_far is r_out, f"own_far={own_far and own_far['id']}")

    # 4. Negative: prop closer to outer base boundary than inner tower boundary MUST stay on outer base
    o_outer_wall = (20.0, 0.2, 4.0)
    lo_ow = np.array([19.5 * U, 0.0 * U, 1.0 * U])
    hi_ow = np.array([20.5 * U, 0.5 * U, 6.0 * U])
    own_ow = scenery._nested_facade_owner(reg, r_out, o_outer_wall, lo_ow, hi_ow)
    _expect(bad, "KIT-U50 反例（更近外墙）：贴近外包基底外壁的挂件保持归属外包基底",
            own_ow is r_out, f"own_ow={own_ow and own_ow['id']}")

    # 5. Negative: non-nested adjacent smaller wing (overlap 0) MUST NOT steal prop on outer base
    o_adj_edge = (39.9, 10.0, 4.0)
    lo_ae = np.array([39.5 * U, 9.5 * U, 1.0 * U])
    hi_ae = np.array([40.0 * U, 10.5 * U, 6.0 * U])
    own_ae = scenery._nested_facade_owner(reg, r_out, o_adj_edge, lo_ae, hi_ae)
    _expect(bad, "KIT-U50 反例（非嵌套邻接）：无重叠邻接小翼楼不抢外包主楼上的挂件",
            own_ae is r_out, f"own_ae={own_ae and own_ae['id']}")
    return bad[0]


def test_u51_scenery_struct_true_height() -> int:
    """KIT-U51: registry reads exact top z from design.structs storeys + parapet/roof_boxes (incl. tiers)."""
    import scenery

    bad = [0]
    U = scenery.U
    fp_main = [[0, 0], [30, 0], [30, 20], [0, 20]]
    fp_tier = [[5, 5], [25, 5], [25, 15], [5, 15]]
    fp_far = [[60, 0], [80, 0], [80, 15], [60, 15]]
    design = type("DesU51", (), {
        "spec": {"layout": {"origin_m": [0.0, 0.0]}},
        "structs": {
            "b_main": {
                "origin_hammer": [0.0, 0.0, round(0.15 * U, 2)],
                "data": {
                    "outline": "way/1001",
                    "storeys": [
                        {"level": 1, "elevation_m": 0.0, "height_m": 5.0},
                        {"level": 2, "elevation_m": 5.0, "height_m": 4.5},
                        {"level": 3, "elevation_m": 9.5, "height_m": 4.5},
                        {"level": 4, "elevation_m": 14.0, "height_m": 4.5},
                        {"level": 5, "elevation_m": 18.5, "height_m": 4.5},
                        {"level": 6, "elevation_m": 23.0, "height_m": 4.5},
                        {"level": 7, "elevation_m": 27.5, "height_m": 4.5},
                        {"level": 8, "elevation_m": 32.0, "height_m": 4.6},
                    ],
                    "shell": {
                        "parapet_m": 1.4,
                        "roof_boxes": [{"id": "rb_sky", "h_m": 1.8}],
                        "tiers": [
                            {"outline": "way/1002", "levels": [1, 2, 3], "parapet_m": 1.0},
                        ],
                    },
                },
            }
        },
        "areas": {
            "a1": {
                "id": "a1",
                "data": {
                    "structures": [
                        {"outline": "way/1001", "name": "高楼主体", "grade": "可进入", "levels": "8", "footprint_m": fp_main},
                        {"outline": "way/1002", "name": "三层退台", "grade": "外立面", "levels": "3", "footprint_m": fp_tier},
                        {"outline": "way/2001", "name": "普通远景楼", "grade": "远景", "levels": "6", "footprint_m": fp_far},
                    ],
                    "scenery": [], "ground": [], "fixtures": [],
                },
            }
        },
    })()

    reg = scenery.registry(design)
    by_id = {r["id"]: r for r in reg}
    r_main = by_id["structure:way/1001"]
    r_tier = by_id["structure:way/1002"]
    r_far = by_id["structure:way/2001"]

    # 1. Positive: detailed 8F building main z1 = 0.15 + 36.6 + 1.4 (parapet) = 38.15 m (NOT 8*3.3=26.4 m);
    #    localized roof_box (h_m=1.8 -> 38.55 m) is tracked separately in roof_box_zones (KIT-U53).
    _expect(bad, "KIT-U51/U53 正例（详设高楼）：按 origin_z + storeys + parapet 精确计算主顶 z1=38.15 m",
            abs(r_main["z1"] - 38.15) < 0.02 and r_main["declared_h"] is None,
            f"z1={r_main['z1']}, declared_h={r_main['declared_h']}")
    # 2. Positive: stepped tier gets exact 0.15 + 14.0 + 1.0 = 15.15 m (NOT 3*3.3=9.9 m)
    _expect(bad, "KIT-U51 正例（退台 tiers）：按子层段 levels=[1,2,3] + parapet 精确计算 z1=15.15 m",
            abs(r_tier["z1"] - 15.15) < 0.02, f"z1={r_tier['z1']}")
    # 3. Positive: real top facade & skylight at z=37.5 m now owned by way/1001
    own_ok = scenery.owner(reg, 15.0, 10.0, 37.5, exclude_ground=True)
    _expect(bad, "KIT-U51 正例（高楼面归属）：37.5 m 真实女儿墙/采光顶面归属 way/1001",
            own_ok is r_main, f"own_ok={own_ok and own_ok['id']}")
    # 4. Negative (anti-loophole): illegal over-height brush at z=41.0 m (>38.55+0.6) MUST still return None (report N1)
    own_over = scenery.owner(reg, 15.0, 10.0, 41.0, exclude_ground=True)
    _expect(bad, "KIT-U51 反例（违建超高不放水）：超出设计顶高 41.0 m 违建面仍返回 None 报 N1",
            own_over is None, f"own_over={own_over and own_over['id']}")
    # 5. Negative (compatibility): far building without detailed structure keeps levels * 3.3 = 19.8 m
    _expect(bad, "KIT-U51 反例（无详设远景兼容）：无详设 6 层远景楼沿用 6*3.3=19.8 m",
            abs(r_far["z1"] - 19.8) < 0.02, f"z1={r_far['z1']}")
    return bad[0]


def test_u52_ground_steps_profile_points_z_range() -> int:
    """KIT-U52: ground registry reads steps.z_m / profile.z_m / points.at[*][2] while keeping flat & over-height strict."""
    import numpy as np
    import scenery

    bad = [0]
    U = scenery.U
    design = type("DesU52", (), {
        "spec": {"layout": {"origin_m": [0.0, 0.0]}},
        "structs": {},
        "areas": {
            "a1": {
                "id": "a1",
                "data": {
                    "structures": [], "scenery": [], "fixtures": [],
                    "ground": [
                        {"id": "g_flat", "surface": "paving", "elev_m": 0.15, "material": "m/pave",
                         "polys": [[[0, 0], [40, 0], [40, 20], [0, 20]]]},
                        {"id": "g_steps", "surface": "paving", "material": "m/pave",
                         "steps": {"line": [[10, 20], [10, 35]], "z_m": [0.15, 5.0], "riser_m": 0.15},
                         "polys": [[[0, 20], [20, 20], [20, 35], [0, 35]]]},
                        {"id": "g_ramp", "surface": "road", "material": "m/road",
                         "profile": {"line": [[20, 20], [40, 20]], "z_m": [0.15, 2.5]},
                         "polys": [[[20, 20], [40, 20], [40, 35], [20, 35]]]},
                        {"id": "g_pts", "surface": "grass", "material": "m/grass",
                         "points": {"at": [[40, 0, 0.15], [60, 0, 1.8], [50, 20, 3.2]]},
                         "polys": [[[40, 0], [60, 0], [60, 20], [40, 20]]]},
                    ],
                },
            }
        },
    })()
    reg = scenery.registry(design)
    by_id = {r["id"]: r for r in reg}
    r_flat = by_id["ground:g_flat"]
    r_steps = by_id["ground:g_steps"]
    r_ramp = by_id["ground:g_ramp"]
    r_pts = by_id["ground:g_pts"]

    _expect(bad, "KIT-U52 正例（steps.z_m）：读取 [0.15, 5.0] 正确设置 elev_m=5.0、z1=8.0、is_elevated=True、elev_rel=4.85",
            abs(r_steps["elev_m"] - 5.0) < 1e-3 and abs(r_steps["z1"] - 8.0) < 1e-3
            and r_steps["is_elevated"] is True and abs(r_steps["elev_rel"] - 4.85) < 1e-3,
            str({k: r_steps[k] for k in ("z0", "z1", "elev_m", "elev_rel", "is_elevated", "support_z0")}))
    _expect(bad, "KIT-U52 正例（profile.z_m & points.at）：坡面与测点地面准确读取最大顶标高并标 is_elevated",
            abs(r_ramp["elev_m"] - 2.5) < 1e-3 and r_ramp["is_elevated"] is True
            and abs(r_pts["elev_m"] - 3.2) < 1e-3 and r_pts["is_elevated"] is True,
            f"ramp={r_ramp['elev_m']} pts={r_pts['elev_m']}")
    _expect(bad, "KIT-U52 反例（平地不变）：普通平地 g_flat 保持 is_elevated=False、elev_rel=0.0",
            r_flat["is_elevated"] is False and abs(r_flat["elev_rel"]) < 1e-3, str(r_flat["is_elevated"]))

    # Verify _owner_at for vertical faces:
    # tri 0: tall step riser/side wall (z=1.0..4.8 m) inside g_steps -> MUST belong to g_steps
    # tri 1: illegal wall above g_steps top (z=5.0..7.5 m, hi=7.5 > 5.0+0.6) -> MUST return None (N1)
    # tri 2: illegal wall on flat g_flat (z=0.15..2.5 m) -> MUST return None (N1)
    ctr = np.array([[10.0 * U, 28.0 * U, 3.8 * U], [10.0 * U, 28.0 * U, 6.2 * U], [10.0 * U, 10.0 * U, 1.3 * U]], float)
    lo = np.array([[10.0 * U, 28.0 * U, 1.0 * U], [10.0 * U, 28.0 * U, 5.0 * U], [10.0 * U, 10.0 * U, 0.15 * U]], float)
    hi = np.array([[10.0 * U, 28.0 * U, 4.8 * U], [10.0 * U, 28.0 * U, 7.5 * U], [10.0 * U, 10.0 * U, 2.5 * U]], float)
    tris = type("TrisU52", (), {
        "obj": [None, None, None], "ctr": ctr, "lo": lo, "hi": hi,
        "vert": np.array([True, True, True], bool), "kind": ["face", "face", "face"],
    })()
    own_step = scenery._owner_at(tris, reg, 0)
    own_over = scenery._owner_at(tris, reg, 1)
    own_flat = scenery._owner_at(tris, reg, 2)
    _expect(bad, "KIT-U52 竖面归属：大台阶 4.8 m 支撑侧壁归属 g_steps；超顶 7.5 m 违建墙与平地围挡均返回 None（零放水）",
            own_step is r_steps and own_over is None and own_flat is None,
            f"step={own_step and own_step['id']} over={own_over and own_over['id']} flat={own_flat and own_flat['id']}")
    return bad[0]


def test_u53_scenery_roofbox_local_zone() -> int:
    """KIT-U53: localized roof_box height zones prevent central skylights from stealing taller adjacent gatehouse faces."""
    import scenery

    bad = [0]
    U = scenery.U
    # Main building (0..40 x 0..40, main roof 0.6 + 22.5 + 1.1 = 24.2 m) with central skylight rect [10,10,30,30] h_m=2.5 (top 25.6 m)
    # Adjacent taller gatehouse (40..50 x 10..30, top 28.8 m) shares the east edge x=40.
    # Non-zero layout origin_m=[100, -50] verifies coordinate shifting of roof_box_zones.
    design = type("DesU53", (), {
        "ox": 100.0, "oy": -50.0,
        "spec": {"layout": {"origin_m": [100.0, -50.0]}},
        "structs": {
            "lib_main": {
                "origin_hammer": [0.0, 0.0, round(0.6 * U, 2)],
                "data": {
                    "outline": "way/8001",
                    "frame": {"origin": [100.0, -50.0], "u_angle_deg": 0.0},
                    "storeys": [{"level": lv, "elevation_m": (lv - 1) * 4.5, "height_m": 4.5} for lv in range(1, 6)],
                    "shell": {
                        "parapet_m": 1.1,
                        "roof_boxes": [{"id": "rb_skylight", "rect": [10.0, 10.0, 30.0, 30.0], "h_m": 2.5}],
                    },
                },
            }
        },
        "areas": {
            "a1": {
                "id": "a1",
                "data": {
                    "structures": [
                        {"outline": "way/8001", "name": "主馆", "grade": "可进入", "levels": "5", "height_m": 23.6,
                         "footprint_m": [[100, -50], [140, -50], [140, -10], [100, -10]]},
                        {"outline": "way/8002", "name": "门楼", "grade": "可进入", "levels": "6", "height_m": 28.8,
                         "footprint_m": [[140, -40], [150, -40], [150, -20], [140, -20]]},
                    ],
                    "scenery": [], "ground": [], "fixtures": [],
                },
            }
        },
    })()
    reg = scenery.registry(design)
    by_id = {r["id"]: r for r in reg}
    r_main = by_id["structure:way/8001"]
    r_gh = by_id["structure:way/8002"]

    _expect(bad, "KIT-U53 主楼顶高：z1 收紧为主楼顶 24.2 m（不平摊中央采光顶），并登记局部 roof_box_zones",
            abs(r_main["z1"] - 24.2) < 0.02 and len(r_main.get("roof_box_zones") or []) == 1
            and abs(r_main["roof_box_zones"][0][2] - 25.6) < 0.02,
            f"z1={r_main['z1']}, rbz={len(r_main.get('roof_box_zones') or [])}")

    # 1. Positive: central skylight face at map coords (20, 20, 25.55 m) MUST belong to r_main
    own_sky = scenery.owner(reg, 20.0, 20.0, 25.55, for_face=True, exclude_ground=True)
    _expect(bad, "KIT-U53 正例（局部采光顶归属）：中央天窗区 (20, 20, 25.55 m) 精准归属主馆",
            own_sky is r_main, f"own_sky={own_sky and own_sky['id']}")

    # 2. Negative: taller adjacent gatehouse wall at shared edge (40.0, 20.0, 25.33 m) MUST belong to gatehouse, NOT main
    own_gh = scenery.owner(reg, 40.0, 20.0, 25.33, for_face=True, exclude_ground=True)
    _expect(bad, "KIT-U53 反例（邻栋门楼不被抢面）：共边处 25.33 m 门楼竖面归属更高门楼，不被主馆借天窗抢走",
            own_gh is r_gh, f"own_gh={own_gh and own_gh['id']}")

    # 3. Negative (anti-loophole): illegal over-height face at perimeter outside skylight (3.0, 20.0, 25.5 m) MUST return None (N1)
    own_illegal = scenery.owner(reg, 3.0, 20.0, 25.5, for_face=True, exclude_ground=True)
    _expect(bad, "KIT-U53 反例（非屋顶盒区违建不放水）：主馆边沿非采光顶区域 25.5 m 违建面返回 None 报 N1",
            own_illegal is None, f"own_illegal={own_illegal and own_illegal['id']}")
    return bad[0]


def test_u54_mega_plaza_bands() -> int:
    """KIT-U54: mega ceremonial plaza (inscribed diameter >= 100 m) lets 60-120 m enclosure cover 0-60 m; strict anti-loophole."""
    import numpy as np
    from shapely.geometry import Polygon
    import scenery, verify

    bad = [0]
    U = scenery.U
    dec = {"scene_depth_bands_m": [25, 60, 120, 150], "scene_segment_min_deg": 5, "scene_near_band_min_deg": 10, "scene_near_band_min_h_m": 3.0}
    pt_center = [np.array([0.0, 0.0, 64.0])]
    ring_bldg_65_135 = {"id": "structure:b_ring", "kind": "structure", "type": "building", "place": "main",
                        "poly": Polygon([(65, -40), (140, -40), (140, 40), (65, 40)]), "z0": 0.0, "z1": 30.0}

    # 1. Positive: mega plaza 140x140 m (area 19600 m², inscribed diameter 140 m >= 100 m) with 60-120/120-150 m enclosure -> 0 FAIL
    reg_mega_ok = [
        {"id": "ground:g_mega", "kind": "ground", "area_id": "plaza", "surface": "paving", "material": "m/stone",
         "poly": Polygon([(-70, -70), (70, -70), (70, 70), (-70, 70)]), "z0": -0.5, "z1": 3.0},
        ring_bldg_65_135,
    ]
    rep_ok = verify.Report()
    scenery._bands(None, rep_ok, reg_mega_ok, pt_center, [], None, dec)
    _expect(bad, "KIT-U54 正例（超大礼仪广场）：内切径 140 m >= 100 m 且 60–120 m 有效围合时承接 0–60 m，零报错",
            len(rep_ok.findings) == 0, str([f["what"] for f in rep_ok.findings]))

    # 2. Negative: medium plaza 80x80 m (inscribed diameter 80 m < 100 m) missing 25-60 m MUST still fail 0-25 & 25-60
    reg_med = [
        {"id": "ground:g_med", "kind": "ground", "area_id": "plaza", "surface": "paving", "material": "m/stone",
         "poly": Polygon([(-40, -40), (40, -40), (40, 40), (-40, 40)]), "z0": -0.5, "z1": 3.0},
        ring_bldg_65_135,
    ]
    rep_med = verify.Report()
    scenery._bands(None, rep_med, reg_med, pt_center, [], None, dec)
    med_bands = [f.get("band") for f in rep_med.findings]
    _expect(bad, "KIT-U54 反例（中型广场不放水）：内切径 80 m < 100 m 缺 25–60 m 时仍硬拦 0–25 m 与 25–60 m",
            [0.0, 25.0] in med_bands and [25.0, 60.0] in med_bands, str(med_bands))

    # 3. Negative: unenclosed mega void 140x140 m with NO 60-120 m building/tree_line MUST still fail all bands
    reg_empty = [
        {"id": "ground:g_mega", "kind": "ground", "area_id": "plaza", "surface": "paving", "material": "m/stone",
         "poly": Polygon([(-70, -70), (70, -70), (70, 70), (-70, 70)]), "z0": -0.5, "z1": 3.0},
    ]
    rep_empty = verify.Report()
    scenery._bands(None, rep_empty, reg_empty, pt_center, [], None, dec)
    empty_bands = [f.get("band") for f in rep_empty.findings]
    _expect(bad, "KIT-U54 反例（无围合超大空地不放水）：四周无 60–120 m 围合时 0–25/25–60/60–120 m 全部硬拦",
            [0.0, 25.0] in empty_bands and [25.0, 60.0] in empty_bands and [60.0, 120.0] in empty_bands,
            str(empty_bands))
    return bad[0]


def test_u55_n4_declared_h_with_roofboxes() -> int:
    """KIT-U55: N4 aligns height benchmark with detailed structure storeys + max(parapet, roof_boxes) without base_z."""
    import numpy as np
    from shapely.geometry import LineString
    import scenery, verify

    bad = [0]
    U = scenery.U
    design = type("DesU55", (), {
        "ox": 0.0, "oy": 0.0,
        "spec": {"layout": {"origin_m": [0.0, 0.0]}},
        "structs": {
            "b_shop": {
                "origin_hammer": [0.0, 0.0, round(0.6 * U, 2)],
                "data": {
                    "outline": "way/9001",
                    "frame": {"origin": [0.0, 0.0], "u_angle_deg": 0.0},
                    "storeys": [{"level": lv, "elevation_m": (lv - 1) * 4.5, "height_m": 4.5} for lv in range(1, 4)],
                    "shell": {
                        "parapet_m": 1.2,
                        "roof_boxes": [{"id": "rb_vault", "rect": [10.0, 5.0, 30.0, 15.0], "h_m": 2.5}],
                    },
                },
            },
        },
        "areas": {
            "a1": {
                "id": "a1",
                "data": {
                    "structures": [
                        {"outline": "way/9001", "name": "商业街", "grade": "可进入", "levels": "3", "height_m": 13.5,
                         "footprint_m": [[0, 0], [40, 0], [40, 20], [0, 20]]},
                        {"outline": "way/9002", "name": "无详设远景楼", "grade": "远景", "levels": "4", "height_m": 12.0,
                         "footprint_m": [[100, 0], [120, 0], [120, 20], [100, 20]]},
                    ],
                    "scenery": [], "ground": [], "fixtures": [],
                },
            }
        },
    })()
    reg = scenery.registry(design)
    by_id = {r["id"]: r for r in reg}
    r_shop = by_id["structure:way/9001"]
    r_far = by_id["structure:way/9002"]

    _expect(bad, "KIT-U55 struct_design_h：详设商业街记录纯结构总高 13.5+2.5=16.0 m（不含 origin_z 0.6 m），无详设远景为 None",
            abs((r_shop.get("struct_design_h") or 0.0) - 16.0) < 1e-3 and r_far.get("struct_design_h") is None,
            f"shop={r_shop.get('struct_design_h')} far={r_far.get('struct_design_h')}")

    dec = {
        "scene_depth_bands_m": [25, 60, 120, 150],
        "play_object_brushsides_max": 12000, "near_object_brushsides_max": 320,
        "mid_object_brushsides_max": 120, "far_object_brushsides_max": 40, "sky_object_brushsides_max": 12,
        "object_materials_max": {"play": 64, "near": 12, "mid": 6, "far": 3},
        "scene_size_tol": 0.10, "scene_footprint_tol": 0.15, "far_group_brushsides_max": [100, 240],
    }
    route = LineString([(0.0, -5.0), (40.0, -5.0)])

    def _mk_tris(specs):
        # specs: [(x0, y0, z0, x1, y1, z1, mat, fid)]
        lo = np.array([[s[0] * U, s[1] * U, s[2] * U] for s in specs], float)
        hi = np.array([[s[3] * U, s[4] * U, s[5] * U] for s in specs], float)
        ctr = 0.5 * (lo + hi)
        n = len(specs)
        return type("TrisU55", (), {
            "n": n, "kind": ["face"] * n, "lo": lo, "hi": hi, "ctr": ctr,
            "nz": np.zeros(n, float), "mat": [s[6] for s in specs], "fid": [s[7] for s in specs],
        })()

    # 1. Positive: shop built accurately (0..15.3 m perimeter + 15.3..16.6 m rb_vault inside roof_box_zone), far built 0..12.0 m -> 0 N4
    tris_ok = _mk_tris([
        (0.0, 0.0, 0.0, 40.0, 20.0, 15.3, "m/wall", 1),
        (10.0, 5.0, 15.3, 30.0, 15.0, 16.6, "m/skylight", 2),
        (100.0, 0.0, 0.0, 120.0, 20.0, 12.0, "m/far", 3),
    ])
    rep_ok = verify.Report()
    scenery._tiers(None, rep_ok, tris_ok, reg, route, dec)
    _expect(bad, "KIT-U55 正例：带合法 roof_boxes 详设楼实测 16.6 m（vs 16.0 m，+3.8% <= 10%）与远景楼 12.0 m 全过 N4",
            len(rep_ok.findings) == 0, str([f["what"] for f in rep_ok.findings]))

    # 2. Negative: detailed building built too short (12.0 m vs 16.0 m, -25%) AND far building built too short (9.0 m vs 12.0 m, -25%) -> both FAIL N4
    tris_short = _mk_tris([
        (0.0, 0.0, 0.0, 40.0, 20.0, 12.0, "m/wall", 1),
        (100.0, 0.0, 0.0, 120.0, 20.0, 9.0, "m/far", 2),
    ])
    rep_short = verify.Report()
    scenery._tiers(None, rep_short, tris_short, reg, route, dec)
    fails_s = [f["what"] for f in rep_short.findings if f["check"] == "N4"]
    _expect(bad, "KIT-U55 反例（整楼偏矮/无详设远景）：详设楼建矮至 12 m 与远景楼建矮至 9 m 均照常报 N4",
            any("way/9001" in w and "设计高 16.0 m" in w for w in fails_s)
            and any("way/9002" in w and "设计高 12.0 m" in w for w in fails_s),
            str(fails_s))

    # 3. Negative (anti-loophole): illegal over-height face OUTSIDE roof_box_zone at (3.0, 10.0, 16.5 m) still rejected by owner() -> N1
    own_oob = scenery.owner(reg, 3.0, 10.0, 16.5, for_face=True, exclude_ground=True)
    _expect(bad, "KIT-U55 反例（非屋顶盒区违建不放水）：非拱顶区 16.5 m 违建面仍由 owner() 返回 None 报 N1",
            own_oob is None, f"own_oob={own_oob and own_oob['id']}")
    return bad[0]


def test_u56_open_shallow_water_bands() -> int:
    """KIT-U56: open shallow water (connected water >=2000 m2, inscribed diameter >=40 m) lets 25-60 m cover 0-25 m."""
    import numpy as np
    from shapely.geometry import Polygon
    import scenery, verify

    bad = [0]
    dec = {"scene_depth_bands_m": [25, 60, 120, 150], "scene_segment_min_deg": 5, "scene_near_band_min_deg": 10, "scene_near_band_min_h_m": 3.0}
    pt_shallow = [np.array([0.0, 0.0, 64.0])]
    ring_grove_30_160 = {"id": "scenery:grove_shore", "kind": "scenery", "type": "tree_line", "place": "main",
                         "poly": Polygon([(30, -40), (160, -40), (160, 40), (30, 40)]), "z0": 0.0, "z1": 12.0}

    # 1. Positive: shallow strip (-5..10 x -30..30, 900 m2) connected to adjacent deep lake (-65..-5 x -30..30, 3600 m2)
    #    Union is 75x60 m (4500 m2, inscribed diameter 60 m >= 40 m) + 25-60 m enclosure -> 0-25 m covered, 0 FAIL
    reg_lake_ok = [
        {"id": "ground:g_shallow", "kind": "ground", "area_id": "lake_e", "surface": "water", "material": "m/water_s",
         "poly": Polygon([(-5, -30), (10, -30), (10, 30), (-5, 30)]), "z0": -0.5, "z1": 2.5},
        {"id": "ground:g_deep", "kind": "ground", "area_id": "lake_w", "surface": "water", "material": "m/water_d",
         "poly": Polygon([(-65, -30), (-5, -30), (-5, 30), (-65, 30)]), "z0": -2.0, "z1": 2.5},
        ring_grove_30_160,
    ]
    rep_ok = verify.Report()
    scenery._bands(None, rep_ok, reg_lake_ok, pt_shallow, [], None, dec)
    _expect(bad, "KIT-U56 正例（开阔浅水湖滩）：连通水面 >=2000 m² 且内切径 60 m >= 40 m，25–60 m 围合承接 0–25 m",
            len(rep_ok.findings) == 0, str([f["what"] for f in rep_ok.findings]))

    # 2. Negative: narrow canal 20x200 m (area 4000 m2, inscribed diameter 20 m < 40 m) -> MUST still fail 0-25 m
    reg_canal = [
        {"id": "ground:g_canal", "kind": "ground", "area_id": "canal", "surface": "water", "material": "m/water_s",
         "poly": Polygon([(-10, -100), (10, -100), (10, 100), (-10, 100)]), "z0": -0.5, "z1": 2.5},
        ring_grove_30_160,
    ]
    rep_canal = verify.Report()
    scenery._bands(None, rep_canal, reg_canal, pt_shallow, [], None, dec)
    canal_bands = [f.get("band") for f in rep_canal.findings]
    _expect(bad, "KIT-U56 反例（窄河沟不放水）：虽面积 4000 m² 但内切径 20 m < 40 m，仍硬拦 0–25 m",
            [0.0, 25.0] in canal_bands, str(canal_bands))

    # 3. Negative: open lake with NO 25-60 m enclosure -> MUST still fail 0-25 m & 25-60 m
    reg_empty_lake = [
        {"id": "ground:g_shallow", "kind": "ground", "area_id": "lake_e", "surface": "water", "material": "m/water_s",
         "poly": Polygon([(-5, -30), (10, -30), (10, 30), (-5, 30)]), "z0": -0.5, "z1": 2.5},
        {"id": "ground:g_deep", "kind": "ground", "area_id": "lake_w", "surface": "water", "material": "m/water_d",
         "poly": Polygon([(-65, -30), (-5, -30), (-5, 30), (-65, 30)]), "z0": -2.0, "z1": 2.5},
    ]
    rep_empty = verify.Report()
    scenery._bands(None, rep_empty, reg_empty_lake, pt_shallow, [], None, dec)
    empty_bands = [f.get("band") for f in rep_empty.findings]
    _expect(bad, "KIT-U56 反例（无围合空湖不放水）：四周无 25–60 m 围合时 0–25 m 与 25–60 m 全部硬拦",
            [0.0, 25.0] in empty_bands and [25.0, 60.0] in empty_bands, str(empty_bands))
    return bad[0]


def test_u57_n6_ground_top_material_band() -> int:
    """KIT-U57: N6 地面顶面材质检查限标高窄带、剔除被上层路面盖死的底层垫板、严格轮廓归属并按开放区独立报错。"""
    import numpy as np
    import scenery, verify
    from shapely.geometry import Polygon

    bad = [0]
    U = scenery.U
    dec = {"ground_material_mismatch_max": 0.2}

    def _make_tris(quads):
        # quads: list of (x0, y0, x1, y1, z_m, mat)
        verts, mats, kinds = [], [], []
        for x0, y0, x1, y1, zm, mat in quads:
            p0 = [x0 * U, y0 * U, zm * U]
            p1 = [x1 * U, y0 * U, zm * U]
            p2 = [x1 * U, y1 * U, zm * U]
            p3 = [x0 * U, y1 * U, zm * U]
            verts.append([p0, p1, p2])
            verts.append([p0, p2, p3])
            mats.extend([mat, mat])
            kinds.extend(["face", "face"])
        V = np.asarray(verts, float) if verts else np.zeros((0, 3, 3), float)
        t = type("_FakeTris", (), {})()
        t.V = V
        t.mat = mats
        t.kind = kinds
        t.n = len(V)
        t.nz = np.ones(t.n, float)
        t.ctr = V.mean(1) if t.n else np.zeros((0, 3), float)
        t.lo = V.min(1) if t.n else np.zeros((0, 3), float)
        t.hi = V.max(1) if t.n else np.zeros((0, 3), float)
        return t

    def _g_entry(aid, gid, poly, z_lo, z_hi, mat):
        return {
            "id": f"ground:{gid}", "kind": "ground", "area_id": aid,
            "poly": poly, "pb": poly.buffer(0.6), "area": poly.area,
            "z0": z_lo - 0.5, "z1": z_hi + 3.0,
            "elev_lo_m": z_lo, "elev_m": z_hi,
            "surface": "paved", "material": mat,
        }

    p_a = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    p_b = Polygon([(20, 0), (30, 0), (30, 10), (20, 10)])
    p_steps = Polygon([(40, 0), (50, 0), (50, 10), (40, 10)])
    reg = [
        _g_entry("area_a", "G_paving", p_a, 0.15, 0.15, "m/paving"),
        _g_entry("area_b", "G_paving", p_b, 0.15, 0.15, "m/paving"),
        _g_entry("area_c", "G_steps", p_steps, 0.15, 3.0, "m/stone"),
    ]

    # 1. Positive: area_a has valid top paving@0.18 covering hidden soil@0.15, plus high window@1.69/ceiling@3.10
    #    and a buffer-only wrong face at x=-0.3 (outside p_a); area_c steps have valid m/stone at z=0.5/1.5/2.8.
    #    Negative: area_b (same ground id G_paving) has exposed uncovered soil@0.15 -> ONLY area_b must fail.
    tris_mix = _make_tris([
        (0, 0, 10, 10, 0.18, "m/paving"),      # area_a visible top
        (0, 0, 10, 10, 0.15, "m/soil"),        # area_a hidden base slab directly under paving@0.18
        (2, 2, 8, 8, 0.65, "m/floor_band"),    # area_a high band (> elev+0.25)
        (2, 2, 8, 8, 1.69, "m/window"),        # area_a high window sill
        (2, 2, 8, 8, 3.10, "m/ceiling_light"), # area_a high light
        (-0.5, 0, -0.1, 10, 0.18, "m/wrong"),  # outside p_a strict poly, inside 0.6 m buffer
        (20, 0, 30, 10, 0.15, "m/soil"),       # area_b EXPOSED soil (nothing above it)
        (40, 0, 50, 3, 0.50, "m/stone"),       # area_c variable-z steps ok
        (40, 3, 50, 6, 1.50, "m/stone"),       # area_c variable-z steps ok
        (40, 6, 50, 10, 2.80, "m/stone"),      # area_c variable-z steps ok
    ])
    rep1 = verify.Report()
    scenery._check_ground_top_materials(rep1, "N6", tris_mix, reg, dec)
    grounds_bad = [f.get("ground") for f in rep1.findings]
    _expect(bad, "KIT-U57 正反例（高空件/遮挡底层/缓冲不误报 + 裸露底土独立按开放区拦截）",
            grounds_bad == ["area_b/ground:G_paving"], str(grounds_bad))

    # 2. Negative: variable-elevation steps with wrong material inside [z_lo, z_hi] must fail
    tris_bad_steps = _make_tris([
        (40, 0, 50, 3, 0.50, "m/wrong"),
        (40, 3, 50, 6, 1.50, "m/wrong"),
        (40, 6, 50, 10, 2.80, "m/stone"),
    ])
    rep2 = verify.Report()
    scenery._check_ground_top_materials(rep2, "N6", tris_bad_steps, reg, dec)
    grounds_bad2 = [f.get("ground") for f in rep2.findings]
    _expect(bad, "KIT-U57 反例（变标高台阶实铺错材质仍硬拦）",
            grounds_bad2 == ["area_c/ground:G_steps"], str(grounds_bad2))

    # 3. Verify _registry_design preserves elev_lo_m for steps ground
    fake_design = type("_D", (), {
        "structs": {},
        "areas": {"area_c": {"data": {"ground": [{
            "id": "G_steps", "surface": "paving", "material": "m/stone",
            "polys": [[[40, 0], [50, 0], [50, 10], [40, 10]]],
            "steps": {"line": [[40, 0], [40, 10]], "z_m": [0.15, 3.0], "riser_m": 0.15},
        }]}}},
        "spec": {"structures": []},
    })()
    reg_des = scenery._registry_design(fake_design)
    g_rec = [r for r in reg_des if r["kind"] == "ground" and r["id"] == "ground:G_steps"]
    _expect(bad, "KIT-U57 _registry_design 保留变标高 elev_lo_m 与 elev_m",
            len(g_rec) == 1 and abs(g_rec[0].get("elev_lo_m", -1) - 0.15) < 1e-6 and abs(g_rec[0].get("elev_m", -1) - 3.0) < 1e-6,
            str(g_rec))
    return bad[0]


def test_u58_n6_grass_vs_planting_canopy() -> int:
    """KIT-U58: N6 区分可走开阔平草坪与不可走种植台，并计入归属种植区的真实植被模型（严防非植被杂物与空树池放水）。"""
    import numpy as np
    import scenery, verify
    from shapely.geometry import Polygon

    bad = [0]
    U = scenery.U
    dec = {
        "planting_coverage_min": 0.6,
        "ground_types": [
            {"id": "grass", "name": "草地", "walkable": True, "elev_m": 0.15},
            {"id": "planting", "name": "树池和灌木丛", "walkable": False, "elev_m": 0.3},
            {"id": "grass_closed", "name": "禁入草坡", "walkable": False, "elev_m": 0.3},
        ],
    }

    def _g_entry(aid, gid, raw_s, poly, elev=0.15):
        return {
            "id": f"ground:{gid}", "kind": "ground", "area_id": aid,
            "poly": poly, "pb": poly.buffer(0.6), "area": poly.area,
            "z0": elev - 0.5, "z1": elev + 3.0, "elev_lo_m": elev, "elev_m": elev,
            "surface": scenery.canon_surface(raw_s), "raw_surface": raw_s,
            "material": "custom/grass",
        }

    def _fake_md(models):
        # models: list of (model_path, ox_m, oy_m, lo_xy_m, hi_xy_m)
        vms = []
        for mp, ox, oy, (x0, y0), (x1, y1) in models:
            vms.append({
                "src": {"model": mp, "origin": [ox * U, oy * U, 0.3 * U]},
                "lo": np.array([x0 * U, y0 * U, 0.3 * U], float),
                "hi": np.array([x1 * U, y1 * U, 2.5 * U], float),
            })
        return type("_FakeMD", (), {"visible_models": lambda self: vms})()

    p_lawn = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    p_bed_empty = Polygon([(20, 0), (30, 0), (30, 10), (20, 10)])
    p_bed_shrub = Polygon([(40, 0), (50, 0), (50, 10), (40, 10)])
    p_bed_crate = Polygon([(60, 0), (70, 0), (70, 10), (60, 10)])
    p_grass_closed = Polygon([(80, 0), (90, 0), (90, 10), (80, 10)])
    reg = [
        _g_entry("plaza", "G_grass", "grass", p_lawn, 0.15),
        _g_entry("plaza", "G_plant_empty", "planting", p_bed_empty, 0.3),
        _g_entry("plaza", "G_plant_shrub", "planting", p_bed_shrub, 0.3),
        _g_entry("plaza", "G_plant_crate", "planting", p_bed_crate, 0.3),
        _g_entry("plaza", "G_grass_closed", "grass_closed", p_grass_closed, 0.3),
    ]
    md = _fake_md([
        # Real shrub placed directly in G_plant_shrub (owned by ground:G_plant_shrub, not scenery:*) covering 80%
        ("models/props_foliage/urban_bush_01.mdl", 45.0, 5.0, (41.0, 0.0), (49.0, 10.0)),
        # Non-vegetation crate covering 90% of G_plant_crate -> MUST NOT count as canopy
        ("models/props_junk/wood_crate001a.mdl", 65.0, 5.0, (60.5, 0.0), (69.5, 10.0)),
    ])
    rep = verify.Report()
    scenery._check_planting_coverage(rep, "N6", md, reg, reg, dec, cat_map={})
    failed = sorted(f.get("ground") for f in rep.findings)
    _expect(bad, "KIT-U58 正反例：可走草坪免树冠、树池内真实灌木计入覆盖、空树池/禁入草坡/非植被箱子仍硬拦",
            failed == ["plaza/ground:G_grass_closed", "plaza/ground:G_plant_crate", "plaza/ground:G_plant_empty"],
            str(failed))

    # Custom vegetation model identified via models.json cat_map (non-foliage path) must count,
    # while a bush-named model explicitly tagged as furniture in cat_map must NOT count.
    p_cat_ok = Polygon([(100, 0), (110, 0), (110, 10), (100, 10)])
    p_cat_ng = Polygon([(120, 0), (130, 0), (130, 10), (120, 10)])
    reg2 = [
        _g_entry("yard", "G_cat_ok", "planting", p_cat_ok, 0.3),
        _g_entry("yard", "G_cat_ng", "planting", p_cat_ng, 0.3),
    ]
    md2 = _fake_md([
        ("models/custom/planter_box_01.mdl", 105.0, 5.0, (101.0, 0.0), (109.0, 10.0)),
        ("models/custom/fake_bush_bench.mdl", 125.0, 5.0, (121.0, 0.0), (129.0, 10.0)),
    ])
    cat_map = {
        "models/custom/planter_box_01.mdl": "vegetation",
        "models/custom/campus_canopy_01.mdl": "tree",
        "models/custom/fake_bush_bench.mdl": "furniture",
    }
    p_cat_tree = Polygon([(140, 0), (150, 0), (150, 10), (140, 10)])
    reg2.append(_g_entry("yard", "G_cat_tree", "planting", p_cat_tree, 0.3))
    md2 = _fake_md([
        ("models/custom/planter_box_01.mdl", 105.0, 5.0, (101.0, 0.0), (109.0, 10.0)),
        ("models/custom/fake_bush_bench.mdl", 125.0, 5.0, (121.0, 0.0), (129.0, 10.0)),
        ("models/custom/campus_canopy_01.mdl", 145.0, 5.0, (141.0, 0.0), (149.0, 10.0)),
    ])
    rep2 = verify.Report()
    scenery._check_planting_coverage(rep2, "N6", md2, reg2, reg2, dec, cat_map=cat_map)
    failed2 = [f.get("ground") for f in rep2.findings]
    _expect(bad, "KIT-U58 models.json 品类识别：vegetation/tree 计入覆盖、非植被 furniture 即使带 bush 词也不放水",
            failed2 == ["yard/ground:G_cat_ng"], str(failed2))

    # Verify _registry_design preserves raw_surface while keeping surface='planting' for detail gates
    fake_design = type("_D", (), {
        "structs": {},
        "areas": {"plaza": {"data": {"ground": [{
            "id": "G_grass", "surface": "grass", "material": "custom/grass",
            "polys": [[[0, 0], [10, 0], [10, 10], [0, 10]]], "elev_m": 0.15,
        }]}}},
        "spec": {"structures": []},
    })()
    reg_des = scenery._registry_design(fake_design)
    g_rec = [r for r in reg_des if r["kind"] == "ground" and r["id"] == "ground:G_grass"]
    _expect(bad, "KIT-U58 _registry_design 保留 raw_surface='grass' 且保持 surface='planting'（守住 detail 红线）",
            len(g_rec) == 1 and g_rec[0].get("raw_surface") == "grass" and g_rec[0].get("surface") == "planting",
            str(g_rec))
    return bad[0]


def test_u59_tris_nz_winding_and_area_weighting() -> int:
    """KIT-U59: Tris.nz 真实朝外法线（md.faces + md.displacements）与 N6 地面顶面材质 3D 面积加权。"""
    import numpy as np
    import scenery, selftest, verify, vmap, vsamples
    from shapely.geometry import Polygon

    bad = [0]
    U = scenery.U
    dec = {"ground_material_mismatch_max": 0.2}

    # 1. Pure-geometry area weighting: 10 tiny wrong slivers (0.1% area, 83% count) MUST pass; 30% wrong area MUST fail
    def _make_tris(quads):
        verts, mats, kinds = [], [], []
        for x0, y0, x1, y1, zm, mat in quads:
            p0 = [x0 * U, y0 * U, zm * U]
            p1 = [x1 * U, y0 * U, zm * U]
            p2 = [x1 * U, y1 * U, zm * U]
            p3 = [x0 * U, y1 * U, zm * U]
            verts.append([p0, p1, p2])
            verts.append([p0, p2, p3])
            mats.extend([mat, mat])
            kinds.extend(["face", "face"])
        V = np.asarray(verts, float)
        t = type("_FakeTris", (), {})()
        t.V, t.mat, t.kind, t.n = V, mats, kinds, len(V)
        t.nz = np.ones(t.n, float)
        t.ctr = V.mean(1)
        t.lo = V.min(1)
        t.hi = V.max(1)
        return t

    p_ok = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    p_bad = Polygon([(20, 0), (30, 0), (30, 10), (20, 10)])
    reg_geom = [
        {"id": "ground:G_sliver", "kind": "ground", "area_id": "a1", "poly": p_ok, "pb": p_ok.buffer(0.6),
         "area": p_ok.area, "z0": -0.5, "z1": 3.0, "elev_lo_m": 0.0, "elev_m": 0.0, "surface": "paved", "material": "m/road"},
        {"id": "ground:G_wrong", "kind": "ground", "area_id": "a2", "poly": p_bad, "pb": p_bad.buffer(0.6),
         "area": p_bad.area, "z0": -0.5, "z1": 3.0, "elev_lo_m": 0.0, "elev_m": 0.0, "surface": "paved", "material": "m/road"},
    ]
    sliver_quads = [(0.0, 0.0, 10.0, 10.0, 0.0, "m/road")]
    for k in range(5):  # 5 tiny 0.1x0.1 m wrong quads = 10 triangles (83% count) but 0.05/100.05 m2 (0.05% area)
        sliver_quads.append((0.1 + k * 0.2, 0.1, 0.2 + k * 0.2, 0.2, 0.0, "m/soil"))
    sliver_quads.append((20.0, 0.0, 27.0, 10.0, 0.0, "m/road"))   # 70 m2 ok
    sliver_quads.append((27.0, 0.0, 30.0, 10.0, 0.0, "m/soil"))   # 30 m2 wrong (30% > 20%)
    rep_area = verify.Report()
    scenery._check_ground_top_materials(rep_area, "N6", _make_tris(sliver_quads), reg_geom, dec)
    bad_g = [f.get("ground") for f in rep_area.findings]
    _expect(bad, "KIT-U59 面积加权：微碎错三角(0.05%面积/83%个数)不误报，真刷错30%面积仍硬拦",
            bad_g == ["a2/ground:G_wrong"], str(bad_g))

    # 2. Real vbsp.exe BSP end-to-end verification (both md.faces and md.displacements outward normals)
    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U59：本机无 vbsp，跳过真实 BSP 测例")
        return bad[0]
    tmp, proj = selftest.fresh()
    try:
        selftest.chain(proj)
        bsp = vsamples.build(proj, "disp_walk_ok", None, Path(g) / "bin" / "vbsp.exe", Path(g))
        md = vmap.MapData(bsp)
        tris = scenery.Tris(md)
        face_mask = np.array([k == "face" and isinstance(fid, int) for k, fid in zip(tris.kind, tris.fid)], bool)
        disp_mask = np.array([k == "face" and isinstance(fid, tuple) and fid[0] == "disp" for k, fid in zip(tris.kind, tris.fid)], bool)
        # Brush top faces (z ≈ 0) must have nz > +0.99; interior ceiling/underside faces (z ≈ 112u) must have nz < -0.99
        top_brush_nz = tris.nz[face_mask & (np.abs(tris.ctr[:, 2]) < 1.0) & (np.abs(tris.nz) > 0.9)]
        ceil_brush_nz = tris.nz[face_mask & (np.abs(tris.ctr[:, 2] - 112.0) < 1.0) & (np.abs(tris.nz) > 0.9)]
        disp_nz = tris.nz[disp_mask]
        _expect(bad, "KIT-U59 真实 BSP：普通笔刷顶面 nz > +0.99 且顶棚/底面 nz < -0.99（不再整表反号）",
                bool(top_brush_nz.size) and bool(np.all(top_brush_nz > 0.99))
                and bool(ceil_brush_nz.size) and bool(np.all(ceil_brush_nz < -0.99)),
                f"top={top_brush_nz[:4]} ceil={ceil_brush_nz[:4]}")
        _expect(bad, "KIT-U59 真实 BSP：displacement 位移地形三角 100% 朝上（nz > 0.5）",
                bool(disp_nz.size) and bool(np.all(disp_nz > 0.5)),
                f"n={disp_nz.size} min={float(disp_nz.min()) if disp_nz.size else None}")
        # Pick actual ground material at z=0 brush top to verify N6 pass & fail end-to-end on real BSP
        top_idx = np.flatnonzero(face_mask & (tris.nz > 0.99) & (np.abs(tris.ctr[:, 2]) < 1.0))
        j0 = int(top_idx[0])
        cx, cy = float(tris.ctr[j0, 0] / U), float(tris.ctr[j0, 1] / U)
        real_mat = str(tris.mat[j0]).lower()
        patch_p = Polygon([(cx - 1.0, cy - 1.0), (cx + 1.0, cy - 1.0), (cx + 1.0, cy + 1.0), (cx - 1.0, cy + 1.0)])
        reg_ok = [{"id": "ground:G_real", "kind": "ground", "area_id": "yard", "poly": patch_p, "pb": patch_p.buffer(0.6),
                   "area": patch_p.area, "z0": -0.5, "z1": 3.0, "elev_lo_m": 0.0, "elev_m": 0.0,
                   "surface": "paved", "material": real_mat}]
        reg_ng = [{**reg_ok[0], "material": "concrete/definitely_wrong_mat"}]
        rep_ok = verify.Report()
        rep_ng = verify.Report()
        scenery._check_ground_top_materials(rep_ok, "N6", tris, reg_ok, dec)
        scenery._check_ground_top_materials(rep_ng, "N6", tris, reg_ng, dec)
        _expect(bad, "KIT-U59 真实 BSP 端到端：正确顶面材质通过 N6、错材质硬拦 N6",
                len(rep_ok.findings) == 0 and [f.get("ground") for f in rep_ng.findings] == ["yard/ground:G_real"],
                f"ok={rep_ok.findings} ng={rep_ng.findings}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u61_blind_plan_atomic_dir() -> int:
    """KIT-U61: `kit blind plan` 校验失败时（unchanged_failed / photos_bad / leak）绝不残留空轮次目录或临时目录；正常出题完整原子落盘。"""
    import blind
    import project
    import selftest
    import stepgate
    import vdesign
    import vmap
    import vsamples
    from PIL import Image
    import numpy as np

    g = selftest.game_dir()
    if not g or not (Path(g) / "bin" / "vbsp.exe").exists():
        print("NOTE KIT-U61：本机无 vbsp，跳过真实 BSP 测例")
        return 0
    bad = [0]
    tmp, proj = selftest.fresh()
    old_root = os.environ.get("KIT_PROJECT")
    try:
        selftest.chain(proj)
        dec_p = proj / "standards" / "decisions.json"
        dec_d = json.loads(dec_p.read_text(encoding="utf-8"))
        dec_d["items"] = [it for it in (dec_d.get("items") or []) if it.get("id") != "text_materials"]
        dec_d["items"].append({"id": "text_materials", "value": [], "status": "暂定", "step": "G5"})
        dec_p.write_text(json.dumps(dec_d, ensure_ascii=False, indent=1), encoding="utf-8")
        loc_p = proj / "kit.local.json"
        loc_d = json.loads(loc_p.read_text(encoding="utf-8")) if loc_p.exists() else {}
        loc_d["game_dir"] = str(g)
        loc_p.write_text(json.dumps(loc_d, ensure_ascii=False, indent=1), encoding="utf-8")
        bsp = vsamples.build(proj, "u61_atomic", None, Path(g) / "bin" / "vbsp.exe", Path(g))
        os.environ["KIT_PROJECT"] = str(proj)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        md = vmap.MapData(bsp)
        rd_ = proj / "design" / "detail" / "L01"
        spec_raw = json.loads((rd_ / "spec.json").read_text(encoding="utf-8"))
        for st in spec_raw.get("structures") or []:
            for it in (st.get("data") or {}).get("interiors") or []:
                for q in it.get("items") or []:
                    if isinstance(q.get("ask"), str):
                        q["ask"] = q["ask"].replace("走廊", "这处空间")
        (rd_ / "spec.json").write_text(json.dumps(spec_raw, ensure_ascii=False), encoding="utf-8")
        (rd_ / "deliverables.json").unlink(missing_ok=True)
        stepgate.record_stamp(1, "G3", True, project=proj)
        stepgate.record_stamp(1, "G4", True, project=proj)
        stepgate.record_stamp(1, "G5", True, project=proj)
        elements = json.loads((rd_ / "elements.json").read_text(encoding="utf-8"))["elements"]
        design = vdesign.Design(spec_raw, elements)
        vis1 = vmap.visual_sha(md)
        vis2 = {**vis1, "visual_sha": "6161616161616161616161616161616161616161616161616161616161616161"}
        want = blind.poses(design)
        all_keys = sorted(want)
        shots_dir = proj / "work" / "L01" / "shots_u61"
        shots_dir.mkdir(parents=True, exist_ok=True)
        blind_root = proj / "work" / "L01" / "blind"

        def _write_shots(vis_sha: str) -> Path:
            rows = []
            for idx_k, k in enumerate(all_keys, 1):
                f = shots_dir / f"s{idx_k:03d}.png"
                if not f.exists():
                    selftest._canary_fixture_shot().save(f)
                rows.append({"room_key": k, "pose": want[k], "file": str(f)})
            sp = shots_dir / f"shots_{vis_sha[:8]}.json"
            sp.write_text(json.dumps({"visual_sha": vis_sha, "shots": rows}, ensure_ascii=False), encoding="utf-8")
            return sp

        def _has_tmp() -> bool:
            return blind_root.exists() and any(p.name.startswith(".plan-tmp-") for p in blind_root.iterdir())

        s1 = _write_shots(vis1["visual_sha"])

        # 1. Negative: `leak` failure must leave neither round dir nor .plan-tmp-*
        spec_leak = json.loads(json.dumps(spec_raw))
        for st in spec_leak.get("structures") or []:
            for it in (st.get("data") or {}).get("interiors") or []:
                if it.get("items"):
                    it["items"][0]["ask"] = "走廊里有几扇门？"
                    break
        design_leak = vdesign.Design(spec_leak, elements)
        err_leak = ""
        try:
            blind.plan(1, s1, "r_leak", design_leak, md, vis1)
        except project.KitError as e:
            err_leak = str(e)
        _expect(bad, "KIT-U61 反例（leak 拦截不残留空目录与临时目录）",
                "房间名" in err_leak and not blind.round_dir(1, "r_leak").exists() and not _has_tmp(),
                f"err={err_leak} exists={blind.round_dir(1, 'r_leak').exists()} tmp={_has_tmp()}")

        # 2. Negative: `photos_bad` failure must leave neither round dir nor .plan-tmp-*
        spec_photo = json.loads(json.dumps(spec_raw))
        for st in spec_photo.get("structures") or []:
            for it in (st.get("data") or {}).get("interiors") or []:
                if it.get("items"):
                    it["items"][0]["photo"] = {"ref": "S_NO_SUCH_PHOTO"}
                    break
        design_photo = vdesign.Design(spec_photo, elements)
        err_photo = ""
        try:
            blind.plan(1, s1, "r_photo", design_photo, md, vis1)
        except project.KitError as e:
            err_photo = str(e)
        _expect(bad, "KIT-U61 反例（photos_bad 拦截不残留空目录与临时目录）",
                "参考照片" in err_photo and not blind.round_dir(1, "r_photo").exists() and not _has_tmp(),
                f"err={err_photo} exists={blind.round_dir(1, 'r_photo').exists()} tmp={_has_tmp()}")

        # 3. Positive: normal plan publishes cleanly & atomically
        rc_ok = blind.plan(1, s1, "r_ok", design, md, vis1)
        r_ok_dir = blind.round_dir(1, "r_ok")
        _expect(bad, "KIT-U61 正例（正常出题原子落盘 plan.json 与 handed/task.json 且无临时目录残留）",
                rc_ok == 0 and (r_ok_dir / "plan.json").is_file() and (r_ok_dir / "handed" / "task.json").is_file() and not _has_tmp(),
                f"rc={rc_ok} plan={(r_ok_dir / 'plan.json').is_file()} tmp={_has_tmp()}")

        # Collect r_ok with 1 failed room & rest passed, then test unchanged_failed in r_idle
        plan1 = json.loads((r_ok_dir / "plan.json").read_text(encoding="utf-8"))
        lay1 = blind.layout(design, plan1["seed"], schema=plan1["schema"],
                            projection=plan1["frozen_projection"],
                            image_for=lambda g: r_ok_dir / "handed" / "img" / g["image"])
        fail_key = all_keys[0]
        ans_groups = []
        for g_item in lay1["groups"]:
            if g_item["key"] is None:
                ans_groups.append({"group": g_item["group"], "identified_as": "", "basis": "see",
                                   "items": [{"id": q["id"], "result": q["correct"], "note": "canary"}
                                             for q in g_item["questions"]]})
            else:
                acc0 = plan1["frozen_projection"][g_item["key"]]["accept"][0]
                ok_room = (g_item["key"] != fail_key)
                ans_groups.append({"group": g_item["group"],
                                   "identified_as": acc0 if ok_room else "完全不对的屋子",
                                   "basis": "see",
                                   "items": [{"id": q["id"], "result": "same" if ok_room else "diff",
                                              "note": "" if ok_room else "不符"} for q in g_item["questions"]]})
        (r_ok_dir / "handed" / "answers.json").write_text(
            json.dumps({"round": "r_ok", "groups": ans_groups}, ensure_ascii=False), encoding="utf-8")
        blind.collect(1, "r_ok", design, md, vis1)

        # 4. Negative: `unchanged_failed` with other rooms hitting `reused` MUST NOT leave empty round dir
        s2 = _write_shots(vis2["visual_sha"])
        err_idle = ""
        try:
            blind.plan(1, s2, "r_idle", design, md, vis2)
        except project.KitError as e:
            err_idle = str(e)
        _expect(bad, "KIT-U61 反例（unchanged_failed 拦截即使命中 reused 也不残留空轮次目录或临时目录）",
                "无实质变化" in err_idle and not blind.round_dir(1, "r_idle").exists() and not _has_tmp(),
                f"err={err_idle} exists={blind.round_dir(1, 'r_idle').exists()} tmp={_has_tmp()}")
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u60_ident_copy_paste_guard() -> int:
    """KIT-U60: R3 blocks cross-round copy-pasted review prose on current round when images changed,
    while avoiding false positives on short enums, small samples (<4), unchanged images, and old rounds."""
    import ident
    import project
    import verify
    from types import SimpleNamespace

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u60_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (tmp / "sources").mkdir(parents=True, exist_ok=True)
        (tmp / "sources" / "index.json").write_text(json.dumps([]), encoding="utf-8")
        (tmp / "design").mkdir(parents=True, exist_ok=True)
        (tmp / "design" / "REVIEW-LOG.md").write_text("# log\n", encoding="utf-8")
        ld = tmp / "design" / "detail" / "L01"
        wd = tmp / "work" / "L01"
        ld.mkdir(parents=True, exist_ok=True)
        wd.mkdir(parents=True, exist_ok=True)
        bsp_fake = tmp / "build" / "L01" / "m.bsp"
        bsp_fake.parent.mkdir(parents=True, exist_ok=True)
        bsp_fake.write_bytes(b"bsp_u60")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        def _make_entries(n: int) -> dict:
            return {
                "entries": [
                    {"key": f"a/ident/-/k_{i}", "what": f"要素{i}", "compare": ["颜色", "比例"], "refs": ["S01"]}
                    for i in range(n)
                ]
            }

        def _run_check(summary: dict, reviews: list[dict], cur_vsha: str):
            import checkcontract
            (wd / "ident-review.json").write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
            (wd / "ident.done.json").write_text("[]", encoding="utf-8")
            rep = verify.Report()
            c = SimpleNamespace(
                level=1,
                step="G5",
                rep=rep,
                md=None,
                bsp_path=str(bsp_fake),
                bsp_p=bsp_fake,
                rule_input_paths=set(),
            )
            orig_fh = checkcontract.file_hash
            checkcontract.file_hash = lambda _p: cur_vsha
            try:
                verify.check_ident_table(c, summary)
            finally:
                checkcontract.file_hash = orig_fh
            return [f for f in rep.findings if f.get("check") == "R3" and "跨轮照抄" in str(f.get("what", ""))]

        prose_a = {"颜色": "一样，主墙呈浅米灰与暖白配色，与实景照片色调接近。", "比例": "一样，窗墙比例与层高节奏和照片基本一致。"}
        prose_b = {"颜色": "一样，新渲染图中屋顶深灰瓦与砖墙暖红过渡自然。", "比例": "一样，新视角下柱廊开间明显收紧且与实景相符。"}
        prose_c = {"颜色": "不一样，渲染图草地偏黄且墙面略暗，缺乏照片明亮度。", "比例": "不一样，入口台阶偏窄且整体高度低于照片参照。"}
        note_old = "入口立面颜色偏暗且台阶比例略窄，需调亮并加宽台阶。"
        note_new = "屋檐阴影略重且左侧栏杆偏高，建议抬亮环境并降栏杆。"

        # 1. Negative: >=50% (3/4) verbatim result copy-paste with changed eye_sha256 -> FAIL
        s4 = _make_entries(4)
        r_dup_res = []
        for i in range(4):
            k = f"a/ident/-/k_{i}"
            r_dup_res.append({"id": k, "visual_sha": "v1", "eye_sha256": f"e1_{i}", "result": prose_a})
            cur_res = {"颜色": "一样，主墙呈浅米灰与暖白配色，\n与实景照片色调接近。", "比例": prose_a["比例"]} if i < 3 else prose_b
            r_dup_res.append({"id": k, "visual_sha": "v2", "eye_sha256": f"e2_{i}", "result": cur_res})
        hits_res = _run_check(s4, r_dup_res, "v2")
        _expect(bad, "KIT-U60 反例（result 照抄 3/4=75% 且图已变化 -> R3 FAIL）",
                len(hits_res) == 1 and "3/4" in hits_res[0]["what"] and "隔离" in hits_res[0]["fix"],
                f"hits={hits_res}")

        # 2. Negative: result rewritten, but defect_note copy-pasted 3/4=75% with changed image_sha256 -> FAIL
        r_dup_note = []
        for i in range(4):
            k = f"a/ident/-/k_{i}"
            r_dup_note.append({"id": k, "visual_sha": "v1", "image_sha256": f"i1_{i}", "result": prose_c, "defect_note": note_old})
            cur_note = note_old if i < 3 else note_new
            r_dup_note.append({"id": k, "visual_sha": "v2", "image_sha256": f"i2_{i}", "result": prose_b, "defect_note": cur_note})
        hits_note = _run_check(s4, r_dup_note, "v2")
        _expect(bad, "KIT-U60 反例（defect_note 辅判据照抄 3/4=75% 且图已变化 -> R3 FAIL）",
                len(hits_note) == 1 and "defect_note" in hits_note[0]["what"],
                f"hits={hits_note}")

        # 3. Positive: normal rewrite (only 1/4 coincidentally same < 50%) -> PASS
        r_ok = []
        for i in range(4):
            k = f"a/ident/-/k_{i}"
            r_ok.append({"id": k, "visual_sha": "v1", "eye_sha256": f"e1_{i}", "result": prose_a, "defect_note": note_old})
            cur_res = prose_a if i == 0 else prose_b
            r_ok.append({"id": k, "visual_sha": "v2", "eye_sha256": f"e2_{i}", "result": cur_res, "defect_note": note_new})
        hits_ok = _run_check(s4, r_ok, "v2")
        _expect(bad, "KIT-U60 正例（图变评语正常重写仅 1/4 相同 -> 放行）", len(hits_ok) == 0, f"hits={hits_ok}")

        # 4. Positive: short 2-char enums (value chars < 15) must not trigger false positive
        short_enum = {"颜色": "一样", "比例": "一样"}
        r_short = []
        for i in range(4):
            k = f"a/ident/-/k_{i}"
            r_short.append({"id": k, "visual_sha": "v1", "eye_sha256": f"e1_{i}", "result": short_enum})
            r_short.append({"id": k, "visual_sha": "v2", "eye_sha256": f"e2_{i}", "result": short_enum})
        hits_short = _run_check(s4, r_short, "v2")
        _expect(bad, "KIT-U60 正例（极短 2 字枚举串 4/4 一致 -> 不误杀）", len(hits_short) == 0, f"hits={hits_short}")

        # 5. Positive: small sample (< 4 changed entries) must not trigger false positive
        s3 = _make_entries(3)
        r_small = []
        for i in range(3):
            k = f"a/ident/-/k_{i}"
            r_small.append({"id": k, "visual_sha": "v1", "eye_sha256": f"e1_{i}", "result": prose_a})
            r_small.append({"id": k, "visual_sha": "v2", "eye_sha256": f"e2_{i}", "result": prose_a})
        hits_small = _run_check(s3, r_small, "v2")
        _expect(bad, "KIT-U60 正例（当轮图变样本 <4 条 -> 不误杀）", len(hits_small) == 0, f"hits={hits_small}")

        # 6. Positive: unchanged image fingerprints excluded from changed count
        r_same_img = []
        for i in range(4):
            k = f"a/ident/-/k_{i}"
            r_same_img.append({"id": k, "visual_sha": "v1", "eye_sha256": f"same_{i}", "result": prose_a})
            r_same_img.append({"id": k, "visual_sha": "v2", "eye_sha256": f"same_{i}", "result": prose_a})
        hits_same_img = _run_check(s4, r_same_img, "v2")
        _expect(bad, "KIT-U60 正例（图像指纹未变条目不计入照抄拦截）", len(hits_same_img) == 0, f"hits={hits_same_img}")

        # 7. Positive: historical old round copy-paste (v1->v2) MUST NOT be retroactively flagged on clean v3
        r_hist = []
        for i in range(4):
            k = f"a/ident/-/k_{i}"
            r_hist.append({"id": k, "visual_sha": "v1", "eye_sha256": f"e1_{i}", "result": prose_a})
            r_hist.append({"id": k, "visual_sha": "v2", "eye_sha256": f"e2_{i}", "result": prose_a})
            r_hist.append({"id": k, "visual_sha": "v3", "eye_sha256": f"e3_{i}", "result": prose_b})
        hits_hist = _run_check(s4, r_hist, "v3")
        _expect(bad, "KIT-U60 正例（历史旧轮 v1->v2 照抄不倒查，当前轮 v3 重写放行）",
                len(hits_hist) == 0 and ident.detect_copy_pasted_reviews(s4["entries"], r_hist, "v3") is None,
                f"hits={hits_hist}")
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def test_u63_blind_integrity_dag_memo() -> int:
    """KIT-U63: `_verify_round_raw_integrity` shares a per-call `_memo` across the DAG so multi-round
    incremental reuse runs in O(V+E) instead of O(2^N), while never caching cycles/failures or stale disk state."""
    import blind
    import project

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u63_"))
    old_root = os.environ.get("KIT_PROJECT")
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "standards").mkdir(parents=True, exist_ok=True)
        (tmp / "standards" / "decisions.json").write_text(json.dumps({"items": []}), encoding="utf-8")
        (tmp / "sources").mkdir(parents=True, exist_ok=True)
        (tmp / "sources" / "index.json").write_text("[]", encoding="utf-8")
        os.environ["KIT_PROJECT"] = str(tmp)
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()

        design = {"rooms": [{"key": "A/space/1/r0", "type": "大厅"}]}
        fake_room = {"ok": True, "reasons": [], "use_ok": True, "form_ok": True, "view_ok": True}
        orig_layout = blind.layout
        orig_judge = blind.judge
        orig_proj = blind.review_projection
        orig_room_ok = blind.room_ok
        orig_sha = blind._sha

        judge_calls = []
        sha_calls = []

        def _fake_layout(_design, seed, schema=None, image_for=None, projection=None):
            return {"groups": [{"group": "g0", "key": "A/space/1/r0", "image": "r0.png"}]}

        def _fake_judge(_design, seed, answers, layout_data=None, projection=None, req_keys=None):
            judge_calls.append(seed)
            return {"A/space/1/r0": dict(fake_room)}, []

        def _counting_sha(p: Path) -> str:
            sha_calls.append(p.name)
            return orig_sha(p)

        def _write_round(name: str, seed: int, reused_from: list[str] | None = None, payload: bytes | None = None):
            rd_dir = blind.round_dir(1, name)
            img_dir = rd_dir / "handed" / "img"
            img_dir.mkdir(parents=True, exist_ok=True)
            img_p = img_dir / "r0.png"
            raw = payload if payload is not None else f"img-{name}".encode("utf-8")
            img_p.write_bytes(raw)
            reused_rooms = {}
            reused_files = {}
            if reused_from:
                # Put every ancestor into reused_rooms via synthetic keys to create a dense cross-reuse DAG
                for idx, src in enumerate(reused_from):
                    reused_rooms[f"A/space/1/r0" if idx == 0 else f"A/space/1/r_dep_{idx}"] = {
                        "from_round": src,
                        "entry_png": "handed/img/r0.png",
                    }
            pl = {
                "schema": blind.SCHEMA_PLAN,
                "seed": seed,
                "visual_sha": f"vis-{name}",
                "design_sha": "d0",
                "handed": {"img/r0.png": orig_sha(img_p)},
                "reused_files": reused_files,
                "waived_files": {},
                "reused_rooms": reused_rooms,
                "waived_rooms": {},
                "shots": {"A/space/1/r0": {"pose": {"pos": [0, 0, 64], "yaw": 0, "pitch": 0, "fov": 90}, "text_rays": 0}},
            }
            (rd_dir / "plan.json").write_text(json.dumps(pl, ensure_ascii=False), encoding="utf-8")
            (rd_dir / "handed" / "answers.json").write_text(json.dumps({"round": name, "groups": [{"group": "g0"}]}), encoding="utf-8")
            return img_p

        def _fake_layout_dag(_design, seed, schema=None, image_for=None, projection=None):
            groups = [{"group": "g0", "key": "A/space/1/r0", "image": "r0.png"}]
            for idx in range(1, 13):
                groups.append({"group": f"gd{idx}", "key": f"A/space/1/r_dep_{idx}", "image": "r0.png"})
            return {"groups": groups}

        def _fake_judge_dag(_design, seed, answers, layout_data=None, projection=None, req_keys=None):
            judge_calls.append(seed)
            return {g["key"]: dict(fake_room) for g in (layout_data or {}).get("groups", []) if g.get("key")}, []

        blind.layout = _fake_layout_dag
        blind.judge = _fake_judge_dag
        blind.review_projection = lambda _d: {}
        blind.room_ok = lambda r: bool(r.get("ok", True))
        blind._sha = _counting_sha
        try:
            # 1. Positive: 12-layer cross-reuse DAG (2^11 = 2048 unmemoized calls -> exactly 12 unique evaluations)
            img_paths = {}
            img_paths["r0"] = _write_round("r0", seed=100, reused_from=None)
            for i in range(1, 12):
                # Each round references ALL previous rounds (exact worst-case pattern seen in L02 G6/G7)
                img_paths[f"r{i}"] = _write_round(f"r{i}", seed=100 + i, reused_from=[f"r{j}" for j in range(i)])

            judge_calls.clear()
            sha_calls.clear()
            info = blind._verify_round_raw_integrity(1, "r11", design)
            _expect(bad, "KIT-U63 正例：12 层交叉复用 DAG 共享 memo 仅校验每个唯一轮 1 次（12 次而非 2048 次）",
                    info is not None and len(sha_calls) == 12 and len(judge_calls) == 12 and len(set(judge_calls)) == 12,
                    f"info_ok={info is not None} sha_calls={len(sha_calls)} judge_calls={judge_calls}")

            # 2. Negative: cycle A -> B -> C -> B and top-level R -> A -> R MUST still return None
            _write_round("cyc_c", seed=203, reused_from=["cyc_b"])
            _write_round("cyc_b", seed=202, reused_from=["cyc_c"])
            _write_round("cyc_a", seed=201, reused_from=["cyc_b"])
            res_cyc1 = blind._verify_round_raw_integrity(1, "cyc_a", design)
            _write_round("cyc_top", seed=204, reused_from=["cyc_a2"])
            _write_round("cyc_a2", seed=205, reused_from=["cyc_top"])
            res_cyc2 = blind._verify_round_raw_integrity(1, "cyc_top", design, {"cyc_top"})
            _expect(bad, "KIT-U63 反例（环路拦截）：A->B->C->B 与 R->A->R 环路严格返回 None 且不写入 memo",
                    res_cyc1 is None and res_cyc2 is None,
                    f"cyc1={res_cyc1} cyc2={res_cyc2}")

            # Also verify memo pre-populated with a cycle node cannot bypass `seen` check
            fake_memo = {"cyc_top": {"round": "cyc_top", "rooms": {}}}
            res_seen_first = blind._verify_round_raw_integrity(1, "cyc_top", design, {"cyc_top"}, fake_memo)
            _expect(bad, "KIT-U63 反例（seen 优先于 memo）：环路检测绝不被 memo 绕过",
                    res_seen_first is None, f"res={res_seen_first}")

            # 3. Negative: tampering leaf round file invalidates entire DAG verification
            img_paths["r0"].write_bytes(b"TAMPERED-LEAF-BYTES")
            res_tampered = blind._verify_round_raw_integrity(1, "r11", design)
            _expect(bad, "KIT-U63 反例（底层篡改与无跨调用陈旧缓存）：r0 被改后重新校验立即返回 None",
                    res_tampered is None, f"res={res_tampered}")
        finally:
            blind.layout = orig_layout
            blind.judge = orig_judge
            blind.review_projection = orig_proj
            blind.room_ok = orig_room_ok
            blind._sha = orig_sha
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
        project.root.cache_clear()
        project.decision_items.cache_clear()
        project.local.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def run() -> int:
    return (test_u02_ops() + test_u03_deliverables() + test_u04_stepgate() + test_u05_prefilter()
            + test_u06_gtools() + test_u07_guard() + test_u08_u09_pdtools() + test_u10_u11_production_chain()
            + test_u14_real_bsp_deliverables() + test_u15_real_bsp_sky3d() + test_u16_n3_ground_and_area_ref()
            + test_u17_n4_far_structure_tier() + test_u18_scenery_val_callable()
            + test_u19_scenery_owner_and_n3_labels() + test_u20_watchdog_config_and_counters()
            + test_u21_authorized_fix_approve() + test_u22_decisions_scope_and_guard()
            + test_u23_owner_bands_and_real_rays() + test_u24_n2_ground_models_and_sky3d()
            + test_u25_fixtures_pitch_and_diagonal_grid() + test_u26_g5_defers_g7_skybox()
            + test_u27_n1_n2_full_list_and_brief_denoise() + test_u28_r3_image_dedup_reuse_and_deferred_g9()
            + test_u29_r4_per_room_incremental_reuse() + test_u30_full_dump_batch_rules_and_brief_latest()
            + test_u31_hardening_dual_feature_snapshot_and_auth() + test_u32_bucket_waivers_and_r4_contract()
            + test_u33_role_rules_and_round2_advisor() + test_u34_bsp_props_entity_whitelist()
            + test_u35_shallow_pose_waived_plan_and_feature_boundary() + test_u36_accept_morphemes_rubric_and_oob_gates()
            + test_u37_area_omitted_and_compressed_outdoor_saferoom() + test_u38_footprint_shift_and_n4_ground_skybox()
            + test_u39_blind_feature_text_boundaries() + test_u40_ident_area_structure_shift()
            + test_u41_owner_strict_water_samples_and_band_rings() + test_u42_elevated_ground_and_broad_plaza_band()
            + test_u43_trivial_fix_whitelist()
            + test_u44_scenery_elev_cover_omitted_facade_and_sibling_ref()
            + test_u45_engine_budget_gates()
            + test_u46_model_mesh_quality_and_facade_owner()
            + test_u47_asset_routing_mesh_generator_and_docs()
            + test_u48_optional_mesh_gen_p0_and_doctor()
            + test_u50_nested_facade_prop_owner()
            + test_u51_scenery_struct_true_height()
            + test_u52_ground_steps_profile_points_z_range()
            + test_u53_scenery_roofbox_local_zone()
            + test_u54_mega_plaza_bands()
            + test_u55_n4_declared_h_with_roofboxes()
            + test_u56_open_shallow_water_bands()
            + test_u57_n6_ground_top_material_band()
            + test_u58_n6_grass_vs_planting_canopy()
            + test_u59_tris_nz_winding_and_area_weighting()
            + test_u60_ident_copy_paste_guard()
            + test_u61_blind_plan_atomic_dir()
            + test_u63_blind_integrity_dag_memo())
