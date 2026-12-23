"""要素表（P-kit-recognition-checklist）自测：单文件核验、整关汇总、地标、旧关只提醒、kit ident、编译门槛、R3 新口径、kit detail describe。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from selftest import KIT, L, edit, fresh, game_dir, kit, verify_project

A = f"{L}/areas/yard.json"
S = f"{L}/structures/A.json"
GRASS = {"id": "k_grass", "what": "整片草坪", "why": "进院子第一眼就是草坪", "refs": ["S0002"], "compare": ["颜色", "范围"],
         "by": ["ground:G1"], "geometry": False}
TREES = {"id": "k_trees", "what": "北侧一排树", "why": "树挡住北面", "refs": ["S0002"], "compare": ["疏密", "高低"],
         "poly": [[20, 20], [40, 20], [40, 25], [20, 25]], "density": 1, "h_m": [0, 100], "geometry": False}
KEY_GRASS, KEY_TREES = "yard/ident/-/k_grass", "yard/ident/-/k_trees"
TREE = "models/props_foliage/tree_pine04.mdl"


def photo(proj, grade="确认"):
    (proj / "sources" / "photos").mkdir(parents=True, exist_ok=True)
    (proj / "sources" / "photos" / "S0002.jpg").write_bytes(b"jpg")
    edit(proj, "sources/index.json", lambda d: d.append({"id": "S0002", "type": "photo", "path": "photos/S0002.jpg", "subject": "yard",
                                                        "grade": grade, "use": ["look"], "date": "2026-01-01", "origin": "自测"}))


def table(proj, rows):
    def put(d):
        d["ident"] = rows
        d.pop("ident_why", None)
    edit(proj, A, put)


def chain(proj):
    out = {}
    for name, args in (("plan", ["plan", "build"]), ("structure", ["detail", "structure", S]), ("area", ["detail", "area", A]),
                       ("layout", ["detail", "layout", f"{L}/layout.json"]), ("spec", ["spec", "1"])):
        out[name] = kit(proj, *args)
    return out


def write_vmf(path, brush_at, tree_at):
    from srctools.math import Vec
    from srctools.vmf import VMF
    vmf = VMF()
    x, y = brush_at
    vmf.add_brush(vmf.make_prism(Vec(x - 64, y - 64, -16), Vec(x + 64, y + 64, 0), "TEST/GRASS").solid)
    if tree_at:
        vmf.create_ent("prop_static", model=TREE, origin=f"{tree_at[0]} {tree_at[1]} 0")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        vmf.export(f)


def inproc(proj, code):
    env = {**os.environ, "KIT_PROJECT": str(proj), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    head = f"import sys, json\nsys.path.insert(0, r'{KIT / 'scripts' / 'kitlib'}')\n"
    r = subprocess.run([sys.executable, "-c", head + code], capture_output=True, text=True, encoding="utf-8", env=env)
    return r.stdout + r.stderr


def fingerprint_checks():
    import vsamples

    game = game_dir()
    vbsp = Path(game, "bin", "vbsp.exe") if game else None
    if not vbsp or not vbsp.exists():
        print("NOTE 本机没有 vbsp：跳过 R3 刷体指纹顺序样本")
        return []

    tmp, proj = fresh()
    try:
        from blind import SCHEMA_RECORD
        from project import rd, wr

        def add_brush_model(sample):
            panel = sample.ent("func_illusionary", targetname="sample_panel")
            sample.box((16, 96, 32), (20, 136, 80), ent=panel)

        verify_project(proj)
        level, work = proj / L, proj / "work/L01"
        vsamples.design(level)
        vsamples.sample_work("good", proj)
        edit(proj, f"{L}/spec.json", lambda spec: spec["structures"][0]["data"]["floors"][0]["spaces"].append({
            "id": "room", "kind": "room", "poly_m": [[2, 2], [12, 2], [12, 8], [2, 8]],
        }))
        photo(proj)
        edit(proj, "sources/index.json", lambda rows: rows[-1].update(type="panorama", title="自测航拍全景"))
        bsp = vsamples.build(proj, "good", add_brush_model, vbsp, Path(game))
        code, out = kit(proj, "blind", "poses", "1", "--bsp", str(bsp))
        if code:
            return [("R3 指纹样本：blind poses", False, out[-1000:])]
        picture = json.loads(out)["visual_sha"]
        order = inproc(proj, f"""
from pathlib import Path
from vmap import MapData, visual_sha
md = MapData(Path({str(bsp)!r}))
panel = md.named('sample_panel')[0]
print('BRUSH', panel['model'].startswith('*'))
print('FRESH', visual_sha(md)['visual_sha'])
md = MapData(md.path)
md.world_model()
print('AFTER', visual_sha(md)['visual_sha'])
""")
        results = [("R3 指纹样本：先读真实刷体模型仍与 blind poses 一致",
                    {"BRUSH True", f"FRESH {picture}", f"AFTER {picture}"} <= set(order.splitlines()), order)]

        entries, done, reviews = [], [], []
        for state, answer in (("complete", "一样"), ("different", "不一样：位置不同"),
                              ("incomparable", "不可比：S0002：纹样只占数个像素；缺：同向近景照"), ("dropped", None)):
            key = f"yard/ident/-/{state}"
            entries.append({"key": key, "what": state, "refs": ["S0002"], "compare": ["图案"],
                            "region_m": [[[0, 0], [2, 0], [2, 4], [0, 4]]]})
            if answer is None:
                done.append({"id": key, "done": "dropped", "reason": "样例放弃", "approval": "样例同意"})
                rlog_p = proj / "design" / "REVIEW-LOG.md"
                rlog_p.parent.mkdir(parents=True, exist_ok=True)
                rlog_p.write_text(f"# 评审与拍板记录\n- [拍板] 放弃 {key}：样例同意\n", encoding="utf-8")
                continue
            done.append({"id": key, "done": True, "made_with": [{"entity": "sample_panel"}], "changed": "样例更新"})
            reviews.append({"id": key, "visual_sha": picture, "result": {"图案": answer}})
        wr(level / "ident.json", {"sha": "brush-fingerprint-sample", "entries": entries})
        done_path = work / "ident.done.json"
        wr(work / "ident-review.json", reviews)
        wr(work / "ident-review-evidence.json", [{"id": entries[2]["key"], "visual_sha": picture,
                                                  "items": {"图案": {"S0002": "航拍"}}}])
        wr(work / "interior-review.json", {"schema": SCHEMA_RECORD, "round": "fingerprint", "visual_sha": picture})
        wr(done_path, done)
        code, out = kit(proj, "ident", "1", "--vmf", str(bsp.with_suffix(".vmf")), "--step", "G7")
        results.append(("R3 指纹样本：kit ident 按当前原答认出不可比", code == 0 and "眼高比对有不可比项：图案" in out, out[-1000:]))

        want_counts = dict.fromkeys(("complete", "different", "incomparable", "dropped"), 1)
        for extra in (("--only", "resources"), ()):
            wr(done_path, done)
            report_path = work / "verify.json"
            report_path.unlink(missing_ok=True)
            code, out = kit(proj, "verify", "1", "--step", "G7", "--build", "quick", "--bsp", str(bsp), *extra)
            report = rd(report_path) if report_path.exists() else {}
            ledger = rd(done_path)
            r3 = [f["what"] for f in report.get("findings", []) if f["check"] == "R3"]
            label = "资源专项" if extra else "完整 G7"
            good = (code == 1 and "Traceback" not in out and report.get("ident", {}).get("counts") == want_counts
                    and len(r3) == 1 and "和照片不一样" in r3[0]
                    and {r.get("review_visual_sha") for r in ledger} == {picture}
                    and {r["id"]: r.get("review_status") for r in ledger} == {e["key"]: e["what"] for e in entries})
            results.append((f"R3 指纹样本：{label} 的四类计数、逐条状态和回写指纹", good,
                            f"{report.get('ident', {}).get('counts')}, {r3!r}, {out[-1000:]}"))
            if not extra:
                r4 = [f["what"] for f in report.get("findings", []) if f["check"] == "R4"]
                results.append(("R4 指纹样本：完整 G7 认可同一画面并继续核对原始轮次",
                                any("缺" in f and "plan.json" in f for f in r4) and not any("不是这张画面" in f for f in r4),
                                repr(r4)))
        return results
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run() -> int:
    res = []

    def case(what, setup, step, want_fail, text):
        tmp, proj = fresh()
        try:
            photo(proj)
            setup(proj)
            code, out = chain(proj)[step]
            line = next((ln for ln in out.splitlines() if ln.startswith(("FAIL", "WARN")) and text in ln), "")
            good = "Traceback" not in out and (code != 0 if want_fail else code == 0) and bool(line) == bool(text)
            res.append((what, good, out[-600:]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    case("正样本：开放区要素表（地面承载 + 自带成片范围）全链通过", lambda p: table(p, [GRASS, TREES]), "spec", False, "")
    case("坏样本：照片用途不含 look", lambda p: (table(p, [GRASS]), edit(p, "sources/index.json", lambda d: d[-1].update({"use": ["structure"]}))),
         "area", True, "有照片")
    case("坏样本：只靠氛围文字承载", lambda p: table(p, [{**GRASS, "by": ["atmosphere:a_yard"]}]), "area", True, "不靠氛围")
    case("坏样本：by 指向不存在的元素", lambda p: table(p, [{**GRASS, "by": ["ground:G9"]}]), "area", True, "实际存在")
    case("坏样本：成片的没写疏密和高度", lambda p: table(p, [{k: v for k, v in TREES.items() if k != "density"}]), "area", True, "density")
    case("坏样本：要比的项不在固定词里", lambda p: table(p, [{**GRASS, "compare": ["像不像"]}]), "area", True, "固定词")
    case("坏样本：外立面级引用内部", lambda p: (edit(p, S, lambda d: d.update({"ident": [{**GRASS, "by": ["space:1/h1"]}]})),
                                       edit(p, S, lambda d: d.__setitem__("grade", "外立面"))), "structure", True, "外立面级")
    case("坏样本：新关有文件没写要素表", lambda p: edit(p, A, lambda d: (d.pop("ident"), d.pop("ident_why"))), "spec", True, "都写了要素表")
    case("旧关（有 D6 拍板记录）缺要素表只提醒", lambda p: (edit(p, A, lambda d: (d.pop("ident"), d.pop("ident_why"))),
                                              (p / "design" / "approvals.json").write_text(json.dumps({"L01/D6": {"sha": "x", "date": "2026-01-01", "note": "旧"}}),
                                                                                           encoding="utf-8")), "spec", False, "只提醒")
    landmark = [{"name": "院子", "kind": "area", "ref": "yard", "why": "自测"}]
    case("坏样本：地标没有要素", lambda p: edit(p, "design/plan/levels/L1.json", lambda d: d.__setitem__("landmarks", landmark)),
         "spec", True, "有要素表条目")
    case("坏样本：地标的照片只是网络等级", lambda p: (table(p, [GRASS]), edit(p, "design/plan/levels/L1.json", lambda d: d.__setitem__("landmarks", landmark)),
                                         edit(p, "sources/index.json", lambda d: d[-1].update({"grade": "网络"}))), "spec", True, "官方")
    case("正样本：开放区地标有确认等级照片", lambda p: (table(p, [GRASS]), edit(p, "design/plan/levels/L1.json", lambda d: d.__setitem__("landmarks", landmark))),
         "spec", False, "")

    # kit ident / compile gate / R3 / describe on one project with the positive table
    tmp, proj = fresh()
    try:
        photo(proj)
        table(proj, [GRASS, TREES])
        chain(proj)
        summary = proj / L / "ident.json"
        res.append(("kit spec 写出设计侧要素表 design/detail/L01/ident.json，带位置", summary.exists() and all(
            e.get("region_m") for e in json.loads(summary.read_text(encoding="utf-8"))["entries"])))
        els = json.loads((proj / L / "elements.json").read_text(encoding="utf-8"))["elements"]
        res.append(("要素表条目进 elements.json", any(e["key"] == KEY_GRASS for e in els)))
        bd, work = proj / "build" / "L01", proj / "work" / "L01"
        vmf, bsp = bd / "s_c1m1.vmf", bd / "s_c1m1.bsp"
        tree = [round((30 - 23) / 0.0254), round((22 - 13) / 0.0254)]
        write_vmf(vmf, (0, 0), tree)
        bsp.write_bytes(b"not a real map")
        code, out = kit(proj, "verify", "1", "--step", "G5")
        rep = json.loads((work / "verify.json").read_text(encoding="utf-8"))
        res.append(("编译门槛：没跑 kit ident 时 verify 只报要素表、不跑技术检查", code == 1 and rep.get("ident_gate") and not rep["checks"]
                    and "Traceback" not in out, out[-400:]))
        done = [{"id": KEY_GRASS, "done": True, "made_with": [{"material": "TEST/GRASS"}]}]
        (work / "ident.done.json").write_text(json.dumps(done), encoding="utf-8")
        code, out = kit(proj, "ident", "1", "--vmf", str(vmf))
        res.append(("kit ident：done 里缺条目就不通过", code == 1 and "k_trees" in out, out[-400:]))
        done.append({"id": KEY_TREES, "done": True, "made_with": [{"model": TREE}]})
        (work / "ident.done.json").write_text(json.dumps(done), encoding="utf-8")
        code, out = kit(proj, "ident", "1", "--vmf", str(vmf))
        res.append(("kit ident：材质和模型都落在要素位置上就通过", code == 0, out[-400:]))
        gate = inproc(proj, f"import ident\nprint('GATE', ident.gate(1, __import__('pathlib').Path(r'{vmf}'), 'G5'))")
        res.append(("编译门槛：kit ident 通过后放行", "GATE None" in gate, gate[-400:]))
        write_vmf(vmf, (3000, 3000), tree)
        code, out = kit(proj, "verify", "1", "--step", "G5")
        rep = json.loads((work / "verify.json").read_text(encoding="utf-8"))
        res.append(("编译门槛：kit ident 之后 VMF 改了要重跑", code == 1 and any("不是这份 VMF" in x for x in rep.get("ident_gate", [])), out[-400:]))
        code, out = kit(proj, "ident", "1", "--vmf", str(vmf))
        res.append(("kit ident：材质不在要素位置上就不通过", code == 1 and "没有落在" in out, out[-400:]))
        write_vmf(vmf, (0, 0), tree)
        sha = sha256(bsp.read_bytes()).hexdigest()
        same = {"颜色": "一样", "范围": "一样", "疏密": "一样", "高低": "一样"}
        (work / "ident-review.json").write_text(json.dumps([
            {"id": KEY_GRASS, "bsp_sha256": "old", "made_with": [{"material": "TEST/GRASS"}], "result": {"颜色": "不一样：发黄", "范围": "一样"}}]),
            encoding="utf-8")
        code, out = kit(proj, "ident", "1", "--vmf", str(vmf))
        res.append(("返工：上次比对没过、做法没变就不通过", code == 1 and "做法（made_with）没变" in out, out[-400:]))
        done[0].update({"made_with": [{"material": "TEST/GRASS2"}], "changed": "换成偏绿的草地材质"})
        r3 = inproc(proj, (
            "import verify, ident\nfrom pathlib import Path\n"
            "class C: pass\n"
            "def run(rows):\n"
            f"    Path(r'{work / 'ident-review.json'}').write_text(json.dumps(rows), encoding='utf-8')\n"
            f"    c = C(); c.level = 1; c.bsp_path = Path(r'{bsp}'); c.rep = verify.Report()\n"
            "    verify.check_ident(c)\n"
            "    return [f['what'] for f in c.rep.findings if f['check'] == 'R3' and f['severity'] == 'FAIL'], c.ident\n"
            f"same = {same!r}\nsha = '{sha}'\n"
            f"ok = [{{'id': k, 'bsp_sha256': sha, 'result': same}} for k in ('{KEY_GRASS}', '{KEY_TREES}')]\n"
            "print('NONE', run([])[0])\n"
            "print('OK', run(ok))\n"
            f"bad = [{{'id': '{KEY_GRASS}', 'bsp_sha256': s, 'result': {{'颜色': '不一样：发黄', '范围': '一样'}}}} for s in ('a', 'b', sha)] + ok[1:]\n"
            "print('STOP', run(bad))\n"
            "for label, color in (\n"
            "    ('COLOR_DARK', '一样：整体偏暗，归一化后仍是同一色族且部位相对明暗一致'),\n"
            "    ('COLOR_FAMILY', '不一样：归一化后，参照为斑驳灰绿，渲染主体为黄褐并有分明的深绿分色'),\n"
            "):\n"
            "    row = {**ok[0], 'result': {'颜色': color, '范围': '一样'}}\n"
            "    errors, counts = run([row, ok[1]])\n"
            "    rounds = ident.failed_rounds([row], row['id'], ['颜色', '范围'])\n"
            "    print(label, len(rounds), counts['complete'], errors)\n"))
        res.append(("R3 新口径：没有当前画面的比对记录就报", "没有当前画面的眼高比对记录" in r3, r3[-600:]))
        res.append(("R3 新口径：每项都一样才算完成", "OK ([], {'must': 2, 'complete': 2" in r3, r3[-600:]))
        res.append(("R3 新口径：三轮仍不一样就停止重试、单列", "已停止重试" in r3 and "'stopped': [{" in r3, r3[-600:]))
        res.append(("R3 颜色：归一化后只有整体亮度差异，通过且不计失败轮",
                    "COLOR_DARK 0 2 []" in r3.splitlines(), r3[-600:]))
        color_family = next((line for line in r3.splitlines() if line.startswith("COLOR_FAMILY ")), "")
        res.append(("R3 颜色：归一化后色族不同，报错且计入失败轮",
                    color_family.startswith("COLOR_FAMILY 1 1 [") and "和照片不一样" in color_family
                    and "黄褐" in color_family, r3[-600:]))
        edit(proj, "sources/index.json", lambda rows: rows[-1].update(type="panorama", title="自测航拍全景"))
        edit(proj, f"{L}/ident.json", lambda data: next(e for e in data["entries"] if e["key"] == KEY_GRASS).update(compare=["图案"]))
        (work / "ident-review-evidence.json").write_text(json.dumps([
            {"id": KEY_GRASS, "visual_sha": sha, "items": {"图案": {"S0002": "航拍"}}},
        ]), encoding="utf-8")
        cases = {
            "合规": {"图案": "不可比：S0002：草地纹样只占数个像素；缺：同向近景照"},
            "整条": "不可比：没拍到",
            "缺证据": {"图案": "不可比：S0002：草地纹样只占数个像素"},
            "禁用项": {"图案": "一样", "颜色": "不可比：光不同"},
        }
        for label, result in cases.items():
            review_path = work / "ident-review.json"
            review_path.write_text(json.dumps([
                {"id": KEY_GRASS, "visual_sha": sha, "made_with": done[0]["made_with"], "result": result},
            ]), encoding="utf-8")
            code, output = kit(proj, "ident", "1", "--vmf", str(vmf))
            # Rows in the original fixture still have TEST/GRASS on disk.
            report = json.loads((work / "ident-check.json").read_text(encoding="utf-8"))
            record = next(e for e in report["entries"] if e["key"] == KEY_GRASS)
            expected = label == "合规"
            res.append((f"kit ident 不可比：{label}", (code == 0) == expected
                        and bool(record["review_errors"]) != expected
                        and (record["status"] == "incomparable") == expected, output[-600:]))
        r3 = inproc(proj, f'''
import ident, verify, checkcontract
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
key, sha = {KEY_GRASS!r}, {sha!r}
done_path = Path(r'{work / "ident.done.json"}')
evidence_path = Path(r'{work / "ident-review-evidence.json"}')
entry = next(e for e in ident.load_summary(1)['entries'] if e['key'] == key)
answer = '不可比：S0002：纹样只占数个像素；缺：同向近景照'
def run(rows):
    c = SimpleNamespace(level=1, bsp_path=Path(r'{bsp}'), rep=verify.Report())
    with patch.object(ident, '_reviews', return_value=rows):
        verify.check_ident_table(c, {{'entries': [entry]}})
    return c
row = {{'id': key, 'visual_sha': sha, 'result': {{'图案': answer}}}}
c = run([row] * 3)
print('INCOMPARABLE', c.ident['complete'], len(c.ident['different']), len(c.ident['all_incomparable']),
      len(c.ident['stopped']), len(ident.failed_rounds([row] * 3, key, ['图案'])), len(c.rep.findings),
      checkcontract.result('R3', c.rep)['state'])
ident.write_review_status(*c.ident_ledger)
ledger = json.loads(done_path.read_text(encoding='utf-8'))
print('LEDGER', ledger[0]['done'], ledger[0]['review_status'], ledger[0]['review_visual_sha'] == sha)
review = json.loads(evidence_path.read_text(encoding='utf-8'))
review[0]['items']['图案']['S9999'] = '可判'
evidence_path.write_text(json.dumps(review), encoding='utf-8')
row['result']['图案'] = answer.replace('；缺', '；S9999：轮廓清楚；缺')
print('VISIBLE', run([row]).rep.findings[0]['what'])
review[0]['items']['图案']['S9999'] = '裁切'
evidence_path.write_text(json.dumps(review), encoding='utf-8')
row['result']['图案'] = answer.replace('；缺', '；S9999：草地近侧被裁切；缺')
c = run([row])
print('CROPPED', len(c.rep.findings), len(c.ident['all_incomparable']))
review[0]['visual_sha'] = 'stale'
evidence_path.write_text(json.dumps(review), encoding='utf-8')
print('STALE', run([row]).rep.findings[0]['what'])
''')
        for label, match in (
            ("合规不可比不计任一通过或失败轮且作为未覆盖项", "INCOMPARABLE 0 0 1 0 0 0 unsupported"),
            ("写入做法记录的独立状态及画面指纹", "LEDGER True incomparable True"),
            ("独立审阅标明参照可判时 R3 报错", "S9999 按可判处理，不能答不可比"),
            ("非航拍参照确实裁切时可答不可比", "CROPPED 0 1"),
            ("独立审阅画面过期时 R3 报错", "缺当前 visual_sha 的逐项独立审阅"),
        ):
            res.append((f"R3 不可比：{label}", match in r3 and "Traceback" not in r3, r3[-800:]))
        (proj / L / "preview.json").write_text(json.dumps({"views": [{"id": "v1", "at": [20, 18], "yaw_deg": 90, "photo": "S0002"}]}),
                                               encoding="utf-8")
        code, out = kit(proj, "detail", "describe", "1")
        pj = proj / L / "preview" / "prompts.json"
        prompt = json.loads(pj.read_text(encoding="utf-8"))["views"][0]["prompt"] if pj.exists() else ""
        res.append(("kit detail describe：按视点写出描述、不带地名", code == 0 and "北侧一排树" in prompt and "院子" not in prompt
                    and "A 楼" not in prompt, out[-600:]))
        code, out = kit(proj, "page", "1")
        page = (proj / L / "level.html").read_text(encoding="utf-8") if code == 0 else ""
        res.append(("整关页有要素表页签和生成图对比", 'data-t="ident"' in page and KEY_GRASS in page and "本关没做生成图对比" in page, out[-400:]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    res.extend(fingerprint_checks())
    bad = 0
    for row in res:
        what, good = row[0], row[1]
        print(("OK   " if good else "FAIL ") + "要素表：" + what + ("" if good or len(row) < 3 else "\n" + row[2]))
        bad += 0 if good else 1
    return bad


if __name__ == "__main__":
    sys.exit(1 if run() else 0)
