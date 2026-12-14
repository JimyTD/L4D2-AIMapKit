"""场地外围与远景（P-kit-site-outside-and-far-20261211/N1–N7）自测。

两组：
- 设计侧：`kit detail area`、`kit spec`、`kit scene audit`，纯 JSON，快。
- 地图侧：一个 60×60 m 的院子，四周有实际的树带、楼、地面分区，跑一次 vbsp 之后把地图改成坏样本，
  看 `kit verify` 是不是报在 N1–N6 上。坏样本全部是“一圈墙 + 黄平地”“远景楼是灰块”这类真实做法。

环境变量 `KIT_SCENE_SAMPLES=design` 让采样点只按设计坐标取：好样本的地图是一间封闭的屋子，
按地图几何判会把每一处都算成“有顶盖”，N1/N2 就成了不适用，用例什么也证明不了。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from selftest import L, edit, fresh, kit

U = 0.0254
AREA = f"{L}/areas/yard.json"


# ---------------------------------------------------------------- design side

def _yard(proj):
    return json.loads((proj / AREA).read_text(encoding="utf-8"))


def design_chain(proj):
    """跑通一次整链（和 selftest 的 CHAIN 一致），后面的用例只重跑其中一步。"""
    from selftest import chain
    return chain(proj)


def run_design() -> int:
    res = []

    def case(what, setup, step, want_fail, text, run=None):
        tmp, proj = fresh()
        try:
            design_chain(proj)   # 先在没改坏的样例上跑通一遍，再改坏、再跑同一个命令
            setup(proj)
            code, out = run(proj) if run else (kit(proj, "detail", "area", AREA) if step == "area" else kit(proj, "spec", "1"))
            hit = [ln for ln in out.splitlines() if ln.startswith(("FAIL", "WARN", "错误", "- ")) and text in ln]
            good = "Traceback" not in out and (code != 0 if want_fail else code == 0) and bool(hit) == bool(text)
            res.append((what, good, out[-700:]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def drop(*keys):
        def go(proj):
            edit(proj, AREA, lambda d: [d.pop(k, None) for k in keys])
        return go

    case("正样本：开放区写了场地账（远景、景物、地面、视点、敞开）全链通过", lambda p: None, "area", False, "")
    case("坏样本：没写 visible_extent（场地要建到多大没人写）", drop("visible_extent"), "area", True, "visible_extent")
    case("坏样本：visible_extent 只有 40 m", lambda p: edit(p, AREA, lambda d: d.__setitem__("visible_extent", 40)),
         "area", True, "不小于")
    case("坏样本：没写 vista_sectors", drop("vista_sectors"), "area", True, "vista_sectors")
    case("坏样本：开阔声明没有照片", lambda p: edit(p, AREA, lambda d: [s.pop("photo", None) for s in d["vista_sectors"]]),
         "area", True, "照片能用")
    case("坏样本：开阔声明一块写了 120°（虚空用“声明敞开”糊过去）",
         lambda p: edit(p, AREA, lambda d: d["vista_sectors"][0].update({"from_deg": 0, "to_deg": 120})),
         "area", True, "单块上限")
    case("坏样本：没写 views（这里应该看到什么）", drop("views"), "area", True, "views 是数组")
    case("坏样本：视点 sees 只有 2 件", lambda p: edit(p, AREA, lambda d: d["views"][0].__setitem__("sees", d["views"][0]["sees"][:2])),
         "area", True, "不少于")
    case("坏样本：视点 sees 只有 1 种", lambda p: edit(p, AREA, lambda d: d["views"][0].__setitem__(
        "sees", ["ground:G1", "ground:G1", "ground:G1"])), "area", True, "种")
    case("坏样本：视点 sees 指向没登记的东西", lambda p: edit(p, AREA, lambda d: d["views"][0]["sees"].append("scenery:nope")),
         "area", True, "在登记表里")
    case("坏样本：地面没写材质（只写了“草地”这个类型）", lambda p: edit(p, AREA, lambda d: d["ground"][0].pop("material")),
         "area", True, "material")
    case("坏样本：种植区拿黄泥当材质", lambda p: edit(p, AREA, lambda d: d["ground"][0].__setitem__(
        "material", "nature/soil_dirt")), "area", True, "不许拿黄泥")
    case("坏样本：种植区没写草地覆盖", lambda p: edit(p, AREA, lambda d: [d.__setitem__("scenery", [
        s for s in d["scenery"] if s["type"] not in ("tree", "tree_line", "hedge")])]), "area", True, "种草")
    case("坏样本：边界段写成纯墙", lambda p: edit(p, AREA, lambda d: [s.__setitem__("boundary_kind", "wall")
                                                             for s in d["boundary"] if s["kind"] == "barrier"]),
         "area", True, "纯 wall 不算")
    case("坏样本：景物 tier 和它到路线的距离对不上",
         lambda p: edit(p, AREA, lambda d: [s.update({"tier": "far"}) for s in d["scenery"] if s["id"] == "north_trees"]),
         "spec", True, "对得上")
    case("坏样本：景物没写材质和颜色", lambda p: edit(p, AREA, lambda d: [s.pop("color") for s in d["scenery"]]),
         "area", True, "材质、颜色")
    case("坏样本：景物 type 不在闭集里", lambda p: edit(p, AREA, lambda d: d["scenery"][0].__setitem__("type", "stuff")),
         "area", True, "闭集")
    case("坏样本：景物没有尺寸", lambda p: edit(p, AREA, lambda d: [s.pop("size_m") for s in d["scenery"]]),
         "area", True, "尺寸")
    case("坏样本：景物 poly 自相交（蝴蝶结面积会被算成 0 或一半）",
         lambda p: edit(p, AREA, lambda d: d["scenery"].append({
             "id": "bow", "type": "hedge", "tier": "play", "poly": [[0, 14], [4, 18], [4, 14], [0, 18]],
             "size_m": [4, 4, 1.2], "material": "nature/hedge", "color": "深绿", "src": "@made"})),
         "area", True, "不自相交")
    case("坏样本：开阔声明拆成 6 块小块绕总量上限",
         lambda p: edit(p, AREA, lambda d: d.__setitem__("vista_sectors", [
             {"id": f"v{i}", "from_deg": i * 50, "to_deg": i * 50 + 8, "why": "拆块",
              "photo": {"ref": "S0002", "bearing_deg": i * 50 + 4, "fov_deg": 40}} for i in range(6)])),
         "area", True, "不超过 4 块")
    case("坏样本：远景楼没写 place/facade/color",
         lambda p: edit(p, f"{L}/structures/A.json", lambda d: d.__setitem__("grade", "远景")),
         "spec", True, "place")
    case("坏样本：没写场地账时 scene audit 拒绝出表、点出缺什么",
         lambda p: edit(p, f"{L}/spec.json", lambda d: [d["areas"][0]["data"].pop(k, None) for k in ("visible_extent", "views")]),
         "audit", True, "还没写场地账", run=lambda p: kit(p, "scene", "audit", "1"))
    case("坏样本：横幅挂 boundary_kind: tree_line 冒充树带",
         lambda p: edit(p, AREA, lambda d: d["scenery"].append({
             "id": "banner", "type": "sign", "tier": "near", "line": [[0, 20], [40, 20]], "width_m": 0.3,
             "size_m": [40, 0.3, 3], "material": "signs/construction", "color": "蓝白",
             "boundary_kind": "tree_line", "src": "@made"})),
         "area", True, "冒充边界")
    case("坏样本：退化的铺装多边形（所有点共线）不崩、报错",
         lambda p: edit(p, AREA, lambda d: d["ground"].append({
             "id": "G9", "surface": "road", "material": "concrete/road_asphalt", "elev_m": 0,
             "polys": [[[0, 30], [10, 30], [20, 30]]], "src": "@made"})),
         "area", True, "G9")
    case("坏样本：开阔声明缺 from_deg 不崩、报错",
         lambda p: edit(p, AREA, lambda d: d["vista_sectors"].append({
             "id": "half", "to_deg": 200, "why": "缺字段", "photo": {"ref": "S0002", "bearing_deg": 96, "fov_deg": 40}})),
         "area", True, "half")
    case("坏样本：kit approve L01/site 在没出扇区账表时拒绝登记",
         lambda p: None, "approve", True, "扇区账表",
         run=lambda p: kit(p, "approve", "L01/site", "--note", "自测"))
    for row in res:
        what, good = row[0], row[1]
        print(("OK   " if good else "FAIL ") + "场地账：" + what + ("" if good or len(row) < 3 else "\n" + row[2]))
    return sum(0 if r[1] else 1 for r in res)


# ---------------------------------------------------------------- map side
#
# 地图侧走 vsamples 那条已经跑通的路：样例项目 + 样例 spec + 真 vbsp，然后只改地形/景物这一段。
# 设计账（yard.json）不动，改的都是“怎么建”：这就是要抓的“设计写了、地图里没有/换成一块大平面”。

def _game():
    from selftest import game_dir
    g = game_dir()
    return Path(g) if g else None


def _srctools():
    import importlib.util
    return all(importlib.util.find_spec(n) for n in ("scipy", "srctools"))


def _site_map(mutate=None):
    """在 vsamples 的好样本上改院子：默认给地面加位移（detail 的来源）、沿北边界种一排树、加 sky_camera。

    只用 srctools 的 VMF 接口，不碰设计数据。"""
    from srctools import Vec
    from srctools.vmf import DispVertex
    import vsamples
    m = vsamples.good()
    # 位移地面：detail props 只在带 %detailtype 的位移材质面上生成
    s = m.box((-16, 16, -8), (300, 400, 0), mat="nature/blendgrass_grass_02")
    for sd in s.sides:
        if round(sd.normal().z) == -1:
            sd.disp_power = 3
            sd.disp_pos = Vec(0, 16, 0)
            sd.disp_allowed_vert = [-1] * 10
            sd._disp_verts = [DispVertex(ix, iy, normal=Vec(0, 0, 1), distance=0)
                              for iy in range(9) for ix in range(9)]
    # 贴花：院子地上铺一片
    for i in range(40):
        o = m.ent("info_overlay", material="decals/asphalt/asphalt1",
                  StartU="0 0 0", EndU="64 0 0", StartV="0 64 0", EndV="0 0 0", BasisNormal="0 0 1")
        o["origin"] = f"{100 + (i % 10) * 40} {40 + (i // 10) * 60} 1"
    # 天空盒
    e = m.ent("sky_camera")
    e["origin"] = "4096 4096 4096"
    e["scale"] = "16"
    if mutate:
        mutate(m)
    return m


def run_map() -> int:
    """坏样本：每个都是“设计写了、地图里是另一回事”，必须报在指定的 N 上。

    好样本不在这里，交给 `verify_samples` 的好样本（它跑到 G6，场景组跟着跑）。"""
    g = _game()
    if not g or not _srctools():
        print("NOTE 本机没找到游戏或 srctools：场地账的地图侧用例没跑")
        return 0
    vbsp = g / "bin" / "vbsp.exe"
    if not vbsp.exists():
        print("NOTE 没有 vbsp：场地账的地图侧用例没跑")
        return 0
    res = []
    tmp, proj = fresh()
    try:
        design_chain(proj)   # 先出 spec.json / elements.json / 页面
        bd = proj / "build" / "L01"
        bd.mkdir(parents=True, exist_ok=True)
        from selftest import edit as _edit
        import vsamples
        _edit(proj, f"{L}/spec.json", lambda spec: vsamples.sample_design("good", spec))
        (proj / "generator").mkdir(exist_ok=True)
        (proj / "generator" / "gen.py").write_text("# sample generator\n", encoding="utf-8")
        scene_only = "scenery_plan,scenery_geo,scenery_view,scenery_visual"

        def wall_ring(m):
            """一圈 12 m 外的灰墙，墙后到天边什么都没有：这就是“挡住视野就算完”的做法。"""
            for lo, hi in (((-60, -60, 0), (44, -56, 240)), ((44, -60, 0), (48, 40, 240)),
                           ((-60, 36, 0), (48, 40, 240)), ((-60, -60, 0), (-56, 40, 240))):
                m.box(lo, hi, mat="concrete/wall_ext_01")
            for e in list(m.v.entities):
                if e["classname"] == "sky_camera":
                    m.v.remove_ent(e)

        def stray_slab(m):
            """设计里没有的一整块大平面：画面里有面，账上没有。"""
            m.box((60, -60, 0), (140, 20, 32), mat="concrete/wall_ext_01")

        def no_sky(m):
            for e in list(m.v.entities):
                if e["classname"] == "sky_camera":
                    m.v.remove_ent(e)

        def no_detail(m):
            """地面退回普通刷（没有位移、没有 detail），把 overlay 也撤掉。"""
            for o in list(m.v.entities):
                if o["classname"] == "info_overlay":
                    m.v.remove_ent(o)
            for b in list(m.v.brushes):
                m.v.brushes.remove(b)
            for lo, hi in (((-16, 16, -8), (300, 400, 0)), ((-16, -16, -16), (1536, 768, 0))):
                m.box(lo, hi, mat="concrete/blacktop_ext_01")

        def nothing(m):
            """院子地面、天空盒、贴花都在，但设计登记的北侧树带一棵没种：只查“图上的面有出处”会全过。"""

        def brush_trees(m):
            """设计写了 24 棵树，生成线用一整块绿色笔刷捏了个“树带”：面有、出处有，件数是 0。"""
            m.box((40, 560, 0), (1400, 760, 354), mat="nature/hedge_01")

        for name, mutate, want in (("wall", wall_ring, ["N2"]), ("stray", stray_slab, ["N1"]),
                                   ("nosky", no_sky, ["N6"]), ("nodetail", no_detail, ["N6"]),
                                   ("unbuilt", nothing, ["N8"]), ("brushtrees", brush_trees, ["N8"])):
            for p in list(bd.glob("*")):
                p.unlink()
            m = _site_map(mutate)
            vmf = bd / "kitsample_c1m1.vmf"
            with open(vmf, "w", encoding="utf-8") as f:
                m.v.export(f)
            r = subprocess.run([str(vbsp), "-game", str(g / "left4dead2"), str(vmf)],
                               capture_output=True, text=True, errors="ignore")
            vmf.with_suffix(".log").write_text(r.stdout + r.stderr, encoding="utf-8")
            if not vmf.with_suffix(".bsp").exists():
                res.append((f"地图侧 {name}：vbsp 没编出 BSP", False, (r.stdout + r.stderr)[-500:]))
                continue
            # 只看场景组：这个临时项目里其它组（摆件、盲审、资源）本来就没配齐，不是这次要验的东西
            code, out = kit(proj, "verify", "1", "--step", "G7", "--only", scene_only)
            try:
                js = json.loads((proj / "work" / "L01" / "verify.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                js = {}
            fails = [f for f in js.get("findings", []) if f["severity"] == "FAIL"]
            got = {f["check"] for f in fails}
            # 反向断言：单位错（Hammer 当米）会把每栋楼报成高几十倍；这类假报不许出现。
            bogus = [f["what"] for f in fails if f["check"] == "N4" and "地图里量到" in f.get("what", "")]
            good = all(w in got for w in want) and "Traceback" not in out and not bogus
            if bogus:
                out += "\n假报：" + "；".join(bogus[:3])
            res.append((f"地图侧 {name}：报 {'、'.join(want)}" + ("" if good else f"（实际 {sorted(got) or '无'}）"),
                        good, out[-1200:]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for what, good, tail in res:
        print(("OK   " if good else "FAIL ") + "场地账：" + what + ("" if good else "\n" + tail))
    return sum(0 if r[1] else 1 for r in res)


def run() -> int:
    bad = run_design()
    bad += run_map()
    return bad


if __name__ == "__main__":
    raise SystemExit(run())
