"""v10: compression shift (layout.json structures[].shift_m) counted in layout, spec, page and area link checks.

Builds a temporary copy of the selftest sample where structure A is moved by SHIFT and the yard is drawn to meet the
moved door, then breaks it on purpose. Leaves nothing behind.
"""

from __future__ import annotations

import json
import shutil

from selftest import L, chain, edit, fresh, kit

SHIFT = [0, -8]
DOOR = [0.12, 0.0]
FENCE = {"挡什么": "2 m 铁栅栏", "玩家翻越": "不能", "感染者翻越": "能", "视线": "能看穿", "理由": "围住院子"}
CROSS = {"survivor": False, "infected": "ai", "sight": "through", "method": "fence"}


def shifted_layout(d, shift=SHIFT):
    d["compression"] = {"used": True, "why": "自测样例：A 楼整块南移", "refs": ["S0001"], "file": f"{L}/compress.json"}
    d["structures"][0]["shift_m"] = list(shift)


def yard_meets_shifted_door(d):
    ring = [[0, -2], [0, 12], [30, 12], [56, 12], [56, 26], [-10, 26], [-10, -2], [0, -2]]
    d["area"] = ring
    d["ground"][0]["polys"] = [ring]
    seg = {s["id"]: s for s in d["boundary"]}
    seg["s1"]["from"] = [0, 0]
    seg["s6"]["to"] = [-10, -2]
    seg["s7"]["from"] = [-10, -2]
    seg["s7"]["to"] = [0, -2]
    s0 = {"id": "s0", "kind": "barrier", "from": [0, -2], "to": [0, 0], "h_m": 2, "view": "栅栏外是平移后的 A 楼西墙",
          "boundary_kind": "fence", "five": FENCE, "cross": CROSS, "src": "@made"}
    d["boundary"] = [s0] + d["boundary"]
    d["links"][0]["at"] = list(DOOR)
    d["route"]["main"][0] = [-0.6, 0]


def setup(proj, yard=True):
    edit(proj, f"{L}/layout.json", shifted_layout)
    (proj / L / "compress.json").write_text(json.dumps({"title": "自测样例", "blocks": [], "route": []}, ensure_ascii=False), encoding="utf-8")
    if yard:
        edit(proj, f"{L}/areas/yard.json", yard_meets_shifted_door)


def fails(out):
    return [ln for ln in out.splitlines() if ln.startswith("FAIL")]


def page_data(proj):
    text = (proj / L / "level.html").read_text(encoding="utf-8")
    return json.loads(text.split("const D=", 1)[1].split(";const PAGES=", 1)[0])


def run() -> int:
    bad = 0

    def expect(what, passed, detail=""):
        nonlocal bad
        print(("OK   " if passed else "FAIL ") + "v10 压缩平移：" + what + ("" if passed else f"\n{detail[-800:]}"))
        bad += 0 if passed else 1

    tmp, proj = fresh()
    try:
        setup(proj)
        chain(proj)
        res = chain(proj)
        for name in ("area", "layout", "spec", "page"):
            code, out = res[name]
            expect(f"正样本 {name} 通过（开放区按平移后位置接门）", code == 0 and "Traceback" not in out, out)
        lb = json.loads((proj / L / "layout.build.json").read_text(encoding="utf-8"))
        inst = lb["instances"][0]
        expect("导出口径不变：origin_hammer = frame.origin + shift_m - origin_m",
               inst["origin_hammer"] == [round((0 + 0 - 23) / 0.0254, 1), round((0 - 8 - 13) / 0.0254, 1), round(0.45 / 0.0254, 1)],
               str(inst["origin_hammer"]))
        ent = lb["entrances"][0]
        expect("出入口按平移后的位置求门外地面（外墙入口 (0, 8) 平移后为 (0, 0)）",
               ent["at_m"] == [0.0, 0.0] and ent["ground_from"].startswith("yard/"), json.dumps(ent, ensure_ascii=False))
        sc = json.loads((proj / L / "spec.check.json").read_text(encoding="utf-8"))
        cover = next((r for r in sc["results"] if "A/d_out 外面有开放区接着" in r["check"]), None)
        expect("spec 按平移后的门点找到接着的开放区", bool(cover and cover["pass"] and "yard" in cover["detail"]), json.dumps(cover, ensure_ascii=False))
        a = next((b for b in page_data(proj)["buildings"] if b["id"] == "A"), None)
        expect("整关页把平移结构体画在平移后的位置", bool(a) and min(y for _, y in a["poly"]) == -8 and max(y for _, y in a["poly"]) == 4,
               json.dumps(a and a["poly"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    cases = [
        ("坏样本：开放区的门点按平移前写", lambda p: (setup(p), edit(p, f"{L}/areas/yard.json", lambda d: d["links"][0].__setitem__("at", [0.12, 8]))),
         "area", "Lout 门点和结构体文件的门 d_out 一致"),
        ("坏样本：开放区留在平移前位置、没有衔接", lambda p: (setup(p, yard=False), edit(p, f"{L}/areas/yard.json", lambda d: d.__setitem__("links", []))),
         "spec", "出入口 A/d_out 外面有开放区接着"),
        ("坏样本：平移量越出地图范围", lambda p: (setup(p), edit(p, f"{L}/layout.json", lambda d: shifted_layout(d, [0, -400]))),
         "layout", "整片在地图范围内"),
    ]
    for what, mutate, must, want in cases:
        tmp, proj = fresh()
        try:
            mutate(proj)
            code, out = chain(proj, upto=must)[must]
            line = next((ln for ln in fails(out) if want in ln), "")
            expect(f"{what} → {line[:100]}", code != 0 and bool(line) and "Traceback" not in out, out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    tmp, proj = fresh()
    try:
        edit(proj, f"{L}/areas/yard.json", lambda d: d.__setitem__("links", []))
        code, out = chain(proj, upto="spec")["spec"]
        expect("对照：不平移时同一份没有衔接的开放区仍接得到门（坏样本只因平移失败）",
               not any("A/d_out 外面有开放区接着" in ln for ln in fails(out)), out)
        edit(proj, f"{L}/layout.json", lambda d: d["structures"][0].__setitem__("shift_m", [0, 0]))
        code, out = kit(proj, "detail", "area", f"{L}/areas/yard.json")
        expect("layout 写 shift_m [0, 0] 时开放区核验与缺省相同", "Traceback" not in out and not any("门点" in ln for ln in fails(out)), out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad
