"""kit selftest: run every checker on the bundled fictional sample, then break the sample on purpose
and make sure each break is caught. Run after changing any script or the format.

The sample (assets/selftest-project) is invented; it exists only to exercise the checkers. Its numbers are
not recommendations. Uses a temporary copy and leaves nothing behind in the Kit.
"""

from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
SAMPLE = KIT / "assets" / "selftest-project"
L = "design/detail/L01"


def kit(proj, *args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    out = subprocess.run([sys.executable, str(KIT / "scripts" / "kit.py"), "--project", str(proj), *args],
                         capture_output=True, text=True, encoding="utf-8", env=env)
    return out.returncode, out.stdout + out.stderr


def edit(proj, rel, fn):
    p = proj / rel
    d = json.loads(p.read_text(encoding="utf-8"))
    fn(d)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def byid(lst, i):
    return next(x for x in lst if x["id"] == i)


def with_items(interiors, ref="S0002"):
    """给测试样例的室内条目补 accept 和比对项：每间期望值、照片框都不同，满足“不跨房间复用”。"""
    for n, e in enumerate(interiors):
        e.setdefault("accept", [e["is"]])
        e.setdefault("items", [
            {"id": "cols", "ask": "这面墙上有几列窗", "type": "数量",
             "photo": {"ref": ref, "box": [0.05, 0.05, 0.5 + 0.02 * n, 0.5]}, "expect": 3 + n, "tolerance": 0},
            {"id": "steps", "ask": "门口台阶有几级", "type": "数量",
             "photo": {"ref": ref, "box": [0.4, 0.4, 0.9, 0.7 + 0.01 * n]}, "expect": 20 + n, "tolerance": 1}])
    return interiors


def floor(d, lv):
    return next(f for f in d["floors"] if f["level"] == lv)


def game_dir():
    for c in ("C:/Program Files (x86)/Steam/steamapps/common/Left 4 Dead 2",):
        if Path(c, "bin", "left4dead2.fgd").exists():
            return c
    return None


CHAIN = [("plan build", ["plan", "build"]), ("plan verify", ["plan", "verify", "--no-render"]),
         ("structure", ["detail", "structure", f"{L}/structures/A.json"]), ("area", ["detail", "area", f"{L}/areas/yard.json"]),
         ("layout", ["detail", "layout", f"{L}/layout.json"]), ("estimate", ["detail", "estimate", "1"]), ("spec", ["spec", "1"]),
         ("page", ["page", "1"]), ("sources check", ["sources", "check"]), ("check campaign", ["check", "campaign"])]

S = f"{L}/structures/A.json"
A = f"{L}/areas/yard.json"
# (what it breaks, file, mutation, command that must fail)
CASES = [
    ("多建了一间不会走进去的房间", S, lambda d: floor(d, 2)["spaces"].append(
        {"id": "rx", "kind": "room", "rects": [[20.0, 7.2, 23.8, 11.76]], "use": "x", "src": "@made"}), "structure"),
    ("漏了一段外墙的立面", S, lambda d: d["shell"]["facades"].pop(1), "structure"),
    ("楼梯没写起跑端", S, lambda d: d["cores"][0]["stair"].pop("start_end"), "structure"),
    ("门没落在两个空间的交界上", S, lambda d: byid(floor(d, 1)["doors"], "d_h")["at"].__setitem__(0, 15.0), "structure"),
    ("走廊窄于标准", "standards/decisions.json", lambda d: byid(d["items"], "corridor_min").__setitem__("value", 200), "structure"),
    ("踏步太高", S, lambda d: d["cores"][0]["stair"].__setitem__("riser_u", 20), "structure"),
    ("引用了不存在的资料", S, lambda d: d["src_defs"]["oral"].__setitem__("refs", ["S9999"]), "structure"),
    ("刷新点的物品不是游戏里的类名", S, lambda d: byid(d["objects"], "o_med")["items"][0].__setitem__("entity", "weapon_flashlight_spawn"), "structure"),
    ("开关触发了事件表里没有的事件", S, lambda d: byid(d["objects"], "o_btn").__setitem__("fires", ["ev_nothing"]), "structure"),
    ("物件引用了规划里没有的条目", S, lambda d: byid(d["objects"], "o_btn").__setitem__("plan", ["play:9"]), "structure"),
    ("地面类型不在项目清单里", A, lambda d: d["ground"][0].__setitem__("surface", "lava"), "area"),
    ("地面致死字段缺伤害参数", "standards/decisions.json",
     lambda d: byid(d["items"], "ground_types")["value"][2].__setitem__("hazard", {"trigger": "trigger_hurt"}), "area"),
    ("地面减速倍率越界", "standards/decisions.json",
     lambda d: byid(d["items"], "ground_types")["value"][2].__setitem__("move", 1.5), "area"),
    ("边界没闭合", A, lambda d: d["boundary"].pop(4), "area"),
    ("栅栏的五件事和翻越字段对不上", A, lambda d: byid(d["boundary"], "s3")["cross"].__setitem__("survivor", True), "area"),
    ("走不到的点其实走得到", A, lambda d: d["route"]["must_not_reach"].__setitem__("x", [20, 22]), "area"),
    ("出口没写接到哪里", A, lambda d: byid(d["boundary"], "s4").pop("leads_to"), "area"),
    ("载具没写车速", A, lambda d: byid(d["objects"], "o_truck").pop("speed_m_s"), "area"),
    ("载具停车点不在路线上", A, lambda d: byid(d["objects"], "o_truck")["stops"][0].__setitem__("at", [30, 16]), "area"),
    ("载具路线穿进楼里", A, lambda d: byid(d["objects"], "o_truck").__setitem__("path", [[-5, 18], [20, 10], [50, 22]]), "area"),
    ("载具停车点的继续条件写错", A, lambda d: byid(d["objects"], "o_truck")["stops"][0].__setitem__("resume_when", [{"after": "ev_tree_down"}]), "area"),
    ("载具终点还写了继续条件", A, lambda d: byid(d["objects"], "o_truck")["stops"][1].__setitem__("resume_when", [{"time_s": 5}]), "area"),
    ("载具停车等的事件不在事件表里", A, lambda d: byid(d["objects"], "o_truck")["stops"][0].__setitem__("resume_when", [{"fired": "ev_nothing"}]), "area"),
    ("能打坏写在了不能打的物件上", A, lambda d: byid(d["objects"], "o_cart").__setitem__("kind", "button") or byid(d["objects"], "o_cart").__setitem__("breakable", True), "area"),
    ("规划条目丢了落点", A, lambda d: d.__setitem__("plan_refs", [r for r in d["plan_refs"] if r["ref"] != "spawn:0"]), "spec"),
    ("事件表里多了没人触发的事件", f"{L}/events.json", lambda d: d["events"].append(
        {"id": "ev_orphan", "type": "PanicEvent", "until": "", "plan": []}), "spec"),
    ("整关面数估算超过预算", "standards/decisions.json",
     lambda d: byid(d["items"], "map_budget_ratio")["value"].__setitem__("goal", 0.0001), "spec"),
    ("起点安全屋缺主武器", S, lambda d: d.__setitem__("objects", [x for x in d["objects"] if x["id"] != "o_gun"]), "spec"),
    ("补给被挪到支线后安全屋不够", S, lambda d: byid(d["objects"], "o_med").update({"level": 1, "in": "h1", "at": [5, 5]}), "spec"),
    ("把基础补给标成特殊补给后安全屋不够", S, lambda d: byid(d["objects"], "o_gun").__setitem__("special", True), "spec"),
    ("大事件前缺基础补给", A, lambda d: d.__setitem__("objects", [x for x in d["objects"] if x["id"] != "o_ev_molo"]), "spec"),
    ("台阶和门外地面标高对不上", f"{L}/layout.json", lambda d: d["structures"][0].__setitem__("z0_m", 0.9), "layout"),
    ("玩法没写原版依据", "design/plan/levels/L1.json", lambda d: d["plays"][0].pop("precedent"), "plan verify"),
    ("资料缺用途字段", "sources/index.json", lambda d: d[0].pop("use"), "sources check"),
    ("建出来的空间没写室内意图", S, lambda d: d.__setitem__("interiors", [x for x in d["interiors"] if x["id"] != "i_c2"]), "structure"),
    ("室内意图没写出事后怎样", S, lambda d: byid(d["interiors"], "i_start").pop("now"), "structure"),
    ("室内意图引用了不存在的照片", S, lambda d: byid(d["interiors"], "i_h1").__setitem__("refs", ["S9999"]), "structure"),
    ("首次出现的房间类型没写比对项", S, lambda d: byid(d["interiors"], "i_c1").__setitem__("items", []), "structure"),
    ("比对项的 type 不在固定词表里", S, lambda d: byid(d["interiors"], "i_h1")["items"][0].__setitem__("type", "像不像"), "structure"),
    ("比对项的 ask 直接问牌子写什么", S, lambda d: byid(d["interiors"], "i_h1")["items"][0].__setitem__("ask", "牌子上写的是什么"), "structure"),
    ("比对项的照片不在资料库", S, lambda d: byid(d["interiors"], "i_h1")["items"][0]["photo"].__setitem__("ref", "S9999"), "structure"),
    ("比对项的照片框越界", S, lambda d: byid(d["interiors"], "i_h1")["items"][0]["photo"].__setitem__("box", [0.2, 0.2, 1.4, 0.6]), "structure"),
    ("比对项的容差大过期望值的三成", S, lambda d: byid(d["interiors"], "i_c1")["items"][0].__setitem__("tolerance", 4.0), "structure"),
    ("两个房间用同一组比对项", S, lambda d: byid(d["interiors"], "i_c2").__setitem__(
        "items", [dict(byid(d["interiors"], "i_h1")["items"][0])]), "structure"),
    ("accept 写成超类词", S, lambda d: byid(d["interiors"], "i_h1").__setitem__("accept", ["房间"]), "structure"),
    ("待决定项没定值就被脚本用到", "standards/decisions.json", lambda d: byid(d["items"], "corridor_min").__setitem__("value", None), "structure"),
]


def stamp_d6(proj):
    """D6 的两份评审材料要比设计文件新；样例复制过来时把它们按现在的时刻重新盖一次。"""
    now = __import__("time").time()
    for n in ("BLIND-REVIEW.json", "PREVIEW-REVIEW.json"):
        p = proj / L / n
        if p.exists():
            os.utime(p, (now, now))


def fresh():
    tmp = Path(tempfile.mkdtemp(prefix="kit_selftest_"))
    proj = tmp / "p"
    shutil.copytree(SAMPLE, proj)
    g = game_dir()
    (proj / "kit.local.json").write_text(json.dumps({"python": sys.executable, "game_dir": g, "agents": {}}), encoding="utf-8")
    return tmp, proj


def chain(proj, upto=None):
    """Run the checker chain in order; returns {name: (code, output)}."""
    res = {}
    for name, args in CHAIN:
        res[name] = kit(proj, *args)
        if upto == name:
            break
    return res


# each case must be caught by the check it targets, not by an unrelated one
EXPECT = {"走廊窄于标准": "游戏尺度", "门没落在两个空间的交界上": "门在交界上", "规划条目丢了落点": "规划覆盖",
          "事件表里多了没人触发的事件": "事件", "整关面数估算超过预算": "预算",
          "起点安全屋缺主武器": "起点安全屋 R0 至少有 1 个 primary",
          "补给被挪到支线后安全屋不够": "起点安全屋 R0 至少有 1 个 medkit",
          "把基础补给标成特殊补给后安全屋不够": "起点安全屋 R0 至少有 1 个 primary",
          "大事件前缺基础补给": "大事件 event:0",
          "载具没写车速": "车速", "载具停车点不在路线上": "在路线上", "载具路线穿进楼里": "不碰楼",
          "载具停车点的继续条件写错": "继续条件写法", "载具终点还写了继续条件": "终点", "载具停车等的事件不在事件表里": "停车等的事件",
          "能打坏写在了不能打的物件上": "breakable",
          "建出来的空间没写室内意图": "有室内意图", "室内意图没写出事后怎样": "出事后怎样", "室内意图引用了不存在的照片": "引用的照片存在",
          "首次出现的房间类型没写比对项": "有比对项 items", "比对项的 type 不在固定词表里": "type 取固定词表",
          "比对项的 ask 直接问牌子写什么": "ask 是中性的", "比对项的照片不在资料库": "照片在资料库里",
          "比对项的照片框越界": "照片框是 0–1", "比对项的容差大过期望值的三成": "容差小于期望值",
          "两个房间用同一组比对项": "不在两个房间重复", "accept 写成超类词": "不是“房间”这类超类词"}


def run() -> int:
    bad = 0
    tmp, proj = fresh()
    try:
        chain(proj)  # first pass creates layout.build.json, spec.json and pages
        res = chain(proj)  # second pass: every checker again, now with all outputs present
        for name, (code, out) in res.items():
            ok = code == 0 and "Traceback" not in out
            print(("OK   " if ok else "FAIL ") + f"样例应通过：{name}" + ("" if ok else "\n" + out[-800:]))
            bad += 0 if ok else 1
        if not game_dir():
            print("NOTE 本机没找到游戏：实体类名的核验跳过，对应用例不算")
        bad += facts_checks(proj)
        bad += handoff_checks(proj)
        bad += status_checks(proj)
        bad += extension_checks(proj)
        bad += legacy_approval_checks(proj)
        bad += kb_checks(proj)
        bad += route_geom_checks()
        bad += budget_checks()
        bad += release_root_checks()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for what, rel, fn, must in CASES:
        if "类名" in what and not game_dir():
            continue
        tmp, proj = fresh()
        try:
            edit(proj, rel, fn)
            res = chain(proj, upto=must)
            code, out = res[must]
            # caught only when a named check failed or a decision was missing, never by a crash
            line = next((ln for ln in out.splitlines() if ln.startswith(("FAIL", "错误"))), "")
            want = EXPECT.get(what)
            if want:
                line = next((ln for ln in out.splitlines() if ln.startswith("FAIL") and want in ln), "")
            caught = code != 0 and bool(line) and "Traceback" not in out
            print(("OK   " if caught else "MISS ") + what + (f" → {line[:110]}" if caught else f"（{must} 没报错）"))
            bad += 0 if caught else 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    bad += verify_samples()
    bad += courtyard_wall_checks()
    bad += release_samples()
    bad += nav_checks()
    import v8_a_tests
    bad += v8_a_tests.run()
    import v8_c_tests
    bad += v8_c_tests.run()
    import v8_d_tests
    bad += v8_d_tests.run()
    import revision_tests
    bad += revision_tests.run()
    import verify_v4_tests
    bad += verify_v4_tests.run()
    import verify_v5_tests
    bad += verify_v5_tests.run()
    import verify_v6_tests
    bad += verify_v6_tests.run()
    import v10_shift_tests
    bad += v10_shift_tests.run()
    import v13_stepped_tests
    bad += v13_stepped_tests.run()
    import verify_i1_tests
    bad += verify_i1_tests.run()
    import stair_open_single_tests
    bad += stair_open_single_tests.run()
    import ident_tests
    bad += ident_tests.run()
    import scenery_tests
    bad += scenery_tests.run()
    import upgrade_tests
    bad += upgrade_tests.run()
    bad += ground_slope_checks()
    bad += interior_review_checks()
    print("selftest: " + ("全部通过" if not bad else f"{bad} 项没通过"))
    return 1 if bad else 0


def release_root_checks() -> int:
    """kit release: without release.development_roots the pack still takes the project's own resource folders,
    so hand-made models and materials are not silently left out of the add-on."""
    import release
    from project import root

    bad = 0

    def expect(what, passed, detail=""):
        nonlocal bad
        print(("OK   " if passed else "FAIL ") + what + ("" if passed else "：" + str(detail)))
        bad += 0 if passed else 1

    tmp, proj = fresh()
    old = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(proj)
        root.cache_clear()
        (proj / "models").mkdir(exist_ok=True)
        (proj / "materials").mkdir(exist_ok=True)
        roots, origin = release.development_roots({})
        expect("kit release：没配 development_roots 时收项目自己的 models、materials",
               [p.name for p in roots] == ["models", "materials"] and origin == "项目目录", (roots, origin))
        roots, origin = release.development_roots({"development_roots": [str(proj / "custom")]})
        expect("kit release：配了 development_roots 就只按配置收",
               [str(p) for p in roots] == [str(proj / "custom")] and origin == "release.development_roots",
               (roots, origin))
        (proj / "models").rmdir()
        (proj / "materials").rmdir()
        roots, origin = release.development_roots({})
        expect("kit release：项目里没有资源目录时返回空，由调用方给出警告", roots == [], roots)
    finally:
        if old is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old
        root.cache_clear()
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def budget_checks() -> int:
    """Budget goal honours a user-approved exception only within request_max."""
    from project import KitError, budget_goal, decisions_fp, level_items

    bad = 0

    def expect(what, passed, detail=""):
        nonlocal bad
        print(("OK   " if passed else "FAIL ") + what + ("" if passed else "：" + str(detail)))
        bad += 0 if passed else 1

    goal, exception = budget_goal(0.6, 4)
    expect("预算：裸数字照旧当目标", goal == 0.6 and exception is None, (goal, exception))

    goal, exception = budget_goal({"goal": 0.6, "warn": 0.8, "fail": 1.0}, 4)
    expect("预算：没有 approved 时按 goal", goal == 0.6 and exception is None, (goal, exception))

    approved = {"level": 4, "ratio": 0.64, "date": "2026-12-08", "by": "负责人",
                "why": "超标不大可以先申请批准，这次我批准"}
    value = {"goal": 0.6, "request_max": 0.70, "approved": [approved]}
    goal, exception = budget_goal(value, 4)
    expect("预算：批准的例外在 request_max 内生效并原样返回",
           goal == 0.64 and exception == approved, (goal, exception))

    goal, exception = budget_goal(value, 3)
    expect("预算：别的关的批准不影响本关", goal == 0.6 and exception is None, (goal, exception))

    try:
        budget_goal({"goal": 0.6, "request_max": 0.70,
                     "approved": [dict(approved, ratio=0.75)]}, 4)
        expect("预算：超过 request_max 的申请报错", False, "没有报错")
    except KitError as e:
        expect("预算：超过 request_max 的申请报错", "request_max" in str(e) or "上限" in str(e), e)

    try:
        budget_goal({"goal": 0.6, "request_max": 0.70,
                     "approved": [dict(approved, why="")]}, 4)
        expect("预算：缺负责人原话的批准报错", False, "没有报错")
    except KitError as e:
        expect("预算：缺负责人原话的批准报错", "why" in str(e), e)

    # approving level 4's exception must not make the other levels' reports and maps look stale
    before = [{"id": "map_budget_ratio", "value": {"goal": 0.6, "warn": 0.8, "fail": 1.0}}]
    after = [{"id": "map_budget_ratio", "value": {"goal": 0.6, "warn": 0.8, "fail": 1.0,
                                                   "request_max": 0.70, "approved": [approved]}}]
    ids = ["map_budget_ratio"]
    expect("预算：批准第 4 关后第 1 关的标准指纹不变",
           decisions_fp(ids, before, 1) == decisions_fp(ids, after, 1), (decisions_fp(ids, before, 1), decisions_fp(ids, after, 1)))
    expect("预算：第 1 关看到的标准值里没有别关的批准", level_items(after, 1) == before, level_items(after, 1))
    expect("预算：第 4 关的标准指纹随批准改变",
           decisions_fp(ids, before, 4) != decisions_fp(ids, after, 4))
    goal, exception = budget_goal(level_items(after, 4)[0]["value"], 4)
    expect("预算：第 4 关看到的标准值仍带自己的批准", goal == 0.64 and exception == approved, (goal, exception))

    return bad


def handoff_checks(proj) -> int:
    """kit spec writes elements / followups / handoff; a changed standard makes check reports stale."""
    bad = 0
    tmp = proj.parent / "handoff"
    shutil.copytree(proj, tmp)
    try:
        edit(tmp, "design/plan/levels/L1.json", lambda d: d["plays"][0].update({"precedent_status": "pending"}))
        kit(tmp, "plan", "build")
        kit(tmp, "spec", "1")
        ld = tmp / L
        res = []
        names = all((ld / n).exists() for n in ("elements.json", "followups.json", "handoff.json"))
        res.append(("kit spec 写出 elements / followups / handoff", names))
        if names:
            els = json.loads((ld / "elements.json").read_text(encoding="utf-8"))["elements"]
            res.append(("elements 带结构体的门和物件、开放区的封路", any(e["collection"] == "door" for e in els)
                        and any(e["collection"] == "object" for e in els) and any(e["collection"] == "boundary" for e in els)))
            res.append(("elements 的 key 整关唯一", len({e["key"] for e in els}) == len(els)))
            res.append(("elements 带载具的停车点和经过点", any(e["key"] == "yard/vehicle_stop/-/o_truck.tree" for e in els)
                        and any(e["collection"] == "vehicle_pass" for e in els)))
            fu = json.loads((ld / "followups.json").read_text(encoding="utf-8"))["items"]
            pk = next((f["key"] for f in fu if f["type"] == "play_precedent" and f["to"] == "build" and f["status"] == "open"), None)
            res.append(("玩法先例 pending 进 followups，交给生成线", bool(pk)))
            if pk:
                (ld / "followups.closed.json").write_text(json.dumps({pk: "selftest"}), encoding="utf-8")
                kit(tmp, "spec", "1")
                fu = json.loads((ld / "followups.json").read_text(encoding="utf-8"))["items"]
                res.append(("followups.closed.json 关掉的项显示 closed", any(f["key"] == pk and f["status"] == "closed" for f in fu)))
        kit(tmp, "approve", "P1", "P3", "P3/L1", "P4", "--note", "selftest")
        _, before = kit(tmp, "status")
        edit(tmp, "standards/decisions.json", lambda d: d["items"].append({"id": "zz_unused", "value": 1, "status": "暂定"}))
        _, mid = kit(tmp, "status")
        res.append(("改了没被用到的值，核验不过期", "核验过期" not in mid and "过期：跑 kit spec" not in mid))
        edit(tmp, "standards/decisions.json", lambda d: byid(d["items"], "corridor_min").__setitem__("value", byid(d["items"], "corridor_min")["value"] + 1))
        _, after = kit(tmp, "status")
        res.append(("改了待决定列表的值，结构体核验显示过期", "核验过期" not in before and "核验过期：A" in after))
        edit(tmp, "standards/decisions.json", lambda d: byid(d["items"], "brushside_cap").__setitem__("value", byid(d["items"], "brushside_cap")["value"] + 1))
        _, after2 = kit(tmp, "status")
        res.append(("改了 spec 用到的值（面数上限），spec 显示过期", "过期：跑 kit spec" in after2))
        res.append(("改了值，下一步不会被带回规划阶段", "下一步：P3" not in after))
        # D6 covers the design, not the embedded standards; handoff lists are compared by content
        kit(tmp, "spec", "1")
        stamp_d6(tmp)
        code6, out6 = kit(tmp, "approve", "L01/D6", "--note", "selftest")
        res.append(("D6 前置齐时能登记", code6 == 0 and "已记录拍板" in out6))
        edit(tmp, "standards/decisions.json", lambda d: byid(d["items"], "corridor_min").__setitem__("why", "selftest: why changed"))
        kit(tmp, "spec", "1")
        _, s6 = kit(tmp, "status")
        res.append(("只改待决定列表，重新合成后 D6 仍是已拍板", re.search(r"D6 整关拍板\s+已拍板", s6) is not None))
        edit(tmp, "sources/index.json", lambda d: d.append({"id": "S9999", "type": "web", "path": "web/x", "subject": "x", "grade": "无关",
                                                            "use": ["look"], "date": "2000-01-01", "url": "https://example.invalid"}))
        _, s7 = kit(tmp, "status")
        res.append(("加一条没被引用的资料，交接清单不过期", "交接清单过期" not in s7))
        edit(tmp, L + "/events.json", lambda d: d["events"][0].__setitem__("name", "selftest renamed"))
        kit(tmp, "spec", "1")
        _, s8 = kit(tmp, "status")
        res.append(("改了设计（事件），D6 显示拍板后已修改", re.search(r"D6 整关拍板\s+拍板后已修改", s8) is not None))
        wd = tmp / "work" / "L01"
        wd.mkdir(parents=True, exist_ok=True)
        els = json.loads((ld / "elements.json").read_text(encoding="utf-8"))["elements"]
        (wd / "gaps.json").write_text(json.dumps([{"id": "g1", "element": els[0]["key"], "problem": "x", "affects": ["walk"]},
                                                  {"id": "g2", "element": "no/such/-/key", "problem": "y", "affects": []}]), encoding="utf-8")
        _, s9 = kit(tmp, "status")
        res.append(("生成线缺口：element 拼错的报出来，影响玩法的计数", "找不到：g2" in s9 and "影响玩法的 1 条" in s9))
        for what, passed in res:
            print(("OK   " if passed else "FAIL ") + "交接：" + what + ("" if passed else "\n" + after[-800:]))
            bad += 0 if passed else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def legacy_approval_checks(proj) -> int:
    """A D6 approval recorded the old way (whole spec.json, standards included) survives a standards change
    when the design part of the committed spec it was recorded on is unchanged; a design edit still shows."""
    import hashlib
    bad = 0
    tmp = proj.parent / "legacy"
    shutil.copytree(proj, tmp)
    try:
        kit(tmp, "spec", "1")
        sp = tmp / L / "spec.json"
        rel = f"{L}/spec.json"
        old = hashlib.sha256(rel.encode() + sp.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]
        (tmp / "design" / "approvals.json").write_text(json.dumps({"L01/D6": {"sha": old, "date": "2000-01-01", "note": "old"}}), encoding="utf-8")
        g = lambda *a: subprocess.run(["git", "-C", str(tmp), *a], capture_output=True)  # noqa: E731
        g("init", "-q")
        g("add", "-A")
        g("-c", "user.name=selftest", "-c", "user.email=selftest@invalid", "commit", "-q", "-m", "x")
        edit(tmp, "standards/decisions.json", lambda d: d["items"].append({"id": "zz_new", "value": 1, "status": "暂定"}))
        kit(tmp, "spec", "1")
        _, s1 = kit(tmp, "status")
        edit(tmp, L + "/events.json", lambda d: d["events"][0].__setitem__("name", "selftest renamed"))
        kit(tmp, "spec", "1")
        _, s2 = kit(tmp, "status")
        for what, passed, out in (("旧算法登记的 D6，只改待决定列表后仍是已拍板", re.search(r"D6 整关拍板\s+已拍板", s1) is not None, s1),
                                  ("旧算法登记的 D6，改了设计后显示拍板后已修改", re.search(r"D6 整关拍板\s+拍板后已修改", s2) is not None, s2)):
            print(("OK   " if passed else "FAIL ") + "拍板：" + what + ("" if passed else "\n" + out[-800:]))
            bad += 0 if passed else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def facts_checks(proj) -> int:
    """D2 structural facts: kit status asks for them before drawing, waits for the answer, then lets drawing start."""
    bad = 0
    tmp = proj.parent / "facts"
    shutil.copytree(proj, tmp)
    try:
        for d in ("structures", "areas"):
            shutil.rmtree(tmp / L / d, ignore_errors=True)
            (tmp / L / d).mkdir()
        steps = []
        kit(tmp, "approve", "P1", "P3", "P3/L1", "P4", "--note", "selftest")
        _, out = kit(tmp, "status")
        steps.append(("没交时提示先交结构事实", "D2 结构事实            还没交" in out and "FACTS.md" in out.split("下一步")[-1]))
        (tmp / L / "FACTS.md").write_text("# 底稿\n", encoding="utf-8")
        _, out = kit(tmp, "status")
        steps.append(("交了没确认时提示等用户回答", "已交，等用户回答" in out and "等用户回答" in out.split("下一步")[-1]))
        (tmp / L / "FACTS.md").write_text("确认：2000-01-01\n# 底稿\n", encoding="utf-8")
        _, out = kit(tmp, "status")
        steps.append(("确认后提示开始画", "已确认" in out and "继续画" in out.split("下一步")[-1]))
        for what, passed in steps:
            print(("OK   " if passed else "FAIL ") + "结构事实：" + what + ("" if passed else "\n" + out[-800:]))
            bad += 0 if passed else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def extension_checks(proj) -> int:
    """A later level extends a shared structure: inherits the shell, adds and removes by id, may not touch the shell."""
    bad = 0
    code = (
        "import json, sys, os\n"
        f"sys.path.insert(0, r'{KIT / 'scripts' / 'kitlib'}')\n"
        "import structure\n"
        f"d = __import__('pathlib').Path(r'{proj}') / 'design/detail/L02/structures'\n"
        "d.mkdir(parents=True, exist_ok=True)\n"
        "ext = {'extends': 'design/detail/L01/structures/A.json', 'level': 2, 'remove': ['cd1'],\n"
        "       'floors': [{'level': 2, 'spaces': [{'id': 'r_new', 'kind': 'room', 'rects': [[20, 7.2, 23.8, 11.76]], 'use': 'x', 'src': '@made'}],\n"
        "                   'doors': [{'id': 'd_new', 'between': ['r_new', 'c2'], 'at': [21.9, 7.1], 'axis': 'u', 'width': 1.2, 'height': 2.7, 'state': 'open', 'kind': 'door', 'src': '@made'}]}],\n"
        "       'objects': [], 'plan_refs': [], 'route': {'path': [[2, 'c2'], [2, 'r_new']], 'must_reach': [], 'must_not_reach': []}}\n"
        "(d / 'A.json').write_text(json.dumps(ext), encoding='utf-8')\n"
        "s = structure.load_spec(d / 'A.json')\n"
        "f2 = next(f for f in s['floors'] if f['level'] == 2)\n"
        "print('SHELL', s['outline'] == 'A' and bool(s['shell']['facades']))\n"
        "print('ADDED', any(x['id'] == 'r_new' for x in f2['spaces']) and any(x['id'] == 'r_start' for x in f2['spaces']))\n"
        "print('REMOVED', not any(x['id'] == 'cd1' for x in f2['closed_doors']))\n"
        "print('OWN', s['objects'] == [] and s['level'] == 2)\n"
        "ext['shell'] = {}\n"
        "(d / 'A.json').write_text(json.dumps(ext), encoding='utf-8')\n"
        "try:\n"
        "    structure.load_spec(d / 'A.json'); print('FORBID False')\n"
        "except Exception as e:\n"
        "    print('FORBID', '外壳' in str(e))\n"
        "ext.pop('shell')\n"
        "ext['floors'][0]['doors'][0].update({'state': 'blocked', 'five': {'挡什么': 'x', '玩家翻越': '不能', '感染者翻越': '能', '视线': '看不穿', '理由': 'x'},\n"
        "                                     'cross': {'survivor': False, 'infected': 'ai', 'sight': 'blocked', 'method': 'clutter'}})\n"
        "(d / 'A.json').write_text(json.dumps(ext), encoding='utf-8')\n"
        "from project import decisions\n"
        "s = structure.load_spec(d / 'A.json'); m = structure.build(s); structure.opening_access(m)\n"
        "exp = structure.export(s, m, decisions())\n"
        "dn = next(x for f in exp['floors'] for x in f['doors'] if x['id'] == 'd_new')\n"
        "print('CROSS', dn.get('cross', {}).get('infected') == 'ai')\n"
        "import area, geo, project\n"
        "y = json.loads((d.parents[1] / 'L01/areas/yard.json').read_text(encoding='utf-8'))\n"
        "y['links'][0]['file'] = 'design/detail/L02/structures/A.json'\n"
        "try:\n"
        "    res = area.check(y, geo.load(), decisions(), project.sources(), project.plan_level(1))\n"
        "    lk = [r for r in res if r['check'].startswith('Lout 门点')]\n"
        "    print('AREALINK', bool(lk) and all(r['pass'] for r in lk))\n"
        "except Exception as e:\n"
        "    print('AREALINK False', type(e).__name__, e)\n"
    )
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "KIT_PROJECT": str(proj)}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", env=env)
    res = out.stdout + out.stderr
    for key, what in (("SHELL", "扩展文件继承写入关的外壳"), ("ADDED", "扩展文件新增空间、保留写入关的空间"),
                      ("REMOVED", "扩展文件用 remove 去掉写入关的元素"), ("OWN", "物件、关号属于扩展所在的关"),
                      ("FORBID", "扩展文件写外壳字段时报错"), ("CROSS", "扩展文件里封住的门，搭建数据带出 cross"),
                      ("AREALINK", "开放区接别关扩展的楼，按合并后的结构体读门坐标")):
        passed = f"{key} True" in res
        print(("OK   " if passed else "FAIL ") + "extends：" + what + ("" if passed else "\n" + res[-800:]))
        bad += 0 if passed else 1
    import shutil as _sh
    _sh.rmtree(proj / "design" / "detail" / "L02", ignore_errors=True)
    return bad


def status_checks(proj) -> int:
    """kit status and kit approve: D1 without compression candidates needs no approval, facade-only
    structures need none, several units can be approved at once, and an edit shows as changed."""
    bad = 0

    def expect(what, passed, out=""):
        nonlocal bad
        print(("OK   " if passed else "FAIL ") + what + ("" if passed else "\n" + out[-600:]))
        bad += 0 if passed else 1

    _, out = kit(proj, "status")
    expect("status：没有压缩候选时 D1 不要求拍板", "完成（无压缩候选" in out, out)
    if "Kit 版本" in out:
        expect("status：没确认过 Kit 版本时提示 --ack", "kit status --ack" in out, out)
        kit(proj, "status", "--ack")
        _, out2 = kit(proj, "status")
        expect("status --ack 之后不再提示", "--ack" not in out2.split("\n\n")[0], out2[:400])
    kit(proj, "approve", "P1", "P3", "P3/L1", "P4", "--note", "selftest")
    _, out = kit(proj, "status")
    expect("status：全部画完、核验全过时，下一步是交整关详设", "下一步：L01 整关详设" in out and "kit approve L01/detail" in out, out[-1500:])
    shell = proj / L / "structures" / "B.json"
    shell.write_text(json.dumps({"grade": "外立面"}), encoding="utf-8")
    _, out = kit(proj, "status")
    expect("status：只有外壳的结构体不要求拍板", "1 个只有外壳" in out and "待拍板：A；" not in out.replace("待拍板：A\n", ""), out)
    shell.unlink()
    code, out = kit(proj, "approve", "L01/detail", "--note", "selftest")
    expect("approve：L01/detail 一次登记整关的结构体和开放区", code == 0 and out.count("已记录拍板") == 2, out)
    _, out = kit(proj, "status")
    expect("status：登记后结构体和开放区显示已拍板", "拍板 1/1" in out and "待拍板：" not in out, out)
    kit(proj, "page", "1")
    html = (proj / L / "level.html").read_text(encoding="utf-8")
    expect("page：刚拍板、还没改东西时改动清单为空", '"changes": []' in html and '"diff_base":' in html, "")
    edit(proj, f"{L}/structures/A.json", lambda d: d["floors"][0]["doors"][0].update({"width_m": 1.2}))
    kit(proj, "page", "1")
    html = (proj / L / "level.html").read_text(encoding="utf-8")
    expect("page：拍板后改了一扇门宽，评审页列出这处改动",
           '"field": "width_m"' in html and '"after": 1.2' in html and '"changes": [{' in html, "")
    edit(proj, f"{L}/areas/yard.json", lambda d: d.__setitem__("title", d.get("title", "") + " "))
    _, out = kit(proj, "status")
    expect("status：拍板后改了文件显示“拍板后已修改”", "拍板后已修改：yard" in out, out)
    edit(proj, "design/plan/levels/L1.json", lambda d: d["legs"][0].update({"compress": True, "compress_why": "selftest"}))
    _, out = kit(proj, "status")
    expect("status：有压缩候选时 D1 要求拍板", "段压缩候选；待拍板" in out, out)
    # D6 前置：盲审、生成图对比、spec 核验都齐了才让登记（12-09 的 approve 照样登记）
    kit(proj, "spec", "1")
    stamp_d6(proj)
    blind = proj / L / "BLIND-REVIEW.json"
    prev = proj / L / "PREVIEW-REVIEW.json"
    keep_blind, keep_prev = blind.read_bytes(), prev.read_bytes()
    blind.unlink()
    code, out = kit(proj, "approve", "L01/D6", "--note", "selftest")
    expect("approve：缺盲审时拒绝登记 D6", code != 0 and "缺 BLIND-REVIEW.json" in out, out)
    stamp_d6(proj)
    prev.unlink()
    code, out = kit(proj, "approve", "L01/D6", "--note", "selftest")
    expect("approve：缺生成图对比时拒绝登记 D6", code != 0 and "缺 PREVIEW-REVIEW.json" in out, out)
    prev.write_bytes(b'{"skipped": "  "}')
    stamp_d6(proj)
    code, out = kit(proj, "approve", "L01/D6", "--note", "selftest")
    expect("approve：skipped 没写理由时拒绝登记 D6", code != 0 and "skipped 没写理由" in out, out)
    prev.write_bytes(keep_prev)
    blind.write_bytes(b"[]")
    old = __import__("time").time() - 60
    os.utime(blind, (old, old))
    code, out = kit(proj, "approve", "L01/D6", "--note", "selftest")
    expect("approve：盲审比设计旧时拒绝登记 D6", code != 0 and "盲审过期" in out, out)
    prev.write_bytes(keep_prev)
    blind.write_bytes(keep_blind)
    stamp_d6(proj)
    code, out = kit(proj, "approve", "L01/D6", "--note", "selftest")
    expect("approve：前置齐时登记 D6", code == 0 and "已记录拍板" in out, out)
    _, out = kit(proj, "status")
    expect("status：D6 前置齐时显示齐", "D6 前置" in out and "齐" in out, out)
    # S6：G10 要人工任务全验过、G9 已登记；G0 要 G0 的待决定项都定了
    wd = proj / "work" / "L01"
    wd.mkdir(parents=True, exist_ok=True)
    todo = wd / "human-todo.json"
    code, out = kit(proj, "approve", "L01/G10", "--note", "selftest")
    expect("approve：缺人工任务清单时拒绝登记 G10", code != 0 and "human-todo.json" in out, out)
    todo.write_text(json.dumps([{"id": "t1", "result": None}, {"id": "t2", "result": "PASS"}]), encoding="utf-8")
    code, out = kit(proj, "approve", "L01/G10", "--note", "selftest")
    expect("approve：还有没验的人工任务时拒绝登记 G10", code != 0 and "result 为 null" in out and "t1" in out, out)
    todo.write_text(json.dumps([{"id": "t1", "result": "PASS"}]), encoding="utf-8")
    code, out = kit(proj, "approve", "L01/G10", "--note", "selftest")
    expect("approve：G9 没登记时拒绝登记 G10", code != 0 and "L01/G9 还没登记" in out, out)
    import manage as manage_mod
    old_root = os.environ.get("KIT_PROJECT")
    try:
        os.environ["KIT_PROJECT"] = str(proj)
        g9 = manage_mod._sha(manage_mod.units()["L01/G9"])
    finally:
        if old_root is None:
            os.environ.pop("KIT_PROJECT", None)
        else:
            os.environ["KIT_PROJECT"] = old_root
    edit(proj, "design/approvals.json", lambda d: d.__setitem__("L01/G9", {"sha": g9, "date": "2026-01-01", "note": "selftest"}))
    code, out = kit(proj, "approve", "L01/G10", "--note", "selftest")
    expect("approve：人工任务全验过、G9 已登记时登记 G10", code == 0 and "已记录拍板：L01/G10" in out, out)
    art = proj / "standards" / "art.md"
    art.write_text("# 美术规范（样例）\n", encoding="utf-8")
    edit(proj, "standards/decisions.json", lambda d: d["items"].append({"id": "zz_g0_open", "value": None, "step": "G0"}))
    code, out = kit(proj, "approve", "G0", "--note", "selftest")
    expect("approve：G0 的待决定项没定时拒绝登记 G0", code != 0 and "zz_g0_open" in out, out)
    edit(proj, "standards/decisions.json", lambda d: d.__setitem__("items", [i for i in d["items"] if i["id"] != "zz_g0_open"]))
    code, out = kit(proj, "approve", "G0", "--note", "selftest")
    expect("approve：G0 待决定项都定了时登记 G0", code == 0 and "已记录拍板：G0" in out, out)
    art.unlink()
    return bad



def kb_checks(proj) -> int:
    """Verify kb/index.jsonl + kb/entries/*.json integrity, required vanilla evidence, and kit kb CLI."""
    import kb as kb_mod

    bad = 0

    def expect(what, passed, detail=""):
        nonlocal bad
        print(("OK   " if passed else "FAIL ") + f"kb：{what}" + ("" if passed else f"\n{detail[:600]}"))
        bad += 0 if passed else 1

    required_ids = {
        "elevator", "changelevel_temp_finale", "saferoom_door", "vehicle_tracktrain",
        "scavenge_respawn_items", "door_clearance_envelope", "text_overlays_decals",
        "vbsp_snapvector_sliver", "noclip_decoration_alignment", "weapon_spawn_physics_support",
        "water_slow_and_lethal",
    }
    rows = kb_mod.load_index()
    idx_ids = [r["id"] for r in rows]
    entry_files = {p.stem for p in kb_mod.ENTRIES_DIR.glob("*.json")}
    expect("索引与条目文件一一对应且包含首批 11 项",
           len(idx_ids) == len(set(idx_ids)) and set(idx_ids) == entry_files and required_ids <= entry_files,
           f"idx={idx_ids} files={sorted(entry_files)}")
    bad_entries = []
    for r in rows:
        e = kb_mod.load_entry(r["id"])
        ev = e.get("evidence") or []
        ev_ok = bool(ev) and all(isinstance(x, dict) and (x.get("map") or x.get("source")) and x.get("notes") for x in ev)
        if not (e.get("id") == r["id"] and e.get("steps") == r.get("steps") and e.get("classes") == r.get("classes")
                and e.get("tags") == r.get("tags") and e.get("when") == r.get("when")
                and e.get("rules") and e.get("anti_patterns") and e.get("invariants") and ev_ok):
            bad_entries.append(r["id"])
    expect("每条结构化字段与实测原版证据非空且和索引一致", not bad_entries, f"异常条目={bad_entries}")

    code_l, out_l = kit(proj, "kb", "list")
    code_ls, out_ls = kit(proj, "kb", "list", "--step", "G4")
    expect("kit kb list 与按步骤过滤正常输出",
           code_l == 0 and len(out_l.splitlines()) >= 11 and code_ls == 0 and "elevator" in out_ls and "vbsp_snapvector_sliver" not in out_ls,
           out_l + "\n" + out_ls)
    code_s, out_s = kit(proj, "kb", "search", "func_elevator")
    code_s2, out_s2 = kit(proj, "kb", "search", "weapon_spawn")
    expect("kit kb search 按类名/关键词命中",
           code_s == 0 and "elevator" in out_s and code_s2 == 0 and "weapon_spawn_physics_support" in out_s2,
           out_s + "\n" + out_s2)
    code_sh, out_sh = kit(proj, "kb", "show", "elevator")
    code_shj, out_shj = kit(proj, "kb", "show", "water_slow_and_lethal", "--format", "json")
    code_miss, out_miss = kit(proj, "kb", "show", "nonexistent_topic_id")
    expect("kit kb show 正常输出紧凑/JSON 条目且缺条目按 KitError 退出",
           code_sh == 0 and "c1m1_hotel" in out_sh and code_shj == 0 and "c3m1_plankcountry" in out_shj and code_miss == 2 and "Traceback" not in out_miss,
           out_sh + "\n" + out_shj + "\n" + out_miss)
    return bad


def route_geom_checks() -> int:
    """Regression checks for concave/ring structure route_m and elevated area ground_at snapping."""
    from shapely.geometry import LineString, Point, Polygon
    import structure
    import vdesign

    bad = 0

    def expect(what, passed, detail=""):
        nonlocal bad
        print(("OK   " if passed else "FAIL ") + what + ("" if passed else f"\n{detail}"))
        if not passed:
            bad += 1

    # 1. 回字形环廊：外圈 [0,0]-[16,16]，中庭内洞 [4,4]-[12,12]，南门 (8,0) 到北门 (8,16)
    ring_poly = Polygon(
        [(0, 0), (16, 0), (16, 16), (0, 16)],
        [[(4, 4), (12, 4), (12, 12), (4, 12)]],
    )
    rect_poly = Polygon([(0, 0), (10, 0), (10, 4), (0, 4)])
    spec_ring = {"route": {"path": ["outside", [1, "corridor_ring"], [1, "exit_room"]]}}
    m_ring = {
        "floors": {
            1: {
                "spaces": [
                    {"id": "corridor_ring", "geom": ring_poly},
                    {"id": "exit_room", "geom": Polygon([(6, 16), (10, 16), (10, 20), (6, 20)])},
                ],
                "doors": [
                    {"id": "d_in", "between": ["outside", "corridor_ring"], "at": [8.0, 0.0]},
                    {"id": "d_out", "between": ["corridor_ring", "exit_room"], "at": [8.0, 16.0]},
                ],
            }
        }
    }
    structure.route_points(spec_ring, m_ring)
    rpts = [q for q in m_ring["floors"][1]["route_pts"] if q[1] <= 16.0 + 1e-6]
    ring_ok = ring_poly.buffer(1e-5)
    ring_valid = (
        len(rpts) >= 3
        and all(ring_ok.contains(Point(q)) for q in rpts)
        and ring_ok.covers(LineString(rpts))
    )
    expect("回字形环廊 route_m 点与连线均严格落在走廊多边形内", ring_valid, f"pts={rpts}")

    # 常规凸矩形仍走长轴中心线
    spec_rect = {"route": {"path": ["outside", [1, "rect_hall"], [1, "next_room"]]}}
    m_rect = {
        "floors": {
            1: {
                "spaces": [
                    {"id": "rect_hall", "geom": rect_poly, "rects": [[0.0, 0.0, 10.0, 4.0]]},
                    {"id": "next_room", "geom": Polygon([(8, 4), (10, 4), (10, 6), (8, 6)])},
                ],
                "doors": [
                    {"id": "d_in", "between": ["outside", "rect_hall"], "at": [1.0, 0.0]},
                    {"id": "d_out", "between": ["rect_hall", "next_room"], "at": [9.0, 4.0]},
                ],
            }
        }
    }
    structure.route_points(spec_rect, m_rect)
    rect_pts = m_rect["floors"][1]["route_pts"]
    expect(
        "常规凸矩形保持原有长轴中心线投影",
        rect_pts[:4] == [(1.0, 0.0), (1.0, 2.0), (9.0, 2.0), (9.0, 4.0)],
        f"pts={rect_pts}",
    )

    # 2. 架空平台门口外墙中心线偏出 0.15 m 时应吸附到平台 elev_m，而不是回退 default_ground_m
    design = vdesign.Design(
        {
            "layout": {"origin_m": [0.0, 0.0], "default_ground_m": 0.0},
            "structures": [],
            "areas": [
                {
                    "id": "skybridge",
                    "data": {
                        "area": [[0, 0], [20, 0], [20, 20], [0, 20]],
                        "ground": [
                            {"id": "deck", "elev_m": 8.4, "polys": [[[2.0, 2.0], [10.0, 2.0], [10.0, 6.0], [2.0, 6.0]]]},
                        ],
                        "route": {"main": [[1.85, 4.0], [6.0, 4.0]]},
                    },
                },
                {
                    "id": "yard",
                    "data": {
                        "area": [[0, 0], [20, 0], [20, 20], [0, 20]],
                        "ground": [
                            {"id": "low", "elev_m": 0.0, "polys": [[[0.0, 0.0], [1.75, 0.0], [1.75, 8.0], [0.0, 8.0]]]},
                        ],
                    },
                },
            ],
        },
        [],
    )
    elev_self = design.ground_at(1.85, 4.0, area_id="skybridge")
    elev_far = design.ground_at(1.5, 10.0, area_id="skybridge")
    wps = design.waypoints()
    wp0_z_m = wps[0][2][2] * 0.0254 if wps else None
    expect(
        "架空平台门口边沿 0.15 m 路线点优先吸附所属开放区 elev_m",
        abs(elev_self - 8.4) < 1e-6 and wp0_z_m is not None and abs(wp0_z_m - 8.4) < 1e-4 and abs(elev_far - 0.0) < 1e-6,
        f"elev_self={elev_self}, wp0_z_m={wp0_z_m}, elev_far={elev_far}",
    )
    return bad


def ground_slope_checks() -> int:
    from copy import deepcopy
    from area import check_slopes
    from groundz import polygon, z
    from verify import route_peak
    from vsamples import slope_zone

    slope = slope_zone()
    a, _, b, _ = slope["polys"][0]
    flat = {"id": "flat", "elev_m": 0, "edge": "flush",
            "polys": [[[a[0] - 1, a[1]], a, [a[0], b[1]], [a[0] - 1, b[1]]]]}
    xyz = deepcopy(slope)
    xyz["points"] = {"at": [[x, y, z(slope, x, y)] for x, y in slope["polys"][0]]}
    del xyz["profile"]
    steps = deepcopy(slope)
    del steps["profile"]
    steps["steps"] = {"line": slope["profile"]["line"], "z_m": slope["profile"]["z_m"], "riser_m": 0.15}
    mid = [(a[k] + b[k]) / 2 for k in range(2)]
    tests = [
        ("profile 查询", abs(z(slope, *mid) - 0.3048) < 1e-9),
        ("points 三角网查询", abs(z(xyz, *mid) - 0.3048) < 1e-9),
        ("steps 按踏步取值", abs(z(steps, *mid) - 0.3048) < 1e-6),
        ("台阶按踏步高判、不按坡道纵坡判", route_peak(steps, [((0, 0), (0, 0, None)), ((0.5, 0), (0, 0.1524, [0.5, 0])), ((1.0, 0), (0, 0.1524, [1, 0]))], 39.37, 15, 18)[0] == "riser_u"),
        ("坡面仍按纵坡判", route_peak(slope, [((0, 0), (0, 0, None)), ((0.5, 0), (0, 0.1, [0.5, 0]))], 39.37, 15, 18)[0] == "slope_pct"),
    ]
    for label, zone, flat_z, limit, expected_fail, step_max in (
        ("坡面和平面 flush", slope, 0, 10, "", 18),
        ("flush 高差超限", slope, 0.03, 10, "flush", 18),
        ("坡度超限", slope, 0, 5, "max_ground_slope_pct", 18),
        ("真实水低于坡面", {**slope, "water": {"bottom_m": -1, "surface_m": .3}}, 0, 10, "真实水面", 18),
        ("台阶不受坡道纵坡限制", steps, 0, 1, "", 18),
        ("台阶踏步高超限", steps, 0, 1000, "step_max", 2),
    ):
        failures = []

        def ok(_group, name, passed, _detail=""):
            if not passed:
                failures.append(name)

        flat["elev_m"] = flat_z
        check_slopes(ok, [(item, polygon(item["polys"][0])) for item in (zone, flat)],
                     {"max_ground_slope_pct": limit, "step_max": step_max})
        tests.append((label, len(failures) == 1 and expected_fail in failures[0] if expected_fail else not failures))
    for label, passed in tests:
        print(("OK   " if passed else "FAIL ") + label)
    return sum(not passed for _, passed in tests)


def verify_samples(only=None) -> int:
    """kit verify against the known-bad maps (scripts/kitlib/vsamples.py): each must be reported by the checks it
    names, the good map must pass. Needs the game and its vbsp; skipped (and said so) without them."""
    import vsamples
    g = game_dir()
    vbsp = Path(g, "bin", "vbsp.exe") if g else None
    if not g or not vbsp.exists():
        print("NOTE 本机没找到游戏或 vbsp（Authoring Tools）：kit verify 的坏样本没跑")
        return 0
    try:
        import srctools  # noqa: F401
        import scipy  # noqa: F401
    except ImportError:
        print("NOTE 当前 python 没装 srctools 或 scipy：kit verify 的坏样本没跑（用项目的 python 跑 kit selftest）")
        return 0
    bad = 0
    tmp, proj = fresh()
    try:
        verify_project(proj)
        dec_p = proj / "standards" / "decisions.json"
        dec_text = dec_p.read_text(encoding="utf-8")
        ld = proj / L
        ld.mkdir(parents=True, exist_ok=True)
        import time as _t
        for name, what, fn, must in [("good", "好样本", None, [])] + vsamples.SAMPLES:
            if only and name not in only:
                continue
            _t.sleep(1.1)  # file times: the map must be newer than the design and the generator
            vsamples.design(ld)
            edit(proj, f"{L}/spec.json", lambda spec: vsamples.sample_design(name, spec))
            vsamples.sample_work(name, proj)
            (proj / "generator" / "gen.py").write_text("# sample generator\n", encoding="utf-8")
            dec_p.write_text(dec_text, encoding="utf-8")
            os.utime(ld / "spec.json")
            os.utime(ld / "elements.json")
            _t.sleep(1.1)
            bsp = vsamples.build(proj, name, fn, vbsp, Path(g))
            if name == "good":
                import hashlib
                expected = {"\n": "7e1b3c2d8de4ca23496322b0016cc9c5ce19395199f75dc30ce4c059c059e72b"}
                # compare the LF-normalised content so a CRLF checkout and a LF checkout agree
                data = bsp.with_suffix(".vmf").read_bytes().replace(b"\r\n", b"\n")
                actual = hashlib.sha256(data).hexdigest()
                ok = actual == expected["\n"]
                print(("OK   " if ok else "FAIL ") + "常值 elev_m 样例 VMF 与 v8 基线一致"
                      + ("" if ok else f"：归一后 sha256 {actual}"))
                bad += not ok
            run = vsamples.RUN.get(name, {})
            if name == "prt_bloat":
                # first run good map on --build quick to establish prt-baseline.json, then recompile bloated map
                good_bsp = vsamples.build(proj, "good_base", None, vbsp, Path(g))
                vsamples.compile_rest(good_bsp, Path(g), fast=True)
                code0, out0 = kit(proj, "verify", "1", "--step", "G3", "--only", "compile", "--build", "quick")
                if code0 != 0 or not (proj / "work" / "L01" / "prt-baseline.json").exists():
                    print(f"FAIL kit verify 样本 {name}：基线没建出来\n{out0[-800:]}")
                    bad += 1
                    continue
                _t.sleep(1.1)
                bsp = vsamples.build(proj, name, fn, vbsp, Path(g))
            if run.get("quick_first"):
                vsamples.compile_rest(bsp, Path(g), fast=True)
                write_interior_review(proj, bsp)
                code, out = kit(proj, "verify", "1", "--step", "G6", "--build", "quick")
                if code != 0:
                    print(f"FAIL kit verify 样本 {name}：快速档本该通过\n{out[-1500:]}")
                    bad += 1
                    continue
                vsamples.run_vbsp(bsp.with_suffix(".vmf"), vbsp, Path(g))
            if run.get("compile"):
                vsamples.compile_rest(bsp, Path(g), fast=run["compile"] == "quick")
            if name == "stale_vmf":
                _t.sleep(1.1)
                (proj / "generator" / "gen.py").write_text("# changed after the map was built\n", encoding="utf-8")
            if name == "other_level_generator":
                _t.sleep(1.1)
                (proj / "generator" / "levels" / "L02.py").write_text("# L02 changed after this map was built\n", encoding="utf-8")
            if name in ("unused_decision", "used_decision"):
                vm = next((proj / "build" / "L01").glob("*.vmf"))
                kit(proj, "inputs", "1", "--vmf", str(vm), "--used", "corridor_min,route_door_w_min")
                _t.sleep(1.1)
                changed = "plan_route_pad_m" if name == "unused_decision" else "corridor_min"
                edit(proj, "standards/decisions.json", lambda d: byid(d["items"], changed).__setitem__("value", byid(d["items"], changed)["value"] + 1))
            if name == "stale_bsp":
                _t.sleep(1.1)
                vm = next((proj / "build" / "L01").glob("*.vmf"))
                vm.write_text(vm.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            shutil.rmtree(proj / "build" / "L01" / "stamps", ignore_errors=True)
            (proj / "work" / "L01" / "step-state.json").unlink(missing_ok=True)
            vsamples.sample_ident(name, proj, bsp)
            write_interior_review(proj, bsp)
            code, out = kit(proj, "verify", "1", *(run.get("args") or ["--step", "G6"]))
            try:
                res = json.loads((proj / "work" / "L01" / "verify.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                res = None
            if os.environ.get("KIT_SAMPLE_KEEP"):
                keep = Path(os.environ["KIT_SAMPLE_KEEP"]) / name
                shutil.rmtree(keep, ignore_errors=True)
                shutil.copytree(proj / "work" / "L01", keep / "work")
                shutil.copytree(proj / "build" / "L01", keep / "build")
            if res is None or "Traceback" in out:
                print(f"FAIL kit verify 样本 {name}：没跑完\n{out[-1500:]}")
                bad += 1
                continue
            got = {f["check"] for f in res["findings"] if f["severity"] == "FAIL"}
            if run.get("warn"):
                got |= {f["check"] for f in res["findings"] if f["severity"] == "WARN"}
            if run.get("pending"):
                st = {ch["id"]: ch.get("status") for ch in res["checks"]}
                miss = [cid for cid in run["pending"] if st.get(cid) != "待完整编译" or cid not in res.get("pending_full", [])]
                hit = sorted({f["check"] for f in res["findings"]} & set(run.get("absent", [])))
                ok = not miss and not hit and res["passed"]
                print(("OK   " if ok else "FAIL ") + f"kit verify 样本 {name}（{what}）：{'、'.join(run['pending'])} 标为待完整编译"
                      + ("" if ok else f"：状态 {[(c, st.get(c)) for c in run['pending']]}，报出 {hit}，passed {res['passed']}"))
            elif run.get("coverage_incomplete"):
                want = run["coverage_incomplete"]
                hit = sorted({f["check"] for f in res["findings"]} & set(run.get("absent", [])))
                miss = [cid for cid in want if cid not in res.get("static_uncovered", [])]
                ok = (res["passed"] is True and res.get("coverage_complete") is False and not miss
                      and not hit and res["fail"] == 0)
                print(("OK   " if ok else "FAIL ") + f"kit verify 样本 {name}（{what}）passed 为 true、覆盖未完成 "
                      + "、".join(want) + "、不报 " + "、".join(run.get("absent", []))
                      + ("" if ok else f"：passed {res['passed']}，coverage_complete {res.get('coverage_complete')}，"
                         f"static_uncovered {res.get('static_uncovered')}，报出 {hit}，fail {res['fail']}"))
            elif run.get("absent"):
                hit = sorted({f["check"] for f in res["findings"]} & set(run["absent"]))
                ok = not hit
                print(("OK   " if ok else "FAIL ") + f"kit verify 样本 {name}（{what}）不报 {'、'.join(run['absent'])}"
                      + ("" if ok else "：" + "；".join(f"{f['check']} {f['what'][:90]}" for f in res["findings"] if f["check"] in hit)[:800]))
            elif name == "good" or name in vsamples.MUST_PASS:
                ok = res["passed"]
                print(("OK   " if ok else "FAIL ") + ("kit verify 好样本全过" if name == "good" else f"kit verify 应通过的样本 {name}（{what}）全过")
                      + ("" if ok else "：" + "；".join(f"{f['check']} {f['what'][:90]}" for f in res["findings"] if f["severity"] == "FAIL")[:1500]
                         + "；静态未覆盖 " + "、".join(res.get("static_uncovered", []))))
            else:
                miss = [c for c in must if c not in got]
                ok = not miss and (code == 1 or bool(run.get("warn")))
                print(("OK   " if ok else "MISS ") + f"kit verify 坏样本 {name}（{what}）→ " + ("、".join(sorted(got)) if ok else f"缺 {'、'.join(miss)}，报出的是 {'、'.join(sorted(got)) or '无'}"))
            if run.get("finding"):
                cid, text, severity = run["finding"]
                if not any(f["check"] == cid and text in f["what"] and f["severity"] == severity for f in res["findings"]):
                    print(f"FAIL 样本 {name} 缺 {cid} {severity} {text}")
                    ok = False
            bad += 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def write_interior_review(proj, bsp, mutate=None):
    """Make work/L01/interior-review.json match this spec and this BSP: one 1x1 PNG per built space."""
    import base64
    import hashlib
    work = proj / "work" / "L01"
    pics = work / "review"
    pics.mkdir(parents=True, exist_ok=True)
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    spec = json.loads((proj / L / "spec.json").read_text(encoding="utf-8"))
    rooms, n = [], 0
    for st in spec.get("structures", []):
        for fl in st.get("data", {}).get("floors", []):
            for sp in fl.get("spaces", []):
                if not (sp.get("poly_m") or sp.get("rects_m")):
                    continue
                n += 1
                name = f"img{n:04d}.png"
                (pics / name).write_bytes(png)
                rooms.append({"key": f"{st['id']}/space/{fl['level']}/{sp['id']}", "images": [name],
                              "image_sha256": {name: hashlib.sha256(png).hexdigest()}, "answer": "（样例）"})
    import vmap
    data = {"visual_sha": vmap.visual_sha(vmap.MapData(bsp))["visual_sha"], "rooms": rooms}
    if mutate:
        mutate(data)
    (work / "interior-review.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def _canary_fixture_shot():
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (256, 144), (95, 100, 105))
    draw = ImageDraw.Draw(image)
    for x in (6, 30, 54, 78, 102, 140, 164, 188, 212, 236):
        light, dark = ((235, 225, 205), (24, 30, 35)) if x < 128 else ((24, 30, 35), (235, 225, 205))
        draw.rectangle((x, 7, x+18, 119), fill=light)
        draw.rectangle((x+9, 12, x+18, 114), fill=dark)
    for y in (23, 49, 79, 105):
        draw.rectangle((0, y, 119, y+4), fill=(95, 135, 157))
        draw.rectangle((139, y+7, 255, y+11), fill=(155, 112, 83))
    return image


def _canary_image_checks():
    from pathlib import Path
    from random import Random
    from unittest.mock import patch
    from PIL import Image
    import blind

    limits = (blind._canary_distances(0, 15, (1 << 24) - 1)
              and not blind._canary_distances(0, 31, (1 << 24) - 1)
              and not blind._canary_distances(0, 15, (1 << 23) - 1))
    projection = {key: {"accept": [key * 2], "items": [{"id": "item", "ask": "问哪一项？", "type": "数量",
                   "expect": n, "photo": {"ref": f"fixture-{n}", "box": [0, 0, 1, 1]}}]}
                  for n, key in enumerate(("a", "b"), 1)}
    with patch.object(blind, "review_projection", return_value=projection), patch.object(blind, "interiors", return_value={}):
        old = blind.layout(None, "photo-legacy", schema=blind.LEGACY_PLAN)
        answers = {"groups": [{"group": g["group"], "identified_as": (g["key"] or "") * 2, "basis": "see", "items": [
            {"id": q["id"], "result": q.get("correct", "same")} for q in g["questions"]]} for g in old["groups"]]}
        _, problems = blind.judge(None, "photo-legacy", answers, layout_data=old)
        legacy_ok = not problems and blind._sha_json(old) == "bb044dfc89e1ebd2bc04ef1c86b0c9e4e208bf50d53779e403e3285a7556e81a"
        answers["groups"][0]["items"][0]["result"] = "unsure"
        _, problems = blind.judge(None, "photo-legacy", answers, layout_data=old)
        legacy_ok = legacy_ok and any("canary 答错" in p for p in problems)
    with tempfile.TemporaryDirectory() as folder:
        flat = Image.new("RGB", (256, 144), (90, 90, 90))
        gradient = Image.linear_gradient("L").resize((256, 144))
        path = Path(folder) / "flat.png"
        flat.save(path)
        result, _, _ = blind._crop_canary([{}], Random(1), lambda: "unused", lambda _: path)
        no_pair = result is None and not blind._structured_crop(flat) and not blind._structured_crop(gradient)
    cases = [("dHash 正例 4 和反例 24 的边界", limits), ("纯色及渐变排除，找不到图对时不可判", no_pair),
             ("旧 schema 题包布局、原合格答案和原拒收答案照旧复算", legacy_ok)]
    for label, ok in cases:
        print(("OK   " if ok else "FAIL ") + "canary " + label)
    return sum(not ok for _, ok in cases)


def blind_round(proj, bsp, room_answers=None):
    """跑一轮完整的室内盲审：kit blind poses → 交画面 → kit blind plan → 写 answers.json。

    `room_answers` 是 {(room_key, item_id): result}，只用来造坏样本；没写的项一律答 same。
    返回 plan.json、task.json 的路径和这一轮的 layout。"""
    import blind as _blind
    import vdesign
    code, out = kit(proj, "blind", "poses", "1", "--bsp", str(bsp))
    assert code == 0, out
    got = json.loads(out[out.index("{"):])
    shots_dir = proj / "work" / "L01" / "shots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    shots = []
    for i, s in enumerate(got["shots"], 1):
        f = shots_dir / f"s{i:03d}.png"
        _canary_fixture_shot().save(f)
        shots.append({**s, "file": str(f)})
    (shots_dir / "shots.json").write_text(json.dumps({"visual_sha": got["visual_sha"], "shots": shots},
                                                     ensure_ascii=False), encoding="utf-8")
    code, out = kit(proj, "blind", "plan", "1", "--shots", str(shots_dir / "shots.json"), "--round", "r1",
                    "--bsp", str(bsp))
    assert code == 0, out
    rd_ = proj / "design" / "detail" / "L01"
    design = vdesign.Design(json.loads((rd_ / "spec.json").read_text(encoding="utf-8")),
                            json.loads((rd_ / "elements.json").read_text(encoding="utf-8"))["elements"])
    rdir = proj / "work" / "L01" / "blind" / "r1"
    plan = json.loads((rdir / "plan.json").read_text(encoding="utf-8"))
    lay = _blind.layout(design, plan["seed"], schema=plan["schema"], image_for=lambda g: rdir / "handed/img" / g["image"])
    groups = []
    for g in lay["groups"]:
        if g["key"] is None:
            items = [{"id": q["id"], "result": q["correct"], "note": "canary"} for q in g["questions"]]
            groups.append({"group": g["group"], "identified_as": "", "basis": "see", "items": items})
            continue
        acc = _blind.review_projection(design)[g["key"]]["accept"]
        items = []
        for q in g["questions"]:
            res = (room_answers or {}).get((g["key"], q["item"]), "same")
            items.append({"id": q["id"], "result": res, "note": "" if res == "same" else "差在窗洞"})
        groups.append({"group": g["group"], "identified_as": acc[0], "basis": "see", "items": items})
    ans = {"round": "r1", "groups": groups}
    (rdir / "handed" / "answers.json").write_text(json.dumps(ans, ensure_ascii=False), encoding="utf-8")
    return rdir, design, lay


def courtyard_wall_checks() -> int:
    """Exercise B1 with an exported courtyard wall and a floor-local facade opening."""
    from types import SimpleNamespace
    import numpy as np
    from shapely.geometry import Polygon
    from geo import solid_parts
    from vdesign import Design, U
    from verify import Report, check_geometry
    from vmap import C_SOLID, Solid, axial

    outline = [(0, 0), (32, 0), (32, 12), (0, 12)]
    courtyard = [(12, 4), (20, 4), (20, 8), (12, 8)]
    # The thin wall band behind the facade occupies the same footprint as the cut.
    band = Polygon([(4, .30), (28, .30), (28, .54), (4, .54)])
    opening = {"level": 1, "type": "window", "access": "view", "center_m": [16, 0], "dir": [1, 0],
               "w_m": 24, "sill_m": .9, "h_m": 1.6}

    def check(parts, openings, has_court, fill):
        shell = {"wall_m": .3, "openings": openings, "edges": [{"from_m": xy} for xy in outline]}
        if has_court:
            shell["holes_m"] = [courtyard]
        floor = {"level": 1, "elevation_m": 0, "height_m": 3, "interior_wall_m": .24,
                 "interior_walls_m": [list(p.exterior.coords) for p in parts]}
        design = Design({"layout": {"origin_m": [0, 0]}, "areas": [], "structures": [
            {"id": "sample", "origin_hammer": [0, 0, 0], "angles_hammer": [0, 0, 0],
             "data": {"shell": shell, "floors": [floor]}}]}, [])
        solids = []
        for lo, hi in fill:
            lo, hi = np.array(lo) * U, np.array(hi) * U
            solids.append(Solid(axial(lo, hi), lo, hi, C_SOLID, {"kind": "brush"}))
        report = Report()
        md = SimpleNamespace(solids=lambda: solids, ents=[], bsp=SimpleNamespace(props=[]))
        check_geometry(SimpleNamespace(rep=report, vmf_path=None), md, design)
        return len([f for f in report.findings if f["check"] == "B1"])

    pieces = list(solid_parts(Polygon(band.exterior.coords, holes=[[(14, .36), (16, .36), (16, .46), (14, .46)]])))
    sill = [((4, .30, 0), (28, .54, .9))]
    filled = [((4, .30, 0), (28, .54, 3))]
    # Even when split into pieces under B1's minimum area, a real wall must still be checked.
    from shapely.geometry import box
    small_pieces = [box(4 + i * .4, .30, 4 + (i + 1) * .4, .54) for i in range(60)]
    cases = [
        ("带孔楼的窗洞三角片不报缺墙", check(pieces, [opening], True, sill) == 0),
        ("不在采样高度的窗洞不豁免删墙", check(pieces, [{**opening, "sill_m": 1.8}], True, sill) == 1),
        ("不在本层的窗洞不豁免删墙", check(pieces, [{**opening, "level": 2}], True, sill) == 1),
        ("贴图窗不豁免删墙", check(pieces, [{**opening, "access": "none"}], True, sill) == 1),
        ("设计窗洞两侧的墙仍要实心", check(pieces, [{**opening, "w_m": 4}], True, sill) == 1),
        ("小片合并后仍能检出整段删墙", check(small_pieces, [], True, []) == 1),
        ("无孔楼完整墙体通过", check([band], [], False, filled) == 0),
    ]
    for name, ok in cases:
        print(("OK   " if ok else "FAIL ") + "B1 " + name)
    return sum(not ok for _, ok in cases)


def blind_space_checks() -> int:
    import blind
    from vdesign import Design

    spaces = [
        {"id": "hall", "kind": "hall", "rects_m": [[0, 0, 6, 6]], "void": {"to_level": 2}},
        {"id": "gap", "kind": "void", "rects_m": [[6, 0, 8, 6]]},
        {"id": "display", "kind": "room", "rects_m": [[8, 0, 10, 6]], "visible_only": True},
    ]
    data = {"floors": [{"level": 1, "elevation_m": 0, "spaces": spaces}],
            "interiors": [{"space": [1, sp["id"]]} for sp in spaces]}
    design = Design({"layout": {"origin_m": [0, 0]}, "areas": [], "structures": [
        {"id": "A", "origin_hammer": [0, 0, 0], "angles_hammer": [0, 0, 0], "data": data}]}, [])
    expected = {"A/space/1/hall"}
    bad = 0
    for check in (blind.targets, blind.interiors, blind.poses):
        keys = set(check(design))
        ok = keys == expected
        print(("OK   " if ok else "FAIL ") + f"blind.{check.__name__}：保留挑空首层，排除 kind:void 和 visible_only"
              + ("" if ok else f"，实际 {sorted(keys)}"))
        bad += 0 if ok else 1
    return bad


def feature_round_checks(proj, bsp, design_path):
    """Exercise the command-line protocol with a deterministic test renderer and a real sample BSP."""
    from hashlib import sha256
    from itertools import product
    import blind_feature
    import numpy as np
    from PIL import Image
    from project import KitError

    def write(path, data):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    bad = 0
    def expect(name, condition):
        nonlocal bad
        print(('OK   ' if condition else 'FAIL ')+'补图：'+name)
        bad += not condition

    loc = proj/'kit.local.json'
    originals = [p.read_bytes() for p in (design_path, loc)]
    folder = proj/'work/L01/blind'
    manifest = proj/'work/L01/shots/shots.json'
    def plan(name):
        return kit(proj, 'blind', 'plan', '1', '--round', name, '--shots', str(manifest), '--bsp', str(bsp))
    def collect():
        return kit(proj, 'blind', 'collect', '1', '--round', 'r1', '--bsp', str(bsp))
    def verify():
        kit(proj, 'verify', '1', '--step', 'G6', '--only', 'dressing', '--bsp', str(bsp))
        report = json.loads((proj/'work/L01/verify.json').read_bytes())
        return [f['what'] for f in report['findings'] if f['check']=='R4']

    try:
        spec = json.loads(originals[0])
        data = spec['structures'][0]['data']
        floor = data['floors'][0]
        for n, entry in enumerate(data['interiors']):
            x = 30+4*n
            door = f'd{n}'
            floor['doors'].append({'id':door, 'between':[f's{n+1}','outside'],
                'segment_m':[[x+.5,5],[x+1.5,5]], 'height_m':2, 'sill_m':0})
            entry['items'][0]['feature_target'] = {'door':door}
        write(design_path,spec)
        renderer = proj/'test_renderer.py'
        renderer.write_text("""import json
import sys
from pathlib import Path
from PIL import Image

request = json.loads(Path(sys.argv[1]).read_bytes())
for view in request['views']:
    image = Image.linear_gradient('L').rotate(90).resize(tuple(request['size'])).convert('RGB')
    width = int(view['pose']['pos'][0]) % 200 + 10
    image.paste((56, 83, 100), (0, 0, width, 100))
    image.save(view['output'])
""", encoding='utf-8')
        write(loc,{**json.loads(originals[1]),'blind_feature_renderer':[sys.executable,str(renderer)]})
        shutil.rmtree(folder / 'r1')
        rnd, design, layout = blind_round(proj,bsp)
        code,_ = collect()
        expect('正常出题、收卷和 R4 重算',code==0 and not verify())
        plan_path, task_path = rnd/'plan.json',rnd/'handed/task.json'
        pristine, task_bytes = plan_path.read_bytes(),task_path.read_bytes()
        task = json.loads(task_bytes)
        pl=json.loads(pristine)
        expected_imgs = {g['key']:sha256((rnd/'handed'/t['questions'][0]['view']).read_bytes()).hexdigest()
                         for g,t in zip(layout['groups'],task['groups']) if g['key']}
        real = [(g, t) for g, t in zip(layout['groups'], task['groups']) if g['key'] is not None]
        check = next(t for g, t in zip(layout['groups'], task['groups']) if g['key'] is None)
        expect('真实题仍用各自补图，局部核对组只用当轮进门图',
               all(q['view'] != t['image'] and pl['handed'][q['view']] == expected_imgs[g['key']]
                   for g, t in real for q in t['questions']) and all('view' not in q for q in check['questions']))
        expect('题包匿名，无目标编号、绝对路径或渲染身份',
               not any(w in task_bytes.decode() for w in ('room_key','feature_target','test_renderer',str(proj),'A/space/')))

        pl['feature_views'][0]['pose']['pitch'] += 2
        write(plan_path,pl)
        expect('私有机位被改，collect 与 verify 均拒绝',collect()[0]!=0 and bool(verify()))
        plan_path.write_bytes(pristine)
        pl=json.loads(pristine)
        q=next(g for g in task['groups'] if 'view' in g['questions'][0])
        q['questions'][0]['view']=q['image']
        write(task_path,task)
        pl['handed']['task.json']=sha256(task_path.read_bytes()).hexdigest()
        write(plan_path,pl)
        expect('即使重填哈希也拒绝错绑题图',collect()[0]!=0)
        task_path.write_bytes(task_bytes)
        plan_path.write_bytes(pristine)
        pl=json.loads(pristine)
        view=next(q['view'] for g in json.loads(task_bytes)['groups'] for q in g['questions'] if 'view' in q)
        img=rnd/'handed'/view
        raw=img.read_bytes()
        Image.new('RGB',blind_feature.SIZE,'white').save(img)
        pl['handed'][view]=sha256(img.read_bytes()).hexdigest()
        write(plan_path,pl)
        expect('替换像素并重填交付哈希，R4 重渲仍拒绝',bool(verify()))
        img.write_bytes(raw)
        plan_path.write_bytes(pristine)
        pl=json.loads(pristine)
        pl['visual_sha']='stale'
        write(plan_path,pl)
        expect('旧地图拒收',collect()[0]!=0)
        plan_path.write_bytes(pristine)
        pl=json.loads(pristine)
        next(iter(pl['shots'].values()))['text_rays']=1
        write(plan_path,pl)
        expect('补图不能替代进门 view_ok',any('进门机位' in s for s in verify()))
        plan_path.write_bytes(pristine)
        wrong = data['interiors'][0]['items'][0]
        wrong['feature_target']={'door':'d1'}
        write(design_path,spec)
        expect('错房间及错目标拒绝出题', '不在本房间' in plan('wrong')[1])
        expect('改绑设计使旧轮过期',collect()[0]!=0)
        wrong['feature_target']={'box_m':[[30.7,7.2,.8],[31.3,8.0,2.0]]}
        write(design_path,spec)
        expect('目标已在进门图清晰可见时拒绝补图', '清晰可见' in plan('visible')[1])
        request=json.loads(manifest.read_bytes())
        request['feature_shots']=[{'file':'anything.png'}]
        write(manifest,request)
        expect('拒绝从截图清单提交任意补图', '不能从 shots.json 提交' in plan('manual')[1])

        pose={'pos':[0.,0.,0.],'yaw':0.,'pitch':0.,'fov':90.}
        bounds=np.array(list(product([10.,12.],[-1.,1.],[-1.,1.])))
        front=np.array([[[5.,-8.,-8.],[5.,8.,-8.],[5.,0.,8.]]])
        empty=np.empty((0,3,3))
        for label,text,occ in [('目标被挡',empty,front),('补图有可见文字',front,empty)]:
            try: blind_feature.check_sight(pose,bounds,text,occ,[])
            except KitError: expect(label,True)
            else: expect(label,False)
    finally:
        for p,content in zip((design_path,loc),originals): p.write_bytes(content)
    return bad


def interior_review_checks() -> int:
    """R4：室内盲审记录必须由 Kit 从这一轮的 plan.json + answers.json 重算出来，且对得上当前画面。"""
    import vsamples
    bad = blind_space_checks() + _canary_image_checks()
    g = game_dir()
    vbsp = Path(g, "bin", "vbsp.exe") if g else None
    if not g or not vbsp.exists():
        print("NOTE 本机没找到游戏或 vbsp：R4 的样本没跑")
        return bad
    tmp, proj = fresh()
    try:
        verify_project(proj)
        ld = proj / L
        ld.mkdir(parents=True, exist_ok=True)
        import time as _t
        _t.sleep(1.1)
        vsamples.design(ld)

        def add_room(spec):
            vsamples.sample_design("good", spec)
            spec["structures"][0]["data"]["floors"][0]["spaces"] = [
                {"id": "s1", "kind": "corridor", "poly_m": [[30, 5], [32, 5], [32, 9], [30, 9]],
                 "use": "样本房间", "is": "样本房间", "now": "还在"},
                {"id": "s2", "kind": "corridor", "poly_m": [[34, 5], [36, 5], [36, 9], [34, 9]],
                 "use": "样本房间二", "is": "样本房间二", "now": "还在"}]
            # 盲审要有 accept 词和比对项：两间同 type，比对项的期望值不同，正好能做 canary
            spec["structures"][0]["data"]["interiors"] = [
                {"id": "i_s1", "space": [1, "s1"], "is": "样本房间", "now": "还在", "accept": ["样本房间", "门卫值班室"],
                 "items": [{"id": "cols", "ask": "沿墙走，门侧的台面上方有几扇窗", "type": "数量",
                            "photo": {"ref": "S0002", "box": [0.1, 0.1, 0.6, 0.6]}, "expect": 4, "tolerance": 0}]},
                {"id": "i_s2", "space": [1, "s2"], "is": "样本房间二", "now": "还在", "accept": ["样本房间二"], "use_type": "就餐区",
                 "items": [{"id": "cols", "ask": "这面墙上有几列窗", "type": "数量",
                            "photo": {"ref": "S0002", "box": [0.2, 0.2, 0.7, 0.7]}, "expect": 7, "tolerance": 0}]}]

        edit(proj, f"{L}/spec.json", add_room)
        vsamples.sample_work("good", proj)
        (proj / "generator" / "gen.py").write_text("# sample generator\n", encoding="utf-8")
        os.utime(ld / "spec.json")
        os.utime(ld / "elements.json")
        _t.sleep(1.1)
        bsp = vsamples.build(proj, "good", None, vbsp, Path(g))
        rdir, _design, lay = blind_round(proj, bsp)
        canary_group = next(g for g in lay["groups"] if g["key"] is None)
        spec_path = ld / "spec.json"
        clean_spec = spec_path.read_bytes()
        spec = json.loads(clean_spec)
        item = spec["structures"][0]["data"]["interiors"][0]["items"][0]
        item["ask"] = "值班台与就餐座位之间有几个出餐开口"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        code, out = kit(proj, "blind", "plan", "1", "--round", "leak", "--bsp", str(bsp),
                        "--shots", str(proj / "work/L01/shots/shots.json"))
        ok = code != 0 and "题目里出现了" in out and all(w in out for w in ("值班", "就餐", "出餐"))
        print(("OK   " if ok else "FAIL ") + "blind plan：ask 含 accept 组成词、use_type 词和关联词时拒绝"
              + ("" if ok else f"\n{out[-800:]}"))
        bad += not ok
        spec_path.write_bytes(clean_spec)
        code, out = kit(proj, "blind", "collect", "1", "--round", "r1", "--bsp", str(bsp))
        print(("OK   " if code == 0 else "FAIL ") + "blind：这一轮可以收" + ("" if code == 0 else f"\n{out[-1500:]}"))
        bad += 0 if code == 0 else 1

        def once(label, expect, mutate_record=None, answers=None, drop=None):
            nonlocal bad
            rec = proj / "work" / "L01" / "interior-review.json"
            rec.unlink(missing_ok=True)
            write_record(proj, rdir, rec)
            if mutate_record:
                d = json.loads(rec.read_text(encoding="utf-8"))
                mutate_record(d)
                rec.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            if drop:
                drop()
            code, out = kit(proj, "verify", "1", "--step", "G6", "--only", "dressing")
            try:
                res = json.loads((proj / "work" / "L01" / "verify.json").read_text(encoding="utf-8"))
                hit = [f for f in res.get("findings", []) if f.get("check") == "R4"]
            except (OSError, ValueError):
                hit = []
            if expect is None:
                ok = not hit and "Traceback" not in out
            else:
                ok = code != 0 and any(expect in f.get("what", "") for f in hit) and "Traceback" not in out
            print(("OK   " if ok else "FAIL ") + "R4 " + label + ("" if ok else f"\n{out[-800:]}"
                                                                  + f"\n{json.dumps(hit, ensure_ascii=False)[:800]}"))
            bad += 0 if ok else 1

        once("当前画面、Kit 重算全过：不报", None)
        once("缺 interior-review.json：报", "缺 interior-review.json",
             drop=lambda: (proj / "work" / "L01" / "interior-review.json").unlink(missing_ok=True))
        once("记录里写了 match_count：直接失败", "写了判定字段", lambda d: d.__setitem__("match_count", 62))
        once("记录里写了 match：直接失败", "写了判定字段", lambda d: d.__setitem__("match", True))
        once("记录是旧格式（没有原始答案）：报", "不是这一版的记录",
             lambda d: (d.pop("schema"), d.__setitem__("rooms", [{"key": "A/space/1/s1"}])))
        once("记录里没写 round：报", "没写 round", lambda d: d.pop("round"))
        once("记录里的画面不是当前这张：报", "不是这张画面", lambda d: d.__setitem__("visual_sha", "0" * 64))
        once("answers.json 没了：报", "答案还没收回",
             drop=lambda: (rdir / "handed" / "answers.json").unlink(missing_ok=True))
        once("handed/ 里的图被改过：报", "出题后被改过",
             drop=lambda: _touched(rdir / "handed" / "img"))
        once("canary 题图漏拷：报", "不见了",
             drop=lambda: (rdir / "handed" / "img" / canary_group["questions"][0]["file"]).unlink())
        once("handed/ 里多了一个文件：报", "多了题目以外的文件",
             drop=lambda: (rdir / "handed" / "img" / "extra.png").write_bytes(b"x"))
        once("handed/ 里的文件名带房间 key：报", "名字里有房间名",
             drop=lambda: _rename_leak(rdir / "handed" / "img", "s1.png"))

        # 坏答案：出场时重出一轮干净的，只改 answers.json
        def bad_answers(label, expect, mutate):
            nonlocal bad
            r = _restore(proj, bsp, rdir)
            write_record(proj, r, proj / "work" / "L01" / "interior-review.json")
            p = r / "handed" / "answers.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            mutate(d)
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            code, out = kit(proj, "verify", "1", "--step", "G6", "--only", "dressing")
            try:
                res = json.loads((proj / "work" / "L01" / "verify.json").read_text(encoding="utf-8"))
                hit = [f for f in res.get("findings", []) if f.get("check") == "R4"]
            except (OSError, ValueError):
                hit = []
            ok = code != 0 and any(expect in f.get("what", "") for f in hit) and "Traceback" not in out
            print(("OK   " if ok else "FAIL ") + "R4 " + label + ("" if ok else
                                                                  f"\n{out[-800:]}\n{json.dumps(hit, ensure_ascii=False)[:800]}"))
            bad += 0 if ok else 1

        def room_of(d, key):
            return next(g for g in d["groups"] if g["identified_as"] == key)

        bad_answers("答案说“读出来的”：判不过", "室内盲审没过",
                    lambda d: room_of(d, "样本房间").__setitem__("basis", "read"))
        bad_answers("答成超类词“房间”：判不过", "室内盲审没过",
                    lambda d: room_of(d, "样本房间").__setitem__("identified_as", "房间"))
        bad_answers("像不像答 diff：判不过", "室内盲审没过",
                    lambda d: room_of(d, "样本房间").__setitem__(
                        "items", [{"id": q["id"], "result": "diff", "note": "少两列"}
                                  for q in room_of(d, "样本房间")["items"]]))
        bad_answers("canary 答错：这一轮不算", "canary 答错", lambda d: _break_canary(d))
        bad_answers("canary 两组都答 same：不算", "canary", lambda d: _canary_all(d, "same"))
        bad_answers("canary 两题都答 unsure：不算", "canary 答错", lambda d: _canary_all(d, "unsure"))
        bad_answers("canary 两题都答 diff：不算", "canary 答错", lambda d: _canary_all(d, "diff"))
        bad_answers("canary 正反答反：不算", "canary 答错", lambda d: _reverse_canary(d))
        for reasons in (("参照没拍到这个对象",), ("目标被挡住", "参照没拍到这个对象")):
            r = _restore(proj, bsp, rdir)
            ans = r / "handed" / "answers.json"
            answers = json.loads(ans.read_bytes())
            real = [g for g in answers["groups"] if g["identified_as"]]
            for group, reason in zip(real, reasons):
                group["items"][0].update(result="unsure", note=reason)
            ans.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
            code, out = kit(proj, "blind", "collect", "1", "--round", "r1", "--bsp", str(bsp))
            ok = code == 0 and out.count("像不像：cols：unsure") == len(reasons)
            print(("OK   " if ok else "FAIL ") + "canary 仍收卷，真实题照报照片问题：" + "、".join(reasons)
                  + ("" if ok else "\n" + out[-800:]))
            bad += not ok
        bad_answers("少答一组：报", "没有答案", lambda d: d["groups"].pop())
        bad_answers("组 id 对不上：报", "题目里没有的组", lambda d: d["groups"].append(
            {"group": "g99", "identified_as": "x", "basis": "see", "items": []}))
        bad_answers("answers 里出现房间编号：报", "房间编号",
                    lambda d: room_of(d, "样本房间").__setitem__("identified_as", "s1 样本房间"))
        bad += feature_round_checks(proj, bsp, ld/'spec.json')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def _touched(img_dir):
    p = sorted(img_dir.glob("*.png"))[0]
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)


def _rename_leak(img_dir, name):
    p = sorted(img_dir.glob("*.png"))[0]
    p.rename(img_dir / name)


def _restore(proj, bsp, rdir):
    """整轮重出：删掉这一轮（plan.json 拒绝覆盖），按同一份设计重新出题、重新写一份全 same 的答案。"""
    shutil.rmtree(rdir, ignore_errors=True)
    (proj / "work" / "L01" / "interior-review.json").unlink(missing_ok=True)
    return blind_round(proj, bsp)[0]


def write_record(proj, rdir, rec):
    """按 plan.json 写一份合法的 interior-review.json（Kit 自己写的那种：只有 round 和两个指纹）。"""
    plan = json.loads((rdir / "plan.json").read_text(encoding="utf-8"))
    rec.write_text(json.dumps({"schema": "kit.interior-review/2", "level": 1, "round": plan["round"],
                               "visual_sha": plan["visual_sha"], "geom_sha": plan["geom_sha"]}, ensure_ascii=False),
                   encoding="utf-8")


def _break_canary(d):
    for g in d["groups"]:
        if g["identified_as"] == "":
            g["items"][0]["result"] = "same" if g["items"][0]["result"] == "diff" else "diff"
            return


def _canary_all(d, res):
    for g in d["groups"]:
        if g["identified_as"] == "":
            for it in g["items"]:
                it["result"] = res


def _reverse_canary(d):
    for g in d["groups"]:
        if g["identified_as"] == "":
            for it in g["items"]:
                it["result"] = {"diff": "same", "same": "diff"}[it["result"]]


def verify_project(proj):
    """The temporary project the kit verify samples use: a generator split into common and per-level parts."""
    (proj / "generator").mkdir()
    (proj / "generator" / "gen.py").write_text("# sample generator\n", encoding="utf-8")
    (proj / "generator" / "levels").mkdir()
    for lv in ("L01", "L02"):
        (proj / "generator" / "levels" / f"{lv}.py").write_text(f"# {lv} only\n", encoding="utf-8")
    loc = json.loads((proj / "kit.local.json").read_text(encoding="utf-8"))
    # the common part is the whole directory; each level's own file is listed under levels (F1 per level)
    loc["verify"] = {"generator": {"common": ["generator"], "levels": {"L01": ["generator/levels/L01.py"], "L02": ["generator/levels/L02.py"]}}}
    (proj / "kit.local.json").write_text(json.dumps(loc), encoding="utf-8")


def release_samples(only=None) -> int:
    """kit release on a two-level pack built from the sample map: L01 changes level to L02, L02 is the temporary
    finale; both are compiled quick, checked, compiled full, checked to G4. The good pack must pass and be installed
    (into a temporary addons folder, never the game's); each bad pack must be stopped by the check it names."""
    import vsamples
    g = game_dir()
    vbsp = Path(g, "bin", "vbsp.exe") if g else None
    if not g or not vbsp.exists() or not Path(g, "bin", "vpk.exe").exists():
        print("NOTE 本机没找到游戏、vbsp 或 vpk：kit release 的样本没跑")
        return 0
    try:
        import srctools  # noqa: F401
        import scipy  # noqa: F401
    except ImportError:
        print("NOTE 当前 python 没装 srctools 或 scipy：kit release 的样本没跑")
        return 0
    G = Path(g)
    bad = 0
    import time as _t

    def pack(proj, muts, step1="G4", full1=True, uncover=False):
        """Build every level first (the changelevel checks look at the next map), then for each: quick compile, kit
        verify --build quick, full compile of the same VMF, kit verify --build full. Returns an error text or None.
        uncover: leave one design object statically uncovered (P7) without any content error."""
        bsps = {}
        for n, mut in muts.items():
            ld = proj / "design" / "detail" / f"L{n:02d}"
            ld.mkdir(parents=True, exist_ok=True)
            vsamples.design(ld, n)
        if uncover:
            # one design object with face_deg, no prop in the map, no front axis in work/models.json: P7 stays
            # statically uncovered without any content error
            edit(proj, f"{L}/spec.json", lambda spec: vsamples.sample_design("full_after_quick_uncovered", spec))
        _t.sleep(1.1)
        for n, mut in muts.items():
            bsps[n] = vsamples.build(proj, f"L{n}", mut, vbsp, G, level=n)
            vsamples.compile_rest(bsps[n], G, fast=True)
        for n, bsp in bsps.items():
            step = step1 if n == 1 else "G4"
            code, out = kit(proj, "verify", str(n), "--step", step, "--build", "quick")
            if code != 0:
                return f"L{n:02d} 的快速档没过 kit verify：{out[-600:]}"
            if n == 1 and not full1:
                continue
            vsamples.run_vbsp(bsp.with_suffix(".vmf"), vbsp, G)
            vsamples.compile_rest(bsp, G, fast=False)
            code, out = kit(proj, "verify", str(n), "--step", step, "--build", "full")
            if code != 0:
                return f"L{n:02d} 的完整编译没过 kit verify：{out[-600:]}"
        return None

    two = {1: vsamples.change_to("kitsample_c1m2"), 2: vsamples.landmark}

    cases = [("good", "好样本：两关，第一关换关到第二关，第二关临时终局", None)] + vsamples.RELEASE
    for name, what, must in cases:
        if only and name not in only:
            continue
        tmp, proj = fresh()
        try:
            verify_project(proj)
            addons = tmp / "addons"
            err = None
            args = []
            if name == "good":
                err = pack(proj, two)
                args = ["--notes", "样本"]
            elif name == "last_not_finale":
                err = pack(proj, two)
                args = ["--upto", "1", "--dry-run"]
            elif name == "wrong_next":
                err = pack(proj, {1: vsamples.change_to("kitsample_c1m9"), 2: vsamples.landmark})
                args = ["--dry-run"]
            elif name == "map_after_verify":
                err = pack(proj, two)
                _t.sleep(1.1)
                bsp = next((proj / "build" / "L02").glob("*.bsp"))
                vsamples.run_vbsp(bsp.with_suffix(".vmf"), vbsp, G)
                args = ["--dry-run"]
            elif name == "verify_too_early":
                err = pack(proj, two, step1="G3")
                args = ["--dry-run"]
            elif name == "verify_quick_only":
                err = pack(proj, two, full1=False)
                args = ["--dry-run"]
            elif name == "verify_uncovered":
                err = pack(proj, two, step1="G6", uncover=True)
                args = ["--dry-run"]
            if err:
                print(f"FAIL kit release 样本 {name}：准备地图时出错：{err}")
                bad += 1
                continue
            release_resource_fixture(proj)
            code, out = kit(proj, "release", "--addons", str(addons), *args)
            if name == "good":
                inst = list(addons.glob("*.vpk")) if addons.exists() else []
                ok = code == 0 and len(inst) == 1 and (proj / "release" / "CHANGELOG.md").exists() and (proj / "RELEASE-GUIDE.md").exists()
                if ok:
                    from srctools.vpk import VPK
                    files = {f.filename for f in VPK(inst[0])}
                    ok = {"addoninfo.txt", "maps/kitsample_c1m1.bsp", "maps/kitsample_c1m2.bsp"} <= files and any(f.startswith("missions/") for f in files)
                code2, out2 = kit(proj, "release", "--addons", str(addons), "--notes", "第二版")
                ok = ok and code2 == 0 and json.loads((proj / "release" / "release.json").read_text(encoding="utf-8"))["version"] == 2
                print(("OK   " if ok else "FAIL ") + f"kit release 好样本：检查过、打包、装进插件目录、版本号加一" + ("" if ok else f"\n{out[-1200:]}\n{out2[-600:]}"))
            else:
                line = next((ln for ln in out.splitlines() if ln.strip().startswith(f"FAIL {must}")), "")
                ok = code == 1 and bool(line) and "Traceback" not in out and not (addons.exists() and any(addons.iterdir()))
                print(("OK   " if ok else "MISS ") + f"kit release 坏样本 {name}（{what}）" + (f"→ {line.strip()[:120]}" if ok else f"：{out[-800:]}"))
            bad += 0 if ok else 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return bad


def release_resource_fixture(proj):
    """Lock a tiny isolated resource snapshot, never claim production provenance.

    Reads the same real assets used by compiled fictional samples, stores their full
    static closure in a test VPK. No dependency on raw game files during validation.
    """
    import closure
    import vmap
    from srctools.vpk import VPK
    files = {}
    for bsp in (proj / "build").glob("L*/*.bsp"):
        md = vmap.MapData(bsp)
        class FixtureFiles(dict):
            def get(self, p, default=None):
                value = md.content.read(p)
                return value if value is not None else default
        packed, roots, unknown = closure.bsp_view(bsp.read_bytes(), bsp.stem)
        report = proj / "work" / bsp.parent.name / "verify.json"
        if report.exists():
            records = json.loads(report.read_text(encoding="utf-8")).get("checks", [])
            if records:
                roots += [(p, "actual checker input fixture", False) for p, h in records[0].get("inputs", {}).get("resources", {}).items() if h is not None]
        walker = closure.Closure([packed, closure.Layer("vanilla:test-snapshot", FixtureFiles())])
        walker.walk(roots)
        if walker.failures:
            raise AssertionError("资源样本无法闭合：" + "；".join(walker.failures))
        for path, rec in walker.records.items():
            if not rec["source"].startswith("bsp:"):
                value = walker.resolve(path)[0]
                if path in files and files[path] != value:
                    raise AssertionError("样本资源同名冲突：" + path)
                files[path] = value
    fixture = proj / "resource-fixture_dir.vpk"
    with VPK(fixture, mode="w") as vp:
        for path, value in files.items():
            vp.add_file(path, value)
    identity = closure.archive_layer(fixture, "fixture").identity
    locp = proj / "kit.local.json"
    conf = json.loads(locp.read_text(encoding="utf-8"))
    conf["release"] = {"vanilla_layers": [{"id": "selftest-snapshot", "path": str(fixture),
                         "sha256": identity["sha256"], "provenance": "isolated fictional selftest resource snapshot"}]}
    locp.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")


def nav_checks() -> int:
    """kit nav stage / collect / clean + release loose-file shadowing warning (uses temporary fake game dirs only)."""
    import os
    import time as _t
    bad = 0

    # 1 & 2: Main machine stage -> collect -> clean protection (no real game binaries required)
    tmp, proj = fresh()
    try:
        tmp_game = tmp / "fake_game"
        maps_dir = tmp_game / "left4dead2" / "maps"
        maps_dir.mkdir(parents=True)
        bsp_dir = proj / "build" / "L01"
        bsp_dir.mkdir(parents=True)
        (bsp_dir / "kitsample_c1m1.bsp").write_bytes(b"VBSP_DUMMY_1")

        code, out = kit(proj, "nav", "stage", "1", "--game-dir", str(tmp_game))
        staged_bsp = maps_dir / "kitsample_c1m1.bsp"
        ok1 = code == 0 and staged_bsp.exists() and staged_bsp.read_bytes() == b"VBSP_DUMMY_1" and "Traceback" not in out
        print(("OK   " if ok1 else "FAIL ") + "kit nav stage：从 build/ 放入散装 .bsp" + ("" if ok1 else f"\n{out[-600:]}"))
        bad += 0 if ok1 else 1

        staged_nav = maps_dir / "kitsample_c1m1.nav"
        staged_nav.write_bytes(b"NAV_DATA_1")
        code, out = kit(proj, "nav", "collect", "1", "--game-dir", str(tmp_game))
        repo_nav = proj / "nav" / "kitsample_c1m1.nav"
        ok2 = (code == 0 and repo_nav.exists() and repo_nav.read_bytes() == b"NAV_DATA_1"
               and not staged_bsp.exists() and not staged_nav.exists() and "Traceback" not in out)
        print(("OK   " if ok2 else "FAIL ") + "kit nav collect：收回 nav/ 并清除散装 .bsp/.nav" + ("" if ok2 else f"\n{out[-600:]}"))
        bad += 0 if ok2 else 1

        # Protection against deleting newer uncollected .nav
        staged_nav.write_bytes(b"NAV_DATA_NEWER")
        future = _t.time() + 10
        os.utime(staged_nav, (future, future))
        code, out = kit(proj, "nav", "clean", "--game-dir", str(tmp_game))
        ok3 = code != 0 and staged_nav.exists() and "collect" in out and "Traceback" not in out
        print(("OK   " if ok3 else "FAIL ") + "kit nav clean：散装 .nav 更新时拒绝误删并提示 collect" + ("" if ok3 else f"\n{out[-600:]}"))
        bad += 0 if ok3 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 3 & 4: Secondary machine (no build/, extract from VPK) + release loose-file WARN
    real_g = game_dir()
    vbsp = Path(real_g, "bin", "vbsp.exe") if real_g else None
    if not real_g or not vbsp.exists() or not Path(real_g, "bin", "vpk.exe").exists():
        print("NOTE 本机没找到游戏、vbsp 或 vpk：kit nav 副机解 VPK 与 release 遮蔽提醒样本跳过")
        return bad
    try:
        import srctools  # noqa: F401
        import scipy  # noqa: F401
        import vsamples
    except ImportError:
        print("NOTE 缺 srctools 或 scipy：kit nav 副机解 VPK 与 release 遮蔽提醒样本跳过")
        return bad

    tmp, proj = fresh()
    tmp_game2 = tmp / "fake_game2"
    bin_link = tmp_game2 / "bin"
    try:
        verify_project(proj)
        G = Path(real_g)
        ld = proj / "design" / "detail" / "L01"
        ld.mkdir(parents=True, exist_ok=True)
        vsamples.design(ld, 1)
        _t.sleep(1.1)
        bsp = vsamples.build(proj, "L1", vsamples.landmark, vbsp, G, level=1)
        vsamples.compile_rest(bsp, G, fast=True)
        code, out = kit(proj, "verify", "1", "--step", "G4", "--build", "quick")
        assert code == 0, out[-600:]
        vsamples.run_vbsp(bsp.with_suffix(".vmf"), vbsp, G)
        vsamples.compile_rest(bsp, G, fast=False)
        code, out = kit(proj, "verify", "1", "--step", "G4", "--build", "full")
        assert code == 0, out[-600:]
        release_resource_fixture(proj)

        maps_dir2 = tmp_game2 / "left4dead2" / "maps"
        addons_dir2 = tmp_game2 / "left4dead2" / "addons"
        maps_dir2.mkdir(parents=True)
        addons_dir2.mkdir(parents=True)
        import subprocess
        subprocess.run(["cmd", "/c", "mklink", "/J", str(bin_link), str(G / "bin")],
                       capture_output=True, check=True)
        locp = proj / "kit.local.json"
        conf = json.loads(locp.read_text(encoding="utf-8"))
        conf["game_dir"] = str(tmp_game2)
        locp.write_text(json.dumps(conf), encoding="utf-8")

        # Leave a loose .bsp in fake_game2/left4dead2/maps/ and run kit release -> expect WARN
        loose_bsp = maps_dir2 / f"{bsp.stem}.bsp"
        loose_bsp.write_bytes(b"OLD_LOOSE")
        code, out = kit(proj, "release", "--notes", "nav遮蔽测试")
        vpk_file = addons_dir2 / "kitsample.vpk"
        ok4 = code == 0 and vpk_file.exists() and "WARN" in out and "散装残留" in out and "Traceback" not in out
        print(("OK   " if ok4 else "FAIL ") + "kit release：检测到散装残留时输出 WARN 遮蔽提醒" + ("" if ok4 else f"\n{out[-800:]}"))
        bad += 0 if ok4 else 1

        # Secondary machine: delete build/ and loose_bsp, stage from VPK
        loose_bsp.unlink()
        shutil.rmtree(proj / "build")
        code, out = kit(proj, "nav", "stage", "1", "--game-dir", str(tmp_game2), "--addons", str(addons_dir2))
        ok5 = code == 0 and loose_bsp.exists() and loose_bsp.stat().st_size > 100 and "Traceback" not in out
        print(("OK   " if ok5 else "FAIL ") + "kit nav stage：副机无 build/ 时从 VPK 解出 .bsp" + ("" if ok5 else f"\n{out[-800:]}"))
        bad += 0 if ok5 else 1
    finally:
        if bin_link.exists():
            try:
                bin_link.rmdir()
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
    return bad
