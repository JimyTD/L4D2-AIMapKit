"""kit verify <level>: the Kit's own acceptance check of a built level.

Reads only the final map (BSP, the VMF it was compiled from, the compile log), the design data made by kit
(spec.json, elements.json, decisions.json, campaign.json) and the installed game (FGD, models, materials).
It never reads a generator's code or intermediate data (parts.json, placements.json ...): a check that reads the
producer's own idea of what it built cannot see where that idea is wrong. Generator code is only looked at for
its modification time (F1).

Every finding names the design element key, a Hammer coordinate, the map entity (class, name, hammerid, model)
and says what is wrong, why it matters and what to change. Results go to work/L<nn>/verify.json (machine) and
work/L<nn>/VERIFY.md (people); the generation line runs it after every step and fixes until it passes.

Checks, why they exist and how the original campaign does it: references/verify.md (same ids as here).
"""

from __future__ import annotations

import fnmatch
import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np

from project import COORD_MAX_U, KIT, KitError, budget_goal, decision_items, level_dir, level_items, local, rd, root, wr

# engine facts (references/engine-facts.md)
PLAYER_HALF_W = 16.0   # standing hull 32 x 32 x 72 (VEC_HULL_MIN/MAX)
PLAYER_H = 72.0
DUCK_H = 36.0          # VEC_DUCK_HULL_MAX
EYE_H = 64.0           # VEC_VIEW
DUCK_EYE_H = 28.0
USE_RADIUS = 96.0      # player_use_radius default, server.dll of the installed game
DOOR_ZONE_M = 0.9      # format/structure.md: nothing that blocks stands within 0.9 m of a door
MAX_EDICTS = 2048
MAX_PLANES = 65536
EPS_W = 0.05

# step -> groups it adds (each step re-runs the groups of the steps before it)
STEP_GROUPS = [("G3", ["fresh", "compile", "geometry", "walk", "doors"]),
               ("G4", ["logic", "level", "interact", "entities", "supply", "hazard"]),
               ("G5", ["resources", "text", "models", "looks", "scenery_plan", "scenery_geo", "scenery_view", "scenery_surface"]),
               ("G6", ["placement", "dressing", "supply_support"]),
               ("G7", ["light", "vis", "scenery_visual"]),
               ("G9", [])]

# checks only a full compile can judge (vvis without -fast, vrad without -fast): on a quick compile they are
# marked "待完整编译", neither failed nor passed (references/verify.md, "快速档和完整编译")
FULL_ONLY = {"C6": "快速档本来就用 -fast", "C7": "只在完整编译上查", "G1": "vrad -fast 不细分补丁，补丁数要完整编译才准",
             "X1": "vvis -fast 的可见性是粗估，可见比例要完整编译才准",
             "N5": "三角面、场景档位的总量在完整编译后才有最终值"}
PROGRESS = re.compile(r"0\.\.\.1\.\.\.2\.\.\.3\.\.\.4\.\.\.5\.\.\.6\.\.\.7\.\.\.8\.\.\.9\.\.\.10")

# design object kind -> map classes that really do the job (moving things move, solid things collide)
REAL_CLASSES = {
    "button": ("func_button", "func_button_timed", "func_rot_button", "point_prop_use_target", "prop_door_rotating"),
    "saferoom_door": ("prop_door_rotating_checkpoint",),
    "event_door": ("prop_door_rotating", "prop_door_rotating_checkpoint", "func_door", "func_door_rotating", "func_movelinear"),
    "elevator": ("func_elevator", "func_movelinear", "func_door", "func_tracktrain"),
    "vehicle": ("func_tracktrain",),
    "alarm": ("prop_car_alarm", "func_button", "func_button_timed", "trigger_once", "trigger_multiple", "func_breakable", "prop_physics"),
    "mounted_gun": ("prop_minigun", "prop_minigun_l4d1", "prop_mounted_machine_gun"),
    "fire": ("env_fire", "inferno", "trigger_hurt"),
}
MOVERS = ("func_elevator", "func_movelinear", "func_door", "func_door_rotating", "func_tracktrain", "func_rotating", "func_platrot")
USABLE = ("func_button", "func_button_timed", "func_rot_button", "point_prop_use_target")

_START_CACHE = None


def starts():
    """Start values of the items kit verify reads, for projects that have not added them yet (G0 item 7)."""
    global _START_CACHE
    if _START_CACHE is None:
        _START_CACHE = {i["id"]: i for i in rd(KIT / "assets" / "decisions-template.json")["items"]}
    return _START_CACHE


def _dec_num(c, key: str, default: float) -> float:
    try:
        val = c.dec(key)
    except Exception:
        return float(default)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    try:
        return float(val)
    except (TypeError, ValueError):
        return float(default)


def _dec_list(c, key: str, default: list) -> list:
    try:
        val = c.dec(key)
    except Exception:
        return list(default)
    return list(val) if isinstance(val, (list, tuple)) else list(default)


CHECKS = {}  # id -> (group, title)
for _cid, _g, _t in [
    ("F1", "fresh", "地图 VMF 是用这一关依赖的生成器、设计和标准值的现状做的"), ("F2", "fresh", "BSP 比 VMF（含实例文件）新"), ("F3", "fresh", "编译日志里有这次编译"),
    ("C1", "compile", "没有漏点"), ("C2", "compile", "vbsp 日志没有 bounds out of range"), ("C3", "compile", "编译后世界范围在 ±16384 以内"),
    ("C4", "compile", "笔刷、笔刷面、平面、实体在上限内"), ("C5", "compile", "vbsp 没有丢掉模型（加载失败、出界）"),
    ("C6", "compile", "说是完整编译的，日志里 vvis、vrad 都完整跑过（没用 -fast）"),
    ("C7", "compile", "完整编译的这份 VMF 先在快速档上过了 kit verify"),
    ("X2", "compile", "完整 vvis 前 .prt 膨胀预警（portal 数、最大面积、高连接度簇或局部碎 portal 暴涨）"),
    ("B1", "geometry", "设计墙体和门洞轮廓与最终地图一致（没有删墙、挖空洞或撑大门洞）"),
    ("B2", "geometry", "没有用模型缩放（modelscale != 1）绕过碰撞或塞进狭小空间"),
    ("B3", "geometry", "最终地图的坡面高度和主路线纵坡符合设计"),
    ("W1", "walk", "从起点走到终点（站立或蹲伏碰撞体）"), ("W2", "walk", "设计路线上每个点都走得到"), ("W3", "walk", "必达点都走得到"),
    ("W4", "walk", "过道净宽不小于设计"),
    ("D1", "doors", "开门后门洞和门前 0.9 m 的净宽、净高不小于路线门最小尺寸"),
    ("I1", "interact", "必须互动的东西从玩家能站的位置按得到"), ("I2", "interact", "锁着的门有开锁路径"),
    ("L1", "logic", "输出的目标存在"), ("L2", "logic", "输出名、输入名在 FGD 里"), ("L3", "logic", "每个设计事件都有自己的 relay，而且有人触发、触发后有事做"),
    ("L4", "logic", "事件按设计的先后发生（一次性的输出不被提前用掉）"), ("L5", "logic", "事件类型做到了（开锁、尸潮）"),
    ("L6", "logic", "用到的实体类型原版战役用过"),
    ("E1", "entities", "设计里的玩法实体在地图里是对应的类型（会动、有碰撞）"), ("E2", "entities", "载具沿设计路线走"),
    ("S1", "supply", "设计里写的基础补给点位（种类和数量）在地图里有对应刷点"),
    ("S2", "supply_support", "补给和武器刷点落在真实承载面上，不悬空不陷地（未开物理下落时必须贴合下方可见表面）"),
    ("H1", "hazard", "标为致死的地面上方被对应的伤害触发区盖满"),
    ("H2", "hazard", "显式声明的整段水柱具有真实 WATER contents"),
    ("H3", "hazard", "游水、移速、伤害与淹死运行验证"),
    ("A5", "entities", "完整 BSP 对象的有效碰撞与明确能力要求一致"),
    ("K1", "entities", "每个要玩家知道怎么用的互动都有引导表，表里的提示在编译后的地图里核得到"),
    ("A6", "placement", "同一 XY 的可见局部台面与碰撞表面一致"),
    ("A7", "entities", "物理、破坏、拾取与 AI 使用的运行验证"),
    ("V1", "level", "换关不指回本图，两边 landmark 同名都在"), ("V2", "level", "已做出的最后一关是临时终局"),
    ("R1", "resources", "没有缺失或 0 字节的资源"), ("R2", "resources", "自制贴图是 VTF 7.4、尺寸是 2 的幂"),
    ("R3", "resources", "必须可辨认的要素有当前地图证据"),
    ("R4", "dressing", "室内盲审记录对得上当前 BSP 和当前眼高画面"),
    ("T1", "text", "文字不镜像"), ("T2", "text", "文字不超出承载面、不重复、不被截断"),
    ("M1", "models", "模型三角面数在档位内"), ("M2", "models", "贴图不拉伸"),
    ("P1", "placement", "模型和模型不相交"), ("P2", "placement", "模型不穿进墙和地面"), ("P3", "placement", "模型不悬空"),
    ("P4", "placement", "看得见的模型落在承载面上：不悬空、不陷进地面台面、层板不穿过它（有没有碰撞都查）"),
    ("P5", "placement", "不做碰撞的装饰模型不和别的模型、墙穿插"),
    ("P6", "placement", "挂件的可见底面离地高度和挂架接触符合设计"),
    ("P7", "placement", "成品交互面的朝向符合设计"),
    ("Q1", "looks", "编译的地图带外观：看得见的面没有白盒材质"),
    ("Q2", "dressing", "编译的地图带摆件：设计里的空间有模型"),
    ("G1", "light", "跑过 vrad，补丁数在上限内"), ("G2", "light", "路线上光源间距不超标，事件触发物附近有光"),
    ("G3", "light", "光源附近有灯具（没有有光没灯）"), ("G4", "light", "有音景"),
    ("DL1", "looks", "交付细目表逐号销账（位置、粗品类、数量与分布全达标）"),
    ("X1", "vis", "跑过 vvis，可见比例在上限内"),
    ("N1", "scenery_geo", "看得见的面都有出处（设计登记过的结构体、景物、地面）"),
    ("N2", "scenery_view", "没有未声明的虚空，纵深每一段都有内容"),
    ("N3", "scenery_view", "设计写的视点真的看得到它写的东西"),
    ("N4", "scenery_geo", "档位和距离对得上，单对象和整关的面数在上限内"),
    ("N8", "scenery_geo", "设计登记的每一件都建出来了，件数对得上；写“能看穿”的栅栏不是实心墙"),
    ("N5", "scenery_visual", "全关模型、位移、静态道具的三角面在预算内"),
    ("N6a", "scenery_surface", "主图室外地面材质与种植区树冠覆盖对得上设计（G5）"),
    ("N6", "scenery_visual", "地面有 detail、overlay、植被，材质和天空盒对得上设计"),
    ("N7", "scenery_plan", "场地账拍过板，拍板后没改过"),
]:
    CHECKS[_cid] = (_g, _t)


class Report:
    def __init__(self):
        self.findings, self.counts, self.provisional, self.notes = [], {}, {}, []
        self.coverage, self.na = {}, {}
        self.objects = {}

    def object_checked(self, cid, obj):
        self.objects.setdefault(cid, set()).add(obj)
        self.ran(cid)

    def uncovered(self, cid, obj, reason):
        self.coverage.setdefault(cid, []).append({"object": obj, "state": "unsupported", "reason": reason})

    def runtime(self, cid, obj, reason):
        self.coverage.setdefault(cid, []).append({"object": obj, "state": "pending_runtime", "reason": reason})

    def inapplicable(self, cid, evidence):
        self.na[cid] = evidence

    def ran(self, cid, n=1):
        self.counts[cid] = self.counts.get(cid, 0) + n

    def add(self, cid, what, why, fix, key=None, where=None, entity=None, severity="FAIL", extra=None):
        self.ran(cid, 0)
        f = {"check": cid, "group": CHECKS[cid][0], "title": CHECKS[cid][1], "severity": severity, "key": key,
             "where": [round(float(x), 1) for x in where] if where is not None else None, "entity": entity,
             "what": what, "why": why, "fix": fix}
        if extra:
            f.update(extra)
        self.findings.append(f)


def ent_ref(e):
    if e is None:
        return None
    d = {"class": e["classname"], "name": e["targetname"] or None, "hammerid": e["hammerid"] or None}
    if e["model"] and e["model"].endswith(".mdl"):
        d["model"] = e["model"]
    return d


def solid_ref(s):
    return {k: v for k, v in dict(s.src).items() if v not in (None, "", [])}


def vmap_vec(s):
    import vmap
    return vmap.vec(s)


def vmap_mask():
    import vmap
    return vmap.MASK_PLAYER


class Ctx:
    """Everything one run needs: design, map, decisions (with Kit start values for missing items)."""

    def __init__(self, level, bsp, vmf, log, overrides, generator):
        self.level, self.bsp_path, self.vmf_path, self.log_path = level, bsp, vmf, log
        self.overrides, self.generator = overrides, generator
        self.items = {i["id"]: i for i in level_items(decision_items(), level)}
        self.used = set()
        self.rep = Report()
        self.build, self.build_from, self.build_why, self.step, self.out_dir = "full", "", [], "G9", None

    def quick_record(self):
        """The last quick-compile run of kit verify for this level (verify-quick.json beside verify.json), or None."""
        p = (self.out_dir or root() / "work" / f"L{self.level:02d}") / "verify-quick.json"
        try:
            return rd(p) if p.exists() else None
        except ValueError:
            return None

    def dec(self, key):
        self.used.add(key)
        if key in self.overrides:
            self.rep.provisional[key] = {"value": self.overrides[key], "from": "命令行 --set（只用于这次运行）"}
            return self.overrides[key]
        it = self.items.get(key)
        if it is not None and it.get("value") is not None:
            return it["value"]
        st = starts().get(key)
        if st is None or st.get("start") is None:
            raise KitError(f"待决定列表 standards/decisions.json 的 {key} 还没有值")
        self.rep.provisional[key] = {"value": st["start"], "from": "Kit 模板起始值；按 G0 第 7 条把这一项加进 standards/decisions.json（status 暂定，写 why 和 verify）",
                                     "hint": st.get("hint", "")}
        return st["start"]


def stamp(p):
    return time.strftime("%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime))


def vmf_sha(vmf):
    """Content fingerprint of the VMF and its instance files: the quick and the full compile must be of the same map."""
    import hashlib
    h = hashlib.sha256()
    if not vmf or not Path(vmf).exists():
        return None
    for p in [Path(vmf)] + instance_files(Path(vmf)):
        if p.exists():
            h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def rel(p):
    try:
        return Path(p).resolve().relative_to(root()).as_posix()
    except ValueError:
        return str(p)


def instance_files(vmf: Path):
    """Instance VMFs the map's func_instance entities point at (relative to the map)."""
    out = []
    try:
        text = vmf.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return out
    for f in re.findall(r'"file"\s+"([^"]+\.vmf)"', text, re.I):
        p = (vmf.parent / f).resolve()
        if p not in out:
            out.append(p)
    return out


# ---------------------------------------------------------------- fresh

def generator_paths(gen, level):
    """The generator files this level depends on: verify.generator is a list (all common) or
    {"common": [...], "levels": {"L01": [...], ...}}. Files under a common directory that another level lists as
    its own are left out: changing one level's code does not make another level's map old."""
    if isinstance(gen, str):
        gen = [gen]
    if isinstance(gen, dict):
        common, levels = list(gen.get("common") or []), dict(gen.get("levels") or {})
    else:
        common, levels = list(gen or []), {}
    mine = list(levels.get(f"L{level:02d}") or levels.get(str(level)) or [])
    others = [g for k, v in levels.items() if k not in (f"L{level:02d}", str(level)) for g in v]
    return common + mine, others


def spec_fp(spec):
    """Fingerprint of spec.json without its embedded standards (those are compared one by one, F1)."""
    import hashlib
    body = {k: v for k, v in spec.items() if k != "standards"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def write_inputs(level, vmf, used) -> int:
    """kit inputs: the generator records what a VMF was made from, right after writing it: <map>.inputs.json beside
    the VMF with the values of the standards this level read and the spec fingerprint. F1 then compares only those."""
    vmf = Path(vmf).resolve()
    if not vmf.exists():
        raise KitError(f"找不到 {vmf}：生成器写完 VMF 再跑 kit inputs")
    spec_p = level_dir(level) / "spec.json"
    if not spec_p.exists():
        raise KitError(f"没有 {rel(spec_p)}：先跑 kit spec {level}")
    ids = [x for u in used or [] for x in u.split(",") if x]
    now = {i["id"]: i.get("value") for i in level_items(decision_items(), level)}
    miss = [k for k in ids if k not in now]
    if miss:
        raise KitError(f"decisions.json 里没有 {', '.join(miss)}")
    out = {"schema": "kit.inputs/1.0", "level": level, "vmf": vmf.name, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
           "spec": spec_fp(rd(spec_p)), "decisions": {k: now[k] for k in sorted(set(ids))}}
    wr(vmf.with_suffix(".inputs.json"), out)
    print(f"{rel(vmf.with_suffix('.inputs.json'))}：{len(out['decisions'])} 项标准值，spec {out['spec']}")
    return 0


def check_fresh(c, md, design_files, spec=None):
    rep = c.rep
    vmf, bsp = c.vmf_path, c.bsp_path
    rep.ran("F1")
    if not vmf or not vmf.exists():
        rep.add("F1", f"找不到编译这张 BSP 用的 VMF（{vmf}）", "没有 VMF 就判断不了地图是不是用最新生成器和设计做的，也查不到被 vbsp 丢掉的东西。",
                "把 VMF 放在 BSP 旁边、同名；或用 kit verify --vmf 指定。")
    else:
        # what the generator says this map was made from (<map>.inputs.json beside the VMF, written when it wrote the
        # VMF): the values of the standards it read and the spec fingerprint. With it, F1 compares those and nothing
        # else from the design; without it, the file times of spec.json, elements.json and decisions.json.
        inp_p = vmf.with_suffix(".inputs.json")
        inputs = None
        if inp_p.exists():
            try:
                inputs = rd(inp_p)
            except ValueError:
                rep.add("F1", f"{rel(inp_p)} 不是合法的 JSON", "F1 要读它判断地图用的是哪些标准值。", "让生成器重新写出它（字段见 references/verify.md 的 F1）。")
        dec_p = root() / "standards" / "decisions.json"
        newest, what = 0, None
        files = list(design_files)
        if inputs is not None:
            # elements.json is derived from spec.json, so with a spec fingerprint neither file's time matters
            files = [p for p in files if p.name != "decisions.json" and not (p.name in ("spec.json", "elements.json") and "spec" in inputs)]
            now = {i["id"]: i.get("value") for i in level_items(decision_items(), c.level)}
            changed = [k for k, v in (inputs.get("decisions") or {}).items() if now.get(k) != v]
            if changed:
                rep.add("F1", f"地图用到的标准值改过了：{', '.join(changed[:8])}" + ("…" if len(changed) > 8 else "") + "（生成时的值和 decisions.json 现在的值不同）",
                        "这一关用到的标准改了却没重新生成，地图还是按旧值做的。没用到的标准改了不算。",
                        "重新跑生成器生成 VMF，再编译，再跑 kit verify。", extra={"file": rel(dec_p), "items": changed})
            if "spec" in inputs and spec is not None and inputs["spec"] != spec_fp(spec):
                rep.add("F1", "spec.json 的设计内容比生成时变了（不算嵌在里面的标准值）", "设计改了却没重新生成，编译出来的还是旧地图。",
                        "重新跑生成器生成 VMF，再编译，再跑 kit verify。", extra={"file": rel(design_files[0])})
        else:
            rep.notes.append(f"没有 {rel(inp_p)}：F1 按 decisions.json 整个文件的修改时间比，改了这一关没用到的标准也会判旧"
                             "（生成器写 VMF 时在旁边写这份文件，字段见 references/verify.md 的 F1）")
        for p in files:
            if p.exists() and p.stat().st_mtime > newest:
                newest, what = p.stat().st_mtime, p
        if not c.generator:
            rep.add("F1", "kit.local.json 没写生成器在哪（verify.generator：生成器代码所在的目录或文件，相对项目根）",
                    "要比较 VMF 和生成器代码的时间：改了生成器没重新生成，拿旧地图编译后会报“已修好”。",
                    "在 kit.local.json 加 \"verify\": {\"generator\": [\"<生成器目录>\"]}；或这次用 kit verify --generator 指定。")
        mine, others = generator_paths(c.generator, c.level)
        skip = [(root() / g).resolve() for g in others]
        for g in mine:
            p = root() / g
            if not p.exists():
                rep.add("F1", f"verify.generator 写的 {g} 不存在", "要比较 VMF 和生成器代码的时间。", "改正 kit.local.json 的 verify.generator。")
                continue
            files = [p] if p.is_file() else [q for q in p.rglob("*") if q.is_file() and "__pycache__" not in q.parts]
            for q in files:
                qr = q.resolve()
                if any(qr == s or s in qr.parents for s in skip):
                    continue
                if q.stat().st_mtime > newest:
                    newest, what = q.stat().st_mtime, q
        if what is not None and vmf.stat().st_mtime + 1 < newest:
            rep.add("F1", f"VMF 比 {rel(what)} 旧（VMF {stamp(vmf)}，它 {stamp(what)}）：地图不是用现在的生成器和设计数据做的",
                    "改了生成器或设计却没重新生成，编译出来的还是旧地图；这时报“已修好”是假的。",
                    "重新跑生成器生成 VMF，再编译，再跑 kit verify。", extra={"file": rel(what)})
    rep.ran("F2")
    if vmf and vmf.exists():
        for p in [vmf] + instance_files(vmf):
            if not p.exists():
                rep.add("F2", f"主图引用的实例文件 {rel(p)} 不存在", "func_instance 的文件缺了，编译出来的地图缺一块。", "让生成器重新写出实例文件。")
            elif bsp.stat().st_mtime + 1 < p.stat().st_mtime:
                rep.add("F2", f"BSP 比 {rel(p)} 旧（BSP {stamp(bsp)}，它 {stamp(p)}）：BSP 不是从现在的 VMF 编译的",
                        "检查和试玩用的是 BSP；VMF 改了没重新编译，等于没改。", "重新编译（vbsp → vvis → vrad），再跑 kit verify。",
                        extra={"file": rel(p)})
    rep.ran("F3")
    if not c.log_path or not c.log_path.exists():
        rep.add("F3", f"找不到编译日志（{c.log_path}）", "漏点、bounds out of range、vbsp 丢模型都只写在日志里，退出码照样是 0。",
                "编译时把 vbsp、vvis、vrad 的输出按顺序写进 BSP 旁边的 <地图>.log；或用 kit verify --log 指定。")
    elif c.log_path.stat().st_mtime + 900 < bsp.stat().st_mtime:  # packing (bspzip) touches the BSP after the log
        rep.add("F3", f"编译日志比 BSP 旧（日志 {stamp(c.log_path)}，BSP {stamp(bsp)}）", "日志不是这次编译的，查不到这次编译的问题。",
                "重新编译并把输出写进日志。")


# ---------------------------------------------------------------- compile

def build_mode(runs):
    """Quick or full compile, read from the log: ('full' | 'quick', [reasons it is not full]). Full vvis runs
    PortalFlow after BasePortalVis (two progress bars); vvis -fast only the first. Full vrad subdivides patches
    (more after subdivision than before); vrad -fast does not. Logs that tools append to hold older runs: only the
    last vvis and vrad runs count."""
    why = []
    vv, vr = runs.get("vvis", ""), runs.get("vrad", "")
    if not vv.strip():
        why.append("日志里没有 vvis")
    elif len(PROGRESS.findall(vv)) < 2:
        why.append("vvis 是 -fast（或没跑完）")
    if not vr.strip():
        why.append("日志里没有 vrad")
    else:
        b = re.findall(r"(\d+) patches before subdivision", vr)
        a = re.findall(r"(\d+) patches after subdivision", vr)
        if not a or not b or int(a[-1]) <= int(b[-1]):
            why.append("vrad 是 -fast（补丁没有细分，或没跑完）")
    return ("quick" if why else "full"), why


def check_compile(c, md, log, design=None):
    import vmap
    rep, b = c.rep, md.bsp
    runs = vmap.last_runs(log) if log else {"vbsp": "", "vvis": "", "vrad": ""}
    rep.ran("C1")
    m = re.search(r"Entity (\S+) \(([-\d. ]+)\) leaked", runs["vbsp"] + "\n" + runs["vvis"])
    if m:
        rep.add("C1", f"地图有漏点：实体 {m.group(1)} 在 ({m.group(2)}) 能看到地图外面", "有漏点时 vvis 不做可见性、vrad 全图照亮，帧率和光照都不对。",
                "按日志里的坐标找没封住的缝（常见：两段墙没接上、门洞外没有地面和外墙）。", where=[float(x) for x in m.group(2).split()],
                entity={"class": m.group(1)})
    elif "leaked" in runs["vbsp"].lower():
        rep.add("C1", "vbsp 日志写着 leaked", "有漏点时 vvis 不做可见性。", "看日志和 .lin 文件找缝。")
    rep.ran("C2")
    bad = sorted(set(re.findall(r"Brush (\d+): bounds out of range", runs["vbsp"])), key=int)
    if bad:
        rep.add("C2", f"vbsp 说 {len(bad)} 个笔刷 bounds out of range（Brush {', '.join(bad[:8])}）",
                "vbsp 把近乎轴向的斜面吸附成轴向却不挪距离，细长的刷子在编译时变成无界；退出码照样是 0，游戏拒绝加载（Map coordinate extents are too large）。",
                "找到这些笔刷（Hammer 里 Map → Go to Brush Number，编号是 VMF 里的顺序），去掉细刺或让它厚到不会吸附。",
                extra={"brushes": bad})
    rep.ran("C3")
    w = md.world_model()
    lo, hi = np.array(list(w.mins)), np.array(list(w.maxes))
    if (np.abs(lo) > COORD_MAX_U).any() or (np.abs(hi) > COORD_MAX_U).any():
        rep.add("C3", f"编译后的世界包围盒 {lo.round(0).tolist()} – {hi.round(0).tolist()} 超出 ±{COORD_MAX_U}",
                "引擎拒绝加载坐标范围超出 ±16384 的地图。", "通常是上面 C2 的无界笔刷；也可能是有东西放在了地图外。")
    rep.ran("C4")
    nb, ns, npl, ne = len(b.brushes), sum(len(x.sides) for x in b.brushes), len(b.planes), len(md.ents)
    goal, exception = budget_goal(c.dec("map_budget_ratio"), c.level)
    for name, n, cap in (("笔刷", nb, c.dec("brush_cap")), ("笔刷面", ns, c.dec("brushside_cap"))):
        if n > cap * goal:
            why = "已批准的例外仍被超出" if exception else "接近上限时再加东西就编译失败；G9 硬标准要求留余量。"
            rep.add("C4", f"{name} {n} 个，超过上限 {cap} 的 {goal:.0%}", why,
                    "按美术规范的预算规则改做法（凹进的画贴图、远处不建）。")
    if npl > MAX_PLANES:
        rep.add("C4", f"平面 {npl} 个，超过引擎上限 {MAX_PLANES}", "超了 vbsp 失败或地图坏掉。", "减少斜面和细碎笔刷。")
    if ne > MAX_EDICTS:
        rep.add("C4", f"BSP 里有 {ne} 个实体，超过运行时上限 {MAX_EDICTS}", "运行时还要加上刷出来的感染者，超了游戏会崩。",
                "合并灯光、去掉不需要名字的实体。", severity="WARN")
    else:
        ew = int(_dec_num(c, "entity_warn_cap", 1600))
        if ne > ew:
            rep.add("C4", f"BSP 里有 {ne} 个实体，已接近运行时上限 {MAX_EDICTS}（预警线 {ew}）",
                "运行时还要为尸潮、特感、掉落武器与粒子留足实体名额，超 1600 极易在尸潮期触发 ED_Alloc 崩溃。",
                "把无 I/O 与动画需求的静态装饰改为 prop_static，并合并冗余灯光/逻辑实体。", severity="WARN",
                extra={"entities": ne, "warn_cap": ew})
    _check_static_prop_dynamic_misuse(c, md)
    rep.ran("C5")
    for mdl in sorted(set(re.findall(r"Error loading studio model \"([^\"]+)\"", runs["vbsp"]))):
        rep.add("C5", f"vbsp 加载不了模型 {mdl}，这个静态道具被删掉了", "日志里只有一行，退出码 0；地图里少了东西。",
                "模型路径写错、没打包，或模型不能做静态道具（改用 prop_dynamic）。", entity={"class": "prop_static", "model": mdl})
    for m in re.finditer(r"Static prop (\S+) outside the map \(([-\d., ]+)\)", runs["vbsp"]):
        rep.add("C5", f"静态道具 {m.group(1)} 在地图外 ({m.group(2)})，被 vbsp 删掉", "放在地图外的东西不会出现。", "检查摆放坐标或封闭范围。",
                where=[float(x) for x in m.group(2).replace(",", " ").split()], entity={"class": "prop_static", "model": m.group(1)})
    for m in re.finditer(r"(\S+\.mdl).*(?:not a static prop|has no static prop|is not marked static)", runs["vbsp"], re.I):
        rep.add("C5", f"模型 {m.group(1)} 不能做静态道具，vbsp 删掉了它", "日志里只有一行。", "改用 prop_dynamic，或换能做静态道具的模型。",
                entity={"class": "prop_static", "model": m.group(1)})
    rep.ran("C6")
    if c.build == "full" and c.build_why:
        rep.add("C6", "说是完整编译（--build full），日志里却不是：" + "；".join(c.build_why),
                "快速档的可见性、光照是粗估，拿它当完整编译交付或发布，进游戏才发现帧率和光照不对。",
                "按完整编译重跑 vvis、vrad（都不加 -fast），输出追加进同一份日志，再跑 kit verify。")
    rep.ran("C7")
    if c.build == "full":
        q = c.quick_record()
        sha = vmf_sha(c.vmf_path)
        steps = [s for s, _ in STEP_GROUPS]
        if not q or (q.get("build") or {}).get("vmf_sha") != sha:
            rep.add("C7", "这份 VMF 没有在快速档上过 kit verify 就做了完整编译" + ("（快速档的记录是另一份 VMF 的）" if q else "（没有快速档的记录）"),
                    "完整编译要一个小时以上；快速档就能查出的摆件、路线、外观问题拖到完整编译以后才发现，每发现一批就再编一次。",
                    "同一份 VMF 先快速编译（vvis、vrad 都 -fast，带外观和摆件），跑 kit verify --build quick 到除“待完整编译”以外全过，再做完整编译。")
        elif not _quick_passed(q) or q.get("only") or steps.index(q.get("step", "G3")) < steps.index(c.step):
            rep.add("C7", f"这份 VMF 的快速档 kit verify 没有全过（到 {q.get('step')}，错 {q.get('fail')} 条" + ("，只跑了部分组" if q.get("only") else "") + "）",
                    "快速档没过就完整编译，问题要在完整编译以后再查一遍、再编一次。",
                    f"先让快速档的 kit verify 跑到 {c.step}、不加 --only，除“待完整编译”以外全过，再完整编译。")
        elif design is not None:
            # 设计写了场地账（有室外场地）时，快速档必须先到 G7 再做任何完整编译：
            # 地面、detail、overlay、天空盒、远景这些在快速档上就能查，留到编完一小时之后才知道，每改一次就多编一次。
            import scenery
            outdoor = scenery.outdoor_area(design)
            if outdoor >= float(c.dec("outdoor_site_min_m2")) and not scenery.missing_site(design) \
                    and steps.index(q.get("step", "G3")) < steps.index("G7"):
                rep.add("C7", f"室外地面 {outdoor:.0f} m²，但快速档只跑到 {q.get('step')}（要到 G7）",
                        "完整编译一小时以上；地面 detail、overlay、天空盒、远景这些在快速档就能查，留到完整档之后每改一次就多编一次。",
                        "同一份 VMF 先在快速档跑到 G7（含 scenery_visual），除“待完整编译”以外全过，再做完整编译。",
                        extra={"outdoor_area_m2": round(outdoor)})
    check_prt(c, design)
    return runs


_DYNAMIC_REF_KEYS = (
    "glow", "hint_target", "attach1", "attach2", "sourceentityname", "applyentity",
    "measuretarget", "measurereference", "targetreference", "target", "target_entity",
    *(f"template{i:02d}" for i in range(1, 17)),
)


def _check_static_prop_dynamic_misuse(c, md):
    """C4：拦截纯静态装饰错用 prop_dynamic / prop_dynamic_override 占用 2048 运行时实体。

    完整豁免：有 I/O 引用（含通配符）、被其他实体的引擎动态引用键（glow / hint_target / point_script_use_target.model /
    template01..16 等）指向、自身有输出、带 parentname 或被作为父级、有非 idle 动画、发光、初始禁用、特效渲染模式、
    挂 vscripts，以及原版 NOT_static_ok 模型（防与 C5 死锁）。
    自制打包模型若仅因 QC 漏写 $staticprop 而用 prop_dynamic_override，不予豁免。
    """
    rep, ct = c.rep, md.content
    io_targets = set()
    ref_names = set()
    for e in md.ents:
        cls_e = (e["classname"] or "").lower()
        self_tn = (e["targetname"] or "").strip().lower()
        pn = (e["parentname"] or "").strip().lower()
        if pn and pn != self_tn:
            ref_names.add(pn)
        for rk in _DYNAMIC_REF_KEYS:
            rv = (e[rk] or "").strip().lower()
            if rv and rv != self_tn and rv != "*":
                if "*" in rv or "?" in rv:
                    io_targets.add(rv)
                else:
                    ref_names.add(rv)
        if cls_e == "point_script_use_target":
            rv = (e["model"] or "").strip().lower()
            if rv and rv != self_tn and rv != "*":
                ref_names.add(rv)
        for o in e.outputs:
            tgt = (getattr(o, "target", "") or "").strip().lower()
            if tgt:
                io_targets.add(tgt)
    misuse = {}
    for e in md.ents:
        cls = (e["classname"] or "").lower()
        if cls not in ("prop_dynamic", "prop_dynamic_override"):
            continue
        m = (e["model"] or "").lower().replace("\\", "/")
        if not m.endswith(".mdl"):
            continue
        if e.outputs:
            continue
        tn = (e["targetname"] or "").strip().lower()
        if tn and (tn in ref_names or any(fnmatch.fnmatchcase(tn, pat) for pat in io_targets)):
            continue
        if (e["parentname"] or "").strip():
            continue
        anim = (e["defaultanim"] or "").strip().lower()
        if anim and anim != "idle":
            continue
        if (e["glowstate"] or "").strip() not in ("", "0"):
            continue
        if (e["startdisabled"] or "").strip() == "1":
            continue
        if (e["renderfx"] or "").strip() not in ("", "0"):
            continue
        if (e["rendermode"] or "").strip() not in ("", "0"):
            continue
        if (e["vscripts"] or "").strip():
            continue
        if (e["pressuredelay"] or "").strip():
            continue
        mi = ct.model(m)
        if not mi or "broken" in mi:
            continue
        is_custom = m in ct.pak
        static_ok = bool(mi.get("static_ok"))
        if not static_ok and not is_custom:
            continue
        rec = misuse.setdefault(m, {"count": 0, "custom_no_static": (is_custom and not static_ok),
                                    "where": vmap_vec(e["origin"]), "cls": cls})
        rec["count"] += 1
    for m, rec in sorted(misuse.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        tail = "（该自制模型 QC 缺 $staticprop，须补 $staticprop 重编并改 prop_static）" if rec["custom_no_static"] else "（该模型支持静态，可直接改 prop_static）"
        rep.add("C4", f"纯静态装饰 {m} 错用 {rec['cls']} 共 {rec['count']} 个{tail}",
                "prop_dynamic 会占用 2048 运行时实体上限（MAX_EDICTS），且不支持静态合批/光照贴图，极易拖垮帧率或导致尸潮期实体溢出。",
                "无 I/O、父子联动或动画需求的装饰统一改为 prop_static（不需碰撞设 solidity=0；自制模型在 QC 补 $staticprop）。",
                where=rec["where"], entity={"class": rec["cls"], "model": m},
                extra={"count": rec["count"], "custom_missing_staticprop": rec["custom_no_static"]})


def _quick_passed(q):
    """快速档记录过没过：不信顶层的 passed，按逐项结果重算（顶层一个布尔值谁都能改）。

    "未覆盖"不算错——它表示这一项在快速档上还判不了，C7 要的是"除待完整编译以外全过"。
    但顶层 `passed` 不再是依据：一项 FAIL、一条 FAIL finding、或者 checks 全空，都算没过。
    """
    checks = q.get("checks")
    if not isinstance(checks, list) or not checks:
        return False
    pending = set(q.get("pending_full") or [])
    seen = set()
    for ch in checks:
        seen.add(ch.get("id"))
        if ch.get("id") in pending:
            continue
        if (ch.get("fail") or 0) > 0 or ch.get("state") == "fail":
            return False
        if ch.get("state") == "pending_runtime":
            continue
    if any(f.get("severity") == "FAIL" for f in q.get("findings") or []):
        return False
    return bool(seen)


def parse_prt(prt_path: Path):
    """Parse a vbsp .prt file: return {clusters, portals, max_area, mean_area, max_deg, high_deg_clusters,
    small_portals, cells: {(cx, cy): count}, portals_list: [(center_xyz, area)]} or None."""
    text = prt_path.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines or not lines[0].startswith("PRT"):
        return None
    idx = 1
    if idx + 1 >= len(lines):
        return None
    try:
        n_clusters = int(lines[idx])
        n_portals = int(lines[idx + 1])
    except ValueError:
        return None
    idx += 2
    # PRT1 has an optional extra line of cluster counts/flags? Actually PRT1: lines[1]=numclusters, lines[2]=numportals,
    # or in PRT2? In L4D2 PRT1 lines[1]=numclusters, lines[2]=numportals, then portal lines immediately.
    deg = [0] * max(n_clusters, 0)
    areas = []
    portals_list = []
    cells = {}
    small = 0
    pt_re = re.compile(r"\(\s*([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s*\)")
    for ln in lines[idx:]:
        m_head = re.match(r"^(\d+)\s+(\d+)\s+(\d+)\s+", ln)
        if not m_head:
            continue
        c0, c1 = int(m_head.group(2)), int(m_head.group(3))
        if 0 <= c0 < len(deg):
            deg[c0] += 1
        if 0 <= c1 < len(deg):
            deg[c1] += 1
        pts = [np.array([float(x), float(y), float(z)], float) for x, y, z in pt_re.findall(ln)]
        area = 0.0
        if len(pts) >= 3:
            acc = np.zeros(3)
            for k in range(1, len(pts) - 1):
                acc += np.cross(pts[k] - pts[0], pts[k + 1] - pts[0])
            area = float(0.5 * np.linalg.norm(acc))
            ctr = np.mean(pts, axis=0)
        else:
            ctr = np.zeros(3)
        areas.append(area)
        portals_list.append((ctr, area))
        cell = (int(math.floor(ctr[0] / 256.0)), int(math.floor(ctr[1] / 256.0)))
        cells[cell] = cells.get(cell, 0) + 1
        if area < 4096.0:
            small += 1
    return {
        "clusters": n_clusters,
        "portals": max(n_portals, len(portals_list)),
        "max_area": round(max(areas) if areas else 0.0, 1),
        "mean_area": round(sum(areas) / len(areas) if areas else 0.0, 1),
        "max_deg": max(deg) if deg else 0,
        "high_deg_clusters": sum(1 for d in deg if d >= 16),
        "small_portals": small,
        "cells": {f"{cx},{cy}": cnt for (cx, cy), cnt in cells.items()},
        "portals_list": portals_list,
    }


def check_prt(c, design):
    """X2: inspect the .prt file generated by vbsp before running full vvis. Save/compare against
    work/L<nn>/prt-baseline.json and warn if portal count, max area, high-degree clusters or local
    dense/fragmented portal regions surge."""
    rep = c.rep
    prt_p = c.bsp_path.with_suffix(".prt")
    if not prt_p.exists() and c.vmf_path:
        alt = c.vmf_path.with_suffix(".prt")
        if alt.exists():
            prt_p = alt
    rep.ran("X2")
    if not prt_p.exists():
        return
    cur = parse_prt(prt_p)
    if cur is None:
        return
    od = c.out_dir or (root() / "work" / f"L{c.level:02d}")
    base_p = od / "prt-baseline.json"
    prev = None
    if base_p.exists():
        try:
            prev = rd(base_p)
        except ValueError:
            prev = None

    summary = {k: cur[k] for k in ("clusters", "portals", "max_area", "mean_area", "max_deg", "high_deg_clusters", "small_portals", "cells")}
    summary["bsp"] = rel(c.bsp_path)
    summary["time"] = time.strftime("%Y-%m-%d %H:%M:%S")

    reasons = []
    hot_cell = None
    hot_pt = None
    if prev:
        p_port = max(1, int(prev.get("portals") or 1))
        d_port = cur["portals"] - p_port
        # flag surge: >= +100 portals or (>= +30% and >= +25 portals)
        if d_port >= 100 or (cur["portals"] >= p_port * 1.3 and d_port >= 25):
            reasons.append(f"portal 数从 {p_port} 涨到 {cur['portals']}（+{d_port}）")
        p_area = max(1.0, float(prev.get("max_area") or 1.0))
        if cur["max_area"] > p_area * 1.5 and cur["max_area"] - p_area > 16384:
            reasons.append(f"最大 portal 面积从 {p_area:.0f} 涨到 {cur['max_area']:.0f}")
        p_hd = int(prev.get("high_deg_clusters") or 0)
        if cur["high_deg_clusters"] >= max(p_hd + 5, int(p_hd * 1.5) + 2):
            reasons.append(f"高连接度簇（≥16 邻接）从 {p_hd} 涨到 {cur['high_deg_clusters']}")
        prev_cells = prev.get("cells") or {}
        deltas = []
        for ck, cnt in cur["cells"].items():
            dc = cnt - int(prev_cells.get(ck, 0))
            if dc >= 15:
                deltas.append((dc, ck, cnt))
        if deltas:
            deltas.sort(reverse=True)
            dc, ck, cnt = deltas[0]
            hot_cell = ck
            reasons.append(f"局部网格 {ck} 新增 {dc} 个 world portal（现 {cnt} 个）")

    # local fragmented portal concentration even without prior baseline
    if not reasons:
        small_cells = {}
        for ctr, area in cur["portals_list"]:
            if area < 4096.0:
                ck = f"{int(math.floor(ctr[0] / 256.0))},{int(math.floor(ctr[1] / 256.0))}"
                small_cells[ck] = small_cells.get(ck, 0) + 1
        if small_cells:
            ck, cnt = max(small_cells.items(), key=lambda kv: kv[1])
            if cnt >= 40:
                hot_cell = ck
                reasons.append(f"局部网格 {ck} 聚集了 {cnt} 个碎 world portal（面积 < 4096 u²）")

    if reasons:
        if hot_cell is None:
            # locate cell with largest positive delta or highest portal density
            prev_cells = (prev or {}).get("cells") or {}
            hot_cell = max(cur["cells"], key=lambda k: (cur["cells"][k] - int(prev_cells.get(k, 0)), cur["cells"][k]), default=None)
        if hot_cell is not None:
            cx, cy = [int(v) for v in hot_cell.split(",")]
            in_cell = [ctr for ctr, _ in cur["portals_list"]
                       if int(math.floor(ctr[0] / 256.0)) == cx and int(math.floor(ctr[1] / 256.0)) == cy]
            if in_cell:
                hot_pt = np.mean(in_cell, axis=0)
        loc_key = design.locate(hot_pt) if (design and hot_pt is not None) else None
        rep.add("X2",
                f"完整 vvis 前 .prt 膨胀预警：{'；'.join(reasons)}"
                + (f"（最集中区域对应设计 {loc_key}）" if loc_key else ""),
                "world brush 切碎或漏转 func_detail 会让 portal 数和簇连接度激增，完整 vvis 可能从 1 小时暴涨到数小时甚至超时。",
                "先别跑完整 vvis：到标出坐标检查是否把台阶、柱子、细碎装饰或镂空刷子留在了 worldspawn，能合并的合并、不挡大视线的改 func_detail。",
                key=loc_key, where=hot_pt, severity="WARN",
                extra={"prt": {k: summary[k] for k in ("clusters", "portals", "max_area", "high_deg_clusters", "small_portals")},
                       "baseline": {k: prev.get(k) for k in ("clusters", "portals", "max_area", "high_deg_clusters")} if prev else None})
    elif prev is None or (cur["portals"] <= int(prev.get("portals") or 0) * 1.1 + 10):
        # save initial baseline, or refresh when stable/smaller
        wr(base_p, summary)


# ---------------------------------------------------------------- design geometry consistency (B1, B2)

def _facade_cuts(part, level, to_xy, wall_m, interior_m):
    """B1 aperture footprints paired with their floor-local height range, all in Hammer units."""
    from shapely.geometry import LineString
    from vdesign import U

    for opening in part.get("openings") or []:
        if opening.get("level") != level or opening.get("access") not in ("view", "walk"):
            continue
        segment = opening.get("segment_m")
        if segment and len(segment) >= 2:
            ends = segment[0], segment[-1]
        elif opening.get("center_m") and opening.get("dir") and opening.get("w_m", 0) > 0:
            x, y = opening["center_m"]
            dx, dy = opening["dir"]
            half = opening["w_m"] / 2.0
            ends = (x - dx * half, y - dy * half), (x + dx * half, y + dy * half)
        else:
            continue
        depth = wall_m + interior_m  # Cover the shell and its immediately adjoining wall band.
        if opening.get("type") == "balcony":
            depth = max(depth, opening.get("recess_m", 0))
            sill, top = opening.get("rail_h_m", 0), math.inf
        else:
            sill = opening.get("sill_m", 0)
            top = sill + opening.get("h_m", opening.get("height_m", 0))
        if top > sill and depth > 0:
            line = LineString([to_xy(*end) for end in ends])
            if line.length > 0:
                yield line.buffer(depth * U, cap_style=2), sill * U, top * U


def check_geometry(c, md, design):
    """B1: final map must preserve designed interior/exterior walls and door openings without deleting walls,
    carving large holes, or widening doors to pass checks.
    B2: no non-door model may be scaled (modelscale / uniformscale != 1) to fit or bypass collision."""
    import vmap
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import unary_union
    rep = c.rep
    U = 1.0 / 0.0254

    arch_solids = [
        s for s in md.solids()
        if (s.contents & vmap.C_SOLID)
        and (s.src.get("kind") == "brush"
             or (s.src.get("kind") == "brush_entity"
                 and not str(s.src.get("entity", "")).lower().startswith(
                     ("prop_", "func_door", "func_button", "func_elevator", "func_tracktrain", "func_movelinear"))))
    ]
    g_arch = vmap.Grid(arch_solids, 256)

    def has_wall_at(pt):
        lo, hi = pt - 2.0, pt + 2.0
        for s in g_arch.query(lo, hi):
            if vmap.box_hits(pt[None, :], [2.0, 2.0, 2.0], s, eps=0.05)[0]:
                return True
        return False

    if design:
        for sid, st in design.structs.items():
            d = st["data"]
            sh = d.get("shell") or {}
            shell_width = float(sh.get("wall_m") or 0)

            def wall_ring(part):
                pts = [design.s_xy(st, *e["from_m"]) for e in part.get("edges", []) if e.get("from_m")]
                if len(pts) < 3 or not sh.get("wall_m"):
                    return None
                try:
                    holes = [[design.s_xy(st, *p) for p in ring] for ring in part.get("holes_m", [])]
                    fp = Polygon(pts, holes).buffer(0)
                except ValueError:
                    return None
                wm_u = float(sh["wall_m"]) * U
                if not fp.is_valid or fp.area <= 100 or wm_u <= 2.0:
                    return None
                return fp.difference(fp.buffer(-wm_u, join_style=2))

            main_ring = wall_ring(sh)
            tier_rings = {}
            for tier in sh.get("tiers", []):
                tier_ring = wall_ring(tier)
                tier_rings.update(dict.fromkeys(tier["levels"], (tier, tier_ring)))

            for fl in d.get("floors", []):
                lv = fl["level"]
                part, shell_ring = tier_rings.get(lv, (sh, main_ring))
                z_fl, h_fl = design.s_floor(st, lv)
                z_mid = z_fl + min(48.0, h_fl * 0.45)
                interior_width = float(fl.get("interior_wall_m", 0.2))
                facade_cuts = list(_facade_cuts(part, lv, lambda u, v: design.s_xy(st, u, v), shell_width, interior_width))

                space_polys = []
                for sp in fl.get("spaces", []):
                    pts_m = sp.get("poly_m")
                    if not pts_m and sp.get("rects_m"):
                        r = sp["rects_m"][0]
                        pts_m = [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
                    if pts_m and len(pts_m) >= 3:
                        try:
                            p = Polygon([design.s_xy(st, u, v) for u, v in pts_m]).buffer(0)
                            if p.is_valid and not p.is_empty:
                                space_polys.append(p)
                        except ValueError:
                            pass
                spaces_union = unary_union(space_polys) if space_polys else Polygon()

                door_excl = []
                for dr in fl.get("doors", []):
                    seg_m = dr.get("segment_m")
                    if seg_m and len(seg_m) >= 2 and dr.get("state") in ("open", "event_open"):
                        ln = LineString([design.s_xy(st, *seg_m[0]), design.s_xy(st, *seg_m[1])])
                        door_excl.append(ln.buffer(max(interior_width * U, 12.0), cap_style=2))
                for vt in fl.get("void_through_m") or []:
                    if vt.get("poly_m") and len(vt["poly_m"]) >= 3:
                        try:
                            door_excl.append(Polygon([design.s_xy(st, u, v) for u, v in vt["poly_m"]]).buffer(2.0))
                        except ValueError:
                            pass
                excl_union = unary_union([spaces_union] + door_excl) if (space_polys or door_excl) else Polygon()

                min_wall_area = 200.0  # Square Hammer units, applied to the reconstructed wall on split floors.
                split_walls = bool(part.get("holes_m"))
                wall_pieces = []
                for idx, poly_m in enumerate(fl.get("interior_walls_m") or []):
                    if len(poly_m) < 3:
                        continue
                    try:
                        wp = Polygon([design.s_xy(st, u, v) for u, v in poly_m]).buffer(0)
                    except ValueError:
                        continue
                    if wp.is_valid and (wp.area > 0 if split_walls else wp.area >= min_wall_area):
                        wall_pieces.append((idx, wp))
                interior_walls = unary_union([wp for _, wp in wall_pieces])
                if split_walls:
                    # Keep even small triangles until the union restores each continuous wall.
                    components = getattr(interior_walls, "geoms", [interior_walls])
                    wall_pieces = list(enumerate(sorted(components, key=lambda wp: (*wp.bounds, wp.area))))
                mid_excl = unary_union([excl_union] + [cut for cut, sill, top in facade_cuts if sill <= z_mid - z_fl <= top])
                for idx_w, wp in wall_pieces:
                    check_wp = wp.difference(mid_excl)
                    core_wp = check_wp.buffer(-2.5)
                    if core_wp.is_empty and check_wp.area > 400:
                        core_wp = check_wp
                    if core_wp.is_empty or core_wp.area < min_wall_area:
                        continue
                    rep.ran("B1")
                    bx0, by0, bx1, by1 = core_wp.bounds
                    step = max(24.0, min(64.0, math.sqrt(core_wp.area / 12.0)))
                    pts = []
                    x = bx0 + step * 0.5
                    while x <= bx1 and len(pts) < 40:
                        y = by0 + step * 0.5
                        while y <= by1 and len(pts) < 40:
                            if core_wp.contains(Point(x, y)):
                                pts.append((x, y))
                            y += step
                        x += step
                    if not pts:
                        rp = core_wp.representative_point()
                        pts = [(rp.x, rp.y)]
                    missed = [pt for pt in pts if not has_wall_at(np.array([pt[0], pt[1], z_mid]))]
                    if (len(pts) >= 2 and len(missed) / len(pts) > 0.45) or (len(pts) == 1 and len(missed) == 1 and wp.area > 600):
                        mx, my = missed[0]
                        rep.add("B1",
                                f"结构体 {sid} {lv}F 的设计内墙缺失或被挖出大块空洞（{len(missed)}/{len(pts)} 个墙体采样点在最终地图里是空的）",
                                "严禁为通过检查擅自删墙或在墙内挖洞；缺少设计内墙会破坏动线、掩体与可见性分区。",
                                "按 spec.json 的 interior_walls_m 还原完整内墙；若设计冲突过不去，保持原墙并登记 gaps.json 交回设计。",
                                key=f"{sid}/wall/{lv}/w_{idx_w}", where=np.array([mx, my, z_mid]))

                design_walls = interior_walls.union(shell_ring) if shell_ring is not None else interior_walls
                if not design_walls.is_empty:
                    wall_core = design_walls.buffer(-1.5)
                    for dr in fl.get("doors", []):
                        if dr.get("state") not in ("open", "event_open") or dr.get("kind") in ("shutter",):
                            continue
                        seg_m = dr.get("segment_m")
                        if not seg_m or len(seg_m) < 2:
                            continue
                        a = np.array(design.s_xy(st, *seg_m[0]))
                        b = np.array(design.s_xy(st, *seg_m[1]))
                        t = (b - a) / (np.linalg.norm(b - a) or 1.0)
                        ctr = (a + b) / 2.0
                        w_u = float(dr.get("width_m") or 0) * U
                        h_u = float(dr.get("height_m") or 2.1) * U
                        z_sill = z_fl + float(dr.get("sill_m") or 0) * U
                        z_d = z_sill + min(48.0, h_u * 0.45)
                        doorway_excl = unary_union([excl_union] + [cut for cut, sill, top in facade_cuts if sill <= z_d - z_fl <= top])
                        for side_name, sgn in (("一侧", -1.0), ("另一侧", 1.0)):
                            side_pts = []
                            for off in (8.0, 20.0, 32.0):
                                q = ctr + t * sgn * (w_u / 2.0 + off)
                                qp = Point(float(q[0]), float(q[1]))
                                if wall_core.contains(qp) and not doorway_excl.covers(qp):
                                    side_pts.append(q)
                            if len(side_pts) >= 2:
                                rep.ran("B1")
                                if all(not has_wall_at(np.array([q[0], q[1], z_d])) for q in side_pts):
                                    q0 = side_pts[0]
                                    rep.add("B1",
                                            f"门 {sid}-{dr['id']} {side_name}的设计实心墙被挖空或门洞被撑大超出设计宽度 {w_u:.0f} u",
                                            "严禁为通过 D1/W3/W4 检查把门洞撑大或在门口往墙里挖大块空洞。",
                                            f"把门洞宽度收回到设计的 {dr.get('width_m', 0):.2f} m（{w_u:.0f} u），还原门口两侧实心墙；过不去时登记 gaps.json 交回设计。",
                                            key=f"{sid}/door/{lv}/{dr['id']}", where=np.array([q0[0], q0[1], z_d]))
                                    break

    reported_b2 = set()
    for e in md.ents:
        mdl = e["model"] or ""
        if not mdl.lower().endswith(".mdl"):
            continue
        cls = e["classname"].lower()
        if cls.startswith("prop_door"):
            continue
        for sk in ("modelscale", "uniformscale"):
            val = e[sk]
            if not val:
                continue
            try:
                sc = float(val)
            except ValueError:
                continue
            if abs(sc - 1.0) > 0.02:
                rep.ran("B2")
                p = vmap_vec(e["origin"])
                sig = (cls, mdl.lower(), tuple(round(float(x), 1) for x in p))
                reported_b2.add(sig)
                rep.add("B2",
                        f"实体 {cls}（{mdl}）使用了缩放 {sk}={sc:g}（只允许 1.0）",
                        "严禁用 modelscale 缩小模型来绕过碰撞或塞进狭小空间，也不得通过缩放改变设计物件尺寸。",
                        "去掉缩放（设回 1.0）或换用合适尺寸的模型；若设计空间确实放不下，保留原几何并登记 gaps.json 交回设计。",
                        key=design.locate(p) if design else None, where=p, entity=ent_ref(e), extra={sk: sc})
    for i, p in enumerate(md.bsp.props):
        sc = p.scaling
        vals = (float(sc),) if isinstance(sc, (int, float)) else (float(sc.x), float(sc.y), float(sc.z))
        if any(abs(v - 1.0) > 0.02 for v in vals):
            rep.ran("B2")
            org = np.array([p.origin.x, p.origin.y, p.origin.z])
            sig = ("prop_static", p.model.lower(), tuple(round(float(x), 1) for x in org))
            reported_b2.add(sig)
            rep.add("B2",
                    f"静态道具 {p.model} 使用了缩放 {vals}（只允许 1.0）",
                    "严禁用缩放模型来绕过碰撞或塞进狭小空间。",
                    "取消缩放；确实放不下时登记 gaps.json 交回设计。",
                    key=design.locate(org) if design else None, where=org, entity={"class": "prop_static", "model": p.model, "index": i})
    if c.vmf_path and c.vmf_path.exists():
        for vp in [c.vmf_path] + instance_files(c.vmf_path):
            if not vp.exists():
                continue
            try:
                from vmap import read_vmf_entities
                v = read_vmf_entities(vp, md.entity_encoding, "VMF:" + rel(vp))
            except Exception:
                continue
            for e in v.entities:
                cls = (e["classname"] or "").lower()
                mdl = (e["model"] or "")
                if cls.startswith("prop_door") or not mdl.lower().endswith(".mdl"):
                    continue
                for sk in ("modelscale", "uniformscale"):
                    val = e[sk]
                    if not val:
                        continue
                    try:
                        sc = float(val)
                    except ValueError:
                        continue
                    if abs(sc - 1.0) > 0.02:
                        org = vmap_vec(e["origin"])
                        sig = (cls, mdl.lower(), tuple(round(float(x), 1) for x in org))
                        if sig in reported_b2:
                            continue
                        rep.ran("B2")
                        reported_b2.add(sig)
                        rep.add("B2",
                                f"VMF 里的 {cls}（{mdl}）写了缩放 {sk}={sc:g}（只允许 1.0）",
                                "严禁用 modelscale 缩放模型来塞进空间或绕过碰撞。",
                                "去掉 VMF 里的缩放键值（设回 1.0）。",
                                key=design.locate(org) if design else None, where=org, entity={"class": cls, "model": mdl})
    rep.ran("B1")
    rep.ran("B2")


# ---------------------------------------------------------------- resources, text, models

class Terrain:
    """Height queries against actual BSP solids and displacement triangles in Hammer units."""

    def __init__(self, md, *, displacements_only=False):
        import vmap

        brushes = [s for s in md.solids() if s.src.get("kind") == "brush" and _is_visible_brush(s)] if not displacements_only else []
        self.brushes = vmap.Grid(brushes, 256)
        self.meshes = md.displacements()
        self.mesh_grid = vmap.Grid([vmap.Solid(vmap.axial(m["lo"], m["hi"]), m["lo"], m["hi"], 0, m["src"])
                                    for m in self.meshes], 256)

    def heights(self, x, y, low, high):
        import vmap

        lo, hi = np.array([x, y, low]), np.array([x, y, high])
        values = [vmap.top_at(s, x, y) for s in self.brushes.query(lo, hi)]
        for entry in self.mesh_grid.query(lo, hi):
            mesh = self.meshes[entry.idx]
            triangles = vmap.near_tris(mesh["verts"], mesh["tris"], lo, hi)
            values.extend(vmap.axis_hits(mesh["verts"], triangles, lo[None, :], 2)[0])
        return [z for z in values if z is not None and low <= z <= high]


def check_ground(c, md, design):
    from shapely import union_all
    from shapely.geometry import LineString
    import groundz
    from vdesign import U

    rep = c.rep
    zones = [(aid, area["data"], zone) for aid, area in design.areas.items()
             for zone in area["data"].get("ground", []) if groundz.sloped(zone)]
    if not zones:
        rep.inapplicable("B3", "设计没有声明坡面分区")
        return
    terrain = Terrain(md)
    tolerance, limit = float(c.dec("ground_slope_tol_m")), float(c.dec("max_route_slope_pct"))
    # read step_max only when this level has stairs, so ramp-only levels keep the same inputs
    step_max = float(c.dec("step_max")) if any(groundz.is_steps(z) for *_, z in zones) else None
    for aid, data, zone in zones:
        key = f"{aid}/ground/-/{zone['id']}"
        rep.object_checked("B3", key)
        try:
            groundz.surface(zone)
        except ValueError as exc:
            rep.add("B3", f"{key} 的坡面声明无效", str(exc), "先用 kit detail area 修正设计坡面。", key=key)
            continue
        region = union_all([groundz.polygon(part) for part in zone["polys"]])

        def sample(xy):
            expected = groundz.z(zone, *xy)
            p = design.area_pt(*xy, z_m=expected)
            values = terrain.heights(*p[:2], -COORD_MAX_U, COORD_MAX_U)
            actual = min(values, key=lambda z: abs(z - p[2])) / U if values else None
            return expected, actual, p

        worst = (0, None, None, None)
        for xy in groundz.grid(region):
            expected, actual, p = sample(xy)
            gap = abs(actual - expected) if actual is not None else math.inf
            if gap > worst[0]:
                worst = gap, expected, actual, p
        gap, expected, actual, p = worst
        if gap > tolerance:
            detail = f"高差 {gap:.3f} m，容差 {tolerance} m" if actual is not None else "采样点下无可解析刷面或位移面"
            rep.add("B3", f"{key} 的最终坡面与设计不符（{detail}）", "地面高度影响落位和走位。",
                    "让最终地图的承载坡面符合地面标高查询。", key=key, where=p,
                    extra={"expected_m": expected, "actual_m": actual})
        points = (data.get("route") or {}).get("main") or []
        if len(points) < 2:
            continue
        measured = [(xy, sample(xy)) for line in groundz.lines(region.intersection(LineString(points)))
                    for xy in groundz.line_samples(line)]
        kind, peak, where = route_peak(zone, measured, U, limit, step_max)
        if kind == "riser_u":
            if peak > step_max + 0.5:
                rep.add("B3", f"{key} 的主路线实测踏步高 {peak:.1f} 单位超过 step_max {step_max:g} 单位",
                        "台阶按踏步高判，不按坡道纵坡判。", "把踏步降到 step_max 以内，或把这一段改成坡道并检查纵坡。",
                        key=key, where=where, extra={"riser_u": peak})
        elif peak > limit:
            rep.add("B3", f"{key} 的主路线实测纵坡 {peak:.2f}% 超过 {limit}%", "过陡坡面影响通行。",
                    "检查此段坡面和路线。", key=key, where=where, extra={"route_slope_pct": peak})


def route_peak(zone, measured, units_per_m, limit, step_max):
    """Highest step along a route: riser in Hammer units for a stairs zone, slope percent otherwise.

    Stairs are judged by tread height (step_max), ramps by max_route_slope_pct; the two are different
    surfaces and using one limit for both forces stairs to be built as ramps."""
    from groundz import is_steps
    stairs = is_steps(zone)
    peak, where = 0.0, None
    for (xy0, (_, z0, _)), (xy1, (_, z1, p)) in zip(measured, measured[1:]):
        if z0 is None or z1 is None:
            continue
        if stairs:
            value = abs(z1 - z0) * units_per_m
        else:
            distance = math.dist(xy0, xy1)
            if distance <= 1e-8:
                continue
            value = 100 * abs(z1 - z0) / distance
        if value > peak:
            peak, where = value, p
    return ("riser_u" if stairs else "slope_pct"), peak, where


def check_resources(c, md, design):
    rep, ct = c.rep, md.content
    seen = {}
    for p in md.bsp.props:
        seen.setdefault(p.model.lower(), ("prop_static", None))
    for e in md.ents:
        m = e["model"]
        if m and m.lower().endswith(".mdl"):
            seen.setdefault(m.lower(), (e["classname"], e))
    if c.vmf_path and c.vmf_path.exists():  # models vbsp dropped are only in the VMF
        for vp in [c.vmf_path] + instance_files(c.vmf_path):
            if vp.exists():
                from vmap import entity_text
                for m in re.findall(r'"model"\s+"([^"*]+\.mdl)"', vp.read_text(encoding="utf-8", errors="surrogateescape"), re.I):
                    m = entity_text(m, md.entity_encoding, "VMF:" + rel(vp), "model")
                    seen.setdefault(m.lower().replace("\\", "/"), ("prop_static", None))
    rep.ran("R1", len(seen))
    for m, (cls, e) in sorted(seen.items()):
        w = ct.where(m)
        if w is None:
            rep.add("R1", f"模型 {m} 找不到（不在 BSP 打包里，也不在游戏里）", "游戏里会显示成错误模型，静态道具会被 vbsp 删掉。", "把模型打包进 BSP，或改用存在的模型。",
                    entity=ent_ref(e) or {"class": cls, "model": m}, where=vmap_vec(e["origin"]) if e else None)
        elif w == "empty":
            rep.add("R1", f"打包的模型 {m} 是 0 字节", "空文件等于没有。", "重新打包。", entity={"class": cls, "model": m})
    mats = {}
    for t in md.bsp.textures:
        mats.setdefault(t.lower(), "笔刷面")
    for o in md.bsp.overlays:
        mats.setdefault(o.texture.mat.lower(), "覆盖")
    for e in md.ents:
        if e["classname"] == "infodecal" and e["texture"]:
            mats.setdefault(e["texture"].lower(), "infodecal")
    for m in seen:
        mi = ct.model(m) if ct.where(m) not in (None, "empty") else None
        if mi and "materials" in mi:
            for t in mi["materials"]:
                mats.setdefault(t[len("materials/"):-4] if t.startswith("materials/") and t.endswith(".vmt") else t, "模型 " + m)
    rep.ran("R1", len(mats))
    for t, where in sorted(mats.items()):
        if t.startswith(("tools/", "maps/", "__")):
            continue
        path = t if t.startswith("materials/") else f"materials/{t}"
        path = path if path.endswith(".vmt") else path + ".vmt"
        w = ct.where(path)
        if w is None:
            rep.add("R1", f"材质 {path} 找不到（用在{where}）", "游戏里显示成紫黑格。", "打包材质和贴图，或改用存在的材质。", entity={"material": path})
        elif w == "empty":
            rep.add("R1", f"打包的材质 {path} 是 0 字节（用在{where}）", "空文件等于没有。", "重新打包。", entity={"material": path})
    for name, info in ct.pak.items():
        if info.file_size == 0:
            rep.add("R1", f"BSP 打包里的 {name} 是 0 字节", "空文件等于没有，引擎会报错或显示错误。", "重新生成这个文件再打包。", entity={"file": name})
    vtfs = [n for n in ct.pak if n.endswith(".vtf")]
    rep.ran("R2", len(vtfs))
    _check_vtf_and_pack_budget(c, md, seen, mats, vtfs)


_VTF_UNCOMPRESSED_FMTS = {
    0: "RGBA8888", 1: "ABGR8888", 2: "RGB888", 3: "BGR888",
    12: "BGRA8888", 16: "BGRX8888", 21: "RGBA16161616",
}
_VTF_BPP = {
    0: 4.0, 1: 4.0, 2: 3.0, 3: 3.0, 4: 2.0, 5: 1.0, 6: 2.0, 7: 1.0, 8: 1.0,
    9: 3.0, 10: 3.0, 11: 4.0, 12: 4.0, 13: 0.5, 14: 1.0, 15: 1.0, 16: 4.0,
    17: 2.0, 18: 2.0, 19: 2.0, 20: 0.5, 21: 8.0, 24: 8.0, 25: 8.0,
}
_VMT_TEX_KEYS = {
    "$basetexture", "$basetexture2", "$bumpmap", "$bumpmap2", "$normalmap",
    "$detail", "$envmapmask", "$blendmodulatetexture", "$lightwarptexture",
    "$selfillummask", "$phongexponenttexture", "$dudvmap", "$flowmap",
    "$hdrbasetexture", "$hdrcompressedtexture", "$ambientoccltexture", "$iris",
}


def _parse_vtf_header(data: bytes):
    """Parse key fields from VTF 7.x header (needs first 64 bytes)."""
    if len(data) < 20 or data[:4] != b"VTF\0":
        return None
    v1, v2 = int.from_bytes(data[4:8], "little"), int.from_bytes(data[8:12], "little")
    w, h = int.from_bytes(data[16:18], "little"), int.from_bytes(data[18:20], "little")
    flags = int.from_bytes(data[20:24], "little") if len(data) >= 24 else 0
    hi_fmt = int.from_bytes(data[52:56], "little", signed=True) if len(data) >= 56 else -1
    mips = data[56] if len(data) >= 57 else 1
    return {"v1": v1, "v2": v2, "w": w, "h": h, "flags": flags, "hi_fmt": hi_fmt, "mips": mips}


def _norm_mat_path(p: str) -> str:
    q = p.strip().strip('"').lower().replace("\\", "/").lstrip("/")
    if not q.startswith("materials/"):
        q = "materials/" + q
    return q if q.endswith(".vmt") else q + ".vmt"


def _norm_vtf_path(p: str) -> str:
    q = p.strip().strip('"').lower().replace("\\", "/").lstrip("/")
    if not q.startswith("materials/"):
        q = "materials/" + q
    return q if q.endswith(".vtf") else q + ".vtf"


def _referenced_pack_assets(c, md, seen_models, seen_mats):
    """BFS closure of all .mdl / .vmt / .vtf assets actually referenced by this BSP."""
    ct = md.content
    queue = []
    visited = set()

    def enqueue(p: str):
        q = p.lower().replace("\\", "/").lstrip("/")
        if q and q not in visited:
            visited.add(q)
            queue.append(q)

    for m in seen_models:
        enqueue(m)
    for t in seen_mats:
        if not t.startswith(("tools/", "__")):
            enqueue(_norm_mat_path(t))
    for e in md.ents:
        cls = (e["classname"] or "").lower()
        if cls in SUPPLY_FGD_MODELS and cls not in ("weapon_spawn", "weapon_melee_spawn") and not (e["model"] or "").lower().endswith(".mdl"):
            enqueue(SUPPLY_FGD_MODELS[cls])
        if cls == "worldspawn":
            sky = (e["skyname"] or "").strip()
            if sky:
                for side in ("up", "dn", "lf", "rt", "ft", "bk"):
                    enqueue(f"materials/skybox/{sky}{side}.vmt")
                    enqueue(f"materials/skybox/{sky}{side}_hdr.vmt")
                    enqueue(f"materials/skybox/{sky}{side}.vtf")
                    enqueue(f"materials/skybox/{sky}{side}_hdr.vtf")
            det = (e["detailmaterial"] or "").strip()
            if det:
                enqueue(_norm_mat_path(det))
        for k, v in e.items():
            if not v:
                continue
            kl = k.lower()
            vl = str(v).strip().replace("\\", "/")
            if kl == "vscripts":
                for s in vl.split():
                    s = s.lower().removesuffix(".nut") + ".nut"
                    enqueue(s if s.startswith("scripts/vscripts/") else "scripts/vscripts/" + s)
            elif kl in ("texture", "material", "overlaymaterial") and not vl.startswith("*"):
                enqueue(_norm_mat_path(vl))
            elif cls in ("env_sprite", "env_glow", "env_spritetrail") and kl == "model" and not vl.startswith("*"):
                enqueue(_norm_mat_path(vl))
            elif re.search(r"\.(mdl|vmt|vtf|nut)$", vl, re.I):
                if vl.lower().endswith(".vmt"):
                    enqueue(_norm_mat_path(vl))
                elif vl.lower().endswith(".vtf"):
                    enqueue(_norm_vtf_path(vl))
                elif vl.lower().endswith(".nut"):
                    enqueue(vl if vl.lower().startswith("scripts/vscripts/") else "scripts/vscripts/" + vl)
                else:
                    enqueue(vl)
        for o in e.outputs:
            if (getattr(o, "input", "") or "").lower() == "runscriptfile" and getattr(o, "params", ""):
                s = o.params.strip().lower().removesuffix(".nut") + ".nut"
                enqueue(s if s.startswith("scripts/vscripts/") else "scripts/vscripts/" + s)

    while queue:
        path = queue.pop()
        data = ct.read(path)
        if path.endswith(".mdl"):
            mi = ct.model(path)
            if mi and "broken" not in mi:
                for ext in (".vvd", ".dx90.vtx", ".phy", ".ani"):
                    enqueue(path[:-4] + ext)
                for t in mi.get("materials") or []:
                    enqueue(_norm_mat_path(t))
                skins = mi.get("material_skins") or []
                folders = mi.get("material_folders") or [""]
                for skin in skins:
                    for tex in skin:
                        t_clean = str(tex).strip().lower().replace("\\", "/").lstrip("/")
                        if not t_clean:
                            continue
                        for folder in folders:
                            f_clean = str(folder).strip().lower().replace("\\", "/").strip("/")
                            cand = _norm_mat_path(f"{f_clean}/{t_clean}" if f_clean else t_clean)
                            if cand in ct.pak or ct.where(cand) is not None:
                                enqueue(cand)
                        enqueue(_norm_mat_path(t_clean))
            if data:
                try:
                    from srctools.filesys import VirtualFileSystem
                    from srctools.mdl import Model
                    fs = VirtualFileSystem({path: data})
                    mdl_obj = Model(fs, fs[path])
                    for inc in mdl_obj.included_models:
                        if getattr(inc, "filename", ""):
                            enqueue(inc.filename)
                except Exception:
                    pass
        elif path.endswith(".vmt") and data:
            txt = data.decode("utf-8", errors="ignore")
            parsed_kv = False
            try:
                from srctools import Keyvalues
                kv = Keyvalues.parse(txt, path, allow_escapes=False)
                for node in kv.iter_tree():
                    if node.has_children():
                        continue
                    kl = node.name.lower()
                    val = node.value.strip()
                    if not val:
                        continue
                    if kl in _VMT_TEX_KEYS or (kl == "$envmap" and val.lower() != "env_cubemap"):
                        enqueue(_norm_vtf_path(val))
                    elif kl in ("include", "$fallbackmaterial", "$bottommaterial", "$crackmaterial"):
                        enqueue(_norm_mat_path(val))
                parsed_kv = True
            except Exception:
                pass
            if not parsed_kv:
                for m_kv in re.finditer(r'"?(\$[a-z0-9_]+|include)"?\s+"?([^"\s{}]+)"?', txt, re.I):
                    kl, val = m_kv.group(1).lower(), m_kv.group(2)
                    if kl in _VMT_TEX_KEYS or (kl == "$envmap" and val.lower() != "env_cubemap"):
                        enqueue(_norm_vtf_path(val))
                    elif kl in ("include", "$fallbackmaterial", "$bottommaterial", "$crackmaterial"):
                        enqueue(_norm_mat_path(val))
        elif path.endswith(".nut") and data:
            txt = data.decode("utf-8", errors="ignore")
            for fn_name, arg in re.findall(r'\b(IncludeScript|DoIncludeScript|PrecacheModel)\s*\(\s*"([^"\n]+)"', txt):
                if fn_name == "PrecacheModel":
                    enqueue(arg)
                else:
                    s = arg.lower().removesuffix(".nut") + ".nut"
                    enqueue(s if s.startswith("scripts/vscripts/") else "scripts/vscripts/" + s)
    return visited


def _check_vtf_and_pack_budget(c, md, seen_models, seen_mats, vtfs):
    """R2 扩展：VTF 尺寸/压缩/Mipmap + 单关自制资源 Packfile/VRAM 双预算 + 未引用孤儿资产硬拦。"""
    rep, ct = c.rep, md.content
    size_max = int(_dec_num(c, "vtf_size_max", 1024))
    trim_max = min(int(_dec_num(c, "vtf_trim_size_max", 2048)), 2048)
    trim_pats = [str(p).lower() for p in _dec_list(c, "vtf_trim_patterns", ["*trim*", "*atlas*", "*facade*", "*sheet*", "materials/skybox/*"])]
    text_pats = [str(p).lower() for p in _dec_list(c, "text_materials", [])]
    vram_bytes = 0.0
    custom_vtf_count = 0
    for n in vtfs:
        data = ct.zip.read(ct.pak[n])[:64]
        hdr = _parse_vtf_header(data)
        if hdr is None:
            rep.add("R2", f"{n} 不是 VTF 文件", "引擎读不了。", "重新转换贴图。", entity={"file": n})
            continue
        v1, v2, w, h, flags, hi_fmt, mips = hdr["v1"], hdr["v2"], hdr["w"], hdr["h"], hdr["flags"], hdr["hi_fmt"], hdr["mips"]
        if (v1, v2) != (7, 4) or w <= 0 or h <= 0 or (w & (w - 1)) or (h & (h - 1)):
            rep.add("R2", f"{n} 是 VTF {v1}.{v2}、{w}×{h}", "L4D2 用 7.4；不是 2 的幂的贴图在一些显卡和画质设置下显示错。",
                    "用 VTF 7.4 重新转换，尺寸调到 2 的幂。", entity={"file": n})
            continue
        nl = n.lower()
        is_map_internal = nl.startswith("maps/") or nl.startswith("materials/maps/")
        is_sky_or_ui = nl.startswith(("materials/skybox/", "materials/vgui/", "materials/console/"))
        if not is_map_internal:
            custom_vtf_count += 1
            bpp = _VTF_BPP.get(hi_fmt, 1.0)
            vram_bytes += float(w) * float(h) * bpp * (4.0 / 3.0 if mips > 1 else 1.0)
            max_dim = max(w, h)
            is_trim = any(fnmatch.fnmatch(nl, pat) for pat in trim_pats)
            cap = trim_max if is_trim else size_max
            if max_dim >= 4096 or max_dim > cap:
                rep.add("R2", f"{n} 尺寸 {w}×{h} 超过上限 {cap}（严禁 ≥4096）",
                        "32 位 Source 1 进程显存与地址空间极度紧张，超大贴图会直接触发换关或运行时 OOM 崩溃。",
                        f"将贴图缩放至 ≤{cap}（Trim Sheet/大立面最高 2048，普通贴图 ≤{size_max}）。",
                        entity={"file": n}, extra={"width": w, "height": h, "cap": cap})
            mat_rel = nl[len("materials/"):-4] if nl.startswith("materials/") and nl.endswith(".vtf") else nl
            is_small_text = (max_dim <= 256) and (is_sky_or_ui or any(fnmatch.fnmatch(mat_rel, pat) or fnmatch.fnmatch(nl, pat) for pat in text_pats))
            if hi_fmt in _VTF_UNCOMPRESSED_FMTS and not is_small_text:
                rep.add("R2", f"{n}（{w}×{h}）使用了未压缩格式 {_VTF_UNCOMPRESSED_FMTS[hi_fmt]}",
                        "未压缩大图显存占用是 DXT1 的 6–8 倍，极易撑爆 32 位引擎内存。",
                        "改用 DXT1（无透明）或 DXT5（带透明通道）重新编码 VTF。",
                        entity={"file": n}, extra={"format": _VTF_UNCOMPRESSED_FMTS[hi_fmt], "width": w, "height": h})
            if max_dim > 64 and not is_sky_or_ui:
                no_mip = bool(flags & 0x0100)
                if mips <= 1 or no_mip:
                    rep.add("R2", f"{n}（{w}×{h}）缺少 Mipmap（mipmapCount={mips}, NOMIP={no_mip}）",
                            "大于 64px 的场景/模型贴图缺少 Mipmap 会在远处剧烈闪烁摩尔纹并拉高显存带宽开销。",
                            "转换 VTF 时开启 Mipmap 生成并取消 NOMIP 标志。",
                            entity={"file": n}, extra={"mips": mips, "nomip": no_mip})
    custom_pack_bytes = sum(
        info.file_size for name, info in ct.pak.items()
        if not name.startswith(("maps/", "materials/maps/")) and not name.endswith(".nav")
    )
    pack_mb = custom_pack_bytes / (1024.0 * 1024.0)
    vram_mb = vram_bytes / (1024.0 * 1024.0)
    if custom_pack_bytes > 0:
        rep.ran("R2")
        rep.notes.append(f"R2 自制资源体量：BSP 内嵌自定义资源 {pack_mb:.1f} MB，自制 VTF {custom_vtf_count} 张（估算显存 {vram_mb:.1f} MB）")
        pack_max = _dec_num(c, "bsp_custom_pack_max_mb", 250.0)
        pack_warn = _dec_num(c, "bsp_custom_pack_warn_mb", 180.0)
        if pack_mb > pack_max:
            rep.add("R2", f"单关 BSP 内嵌自定义资源 {pack_mb:.1f} MB，超过硬上限 {pack_max:.0f} MB",
                    "32 位 L4D2 换关时自定义资源驻留地址空间，超限极易 OOM 闪退。",
                    "按本关闭包裁剪未用资源、复用共享 Trim Sheet 并压缩超大 VTF。",
                    extra={"pack_mb": round(pack_mb, 2), "cap_mb": pack_max})
        elif pack_mb > pack_warn:
            rep.add("R2", f"单关 BSP 内嵌自定义资源 {pack_mb:.1f} MB，超过预警线 {pack_warn:.0f} MB（硬上限 {pack_max:.0f} MB）",
                    "已逼近 32 位引擎安全体量，建议尽早复用共享材质与裁剪冗余资产。",
                    "检查是否有未复用大贴图或未裁剪资源。", severity="WARN",
                    extra={"pack_mb": round(pack_mb, 2), "warn_mb": pack_warn, "cap_mb": pack_max})
        vram_max = _dec_num(c, "vtf_vram_max_mb", 220.0)
        vram_warn = _dec_num(c, "vtf_vram_warn_mb", 150.0)
        if vram_mb > vram_max:
            rep.add("R2", f"单关去重自制 VTF 估算显存 {vram_mb:.1f} MB，超过硬上限 {vram_max:.0f} MB",
                    "自制贴图显存总占用过高会导致 32 位进程 OOM 或严重掉帧。",
                    "合入共享 Trim Sheet、下调非主角材质分辨率并确保使用 DXT1/DXT5。",
                    extra={"vram_mb": round(vram_mb, 2), "cap_mb": vram_max})
        elif vram_mb > vram_warn:
            rep.add("R2", f"单关去重自制 VTF 估算显存 {vram_mb:.1f} MB，超过预警线 {vram_warn:.0f} MB（硬上限 {vram_max:.0f} MB）",
                    "贴图显存占用偏高，建议收敛独立小贴图到共享图集。",
                    "优先合并重复纹理并控制法线/高光贴图尺寸。", severity="WARN",
                    extra={"vram_mb": round(vram_mb, 2), "warn_mb": vram_warn, "cap_mb": vram_max})
    checkable_pak = [
        name for name in ct.pak
        if name.endswith((".mdl", ".vtf"))
        and not name.startswith(("maps/", "materials/maps/", "materials/vgui/", "materials/console/", "materials/correction/", "materials/engine/"))
    ]
    if checkable_pak:
        referenced = _referenced_pack_assets(c, md, seen_models, seen_mats)
        orphan_mdl = sorted(n for n in checkable_pak if n.endswith(".mdl") and n not in referenced)
        orphan_vtf = sorted(n for n in checkable_pak if n.endswith(".vtf") and n not in referenced)
        if orphan_mdl or orphan_vtf:
            waste_bytes = sum(ct.pak[n].file_size for n in orphan_mdl + orphan_vtf)
            for m in orphan_mdl:
                for ext in (".vvd", ".dx90.vtx", ".phy", ".ani"):
                    q = m[:-4] + ext
                    if q in ct.pak:
                        waste_bytes += ct.pak[q].file_size
            waste_mb = waste_bytes / (1024.0 * 1024.0)
            samples = (orphan_mdl[:8] + orphan_vtf[:8])[:15]
            rep.add("R2", f"BSP 打包了本关未引用的孤儿资源（{len(orphan_mdl)} 个 .mdl、{len(orphan_vtf)} 张 .vtf，浪费 {waste_mb:.1f} MB）",
                    "把整仓未用资源盲目塞进单关 BSP 会白白膨胀体积并挤爆 32 位引擎内存。",
                    "改用按本关实际引用闭包裁剪的打包脚本，只打包本关用到的模型、材质与贴图。",
                    extra={"orphan_mdl_count": len(orphan_mdl), "orphan_vtf_count": len(orphan_vtf),
                           "waste_mb": round(waste_mb, 2), "samples": samples})


def check_ident(c):
    from checkcontract import file_hash

    rep = c.rep
    import ident as ident_mod
    summary = ident_mod.load_summary(c.level)
    if summary and summary.get("entries"):
        check_ident_table(c, summary)
        return
    work = root() / "work" / f"L{c.level:02d}"
    design_path, done_path = (work / name for name in ("ident.json", "ident.done.json"))
    c.rule_input_paths = getattr(c, "rule_input_paths", set()) | {design_path, done_path}
    if not (design_path.exists() or done_path.exists()):
        rep.inapplicable("R3", "本关未建立识别要素台账")
        return

    def report(key, message):
        rep.add("R3", message, "必须的识别要素需逐条对应当前交付地图证据。",
                "按 G2、G5 的识别要素台账口径补齐。", key=key)

    def read_rows(path):
        try:
            rows = rd(path)
        except FileNotFoundError:
            if path == design_path:
                report(None, "缺 ident.json")
            return {}
        except (OSError, ValueError):
            rows = None
        if not isinstance(rows, list):
            report(None, f"{path.name} 须为 JSON 数组")
            return {}
        entries = {}
        for row in rows:
            key = row.get("id") if isinstance(row, dict) else None
            if not text(key) or key in entries:
                report(key if isinstance(key, str) else None, f"{path.name} 存在缺失或重复的 id")
                continue
            entries[key] = row
        return entries

    def text(value):
        return isinstance(value, str) and bool(value.strip())

    expected, delivered = read_rows(design_path), read_rows(done_path)
    must, complete, dropped = 0, 0, []
    map_hash = file_hash(c.bsp_path)
    for key, row in expected.items():
        if type(row.get("must")) is not bool or not all(text(row.get(k)) for k in ("what", "where", "src")):
            report(key, f"{key} 的 what、where、src 或 must 无效")
            continue
        required = row["must"]
        must += required
        item = delivered.get(key)
        done = item.get("done") if item else None
        if item is None:
            report(key, f"{key} 缺识别要素完成条目")
            continue
        rep.object_checked("R3", key)
        if done == "dropped":
            reason, approval = item.get("reason"), item.get("approval")
            dropped.append({"id": key, "reason": reason, "approval": approval})
            if not (text(reason) and text(approval)):
                report(key, f"{key} dropped 缺理由或用户同意记录")
        elif type(done) is not bool:
            report(key, f"{key} 的 done 必须为 true、false 或 dropped")
        if not required:
            continue
        if done is not True:
            report(key, f"{key} 为必做识别要素，done 必须为 true")
            continue
        evidence = item.get("evidence")
        if not (isinstance(evidence, dict) and evidence.get("kind") in ("closeup", "measurement")
                and text(evidence.get("path")) and evidence.get("bsp_sha256") == map_hash):
            report(key, f"{key} 缺当前 BSP 的近景或几何复算证据")
            continue
        path = (root() / evidence["path"]).resolve()
        if not path.is_relative_to(root()) or not path.is_file() or not path.stat().st_size:
            report(key, f"{key} 的证据文件不存在、为空或不在项目内")
            continue
        c.rule_input_paths.add(path)
        complete += 1
    for key in delivered.keys() - expected.keys():
        report(key, f"{key} 在 ident.json 中没有对应条目")
    if not expected and not delivered and not any(f["check"] == "R3" for f in rep.findings):
        rep.inapplicable("R3", "识别要素台账为空")
    c.ident = {"must": must, "complete": complete, "dropped": dropped}


def check_ident_table(c, summary):
    """R3 compares every item on the current picture and reports missing evidence separately from differences."""
    import ident as ident_mod
    from checkcontract import file_hash
    rep = c.rep
    work = root() / "work" / f"L{c.level:02d}"
    review_p, done_p = work / "ident-review.json", work / "ident.done.json"
    c.rule_input_paths = getattr(c, "rule_input_paths", set()) | {
        level_dir(c.level) / "ident.json", review_p, done_p, work / "ident-review-evidence.json",
        root() / "sources" / "index.json",
    }
    # R3 和 R4 用同一个“画面”指纹：快速档和完整编译几何、可见材质不变时是同一张画面，不用重拍。
    import vmap
    map_hash = vmap.visual_sha(c.md)["visual_sha"] if getattr(c, "md", None) is not None else file_hash(c.bsp_path)
    reviews = ident_mod._reviews(c.level)
    evidence = ident_mod.review_evidence(c.level)
    done_rows = rd(done_p) if done_p.exists() else []
    done = {r.get("id"): r for r in done_rows if isinstance(r, dict)}
    step_now = str(getattr(c, "step", "G9") or "G9").upper()
    bsp_mtime = c.bsp_p.stat().st_mtime if getattr(c, "bsp_p", None) is not None and c.bsp_p.exists() else 0.0
    must, complete, dropped, deferred_to_g9, stopped = 0, 0, [], [], []
    different, incomparable, all_incomparable, reused, r3_round2 = [], [], [], [], []
    active_entries = []
    statuses = {}
    for e in summary["entries"]:
        key, compare = e["key"], e.get("compare") or []
        must += 1
        rep.object_checked("R3", key)
        row = done.get(key) or {}
        if row.get("done") == "dropped":
            if not (ident_mod.text(row.get("reason")) and ident_mod.text(row.get("approval"))):
                rep.add("R3", f"{key} 放弃缺理由或负责人同意记录", "要素表上的东西不能省，只能经负责人同意放弃。",
                        "在 ident.done.json 写 reason 和 approval（负责人原话）。", key=key)
                statuses[key] = {"review_status": "pending", "review_incomparable": []}
            else:
                ok_ap, why_ap = ident_mod.approval_in_review_log(key, "dropped", row["approval"])
                if not ok_ap:
                    rep.add("R3", f"{key} 放弃未通过 REVIEW-LOG 核验：{why_ap}",
                            "放弃记录必须有 design/REVIEW-LOG.md 中的负责人拍板留痕。",
                            "将负责人明确批准写入 design/REVIEW-LOG.md 并写明该要素 key。", key=key)
                    statuses[key] = {"review_status": "pending", "review_incomparable": []}
                else:
                    dropped.append({"id": key, "reason": row["reason"], "approval": row["approval"]})
                    statuses[key] = {"review_status": "dropped", "review_incomparable": []}
            continue
        rounds = ident_mod.failed_rounds(reviews, key, compare, entry=e)
        if row.get("done") == "deferred_to_g9":
            if not (ident_mod.text(row.get("reason")) and ident_mod.text(row.get("approval"))):
                rep.add("R3", f"{key} 带入 G9 终验缺理由或负责人明确同意原话",
                        "三轮熔断项绝不能自动放行，必须经负责人逐条明确拍板。",
                        "在 ident.done.json 写 reason 和 approval（负责人原话）。", key=key)
                statuses[key] = {"review_status": "pending", "review_incomparable": []}
            else:
                ok_ap, why_ap = ident_mod.approval_in_review_log(key, "deferred_to_g9", row["approval"])
                if len(rounds) < 3:
                    rep.add("R3", f"{key} 仅失败 {len(rounds)} 轮，未满 3 轮熔断禁止登记 deferred_to_g9",
                            "未实改满 3 版不同画面前必须继续按步骤修闭，不能提前推给 G9。",
                            "继续整改重渲并跑匿名比对，满 3 轮仍不过再交负责人裁决。", key=key)
                    statuses[key] = {"review_status": "pending", "review_incomparable": []}
                elif not ok_ap:
                    rep.add("R3", f"{key} 带入 G9 终验未通过 REVIEW-LOG 核验：{why_ap}",
                            "三轮熔断项带入 G9 必须有 design/REVIEW-LOG.md 的负责人明确拍板留痕。",
                            "将负责人明确批准写入 design/REVIEW-LOG.md 并列出该要素 key。", key=key)
                    statuses[key] = {"review_status": "pending", "review_incomparable": []}
                else:
                    d_item = {"id": key, "what": e.get("what"), "reason": row["reason"], "approval": row["approval"]}
                    deferred_to_g9.append(d_item)
                    statuses[key] = {"review_status": "deferred_to_g9", "review_incomparable": []}
                    if step_now == "G9":
                        rep.uncovered("R3", key, f"已获批带入 G9 终验，待负责人最终拍板（补修或改为 dropped）：{row['reason']}")
            continue
        active_entries.append(e)
        current = [r for r in reviews if r.get("id") == key and (r.get("visual_sha") or r.get("bsp_sha256")) == map_hash]
        first_pose_row = next((r for r in reviews if r.get("id") == key and r.get("pose") is not None), None)
        if first_pose_row is not None:
            cur_pose_obj = (current[-1].get("pose") if current else None) or row.get("pose")
            cur_reframe = (current[-1].get("reframe_reason") if current else None) or row.get("reframe_reason")
            if cur_pose_obj is not None and not ident_mod._pose_equal(first_pose_row.get("pose"), cur_pose_obj) and not ident_mod.text(cur_reframe):
                rep.add("R3", f"{key} 相对首轮改了眼高机位（pose）但未写 reframe_reason",
                        "暗改机位会躲开差异部位导致比对失真。",
                        "保持首轮 pose，或写清 reframe_reason 说明客观遮挡/对齐原因。", key=key)
        if not current:
            # Reuse a previous PASSED review ONLY if a freshly rendered picture for the current BSP exists on disk,
            # compare/refs/pose are unchanged, and the rendered picture is byte-identical or substantially unchanged.
            key_hist = [r for r in reviews if r.get("id") == key]
            prev_last = key_hist[-1] if key_hist else None
            reused_ok = False
            if prev_last is not None:
                prev_assess = ident_mod.assess_review(prev_last, e, evidence)
                same_compare = set(prev_last.get("compare") or compare) == set(compare)
                prev_refs = prev_last.get("refs")
                same_refs = (prev_refs is None) or (set(prev_refs) == set(e.get("refs") or []))
                same_pose = ident_mod._pose_equal(prev_last.get("pose"), row.get("pose"))
                cur_img_p, _ = ident_mod._pick_render_image(row)
                if cur_img_p is None:
                    cur_img_p, _ = ident_mod._pick_render_image(prev_last)
                fresh_img = cur_img_p is not None and (
                    row.get("image_visual_sha") == map_hash or (bsp_mtime > 0 and cur_img_p.stat().st_mtime >= bsp_mtime)
                )
                if prev_assess.status == "complete" and not prev_assess.errors and same_compare and same_refs and same_pose and fresh_img:
                    same_img, _ = ident_mod._same_as_prev_image(row if ident_mod._pick_render_image(row)[0] else {**row, "image": str(cur_img_p)}, prev_last)
                    if same_img:
                        reused_ok = True
                        complete += 1
                        reused.append(key)
                        statuses[key] = {"review_status": "complete", "review_incomparable": []}
                        c.rule_input_paths.add(cur_img_p)
            if reused_ok:
                continue
            extra_hint = ""
            if prev_last is not None and ident_mod.review_failed(prev_last, compare):
                same_fail, why_same = ident_mod._same_as_prev_image(row, prev_last)
                if same_fail:
                    extra_hint = f"（检测到当前重渲图与上轮失败画面无实质变化：{why_same}，请先真改画面再送审，禁止空转）"
            statuses[key] = {"review_status": "pending", "review_incomparable": []}
            rep.add("R3", f"{key}（{e.get('what', '')}）没有当前画面的眼高比对记录",
                    "要素表每条要和实景照片并排比过，比的是这张地图。",
                    "按 G9 拍这一条的眼高画面和照片并排，交看不到设计的子 agent 按 compare 逐项答，写进 ident-review.json"
                    "（写 visual_sha 与 image_sha256，旧记录只写 bsp_sha256 的不算当前画面）。" + extra_hint, key=key)
            continue
        last = current[-1]
        assessment = ident_mod.assess_review(last, e, evidence)
        statuses[key] = {"review_status": assessment.status, "review_incomparable": list(assessment.incomparable)}
        for error in assessment.errors:
            rep.add("R3", f"{key} 比对不合规：{error}", "不可比需要当轮全部参照的逐项独立审阅及缺证说明。",
                    "按 G9 第 8 条补证据或对可判内容重新作答。", key=key)
        if assessment.incomparable:
            item = {"id": key, "what": e.get("what"), "items": assessment.incomparable}
            incomparable.append(item)
            if len(assessment.incomparable) == len(compare):
                all_incomparable.append(item)
            rep.uncovered("R3", key, "不可比，待负责人处置：" + "、".join(assessment.incomparable))
        if assessment.differences:
            diff = "；".join(f"{k}：{v}" for k, v in assessment.differences.items())
            item = {"id": key, "what": e.get("what"), "diff": diff, "failed_rounds": len(rounds)}
            different.append(item)
            if len(rounds) >= 3:
                stopped.append(item)
                rep.add("R3", f"{key}（{e.get('what', '')}）比对 {len(rounds)} 轮仍不一样，已停止重试：{diff}",
                        "同一条改了 3 版不同画面仍不像，触发熔断硬停（绝不自动放行）。",
                        "交负责人逐条裁决：① 继续返工；② 同意放弃（ident.done.json 写 done: \"dropped\" + reason + approval）；"
                        "③ 批准带入 G9 终验（写 done: \"deferred_to_g9\" + reason + approval，G5–G7 放行并在 G9 强制单列终验）。", key=key)
            else:
                round2_tip = ""
                if len(rounds) == 2:
                    r3_round2.append(key)
                    round2_tip = (
                        " 【第2轮失败提醒】已连续 2 轮不同画面未过（下轮将触发 3 轮熔断）：先派 agents.main 看当前渲染图与参照照开像素级整改单再攒批修改，"
                        "诊断子 agent 须与下轮匿名比对严格隔离、整改单严禁写入 handed/。"
                    )
                rep.add("R3", f"{key}（{e.get('what', '')}）和照片不一样：{diff}", "要素表上的东西做得不像，就认不出这是哪儿。",
                        "换做法再生成；kit ident 会要求这次的 made_with 和上次不同并写 changed。" + round2_tip, key=key)
        elif assessment.status == "complete":
            complete += 1
    copy_dup = ident_mod.detect_copy_pasted_reviews(active_entries, reviews, map_hash)
    if copy_dup is not None:
        parts = []
        sample_ids = []
        if copy_dup["result_hit"]:
            parts.append(f"result 评语 {len(copy_dup['result_dup_ids'])}/{copy_dup['changed_count']}（{copy_dup['result_ratio']:.0%}）")
            sample_ids.extend(copy_dup["result_dup_ids"])
        if copy_dup["note_hit"]:
            parts.append(f"defect_note 缺陷说明 {len(copy_dup['note_dup_ids'])}/{copy_dup['changed_count']}（{copy_dup['note_ratio']:.0%}）")
            sample_ids.extend(copy_dup["note_dup_ids"])
        uniq_samples = list(dict.fromkeys(sample_ids))
        rep.add(
            "R3",
            f"检测到当轮图像已变化但评语疑似跨轮照抄（{'；'.join(parts)}）：{'、'.join(uniq_samples[:6])}{'…' if len(uniq_samples) > 6 else ''}",
            "当前渲染图指纹相对紧邻上一轮已变化，但半数以上评语或缺陷说明逐字完全一致，违背独立看新图盲审要求。",
            "请重新派严格隔离的独立子 agent（fork_turns=none，禁止传入上轮评语或整改单）逐条重看当前新图并重审写入 ident-review.json。",
            key=uniq_samples[0],
        )
    if reused:
        rep.notes.append(f"R3 复用 {len(reused)} 条上轮已通过且当前 BSP 重渲图无实质变化的要素（免重审）：{'、'.join(reused[:6])}{'…' if len(reused) > 6 else ''}")
    if r3_round2:
        rep.notes.append(
            f"R3 第 2 轮失败提醒（{len(r3_round2)} 项，下轮将触发 3 轮熔断）：先派 agents.main 看图开像素级整改单（与下轮盲审隔离、严禁写入 handed/）："
            f"{'、'.join(r3_round2[:8])}{'…' if len(r3_round2) > 8 else ''}"
        )
    if deferred_to_g9 and step_now != "G9":
        rep.notes.append(f"R3（{step_now}）：{len(deferred_to_g9)} 条经负责人批准暂带入 G9 终验（G9 强制单列）：{'、'.join(x['id'] for x in deferred_to_g9[:6])}")
    pending = [key for key, status in statuses.items() if status["review_status"] == "pending"]
    c.ident = {"must": must, "complete": complete, "different": different, "incomparable": incomparable,
               "dropped": dropped, "deferred_to_g9": deferred_to_g9, "stopped": stopped,
               "all_incomparable": all_incomparable, "pending": pending, "reused": reused,
               "counts": {"complete": complete, "different": len(different), "incomparable": len(incomparable),
                          "dropped": len(dropped)},
               "source": "design"}
    c.ident_ledger = done_p, done_rows, statuses, map_hash


def check_text(c, md, design):
    rep = c.rep
    pats = [p.lower() for p in c.dec("text_materials")]

    def is_text(m):
        m = m.lower()
        return any(fnmatch.fnmatch(m, p) for p in pats)
    n = 0
    seen_t2 = set()
    for f, pts, nout, ti in md.faces():
        if not is_text(ti.mat):
            continue
        s = np.array([ti.s_off.x, ti.s_off.y, ti.s_off.z])
        t = np.array([ti.t_off.x, ti.t_off.y, ti.t_off.z])
        w, h = ti.tex_size
        u = (pts @ s + ti.s_shift) / max(w, 1)
        v = (pts @ t + ti.t_shift) / max(h, 1)
        du, dv = u.max() - u.min(), v.max() - v.min()
        if du < 0.5 or dv < 0.5:  # only the face that shows the text, not its edges
            continue
        n += 1
        ctr = pts.mean(0)
        key = design.locate(ctr) if design else None
        if np.cross(s, t) @ nout > 0:
            rep.add("T1", f"{ti.mat} 在这个面上是镜像的（朝外法线 {nout.round(2).tolist()}，u×v 和它同向）",
                    "从正面看文字左右反了；负缩放、朝向算反、用了指向刷子里面的法线都会这样。",
                    "把这个面的 u 轴取反（或缩放取负），让 u×v 和朝外法线反向。", key=key, where=ctr, entity={"material": ti.mat},
                    extra={"normal_out": nout.round(3).tolist()})
        if (du > 1.05 or dv > 1.05 or du < 0.95 or dv < 0.95) and ti.mat not in seen_t2:
            seen_t2.add(ti.mat)
            rep.add("T2", f"{ti.mat} 在这个面上显示了 {du:.2f}×{dv:.2f} 张贴图（应该正好一张）",
                    "多于一张文字会重复，少于一张文字被截断；牌子大小和贴图对不上。",
                    "按牌子的宽高把贴图缩放到正好铺满一张，偏移对齐到牌子边。", key=key, where=ctr, entity={"material": ti.mat})
    rep.ran("T1", n)
    rep.ran("T2", n)
    for o in md.bsp.overlays:
        if not is_text(o.texture.mat):
            continue
        rep.ran("T1")
        cr = (o.basis_u.cross(o.basis_v)).dot(o.normal)
        su = 1 if o.u_max - o.u_min > 0 else -1
        sv = 1 if o.v_max - o.v_min > 0 else -1
        p = np.array([o.origin.x, o.origin.y, o.origin.z])
        if cr * su * sv > 0:  # every overlay in the original maps has u x v . n of the opposite sign to du * dv
            rep.add("T1", f"贴图覆盖 {o.texture.mat} 是镜像的", "从正面看文字左右反了。", "把 overlay 的 U 起止对调（或 basis 反向）。",
                    key=design.locate(p) if design else None, where=p, entity={"class": "info_overlay", "material": o.texture.mat, "id": o.id})
    props = [(np.array([p.origin.x, p.origin.y, p.origin.z]), p.model) for p in md.bsp.props]
    for e in md.ents:
        if e["classname"] != "infodecal" or not is_text(e["texture"]):
            continue
        rep.ran("T2")
        p = vmap_vec(e["origin"])
        mat = e["texture"].lower()
        key = design.locate(p) if design else None
        near = [m for o, m in props if np.linalg.norm(o - p) < 64 and model_contains(md, m, o, p)]
        if near:
            rep.add("T2", f"文字贴花 {mat} 打在模型 {near[0]} 上：infodecal 贴不到静态模型，会投到后面的墙上",
                    "牌子是模型时，贴花落到墙上，比牌子大的部分露在外面。", "文字做进模型的贴图，或改用贴在笔刷面上的 info_overlay。",
                    key=key, where=p, entity=ent_ref(e))
            continue
        size = decal_size(md, mat)
        face = face_under(md, p)
        if size and face is not None and (size[0] > face[0] + 1 or size[1] > face[1] + 1):
            rep.add("T2", f"文字贴花 {mat} 大小 {size[0]:.0f}×{size[1]:.0f}，比它所在的面（约 {face[0]:.0f}×{face[1]:.0f}）大",
                    "贴花大小只由贴图像素和 $decalscale 决定，不看它要贴的牌子多大，超出的部分贴到旁边。",
                    "改 $decalscale 让贴花小于承载面，或改用 info_overlay 并按牌子定大小。", key=key, where=p, entity=ent_ref(e))
    _check_model_text_uv(c, md, design, is_text)


def _model_slot_material_paths(mi: dict, ct) -> dict[int, tuple[str, str | None]]:
    """Map material slot index -> (short_name, resolved 'materials/...vmt' or None)."""
    skins = mi.get("material_skins") or []
    folders = mi.get("material_folders") or [""]
    out = {}
    if not skins:
        return out
    for idx, tex in enumerate(skins[0]):
        t_clean = str(tex).strip().lower().replace("\\", "/").lstrip("/")
        if not t_clean:
            continue
        found = None
        for folder in folders:
            f_clean = str(folder).strip().lower().replace("\\", "/").strip("/")
            cand = _norm_mat_path(f"{f_clean}/{t_clean}" if f_clean else t_clean)
            if cand in ct.pak or ct.where(cand) is not None:
                found = cand
                break
        if found is None:
            cand = _norm_mat_path(t_clean)
            if cand in ct.pak or ct.where(cand) is not None:
                found = cand
        out[idx] = (t_clean, found)
    return out


def _load_model_declared_text_mats() -> dict[str, set[str]]:
    """Optional per-model text_materials declarations from work/models.json."""
    out = {}
    try:
        p = root() / "work" / "models.json"
        if p.is_file():
            rows = rd(p)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("path") and isinstance(row.get("text_materials"), list):
                        mp = str(row["path"]).lower().replace("\\", "/")
                        out[mp] = {str(x).lower().replace("\\", "/") for x in row["text_materials"] if x}
    except Exception:
        pass
    return out


def _check_model_text_uv(c, md, design, is_text):
    """T1/T2 扩展：自制打包模型文字面 UV 镜像（逐面按自身朝外法线判定，不盲剔背片）与重复平铺 (>1.05)。

    故意不设 <0.95 裁切下限，以完全兼容共享 Trim Sheet / Texture Atlas。
    """
    rep, ct = c.rep, md.content
    seen = {}
    for p in md.bsp.props:
        seen.setdefault(p.model.lower().replace("\\", "/"), np.array([p.origin.x, p.origin.y, p.origin.z]))
    for e in md.ents:
        m = (e["model"] or "").lower().replace("\\", "/")
        if m.endswith(".mdl"):
            seen.setdefault(m, vmap_vec(e["origin"]))
    declared = _load_model_declared_text_mats()
    for m, where in sorted(seen.items()):
        if m not in ct.pak:
            continue
        mi = ct.model(m)
        if not mi or not mi.get("mesh") or mi.get("mesh_uvs") is None or mi.get("mesh_material_slots") is None:
            continue
        V, T = mi["mesh"]
        UV = mi["mesh_uvs"]
        S = mi["mesh_material_slots"]
        if not len(T) or len(S) != len(T):
            continue
        slot_map = _model_slot_material_paths(mi, ct)
        decl_set = declared.get(m, set())
        A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
        area = 0.5 * np.linalg.norm(np.cross(C - A, B - A), axis=1)
        for sl, (short_name, vmt_path) in sorted(slot_map.items()):
            mat_rel = (vmt_path[len("materials/"):-4] if vmt_path and vmt_path.startswith("materials/") and vmt_path.endswith(".vmt") else short_name)
            matched = is_text(mat_rel) or is_text(short_name) or any(
                fnmatch.fnmatch(mat_rel, pat) or fnmatch.fnmatch(short_name, pat) for pat in decl_set
            )
            if not matched:
                continue
            idx = np.where((S == sl) & (area > 1.0))[0]
            if not len(idx):
                continue
            rep.ran("T1")
            rep.ran("T2")
            u0, u1, u2 = UV[T[idx, 0]], UV[T[idx, 1]], UV[T[idx, 2]]
            du1, du2 = u1 - u0, u2 - u0
            uv_det = du1[:, 0] * du2[:, 1] - du1[:, 1] * du2[:, 0]
            mirror_tris = int((uv_det < -1e-7).sum())
            if mirror_tris > 0:
                rep.add("T1", f"自制模型 {m} 文字材质槽 {mat_rel} 有 {mirror_tris}/{len(idx)} 个三角面 UV 镜像（文字左右反了）",
                        "模型文字面 UV 绕向反向会导致从正面（或双面牌背面）看到反字。",
                        "在 Blender 中修正该文字面 UV 展开方向（双面牌背面请独立正排 UV 或改贴无字背板材质）。",
                        where=where, entity={"model": m, "material": mat_rel},
                        extra={"mirrored_tris": mirror_tris, "total_tris": int(len(idx))})
            v_adj = {}
            for ti in idx.tolist():
                for vi in T[ti]:
                    v_adj.setdefault(int(vi), []).append(ti)
            visited = set()
            max_du, max_dv = 0.0, 0.0
            for ti in idx.tolist():
                if ti in visited:
                    continue
                comp, stk = [], [ti]
                visited.add(ti)
                while stk:
                    cur = stk.pop()
                    comp.append(cur)
                    for vi in T[cur]:
                        for nb in v_adj.get(int(vi), ()):
                            if nb not in visited:
                                visited.add(nb)
                                stk.append(nb)
                pts_uv = UV[T[comp]].reshape(-1, 2)
                du = float(pts_uv[:, 0].max() - pts_uv[:, 0].min())
                dv = float(pts_uv[:, 1].max() - pts_uv[:, 1].min())
                if du > max_du:
                    max_du = du
                if dv > max_dv:
                    max_dv = dv
            if max_du > 1.05 or max_dv > 1.05:
                rep.add("T2", f"自制模型 {m} 文字材质槽 {mat_rel} 单个 UV 岛跨度达 {max_du:.2f}×{max_dv:.2f}（上限 1.05，文字重复平铺）",
                        "文字面 UV 跨度大于 1 会导致标牌文字在模型表面重复平铺。",
                        "将该文字面的 UV 归一化到单张贴图（或 Trim Sheet 中对应子块）内，确保跨度 ≤ 1.0。",
                        where=where, entity={"model": m, "material": mat_rel},
                        extra={"uv_span_u": round(max_du, 3), "uv_span_v": round(max_dv, 3)})


def decal_size(md, mat):
    data = md.content.read(f"materials/{mat}.vmt")
    if not data:
        return None
    txt = data.decode("utf-8", "ignore")
    sc = re.search(r'\$decalscale"?\s+"?([\d.]+)', txt, re.I)
    bt = re.search(r'\$basetexture"?\s+"?([^"\s]+)', txt, re.I)
    if not bt:
        return None
    v = md.content.read(f"materials/{bt.group(1).lower()}.vtf")
    if not v or len(v) < 20:
        return None
    w, h = int.from_bytes(v[16:18], "little"), int.from_bytes(v[18:20], "little")
    k = float(sc.group(1)) if sc else 1.0
    return w * k, h * k


def model_contains(md, m, o, p):
    mi = md.content.model(m)
    if not mi or "hull_lo" not in mi:
        return False
    r = max(np.abs(mi["hull_lo"]).max(), np.abs(mi["hull_hi"]).max())
    return np.linalg.norm(p - o) <= r + 2


def face_under(md, p):
    """(width, height) of the smallest brush face the point sits on (within 2 units)."""
    best = None
    for f, pts, nout, ti in md.faces():
        if abs((p - pts[0]) @ nout) > 2:
            continue
        lo, hi = pts.min(0), pts.max(0)
        if ((p < lo - 2) | (p > hi + 2)).any():
            continue
        up = np.array([0, 0, 1.0]) if abs(nout[2]) < 0.9 else np.array([0, 1.0, 0])
        r = np.cross(up, nout)
        r /= np.linalg.norm(r) or 1
        u2 = np.cross(nout, r)
        a, b = pts @ r, pts @ u2
        q = np.array([p @ r, p @ u2])
        if not (a.min() - 1 <= q[0] <= a.max() + 1 and b.min() - 1 <= q[1] <= b.max() + 1):
            continue
        dims = (a.max() - a.min(), b.max() - b.min())
        if best is None or dims[0] * dims[1] < best[0] * best[1]:
            best = dims
    return best


def route_points(design):
    if design is None:
        return np.zeros((0, 3))
    pts = [w[2] for w in design.waypoints() if w[3] == "route"]
    return np.array(pts) if pts else np.zeros((0, 3))


def check_models(c, md, design):
    rep, ct = c.rep, md.content
    tiers = c.dec("model_tris_tiers")
    maxes = sorted(v.get("max") for v in tiers.values() if isinstance(v, dict) and isinstance(v.get("max"), (int, float))) if isinstance(tiers, dict) else []
    route = route_points(design)
    seen = {}
    for p in md.bsp.props:
        seen.setdefault(p.model.lower(), []).append(np.array([p.origin.x, p.origin.y, p.origin.z]))
    for e in md.ents:
        m = e["model"].lower()
        if m.endswith(".mdl"):
            seen.setdefault(m, []).append(vmap_vec(e["origin"]))
    rep.ran("M1", len([m for m in seen if m in ct.pak]))
    if not any(m in ct.pak for m in seen):
        rep.inapplicable("M1", "完整 BSP 实体/static prop 与内嵌资源母表没有适用自制档位的内嵌模型")
    if len(maxes) >= 2:
        for m, pts in sorted(seen.items()):
            if m not in ct.pak:
                continue
            mi = ct.model(m)
            if not mi or mi.get("tris") is None:
                rep.uncovered("M1", m, "自制模型三角拓扑无法解析")
                continue
            near = min((float(np.min(np.linalg.norm(route[:, :2] - p[:2], axis=1))) for p in pts), default=1e9) if len(route) else 0
            cap = maxes[-1] if near <= 25 / 0.0254 else maxes[0]
            if mi["tris"] > cap:
                rep.add("M1", f"模型 {m} 有 {mi['tris']} 个三角面，超过所在档位上限 {cap}（离路线最近 {near * 0.0254:.0f} m）",
                        "超档的模型拖帧率；远处的模型看不清细节。", "降面或做 LOD；远处的换简化版。", entity={"model": m}, where=pts[0])
    hull_max = int(_dec_num(c, "phy_hulls_max", 24))
    hull_large_max = int(_dec_num(c, "phy_hulls_large_max", 40))
    phy_tris_max = int(_dec_num(c, "phy_tris_max", 600))
    phy_tris_large_max = int(_dec_num(c, "phy_tris_large_max", 1000))
    unique_families = {}
    for m, pts in sorted(seen.items()):
        if m not in ct.pak:
            continue
        mi = ct.model(m)
        if not mi or "broken" in mi:
            continue
        pstats = mi.get("phy_stats")
        if isinstance(pstats, dict):
            lo, hi = mi.get("hull_lo"), mi.get("hull_hi")
            bbox_max = float(np.max(hi - lo)) if lo is not None and hi is not None else 0.0
            is_large = bbox_max > 128.0
            h_cap = hull_large_max if is_large else hull_max
            t_cap = phy_tris_large_max if is_large else phy_tris_max
            hc = int(pstats.get("hull_count") or 0)
            pt = int(pstats.get("total_phy_tris") or 0)
            if hc > h_cap or pt > t_cap:
                rep.add("M1", f"自制模型 {m} 碰撞体过复杂（{hc} 个凸包 / {pt} 碰撞三角，上限 {h_cap} 凸包 / {t_cap} 三角）",
                        "VPhysics 对多凸包模型做碰撞检测的 CPU 开销呈非线性增长，易引发尸潮/物理交互卡顿。",
                        "简化碰撞体为少量大盒凸包，高处纯装饰立面构件直接改用 solid 0（由底层简洁笔刷承接碰撞）。",
                        entity={"model": m}, where=pts[0],
                        extra={"hull_count": hc, "total_phy_tris": pt, "hull_cap": h_cap, "tris_cap": t_cap, "is_large": is_large})
        if len(pts) == 1:
            stem = Path(m).stem.lower()
            fam = re.sub(r"(?:_[0-9a-f]{4,}|_\d+)$", "", stem)
            if fam and fam != stem:
                parent = str(Path(m).parent).replace("\\", "/")
                unique_families.setdefault(f"{parent}/{fam}_*", []).append(m)
    fam_warn = int(_dec_num(c, "unique_model_family_warn", 20))
    for fam, items in sorted(unique_families.items()):
        if len(items) >= fam_warn:
            rep.add("M1", f"同类非复用唯一自制模型 {fam} 多达 {len(items)} 种（各仅用 1 次，预警线 {fam_warn}）",
                    "把每段栏杆/构件按边长烤成唯一模型会失去 prop_static 实例化复用优势并迅速膨胀内存与编译时间。",
                    "收敛为 3–5 种标准模数长度的模块化原型重复实例化拼装。",
                    severity="WARN", extra={"family": fam, "count": len(items), "samples": items[:10]})
    _check_custom_model_mesh_quality(c, md, seen)
    lim = c.dec("texture_stretch_max")
    worst, mat_counts, mat_pts, n = {}, {}, {}, 0
    for f in md.bsp.faces:
        ti = f.texinfo
        if ti is None or ti.mat.lower().startswith(("tools/", "maps/")):
            continue
        s, t = ti.s_off, ti.t_off
        ls, lt = math.sqrt(s.x ** 2 + s.y ** 2 + s.z ** 2), math.sqrt(t.x ** 2 + t.y ** 2 + t.z ** 2)
        if ls < 1e-9 or lt < 1e-9:
            continue
        n += 1
        w, h = ti.tex_size
        # texels per unit along u and v, against the texture's own aspect: a w x h image is meant to show w:h
        st = max(ls, lt) / min(ls, lt) - 1
        if st > lim:
            mat_counts[ti.mat] = mat_counts.get(ti.mat, 0) + 1
            if len(mat_pts.setdefault(ti.mat, [])) < 16 and f.edges:
                mat_pts[ti.mat].append([round(float(f.edges[0].a.x), 1), round(float(f.edges[0].a.y), 1), round(float(f.edges[0].a.z), 1)])
            if st > worst.get(ti.mat, (0,))[0]:
                worst[ti.mat] = (st, f)
    rep.ran("M2", n)
    for mat, (st, f) in sorted(worst.items(), key=lambda x: -x[1][0]):
        p = np.array([f.edges[0].a.x, f.edges[0].a.y, f.edges[0].a.z])
        rep.add("M2", f"材质 {mat} 在这里横竖缩放差 {st:.0%}（上限 {lim:.0%}，共 {mat_counts[mat]} 个超标面）", "贴图被拉长或压扁，砖缝、文字变形。",
                "把这个面的贴图缩放改成横竖一致。", key=design.locate(p) if design else None, where=p,
                entity={"material": mat}, extra={"faces": mat_counts[mat], "max_stretch": round(st, 3), "sample_points": mat_pts.get(mat, [])})


def _vmt_flags(ct, vmt_path: str | None) -> tuple[bool, bool]:
    """Return (has_bumpmap, is_alpha_transparent) for a VMT path."""
    if not vmt_path:
        return False, False
    data = ct.read(vmt_path)
    if not data:
        return False, False
    txt = data.decode("utf-8", errors="ignore").lower()
    has_bump = bool(re.search(r'"?\$(?:bumpmap|normalmap)"?\s+"?[^"\s{}]+', txt))
    is_alpha = bool(re.search(r'"?\$(?:alphatest|translucent)"?\s+"?1"?', txt))
    return has_bump, is_alpha


def _min_point_to_tris_dist(pts: np.ndarray, tri_a: np.ndarray, tri_b: np.ndarray, tri_c: np.ndarray) -> float:
    """Exact minimum Euclidean distance between points (P, 3) and triangles (tri_a, tri_b, tri_c) each (M, 3)."""
    if not len(pts) or not len(tri_a):
        return float("inf")
    ab = tri_b - tri_a  # (M, 3)
    ac = tri_c - tri_a  # (M, 3)
    best_d2 = float("inf")
    # Process in small chunks of points to keep peak memory tiny
    chunk = 64
    for s in range(0, len(pts), chunk):
        P = pts[s:s + chunk][:, None, :]  # (K, 1, 3)
        ap = P - tri_a[None, :, :]        # (K, M, 3)
        d1 = np.einsum("ij,kij->ki", ab, ap)
        d2 = np.einsum("ij,kij->ki", ac, ap)
        # Region A: vertex a
        bp = P - tri_b[None, :, :]
        d3 = np.einsum("ij,kij->ki", ab, bp)
        d4 = np.einsum("ij,kij->ki", ac, bp)
        cp = P - tri_c[None, :, :]
        d5 = np.einsum("ij,kij->ki", ab, cp)
        d6 = np.einsum("ij,kij->ki", ac, cp)

        vc = d1 * d4 - d3 * d2
        vb = d5 * d2 - d1 * d6
        va = d3 * d6 - d5 * d4

        # Compute closest point per Voronoi region using masks
        closest = np.empty_like(ap)
        # Inside face region (default)
        denom = va + vb + vc
        safe_denom = np.where(np.abs(denom) > 1e-12, denom, 1.0)
        v_f = vb / safe_denom
        w_f = vc / safe_denom
        closest[:] = tri_a[None, :, :] + ab[None, :, :] * v_f[:, :, None] + ac[None, :, :] * w_f[:, :, None]

        # Edge BC
        m_bc = (va <= 0.0) & ((d4 - d3) >= 0.0) & ((d5 - d6) >= 0.0)
        if np.any(m_bc):
            w_bc = (d4 - d3) / np.where(np.abs((d4 - d3) + (d5 - d6)) > 1e-12, (d4 - d3) + (d5 - d6), 1.0)
            bc_pt = tri_b[None, :, :] + (tri_c - tri_b)[None, :, :] * np.clip(w_bc, 0.0, 1.0)[:, :, None]
            closest[m_bc] = bc_pt[m_bc]
        # Edge AC
        m_ac = (vb <= 0.0) & (d2 >= 0.0) & (d6 <= 0.0)
        if np.any(m_ac):
            w_ac = d2 / np.where(np.abs(d2 - d6) > 1e-12, d2 - d6, 1.0)
            ac_pt = tri_a[None, :, :] + ac[None, :, :] * np.clip(w_ac, 0.0, 1.0)[:, :, None]
            closest[m_ac] = ac_pt[m_ac]
        # Edge AB
        m_ab = (vc <= 0.0) & (d1 >= 0.0) & (d3 <= 0.0)
        if np.any(m_ab):
            v_ab = d1 / np.where(np.abs(d1 - d3) > 1e-12, d1 - d3, 1.0)
            ab_pt = tri_a[None, :, :] + ab[None, :, :] * np.clip(v_ab, 0.0, 1.0)[:, :, None]
            closest[m_ab] = ab_pt[m_ab]
        # Vertex C
        m_c = (d6 >= 0.0) & (d5 <= d6)
        if np.any(m_c):
            closest[m_c] = np.broadcast_to(tri_c[None, :, :], closest.shape)[m_c]
        # Vertex B
        m_b = (d3 >= 0.0) & (d4 <= d3)
        if np.any(m_b):
            closest[m_b] = np.broadcast_to(tri_b[None, :, :], closest.shape)[m_b]
        # Vertex A
        m_a = (d1 <= 0.0) & (d2 <= 0.0)
        if np.any(m_a):
            closest[m_a] = np.broadcast_to(tri_a[None, :, :], closest.shape)[m_a]

        diff = P - closest
        d2_min = float(np.min(np.einsum("kij,kij->ki", diff, diff)))
        if d2_min < best_d2:
            best_d2 = d2_min
            if best_d2 <= 1e-8:
                return 0.0
    return math.sqrt(best_d2) if best_d2 < float("inf") else float("inf")


def _segments_hit_tris(seg_p0: np.ndarray, seg_p1: np.ndarray,
                       tri_a: np.ndarray, tri_b: np.ndarray, tri_c: np.ndarray) -> bool:
    """Möller–Trumbore check whether any segment (seg_p0 -> seg_p1) intersects any triangle."""
    if not len(seg_p0) or not len(tri_a):
        return False
    e1 = tri_b - tri_a  # (M, 3)
    e2 = tri_c - tri_a  # (M, 3)
    dirs = seg_p1 - seg_p0
    for s in range(0, len(seg_p0), 64):
        o = seg_p0[s:s + 64][:, None, :]  # (K, 1, 3)
        d = dirs[s:s + 64][:, None, :]    # (K, 1, 3)
        h = np.cross(d, e2[None, :, :])
        a = np.einsum("kij,ij->ki", h, e1)
        valid = np.abs(a) > 1e-9
        f = np.where(valid, 1.0 / np.where(valid, a, 1.0), 0.0)
        sv = o - tri_a[None, :, :]
        u = f * np.einsum("kij,kij->ki", sv, h)
        q = np.cross(sv, e1[None, :, :])
        v = f * np.einsum("kij,kij->ki", d, q)
        t = f * np.einsum("ij,kij->ki", e2, q)
        hit = valid & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1.0 + 1e-6) & (t >= -1e-6) & (t <= 1.0 + 1e-6)
        if np.any(hit):
            return True
    return False


def _exact_component_gap(idx_i: np.ndarray, other_idx: np.ndarray,
                         A: np.ndarray, B: np.ndarray, C: np.ndarray,
                         tol: float, fallback_gap: float) -> float:
    """Refined exact distance (point-to-triangle both ways + segment-triangle intersection) for candidate > tol."""
    ta_i, tb_i, tc_i = A[idx_i], B[idx_i], C[idx_i]
    lo_i = np.minimum(np.minimum(ta_i.min(0), tb_i.min(0)), tc_i.min(0)) - tol
    hi_i = np.maximum(np.maximum(ta_i.max(0), tb_i.max(0)), tc_i.max(0)) + tol
    ta_o, tb_o, tc_o = A[other_idx], B[other_idx], C[other_idx]
    tri_lo_o = np.minimum(np.minimum(ta_o, tb_o), tc_o)
    tri_hi_o = np.maximum(np.maximum(ta_o, tb_o), tc_o)
    near_o = (tri_hi_o >= lo_i).all(1) & (tri_lo_o <= hi_i).all(1)
    if not np.any(near_o):
        return fallback_gap
    ta_o, tb_o, tc_o = ta_o[near_o], tb_o[near_o], tc_o[near_o]
    lo_o = np.minimum(np.minimum(ta_o.min(0), tb_o.min(0)), tc_o.min(0)) - tol
    hi_o = np.maximum(np.maximum(ta_o.max(0), tb_o.max(0)), tc_o.max(0)) + tol
    tri_lo_i = np.minimum(np.minimum(ta_i, tb_i), tc_i)
    tri_hi_i = np.maximum(np.maximum(ta_i, tb_i), tc_i)
    near_i = (tri_hi_i >= lo_o).all(1) & (tri_lo_i <= hi_o).all(1)
    if not np.any(near_i):
        return fallback_gap
    ta_i, tb_i, tc_i = ta_i[near_i], tb_i[near_i], tc_i[near_i]

    pts_i = np.unique(np.round(np.vstack([ta_i, tb_i, tc_i, 0.5 * (ta_i + tb_i), 0.5 * (tb_i + tc_i), 0.5 * (tc_i + ta_i)]), 4), axis=0)
    d1 = _min_point_to_tris_dist(pts_i, ta_o, tb_o, tc_o)
    if d1 <= tol:
        return d1
    pts_o = np.unique(np.round(np.vstack([ta_o, tb_o, tc_o, 0.5 * (ta_o + tb_o), 0.5 * (tb_o + tc_o), 0.5 * (tc_o + ta_o)]), 4), axis=0)
    d2 = _min_point_to_tris_dist(pts_o, ta_i, tb_i, tc_i)
    best = min(d1, d2, fallback_gap)
    if best <= tol:
        return best
    # Cross-penetrating long beams where neither endpoint lies within tol of the other face
    e0_i = np.vstack([ta_i, tb_i, tc_i])
    e1_i = np.vstack([tb_i, tc_i, ta_i])
    if _segments_hit_tris(e0_i, e1_i, ta_o, tb_o, tc_o):
        return 0.0
    e0_o = np.vstack([ta_o, tb_o, tc_o])
    e1_o = np.vstack([tb_o, tc_o, ta_o])
    if _segments_hit_tris(e0_o, e1_o, ta_i, tb_i, tc_i):
        return 0.0
    return best


def _check_custom_model_mesh_quality(c, md, seen):
    """M1 扩展（KIT-U46）：仅查自制打包模型——
    1) NaN/Inf 顶点或法线（零容忍 FAIL）+ 零面积退化三角容差（>1% 或 >20 FAIL）；
    2) 大面积硬边平滑法线误用（两面均 >16 u²、夹角 >75° 共享平滑按面积占比 >25% FAIL；>=82° 绝不因 $bumpmap 豁免）；
    3) 封闭水密连通分量整壳法线内翻（FAIL，开放壳/双面纸/树叶自动跳过）；
    4) 模型内部孤立悬浮子部件（仅查 bodygroup 0 非透明、非触底分量，最近三角/采样距 >2 u 报 WARN）。
    """
    from collections import defaultdict
    from scipy.spatial import cKDTree

    rep, ct = c.rep, md.content
    for m, pts in sorted(seen.items()):
        if m not in ct.pak:
            continue
        mi = ct.model(m)
        if not mi or "broken" in mi or not mi.get("mesh"):
            continue
        V, T = mi["mesh"]
        N = mi.get("mesh_normals")
        S = mi.get("mesh_material_slots")
        where = pts[0]
        if not len(V) or not len(T):
            continue
        if (not np.isfinite(V).all()) or (N is not None and not np.isfinite(N).all()):
            rep.add("M1", f"自制模型 {m} 网格包含 NaN/Inf 顶点或法线",
                    "非法浮点坐标或法线会导致引擎光照异常、剔除错乱甚至崩溃。",
                    "在 Blender 导出前清理非法顶点并重算法线，重新编译模型。",
                    entity={"model": m}, where=where)
            continue
        A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
        fn_raw = np.cross(C - A, B - A)
        dbl_area = np.linalg.norm(fn_raw, axis=1)
        area = 0.5 * dbl_area
        n_tris = len(T)
        n_deg = int((area <= 1e-6).sum())
        if n_deg > 20 or (n_tris > 0 and n_deg / n_tris > 0.01):
            rep.add("M1", f"自制模型 {m} 存在过多零面积退化三角面（{n_deg}/{n_tris}，{n_deg / n_tris:.1%}）",
                    "大量零面积退化面会导致法线/光照计算发黑并浪费渲染管线。",
                    "在 Blender 中执行 Merge by Distance 与 Delete Loose/Degenerate Dissolve 后重导。",
                    entity={"model": m}, where=where, extra={"degenerate_tris": n_deg, "total_tris": n_tris})
        fn = fn_raw / np.maximum(dbl_area[:, None], 1e-12)
        slot_map = _model_slot_material_paths(mi, ct)
        slot_bump, slot_alpha = {}, {}
        for sl, (_, vmt_p) in slot_map.items():
            hb, ia = _vmt_flags(ct, vmt_p)
            slot_bump[sl] = hb
            slot_alpha[sl] = ia
        Q = np.round(V * 1000.0).astype(np.int64)
        q_keys = [tuple(row) for row in Q.tolist()]
        valid_idx = np.where(area > 1e-6)[0].tolist()
        if not valid_idx:
            continue
        if N is not None and len(N) == len(V):
            edge_map = defaultdict(list)
            for ti in valid_idx:
                i0, i1, i2 = int(T[ti, 0]), int(T[ti, 1]), int(T[ti, 2])
                for u, v in ((i0, i1), (i1, i2), (i2, i0)):
                    ku, kv = q_keys[u], q_keys[v]
                    if ku == kv:
                        continue
                    ek = (ku, kv) if ku < kv else (kv, ku)
                    edge_map[ek].append((ti, u, v, ku < kv))
            hard_w, bad_w = 0.0, 0.0
            for lst in edge_map.values():
                if len(lst) != 2:
                    continue
                (t1, u1, v1, d1), (t2, u2, v2, d2) = lst
                if area[t1] <= 16.0 or area[t2] <= 16.0:
                    continue
                cos_a = float(np.clip(np.dot(fn[t1], fn[t2]), -1.0, 1.0))
                ang = math.degrees(math.acos(cos_a))
                if ang <= 75.0:
                    continue
                w = float(area[t1] + area[t2])
                hard_w += w
                if d1 == d2:
                    dot_a = float(np.dot(N[u1], N[u2]))
                    dot_b = float(np.dot(N[v1], N[v2]))
                else:
                    dot_a = float(np.dot(N[u1], N[v2]))
                    dot_b = float(np.dot(N[v1], N[u2]))
                if dot_a > 0.99 and dot_b > 0.99:
                    if ang >= 82.0:
                        bad_w += w
                    else:
                        s1 = int(S[t1]) if S is not None and t1 < len(S) else -1
                        s2 = int(S[t2]) if S is not None and t2 < len(S) else -1
                        if not (slot_bump.get(s1, False) and slot_bump.get(s2, False)):
                            bad_w += w
            if hard_w > 0.0 and (bad_w / hard_w) > 0.25:
                rep.add("M1", f"自制模型 {m} 大面积硬边误用全局平滑法线（异常占比 {bad_w / hard_w:.0%} > 25%）",
                        "直角/大折角硬表面共享单一平滑法线会在渲染表面产生明显斜向黑灰充气阴影伪影。",
                        "仅对碰撞网格开启平滑，渲染网格按角度硬化法线（如 Blender Auto Smooth / Edge Split ≤35–45°）后重编。",
                        entity={"model": m}, where=where, extra={"bad_smooth_ratio": round(bad_w / hard_w, 3)})
        v_to_tris = defaultdict(list)
        for ti in valid_idx:
            for vi in T[ti]:
                v_to_tris[q_keys[int(vi)]].append(ti)
        visited = set()
        comps = []
        for ti in valid_idx:
            if ti in visited:
                continue
            comp, stk = [], [ti]
            visited.add(ti)
            while stk:
                cur = stk.pop()
                comp.append(cur)
                for vi in T[cur]:
                    for nb in v_to_tris[q_keys[int(vi)]]:
                        if nb not in visited:
                            visited.add(nb)
                            stk.append(nb)
            comps.append(comp)
        flipped_shells = 0
        for comp in comps:
            if len(comp) < 4:
                continue
            dir_cnt = defaultdict(int)
            undir_cnt = defaultdict(int)
            for ci in comp:
                i0, i1, i2 = int(T[ci, 0]), int(T[ci, 1]), int(T[ci, 2])
                for u, v in ((i0, i1), (i1, i2), (i2, i0)):
                    ku, kv = q_keys[u], q_keys[v]
                    if ku == kv:
                        continue
                    dir_cnt[(ku, kv)] += 1
                    ek = (ku, kv) if ku < kv else (kv, ku)
                    undir_cnt[ek] += 1
            if undir_cnt and all(cnt == 2 for cnt in undir_cnt.values()) and all(
                dir_cnt[(a, b)] == 1 and dir_cnt[(b, a)] == 1 for (a, b) in undir_cnt
            ):
                idx_c = np.asarray(comp, dtype=np.int64)
                vol_out = float(np.sum(np.einsum("ij,ij->i", A[idx_c], np.cross(C[idx_c], B[idx_c]))) / 6.0)
                if vol_out < -1e-3:
                    flipped_shells += 1
        if flipped_shells > 0:
            rep.add("M1", f"自制模型 {m} 有 {flipped_shells} 个封闭水密子壳法线整壳内翻",
                    "法线内翻会导致表面正面被背面剔除，游戏里显示成透明黑洞或只能看到内壁。",
                    "在 Blender 编辑模式下全选执行 Recalculate Outside (Shift+N) 后重新导出编译。",
                    entity={"model": m}, where=where, extra={"flipped_shells": flipped_shells})
        if len(comps) > 1 and n_tris <= 6000:
            non_alpha_comps = []
            for comp in comps:
                if S is not None:
                    keep = [ci for ci in comp if not slot_alpha.get(int(S[ci]), False)]
                else:
                    keep = comp
                if keep:
                    non_alpha_comps.append(keep)
            if len(non_alpha_comps) > 1:
                model_min_z = float(V[T[valid_idx]].reshape(-1, 3)[:, 2].min())
                comp_idx = [np.asarray(comp, dtype=np.int64) for comp in non_alpha_comps]
                comp_pts = []
                comp_min_z = []
                for idx_c in comp_idx:
                    p0, p1, p2 = A[idx_c], B[idx_c], C[idx_c]
                    samples = np.vstack([p0, p1, p2, 0.5 * (p0 + p1), 0.5 * (p1 + p2), 0.5 * (p2 + p0), (p0 + p1 + p2) / 3.0])
                    comp_pts.append(samples)
                    comp_min_z.append(float(samples[:, 2].min()))
                floating = 0
                max_gap = 0.0
                for i_c, pts_i in enumerate(comp_pts):
                    if comp_min_z[i_c] <= model_min_z + 2.0:
                        continue
                    others = np.vstack([comp_pts[j_c] for j_c in range(len(comp_pts)) if j_c != i_c])
                    tree = cKDTree(others)
                    dists, _ = tree.query(pts_i, k=1)
                    gap = float(np.min(dists))
                    if gap > 2.0:
                        other_idx = np.concatenate([comp_idx[j_c] for j_c in range(len(comp_idx)) if j_c != i_c])
                        gap = _exact_component_gap(comp_idx[i_c], other_idx, A, B, C, 2.0, gap)
                    if gap > 2.0:
                        floating += 1
                        if gap > max_gap:
                            max_gap = gap
                if floating > 0:
                    rep.add("M1", f"自制模型 {m} 检测到 {floating} 个疑似内部孤立悬空子部件（最大脱离间距 {max_gap:.1f} u）",
                            "独立子部件既不着地也不与主骨架连接，进游戏后会明显浮在半空（如无支架站牌、分离树冠块）。",
                            "核查预览图，为悬空部件补齐实体支架/连接件；若是合法分体组件可忽略此提醒。",
                            severity="WARN", entity={"model": m}, where=where,
                            extra={"floating_components": floating, "max_gap_u": round(max_gap, 2)})


# ---------------------------------------------------------------- walking

class Columns:
    """Per grid column, every solid's (top U, bottom for standing Ls, bottom for ducking Ld, walkable, index) where
    a hull centred on the column overlaps it in plan, computed once with numpy; the walk filters by which solids
    are active this round. Solids are bucketed by their plan box grown by the hull, so a column needs one bucket."""
    B = 64.0

    def __init__(self, solids, hw, disps=()):
        self.solids, self.hw = solids, hw
        bk = {}
        for i, s in enumerate(solids):
            for bx in range(int(math.floor((s.lo[0] - hw) / self.B)), int(math.floor((s.hi[0] + hw) / self.B)) + 1):
                for by in range(int(math.floor((s.lo[1] - hw) / self.B)), int(math.floor((s.hi[1] + hw) / self.B)) + 1):
                    bk.setdefault((bx, by), []).append(i)
        self.raw, self.pack = bk, {}
        self._init_disps(disps, hw)

    def _init_disps(self, disps, hw):
        self.disps = list(disps)
        self.disp_raw = {}
        self.disp_pack = {}
        if not self.disps:
            self.disp_tv = None
            return
        tvs, nms, dis = [], [], []
        for di, d in enumerate(self.disps):
            tv = d.verts[d.tris]
            if not len(tv):
                continue
            nrm = -np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
            ln = np.linalg.norm(nrm, axis=1, keepdims=True)
            ok = ln[:, 0] > 1e-6
            if not ok.any():
                continue
            tv = tv[ok]
            nrm = nrm[ok] / ln[ok]
            tvs.append(tv)
            nms.append(nrm)
            dis.append(np.full(len(tv), di, dtype=np.int32))
        if not tvs:
            self.disp_tv = None
            return
        tv = np.vstack(tvs)
        nm = np.vstack(nms)
        di_arr = np.concatenate(dis)
        self.disp_tv = tv
        self.disp_nm = nm
        self.disp_di = di_arr
        self.disp_d = np.einsum("ij,ij->i", nm, tv[:, 0])
        self.disp_lo = tv.min(1)
        self.disp_hi = tv.max(1)
        # 2D edge outward normals (pointing away from opposite vertex) for exact triangle-square overlap
        xy = tv[:, :, :2]
        e = np.roll(xy, -1, axis=1) - xy
        opp = np.roll(xy, 1, axis=1) - xy
        en = np.stack([e[:, :, 1], -e[:, :, 0]], axis=2)
        sgn = np.where(np.einsum("ijk,ijk->ij", en, opp) > 0, -1.0, 1.0)
        self.disp_en = en * sgn[:, :, None]
        self.disp_ed = np.einsum("ijk,ijk->ij", self.disp_en, xy)
        self.disp_er = (np.abs(self.disp_en[:, :, 0]) + np.abs(self.disp_en[:, :, 1])) * hw
        bx0 = np.floor((self.disp_lo[:, 0] - hw) / self.B).astype(np.int64)
        bx1 = np.floor((self.disp_hi[:, 0] + hw) / self.B).astype(np.int64)
        by0 = np.floor((self.disp_lo[:, 1] - hw) / self.B).astype(np.int64)
        by1 = np.floor((self.disp_hi[:, 1] + hw) / self.B).astype(np.int64)
        bk = {}
        for tid in range(len(tv)):
            for bx in range(int(bx0[tid]), int(bx1[tid]) + 1):
                for by in range(int(by0[tid]), int(by1[tid]) + 1):
                    bk.setdefault((bx, by), []).append(tid)
        self.disp_raw = bk

    def _disp_bucket(self, k):
        if k in self.disp_pack:
            return self.disp_pack[k]
        tids = self.disp_raw.get(k)
        if not tids:
            self.disp_pack[k] = None
            return None
        idx = np.asarray(tids, dtype=np.int32)
        p = (idx, self.disp_lo[idx], self.disp_hi[idx], self.disp_nm[idx], self.disp_d[idx],
             self.disp_en[idx], self.disp_ed[idx], self.disp_er[idx], self.disp_di[idx])
        self.disp_pack[k] = p
        return p

    def disp_records(self, x, y):
        if self.disp_tv is None:
            return np.zeros((0, 5))
        k = (int(math.floor(x / self.B)), int(math.floor(y / self.B)))
        p = self._disp_bucket(k)
        if p is None:
            return np.zeros((0, 5))
        idx, lo, hi, nm, d, en, ed, er, di = p
        hw = self.hw
        hit = (lo[:, 0] <= x + hw) & (hi[:, 0] >= x - hw) & (lo[:, 1] <= y + hw) & (hi[:, 1] >= y - hw)
        if not hit.any():
            return np.zeros((0, 5))
        en_h, ed_h, er_h = en[hit], ed[hit], er[hit]
        sat = ((en_h[:, :, 0] * x + en_h[:, :, 1] * y) <= ed_h + er_h + 1e-4).all(axis=1)
        if not sat.any():
            return np.zeros((0, 5))
        sel = np.flatnonzero(hit)[sat]
        nm_s, d_s = nm[sel], d[sel]
        lo_s, hi_s, di_s = lo[sel], hi[sel], di[sel]
        nz = nm_s[:, 2]
        abs_nz = np.abs(nz)
        slope_ok = abs_nz > 1e-4
        zmin = lo_s[:, 2].copy()
        zmax = hi_s[:, 2].copy()
        if slope_ok.any():
            zc = (d_s[slope_ok] - nm_s[slope_ok, 0] * x - nm_s[slope_ok, 1] * y) / nz[slope_ok]
            dz = (np.abs(nm_s[slope_ok, 0]) + np.abs(nm_s[slope_ok, 1])) * hw / abs_nz[slope_ok]
            zmin[slope_ok] = np.maximum(zmin[slope_ok], zc - dz)
            zmax[slope_ok] = np.minimum(zmax[slope_ok], zc + dz)
        walk = nz >= 0.7
        U = zmax
        Ls = zmin - PLAYER_H
        Ld = zmin - DUCK_H
        return np.c_[U, Ls, Ld, walk, -1 - di_s]

    def _bucket(self, k):
        if k in self.pack:
            return self.pack[k]
        ids = self.raw.get(k, [])
        p = None
        if ids:
            P = [self.solids[i].planes for i in ids]
            cnt = np.array([len(x) for x in P])
            starts_ = np.r_[0, np.cumsum(cnt)[:-1]]
            A = np.vstack(P)
            p = (np.array(ids), starts_, A[:, 0], A[:, 1], A[:, 2], A[:, 3] - EPS_W, np.abs(A[:, 0]) * self.hw + np.abs(A[:, 1]) * self.hw)
        self.pack[k] = p
        return p

    def records(self, x, y):
        k = (int(math.floor(x / self.B)), int(math.floor(y / self.B)))
        p = self._bucket(k)
        if p is None:
            return np.zeros((0, 5))
        ids, st, nx, ny, nz, d, rxy = p
        base = d + rxy - nx * x - ny * y
        flat = np.abs(nz) < 1e-9
        sep = np.maximum.reduceat(np.where(flat, base <= 0, False).astype(np.int8), st) > 0
        up, dn = nz > 1e-9, nz < -1e-9
        with np.errstate(divide="ignore", invalid="ignore"):
            q = base / nz
            U = np.minimum.reduceat(np.where(up, q, np.inf), st)
            Uw = np.minimum.reduceat(np.where(up & (nz >= 0.7), q, np.inf), st)
            Ls = np.maximum.reduceat(np.where(dn, (base - 2 * nz * (PLAYER_H / 2)) / nz, -np.inf), st)
            Ld = np.maximum.reduceat(np.where(dn, (base - 2 * nz * (DUCK_H / 2)) / nz, -np.inf), st)
        ok = ~sep & np.isfinite(U) & (U > Ld)
        walk = Uw <= U + 0.01
        return np.c_[U[ok], Ls[ok], Ld[ok], walk[ok], ids[ok]]


class Walker:
    """Player hull walking on the final map. Columns every GRID units; a column's floors are the tops of the
    solids under it where the hull fits somewhere inside the cell (the hull is tested GRID/2 narrower, so the walk
    can be up to GRID units too lenient in a gap; D1 and W4 measure door and corridor widths exactly).
    Moving to a neighbour column may step up step_max, drop walk_drop_max_u. Movers (lifts, trains, sliding doors)
    get a solid copy at each stop; a mover that has been set moving carries the player between its stops."""
    GRID = 12.0

    def __init__(self, c, md, design, region, sim):
        import vmap
        self.c, self.md, self.design, self.sim = c, md, design, sim
        self.step = float(c.dec("step_max"))
        self.drop = float(c.dec("walk_drop_max_u"))
        self.region = region
        self._inreg = {}
        self.base = md.solids()
        self.disps = [
            vmap.DispMesh(d["verts"], d["tris"], d["lo"], d["hi"], d.get("contents", vmap.C_SOLID),
                          d.get("flags", 0), d.get("player_coll", True), d.get("sight_coll", True), d["src"])
            for d in (md.displacements() if hasattr(md, "displacements") else ())
            if d.get("player_coll", True) or d.get("sight_coll", True)
        ]
        self.player_disps = [d for d in self.disps if d.player_coll]
        extra = self._movers()
        self.all = self.base + extra
        self.grid = vmap.Grid(self.all + self.disps)
        self.cols = Columns(self.all, PLAYER_HALF_W - self.GRID / 2, self.player_disps)
        self.recs = {}
        self.reset()

    def _movers(self):
        import vmap
        self.offsets = {}
        by_ent = {}
        for s in self.base:
            if s.group is not None and s.group["classname"] in MOVERS:
                by_ent.setdefault(id(s.group), (s.group, []))[1].append(s)
        extra = []
        for eid, (e, solids) in by_ent.items():
            cls, o = e["classname"], vmap.vec(e["origin"])
            offs = []
            if cls == "func_elevator":
                for k in ("top", "bottom"):
                    if e[k]:
                        offs.append(vmap.vec(e[k]) - o)
            elif cls == "func_movelinear":
                fwd = np.array([1.0, 0, 0]) @ vmap.rot(tuple(vmap.vec(e["movedir"])))
                dist = float(e["movedistance"] or 0)
                sp = float(e["startposition"] or 0)
                offs = [-fwd * dist * sp, fwd * dist * (1 - sp)]
            elif cls == "func_tracktrain":
                h = float(e["height"] or 0)
                seen, nm = set(), e["target"]
                while nm and nm.lower() not in seen:
                    seen.add(nm.lower())
                    pt = self.md.named(nm)
                    if not pt:
                        break
                    offs.append(vmap.vec(pt[0]["origin"]) + np.array([0, 0, h]) - o)
                    nm = pt[0]["target"]
            offs = [x for x in offs if np.linalg.norm(x) > 1]
            if not offs:
                continue
            self.offsets[eid] = [np.zeros(3)] + offs
            for k, d in enumerate(offs, 1):
                for s in solids:
                    t = s.moved(np.eye(3), d)
                    t.group = e
                    t.src = {**s.src, "stop": k}
                    extra.append(t)
        return extra

    def active(self, s):
        e = s.group
        if e is None:
            return True
        eid = id(e)
        cls = e["classname"]
        stop = s.src.get("stop", 0)
        if eid in self.sim.removed:
            # a platform keeps colliding at every stop; anything else that opened is out of the way
            return cls in ("func_elevator", "func_tracktrain") or (cls == "func_movelinear" and self._vertical(e) and stop > 0)
        if cls.startswith("prop_door"):
            return self.sim.locked(e) or bool(int(e["spawnflags"] or 0) & 32768)
        if stop > 0:
            return eid in self.sim.moving
        return True

    @staticmethod
    def _vertical(e):
        import vmap
        return abs(abs(vmap.vec(e["movedir"])[0]) - 90) < 1

    def reset(self):
        self.cache = {}
        m = vmap_mask()
        self.act = np.array([bool(s.contents & m) and self.active(s) for s in self.all], dtype=bool)

    def column(self, ix, iy):
        k = (ix, iy)
        c = self.cache.get(k)
        if c is not None:
            return c
        rk = self.recs.get(k)
        if rk is None:
            rk = self.cols.records(ix * self.GRID, iy * self.GRID)
            drk = self.cols.disp_records(ix * self.GRID, iy * self.GRID)
            if len(drk):
                rk = np.vstack([rk, drk]) if len(rk) else drk
            self.recs[k] = rk
        if len(rk):
            ids = rk[:, 4].astype(int)
            keep = np.where(ids >= 0, self.act[np.maximum(ids, 0)], True)
            r = rk[keep]
            rows = r[np.argsort(r[:, 0])].tolist()
        else:
            rows = []
        ivs = [(Ls, U) for U, Ls, Ld, w, i in rows]
        ivd = [(Ld, U) for U, Ls, Ld, w, i in rows]
        out = []
        for U, Ls, Ld, w, i in rows:
            if not w:
                continue
            if any(L < U - 0.01 and U < UU - 0.01 for L, UU in ivd):
                continue
            stand = not any(L < U - 0.01 and U < UU - 0.01 for L, UU in ivs)
            if out and abs(out[-1][0] - U) < 1:
                continue
            obj = self.all[int(i)] if int(i) >= 0 else self.player_disps[-1 - int(i)]
            out.append((U, obj, stand))
        col = (out, ivs, ivd)
        self.cache[k] = col
        return col

    @staticmethod
    def free(ivs, b):
        for L, U in ivs:
            if L < b - 0.01 and b < U - 0.01:
                return False
        return True

    def floor_near(self, p, dz=80, stand=True):
        """Node (ix, iy, floor z) nearest to point p among floors within dz of it."""
        ix, iy = int(round(p[0] / self.GRID)), int(round(p[1] / self.GRID))
        best = None
        for dx in range(-5, 6):
            for dy in range(-5, 6):
                fl, _, _ = self.column(ix + dx, iy + dy)
                for b, s, st in fl:
                    if stand and not st:
                        continue
                    dd = abs(b - p[2]) + 2 * (abs(dx) + abs(dy))
                    if abs(b - p[2]) <= dz and (best is None or dd < best[0]):
                        best = (dd, (ix + dx, iy + dy, round(b, 1)))
        return best[1] if best else None

    def bfs(self, starts_, stand_only):
        from collections import deque
        prev = {s: None for s in starts_}
        q = deque(starts_)
        while q:
            node = q.popleft()
            ix, iy, b = node
            fl, ivs, ivd = self.column(ix, iy)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                jx, jy = ix + dx, iy + dy
                inr = self._inreg.get((jx, jy))
                if inr is None:
                    inr = self._inreg[(jx, jy)] = bool(self.region(jx * self.GRID, jy * self.GRID))
                if not inr:
                    continue
                fl2, iv2s, iv2d = self.column(jx, jy)
                for b2, s2, st2 in fl2:
                    if stand_only and not st2:
                        continue
                    if b2 > b + self.step or b2 < b - self.drop:
                        continue
                    if b2 > b and not self.free(ivs if stand_only else ivd, b2):
                        continue
                    if b2 < b - 0.5 and not self.free(iv2s if stand_only else iv2d, b):
                        continue
                    nn = (jx, jy, round(b2, 1))
                    if nn not in prev:
                        prev[nn] = node
                        q.append(nn)
            here = next((f for f in fl if abs(f[0] - b) < 0.6), None)
            if here is not None and here[1].group is not None and id(here[1].group) in self.offsets and id(here[1].group) in self.sim.moving:
                eid = id(here[1].group)
                k0 = here[1].src.get("stop", 0)
                for k, off in enumerate(self.offsets[eid]):
                    if k == k0:
                        continue
                    d = off - self.offsets[eid][k0]
                    nn = self.floor_near(np.array([ix * self.GRID + d[0], iy * self.GRID + d[1], b + d[2]]), dz=24, stand=stand_only)
                    if nn and nn not in prev:
                        prev[nn] = node
                        q.append(nn)
        return prev


def build_region(design, c):
    """Where the walk may go: the design route as a corridor walk_corridor_m wide each side, every built space of the
    structures (grown 48 units), the start and end, must-reach connections, and usable objects' designed ground."""
    from shapely.geometry import LineString, Point as P, Polygon
    from shapely.ops import unary_union
    import shapely
    w = float(c.dec("walk_corridor_m")) / 0.0254
    parts = []
    wps = design.waypoints()
    lines = {}
    for key, lab, p, kind in wps:
        if kind == "route":
            lines.setdefault(key, []).append(p[:2])
    for key, pts in lines.items():
        parts.append(LineString(pts).buffer(w) if len(pts) >= 2 else P(pts[0]).buffer(w))
    for key, poly, *_ in design.spaces():
        parts.append(poly.buffer(48))
    for st in design.structs.values():
        for co in st["data"].get("cores", []):
            if (co.get("stair") or {}).get("style") == "open_single":
                for flt in (co.get("stair") or {}).get("flights", []):
                    fp_m = flt.get("footprint_m")
                    if fp_m and len(fp_m) >= 3:
                        parts.append(Polygon([design.s_xy(st, u, v) for u, v in fp_m]).buffer(48))
    route_pts = [p[:2] for _, _, p, k in wps if k == "route"]
    for _, _, p, k in wps:
        if k == "must_reach" and route_pts:
            near = min(route_pts, key=lambda q: np.linalg.norm(np.array(q) - p[:2]))
            parts.append(LineString([p[:2], near]).buffer(w / 2))
            parts.append(P(p[:2]).buffer(w / 2))
    for which in ("start_room", "end_room"):
        rp = design.room_point(which)
        if rp:
            parts.append(P(rp[1][:2]).buffer(w))
    # Only areas containing an I1 object are expanded. Keep holes and area boundaries;
    # ground geometry enlarges the search domain, never supplies collision or reachability.
    objects = {}
    for key, owner, o, p, lv in design.objects():
        if needs_use(o) and owner in design.areas:
            objects.setdefault(owner, []).append(key)
    if objects:
        surfaces = {g["id"]: g for g in c.dec("ground_types")}
        xy = lambda x, y: ((x - design.ox) / 0.0254, (y - design.oy) / 0.0254)  # noqa: E731
        for owner, keys in objects.items():
            data = design.areas[owner]["data"]
            try:
                boundary = Polygon([xy(x, y) for x, y in data["area"]])
                ground = []
                for g in data.get("ground", []):
                    surface = surfaces.get(g.get("surface"))
                    if surface is None:
                        raise ValueError(f"未知 ground surface {g.get('surface')}")
                    if surface.get("walkable") is not True:
                        continue
                    for poly in g.get("polys", []):
                        shell = poly["shell"] if isinstance(poly, dict) else poly
                        holes = poly.get("holes", []) if isinstance(poly, dict) else []
                        pg = Polygon([xy(x, y) for x, y in shell],
                                     [[xy(x, y) for x, y in ring] for ring in holes])
                        if not pg.is_valid:
                            raise ValueError("可走 ground 几何无效")
                        ground.append(pg)
                if not boundary.is_valid or boundary.is_empty or not ground:
                    raise ValueError("缺有效开放区边界或明确可走的 ground")
                walkable = unary_union(ground).intersection(boundary)
                # Bound this extension to 250k XY columns (12u grid); no whole-map fallback.
                if walkable.is_empty or walkable.area / Walker.GRID ** 2 > 250000:
                    raise ValueError("可走 ground 为空或超过物件范围扩展的 250000 网格列支持上限")
                parts.append(walkable)
            except (ValueError, KeyError, TypeError, shapely.errors.GEOSException) as exc:
                for key in keys:
                    c.rep.uncovered("I1", key, f"物件所在开放区 {owner} 的设计可走范围未覆盖：{exc}")
    if not parts:
        return (lambda x, y: not objects), None
    reg = unary_union(parts)
    shapely.prepare(reg)
    return (lambda x, y: bool(shapely.contains_xy(reg, x, y))), reg


def play(c, md, design, graph):
    """Walk and act until nothing new happens. Returns (walker, reachable nodes, sim, actions log, start)."""
    import vlogic
    sim = vlogic.Sim(md, graph)
    for e in md.ents:
        cls = e["classname"].lower()
        if cls == "logic_auto":
            sim.fire(e, vlogic.SPAWN_OUTPUTS, "地图载入")
        elif cls == "logic_timer" and e["startdisabled"] != "1":
            sim.fire(e, {"ontimer", "ontimerhigh", "ontimerlow"}, "计时器自动开始")
        elif cls == "info_director":
            sim.fire(e, {"ongameplaystart"}, "游戏开始")
    contains, reg = build_region(design, c)
    W = Walker(c, md, design, contains, sim)
    start = design.room_point("start_room")
    if start is None:
        return W, {}, sim, [], None
    s_node = W.floor_near(start[1], dz=120, stand=False)
    if s_node is None:
        return W, {}, sim, [], start
    usable = [e for e in md.ents if e["classname"].lower() in USABLE or e["classname"].lower().startswith("prop_door")
              or (e["classname"].lower().startswith("prop_") and graph.outs(e, {"onplayeruse"}))]
    touch = [e for e in md.ents if e["classname"].lower() in ("trigger_once", "trigger_multiple") and e["model"].startswith("*")]
    breakable = [e for e in md.ents if e["classname"].lower() in ("func_breakable", "prop_physics", "prop_physics_override", "prop_car_alarm", "func_button")
                 and graph.outs(e, vlogic.BREAK_OUTPUTS | {"ondamaged"})]
    done, log = set(), []
    reach = {}
    for _ in range(12):
        W.reset()
        reach = W.bfs([s_node], stand_only=False)
        changed = False
        for e in usable:
            if id(e) in done or not sim.active(e):
                continue
            if use_from(W, md, e, reach) is None:
                continue
            if sim.locked(e):
                if ("locked", id(e)) not in done:
                    done.add(("locked", id(e)))
                    sim.fire(e, {"onuselocked", "onlockeduse"}, f"玩家按了锁着的 {e['targetname']}")
                    changed = True
                continue
            done.add(id(e))
            outs = {"onopen", "onfullyopen"} if e["classname"].lower().startswith("prop_door") else \
                {"onpressed", "onin", "ontimeup", "onusestarted", "onusefinished", "onplayeruse"}
            sim.fire(e, outs, f"玩家按 {e['targetname'] or e['classname']}")
            log.append(("use", e))
            changed = True
        for e in touch:
            if id(e) in done or not sim.active(e):
                continue
            if touches(W, md, e, reach):
                done.add(id(e))
                sim.fire(e, vlogic.TOUCH_OUTPUTS, f"玩家走进 {e['targetname'] or e['classname']}")
                log.append(("touch", e))
                changed = True
        for e in breakable:
            if id(e) in done or id(e) in sim.removed:
                continue
            if seen_from(W, md, e, reach, 1500):
                done.add(id(e))
                sim.fire(e, vlogic.BREAK_OUTPUTS | {"ondamaged"}, f"玩家打 {e['targetname'] or e['classname']}")
                log.append(("break", e))
                changed = True
        if not changed:
            break
    return W, reach, sim, log, start


def ent_box(md, e):
    import vmap
    sol = [s for s in md.solids() if s.group is e]
    if sol:
        return np.min([s.lo for s in sol], axis=0), np.max([s.hi for s in sol], axis=0)
    bm = md.bsp.bmodels.get(e)
    o = vmap.vec(e["origin"])
    if bm is not None:
        M = vmap.rot(e["angles"] or "0 0 0")
        corners = np.array([[x, y, z] for x in (bm.mins.x, bm.maxes.x) for y in (bm.mins.y, bm.maxes.y) for z in (bm.mins.z, bm.maxes.z)]) @ M + o
        return corners.min(0), corners.max(0)
    return o - 4, o + 4


def node_pos(W, n):
    return np.array([n[0] * W.GRID, n[1] * W.GRID, n[2]])


def nodes_near(W, reach, lo, hi, pad):
    idx = getattr(W, "_ridx", None)
    if idx is None or idx[0] is not reach:
        b = {}
        for n in reach:
            b.setdefault((int(n[0] * W.GRID // 128), int(n[1] * W.GRID // 128)), []).append(n)
        W._ridx = idx = (reach, b)
    out = []
    for bx in range(int((lo[0] - pad) // 128), int((hi[0] + pad) // 128) + 1):
        for by in range(int((lo[1] - pad) // 128), int((hi[1] + pad) // 128) + 1):
            for n in idx[1].get((bx, by), ()):
                x, y = n[0] * W.GRID, n[1] * W.GRID
                if lo[0] - pad <= x <= hi[0] + pad and lo[1] - pad <= y <= hi[1] + pad and lo[2] - pad - 72 <= n[2] <= hi[2] + pad:
                    out.append(n)
    return out


def use_from(W, md, e, reach):
    """A reachable node from which a player can +use entity e: eye within USE_RADIUS of e's box and a clear line.
    Returns (node, eye, point) or None."""
    import vmap
    lo, hi = ent_box(md, e)
    for n in nodes_near(W, reach, lo, hi, USE_RADIUS + PLAYER_HALF_W):
        fl, ivs, _ = W.column(n[0], n[1])
        stand = W.free(ivs, n[2])
        eye = node_pos(W, n) + np.array([0, 0, EYE_H if stand else DUCK_EYE_H])
        pt = np.clip(eye, lo, hi)
        if np.linalg.norm(pt - eye) > USE_RADIUS:
            continue
        pt2 = pt + (eye - pt) / (np.linalg.norm(eye - pt) or 1) * 1.0
        blo, bhi = np.minimum(eye, pt2) - 1, np.maximum(eye, pt2) + 1
        # a physics prop does not hide a button for good: players knock it aside
        if not any(vmap.seg_hits(eye, pt2, s, 0.5) for s in W.grid.query(blo, bhi, mask=vmap.MASK_SIGHT, keep=W.active)
                   if s.group is not e and not str(s.src.get("entity", "")).startswith("prop_physics")):
            return n, eye, pt
    return None


def touches(W, md, e, reach):
    lo, hi = ent_box(md, e)
    for n in nodes_near(W, reach, lo, hi, PLAYER_HALF_W):
        p = node_pos(W, n)
        if (p[:2] + PLAYER_HALF_W >= lo[:2]).all() and (p[:2] - PLAYER_HALF_W <= hi[:2]).all() and p[2] <= hi[2] and p[2] + PLAYER_H >= lo[2]:
            return True
    return False


def seen_from(W, md, e, reach, rng):
    import vmap
    lo, hi = ent_box(md, e)
    tgt = (lo + hi) / 2
    cands = nodes_near(W, reach, lo, hi, rng)
    cands.sort(key=lambda n: np.linalg.norm(node_pos(W, n) - tgt))
    for n in cands[:40]:
        eye = node_pos(W, n) + np.array([0, 0, EYE_H])
        blo, bhi = np.minimum(eye, tgt) - 1, np.maximum(eye, tgt) + 1
        if not any(vmap.seg_hits(eye, tgt, s, 0.5) for s in W.grid.query(blo, bhi, mask=vmap.MASK_SIGHT, keep=W.active) if s.group is not e):
            return True
    return False


def check_walk(c, md, design, W, reach, sim, start):
    import vmap
    rep = c.rep
    rep.ran("W1")
    if start is None:
        rep.add("W1", "设计数据里找不到起点房的位置（spec.json start_room）", "没有起点就走不了。", "重新跑 kit spec。")
        return
    if not reach:
        rep.add("W1", "起点房里找不到玩家能站的地面", "玩家出生后会卡住或掉下去。", "起点房地面在设计标高附近要有能站的地面（不被别的东西压住）。",
                key=start[0], where=start[1])
        return
    end = design.room_point("end_room")

    def reached(p, dz=72, rad=64, nodes=None):
        for n in nodes_near(W, reach if nodes is None else nodes, p - rad, p + rad, 0) if nodes is None else nodes:
            q = node_pos(W, n)
            if np.linalg.norm(q[:2] - p[:2]) <= rad and abs(q[2] - p[2]) <= dz:
                return n
        return None

    def nearest(p):
        return min(reach, key=lambda n: np.linalg.norm(node_pos(W, n) - p), default=None)

    def blocker_near(p, target=None, rad=96):
        """What collides around the stuck point and on the straight line from it toward the target (models and
        entities first: those are what generators misplace)."""
        pts = [p] if target is None else [p + (target - p) * t for t in np.linspace(0, 1, max(2, int(np.linalg.norm(target - p) / 48)))]
        out = []
        for q in pts[:40]:
            lo, hi = q - rad, q + rad
            lo[2], hi[2] = q[2], q[2] + PLAYER_H
            for s in W.grid.query(lo, hi, mask=vmap.MASK_PLAYER, keep=W.active):
                if isinstance(s, vmap.DispMesh) and not s.has_tris_near(lo, hi):
                    continue
                if s.hi[2] - s.lo[2] < 4 and s.hi[2] <= q[2] + W.step:
                    continue
                r_ = solid_ref(s)
                if r_ not in out:
                    out.append(r_)
        out.sort(key=lambda r: 0 if r.get("kind") != "brush" else 1)
        return out[:8]

    if end is not None:
        if reached(end[1]) is None:
            near = nearest(end[1])
            q = node_pos(W, near) if near else start[1]
            rep.add("W1", f"从起点走不到终点 {design.spec['end_room'].get('name', '')}：能走到的离终点最近的点在 {q.round(0).tolist()}，还差 {np.linalg.norm(q - end[1]) * 0.0254:.1f} m",
                    "主路线走不通，整关玩不下去。", "到最近点附近看是什么挡住了（门太窄、模型或阻挡体挡路、楼梯断了、该开的门没开），按下面列出的东西改。",
                    key=end[0], where=end[1], extra={"stuck_at": q.round(1).tolist(), "stuck_key": design.locate(q), "near": blocker_near(q)})
            first = next(((lab, p, k) for k, lab, p, kind in design.waypoints() if kind == "route" and reached(p, dz=96, rad=96) is None), None)
            if first:
                rep.findings[-1]["first_missed"] = {"point": first[0], "key": first[2], "where": [round(float(x), 1) for x in first[1]]}
        else:
            sn = W.floor_near(start[1], dz=120, stand=True)
            stand = W.bfs([sn], stand_only=True) if sn else {}
            if reached(end[1], nodes=list(stand)) is None:
                rep.add("W1", "起点到终点只有蹲着才过得去", "原版主路线不要求蹲行，电脑队友和尸潮也走不顺。", "找出蹲行那一段抬高净空。",
                        key=end[0], where=end[1], severity="WARN")
    rep.ran("W2")
    rep.ran("W3")
    missed = {}
    for key, lab, p, kind in design.waypoints():
        if kind in ("route", "must_reach") and reached(p, dz=96, rad=96) is None:
            missed.setdefault((key, kind), []).append((lab, p))
    for (key, kind), lst in missed.items():
        lab, p = lst[0]
        near = nearest(p)
        q = node_pos(W, near) if near else None
        rep.add("W2" if kind == "route" else "W3", f"{lab}走不到" + (f"（同一段还有 {len(lst) - 1} 个点也走不到）" if len(lst) > 1 else "") +
                (f"；能走到的最近点在 {q.round(0).tolist()}，差 {np.linalg.norm(q - p) * 0.0254:.1f} m" if q is not None else ""),
                "设计路线上的点玩家到不了，说明中间有东西挡住或缺了路（门、楼梯、地面）。",
                "到最近点和这个点之间看挡住的东西（下面列出附近的模型和实体），让出通道或补上缺的地面、楼梯、门。",
                key=key, where=p, extra={"stuck_at": q.round(1).tolist() if q is not None else None,
                                         "near": blocker_near(q if q is not None else p, p if q is not None else None)})


def obb_hits(center, R, half, s, eps=0.5):
    """Does an oriented box (center, rows of R = its axes in world, half extents) overlap solid s?"""
    import vmap
    if isinstance(s, vmap.DispMesh):
        corners = np.array([[x, y, z] for x in (-half[0], half[0]) for y in (-half[1], half[1]) for z in (-half[2], half[2])]) @ R + center
        blo, bhi = corners.min(0), corners.max(0)
        if (s.lo > bhi).any() or (s.hi < blo).any():
            return False
        tris = vmap.near_tris(s.verts, s.tris, blo, bhi)
        if not len(tris):
            return False
        tv = (s.verts[tris] - center) @ R.T
        return bool(vmap.tris_box_overlap(tv, np.asarray(half, float) - eps).any())
    v = s.vertices()
    if not len(v):
        return False
    lv = (v - center) @ R.T
    if (lv.min(0) >= half - eps).any() or (lv.max(0) <= -half + eps).any():
        return False
    corners = np.array([[x, y, z] for x in (-half[0], half[0]) for y in (-half[1], half[1]) for z in (-half[2], half[2])]) @ R + center
    proj = corners @ s.planes[:, :3].T
    return bool(np.all(proj.min(0) < s.planes[:, 3] - eps))


def door_frame(t):
    """Rows: along the door (t), through the door (normal), up."""
    t = np.array([t[0], t[1], 0.0])
    t /= np.linalg.norm(t) or 1
    return np.vstack([t, [-t[1], t[0], 0.0], [0, 0, 1.0]])


def check_doors(c, md, design, W):
    """D1: open the door's leaves (both ways, keep the wider result) and measure the widest free passage through
    the opening and 0.9 m either side. Required: route_door_w_min x route_door_h_min; a door the design itself makes
    narrower (squeeze, or a window-like opening) needs its own design size less door_leaf_fit_tol_u."""
    import vmap
    rep = c.rep
    wmin, hmin = float(c.dec("route_door_w_min")), float(c.dec("route_door_h_min"))
    smin = float(c.dec("squeeze_min"))
    tol = float(c.dec("door_leaf_fit_tol_u"))
    step = float(c.dec("step_max"))
    zone = DOOR_ZONE_M / 0.0254
    leaves = [e for e in md.ents if e["classname"].startswith("prop_door")]
    for key, ctr, t, w, h, z, state, kind, sid, dr in design.doors():
        if state not in ("open", "event_open") or kind in ("shutter",):
            continue
        rep.ran("D1")
        need_w = min(smin if dr.get("squeeze") else wmin, w - tol) if (dr.get("squeeze") or w < wmin) else wmin
        need_h = min(hmin, h - tol)
        R = door_frame(t)
        fl = W.floor_near(np.array([ctr[0], ctr[1], z]), dz=40, stand=False)
        z0 = fl[2] if fl else z
        mine = [e for e in leaves if np.linalg.norm(vmap.vec(e["origin"])[:2] - ctr[:2]) < max(w, 48) + 24 and abs(vmap.vec(e["origin"])[2] - z0 - 50) < 90]
        best = None
        for sign in (1, -1):
            sol = []
            for e in mine:
                a = math.radians(float(e["distance"] or 90) * sign)
                o = vmap.vec(e["origin"])
                Rz = np.array([[math.cos(a), math.sin(a), 0], [-math.sin(a), math.cos(a), 0], [0, 0, 1]])
                for s in md.solids():
                    if s.group is e:
                        sol.append(s.moved(Rz, o - o @ Rz))
            meas = clear_width(md, W, ctr, R, z0, step, need_h, zone, mine, sol, max(w, need_w) + 64)
            if best is None or meas[0] > best[0]:
                best = meas
        cw, ch, hits = best
        if cw + 0.5 < need_w or ch + 0.5 < need_h:
            names = ", ".join(sorted({str(r.get("name") or r.get("model") or r.get("entity") or r.get("kind")) for r in hits}))[:200]
            rep.add("D1", f"门 {dr['id']} 打开后量出净宽 {cw:.0f}、净高 {ch:.0f}（要求不小于 {need_w:.0f} × {need_h:.0f}；设计门洞 {w:.0f} × {h:.0f}）"
                    + (f"；挡住的是 {names}" if names else ""),
                    "门洞按设计做，不为配门扇收窄；门扇打开后不能占住通道；门前后 0.9 m 内不能有挡路的东西。窄了玩家和感染者过不去或卡住。",
                    "门洞按设计尺寸做，门扇按门洞宽选或放大、做成双扇，门两侧 0.9 m 内不放挡路的东西；改完再量。",
                    key=key, where=np.array([ctr[0], ctr[1], z0]), entity=ent_ref(mine[0]) if mine else None,
                    extra={"clear_w": round(cw, 1), "clear_h": round(ch, 1), "need": [round(need_w, 1), round(need_h, 1)], "blocking": hits[:6]})


def clear_width(md, W, ctr, R, z0, step, hneed, zone, leaves, leaf_solids, span):
    """Widest free passage along the door within span of its centre: every solid reaching into a slab around the
    door blocks the interval of the door axis it covers inside the slab, and the answer is the widest gap between
    blocked intervals. The door plane (2 units deep) must be clear from step height to hneed; in front of and
    behind it (zone deep) only what a standing player hits counts. Also the free height there. Returns (w, h, hits)."""
    import vmap
    lo = np.array([ctr[0], ctr[1], z0]) - span - zone
    hi = np.array([ctr[0], ctr[1], z0 + hneed + 40]) + span + zone
    ids = {id(e) for e in leaves}
    cands = [s for s in W.grid.query(lo, hi, mask=vmap.MASK_PLAYER) if not (s.group is not None and id(s.group) in ids) and W.active(s)] + leaf_solids
    base = np.array([ctr[0], ctr[1], z0])

    def blocked(top, depth):
        """[(a, b, solid)] intervals along the door axis blocked between step and top within depth of the door."""
        half = np.array([span, depth, (top - step) / 2])
        cc = base + np.array([0, 0, step + (top - step) / 2])
        out = []
        for s in cands:
            if isinstance(s, vmap.DispMesh):
                corners = np.array([[x, y, z] for x in (-span, span) for y in (-depth, depth) for z in (-half[2], half[2])]) @ R + cc
                blo, bhi = corners.min(0), corners.max(0)
                tris = vmap.near_tris(s.verts, s.tris, blo, bhi)
                if not len(tris):
                    continue
                tv = (s.verts[tris] - cc) @ R.T
                hit = vmap.tris_box_overlap(tv, np.array([span, depth - 0.5, half[2] - 0.5]))
                if hit.any():
                    ht = tv[hit]
                    out.append((max(float(ht[:, 0].min()), -span), min(float(ht[:, 0].max()), span), s))
                continue
            v = s.vertices()
            if not len(v):
                continue
            lv = (v - cc) @ R.T
            if (lv[:, 1].min() >= depth - 0.5) or (lv[:, 1].max() <= -depth + 0.5) or (lv[:, 2].min() >= half[2] - 0.5) or (lv[:, 2].max() <= -half[2] + 0.5):
                continue
            # clip the solid to the slab (a wall crossing it at an angle blocks only where it is inside the slab)
            n_l = s.planes[:, :3] @ R.T
            d_l = s.planes[:, 3] - s.planes[:, :3] @ cc
            slab = np.array([[1, 0, 0, span], [-1, 0, 0, span], [0, 1, 0, depth - 0.5], [0, -1, 0, depth - 0.5],
                             [0, 0, 1, half[2] - 0.5], [0, 0, -1, half[2] - 0.5]], float)
            cv = vmap.plane_vertices(np.vstack([np.c_[n_l, d_l], slab]))
            if not len(cv):
                continue
            out.append((max(cv[:, 0].min(), -span), min(cv[:, 0].max(), span), s))
        return out

    def widest(iv):
        iv = sorted(iv, key=lambda x: x[0])
        best, at, cur = 0.0, 0.0, -span
        for a, b, _ in iv:
            if a > cur and a - cur > best:
                best, at = a - cur, (a + cur) / 2
            cur = max(cur, b)
        if span - cur > best:
            best, at = span - cur, (span + cur) / 2
        return best, at
    iv = blocked(hneed, 2) + blocked(min(hneed, step + PLAYER_H), zone)
    w, at = widest(iv)
    hits = [solid_ref(s) for a, b, s in iv if abs((a + b) / 2 - at) < w / 2 + (b - a) / 2 + 16][:8]
    top_ok = 0.0
    for top in np.arange(hneed, step + 4, -4):
        near = [(a, b, s) for a, b, s in blocked(top, 2) if a < at + 16 and b > at - 16]
        if not near or widest(near)[0] >= 32:
            top_ok = top
            break
    return w, top_ok, hits


def check_corridors(c, md, design, W):
    import vmap
    rep = c.rep
    if not design.corridors():
        rep.inapplicable("W4", "完整设计空间母表没有 corridor 类型空间")
        return
    cmin, smin, hmin = float(c.dec("corridor_min")), float(c.dec("squeeze_min")), float(c.dec("headroom_min"))
    step = float(c.dec("step_max"))
    for key, r, z, squeeze, sid, st in design.corridors():
        u0, v0, u1, v1 = min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])
        long_u = (u1 - u0) >= (v1 - v0)
        a = np.array(design.s_xy(st, u0, v0))
        bpt = np.array(design.s_xy(st, u1 if long_u else u0, v0 if long_u else v1))
        cpt = np.array(design.s_xy(st, u0 if long_u else u1, v1 if long_u else v0))
        along, across = bpt - a, cpt - a
        L, Wd = np.linalg.norm(along), np.linalg.norm(across)
        if L < 64 or Wd < 8:
            continue
        need = min(smin if squeeze else cmin, Wd - 2)
        R = np.vstack([np.r_[across / Wd, 0], np.r_[along / L, 0], [0, 0, 1.0]])
        bad = None
        for k in np.arange(32, L - 31, 48):
            rep.ran("W4")
            p = a + along / L * k
            fl = W.floor_near(np.array([*(p + across / 2), z]), dz=40, stand=False)
            z0 = fl[2] if fl else z
            cands = W.grid.query(np.r_[np.minimum(p, p + across) - 4, z0], np.r_[np.maximum(p, p + across) + 4, z0 + hmin], mask=vmap.MASK_PLAYER, keep=W.active)
            ok = False
            for off in np.arange(need / 2, Wd - need / 2 + 1, 4):
                cc = np.r_[p + across / Wd * off, z0 + step + (hmin - step) / 2]
                if not any(obb_hits(cc, R, np.array([need / 2, 8, (hmin - step) / 2]), s) for s in cands):
                    ok = True
                    break
            if not ok:
                hits = []
                for s in cands:
                    if obb_hits(np.r_[p + across / 2, z0 + step + (hmin - step) / 2], R, np.array([Wd / 2 - 1, 8, (hmin - step) / 2]), s):
                        r_ = solid_ref(s)
                        if r_ not in hits:
                            hits.append(r_)
                bad = (np.r_[p + across / 2, z0], hits)
                break
        if bad:
            rep.add("W4", f"过道里有一处放不下 {need:.0f} 单位宽的通道（设计净宽 {Wd:.0f}）", "过道被摆件或构件挤窄，尸潮和电脑队友会卡住。",
                    "把挡在过道里的东西挪到靠墙或拿走，让出设计的净宽。", key=key, where=bad[0], extra={"blocking": bad[1][:6]})


# ---------------------------------------------------------------- logic

def check_logic(c, md, design, graph):
    import vlogic
    rep = c.rep
    f = vlogic.fgd()
    if not graph.edges:
        rep.inapplicable("L1", "完整 BSP 输出母表没有输出接线")
        rep.inapplicable("L2", "完整 BSP 输出母表没有需核对的 I/O 名称")
    if f is not None:
        from project import game_dir
        pending_fgd = [game_dir() / "bin" / "left4dead2.fgd"]
        c.rule_input_paths = getattr(c, "rule_input_paths", set())
        while pending_fgd:
            path = pending_fgd.pop().resolve()
            if path in c.rule_input_paths:
                continue
            c.rule_input_paths.add(path)
            if path.is_file():
                pending_fgd += [path.parent / rel for rel in re.findall(r'@include\s+"([^"\n]+)"', path.read_text(encoding="utf-8", errors="replace"), re.I)]
    for ed in graph.edges:
        src, out, tname, inp, param, delay, times = ed
        rep.ran("L1")
        rep.ran("L2")
        ts = graph.targets(tname, src)
        p = vmap_vec(src["origin"])
        key = design.locate(p) if design else None
        if not ts and tname.lower() not in vlogic.SPECIAL_TARGETS:
            rep.add("L1", f"{vlogic.fmt_edge(ed)}：目标 {tname} 在地图里不存在", "引擎找不到目标就什么也不做，也不报错，事件悄悄失效。",
                    "改成存在的实体名（实例里的名字会被加前缀，主图引用实例里的东西要用 @ 开头的名字）。", key=key, where=p, entity=ent_ref(src))
            continue
        if f is None:
            rep.uncovered("L2", vlogic.fmt_edge(ed), "缺实际 FGD 输入，I/O 名称未核验")
            continue
        io = vlogic.io_names(src["classname"].lower())
        if io is None:
            rep.uncovered("L2", vlogic.fmt_edge(ed), "输出实体类的 FGD I/O 名称未覆盖")
        if io and out not in io[1]:
            rep.add("L2", f"{src['classname']} 没有输出 {out}（{vlogic.fmt_edge(ed)}）", "FGD 里没有的输出永远不会触发。",
                    f"改成这个类有的输出：{', '.join(sorted(io[1])[:12])} …", key=key, where=p, entity=ent_ref(src))
        for t in ts:
            io2 = vlogic.io_names(t["classname"].lower())
            if io2 is None:
                rep.uncovered("L2", vlogic.fmt_edge(ed), "目标实体类的 FGD I/O 名称未覆盖")
            if io2 and inp not in io2[0]:
                rep.add("L2", f"{t['classname']} {tname} 没有输入 {inp}（{vlogic.fmt_edge(ed)}）", "FGD 里没有的输入被引擎忽略。",
                        f"改成目标类有的输入：{', '.join(sorted(io2[0])[:12])} …", key=key, where=p, entity=ent_ref(src))
    if f is None:
        rep.notes.append("没找到游戏的 FGD，输出、输入名没查（L2）")
    evs = design.spec.get("events", []) if design else []
    if design and not evs:
        for cid in ("L3", "L4", "L5"):
            rep.inapplicable(cid, "完整设计事件母表没有事件要求")
    for ev in evs:
        rep.ran("L3")
        key = f"events/event/-/{ev['id']}"
        rn = vlogic.relay_name(ev["id"])
        rel_ = md.named(rn)
        if not rel_:
            rep.add("L3", f"事件 {ev['id']}（{ev.get('name', '')}）在地图里没有 relay {rn}", "G4 约定每个事件一个 @ev_ relay，触发事件就是 Trigger 它；没有它这个事件就没做。",
                    f"按 G4 第 1 条加 logic_relay {rn}，把触发物接到它，它再接事件的效果。", key=key)
            continue
        r = rel_[0]
        if not graph.into.get(id(r)):
            rep.add("L3", f"事件 {ev['id']} 的 relay {rn} 没有任何东西触发它", "没人触发的事件永远不会发生。",
                    "把设计里写的触发物（按钮、触发区、载具停车点、then）接到它。", key=key, where=vmap_vec(r["origin"]), entity=ent_ref(r))
        if not graph.outs(r):
            eff = ev.get("type") == "Effect"
            rep.add("L3", f"{'Effect ' if eff else ''}事件 {ev['id']}（{ev.get('type')}）的 relay {rn} 没有任何输出", "触发了也什么都不发生。",
                    "按事件类型接上效果（尸潮接 director，开锁接门的 Unlock，Tank 接刷怪……）；Effect 的效果在物件上时，给 relay 接一条到那个物件。",
                    key=key, where=vmap_vec(r["origin"]), entity=ent_ref(r), severity="WARN" if eff else "FAIL")
    if design:
        check_order(c, md, design, graph)
    for ev in evs:
        rel_ = md.named(vlogic.relay_name(ev["id"]))
        if not rel_:
            continue
        rep.ran("L5")
        reach_inputs = downstream_inputs(graph, rel_[0])
        key = f"events/event/-/{ev['id']}"
        t = ev.get("type")
        if t in ("PanicEvent", "ScriptedPanicEvent", "Alarm") and not ({"panicevent", "forcepanicevent", "scriptedpanicevent", "beginscript"} & {i for _, i in reach_inputs}):
            rep.add("L5", f"{t} 事件 {ev['id']} 触发后没有让导演出尸潮（没有接到 info_director 的 PanicEvent / ForcePanicEvent / ScriptedPanicEvent）",
                    "原版的尸潮由 info_director 的 PanicEvent 或 ScriptedPanicEvent 发起。", "从 relay 接到 info_director 的对应输入。", key=key, entity=ent_ref(rel_[0]))
        if t == "UnlockDoor" and ev.get("door"):
            sid, _, did = ev["door"].partition("/")
            doors = [e for e in md.ents if e["classname"].lower() in REAL_CLASSES["event_door"] and vlogic.matches(e["targetname"], sid, did)]
            got = {id(e) for e, i in reach_inputs if i in ("unlock", "open", "openawayfrom", "setposition", "toggle")}
            if doors and not any(id(d) in got for d in doors):
                rep.add("L5", f"开锁事件 {ev['id']} 没有开到门 {ev['door']}（{', '.join(d['targetname'] for d in doors)}）", "设计说这个事件开这扇门。",
                        "从 relay 接到这扇门的 Unlock（必要时再 Open）。", key=key, entity=ent_ref(doors[0]))
            elif not doors:
                rep.add("L5", f"开锁事件 {ev['id']} 要开的门 {ev['door']} 在地图里找不到（名字应为 {sid}-{did}）", "找不到门就开不了。",
                        "门的实体名按约定写成 <结构体>-<门 id>。", key=key)
    try:
        van = vlogic.vanilla_classes(str(root() / "build" / "_verify_cache"))
    except Exception as e:
        van = None
        rep.notes.append(f"读不了原版地图，L6 没查（{type(e).__name__}）")
    if van:
        allowed = {x.lower() for x in c.dec("verify_allow_classes")}
        seen = {}
        for e in md.ents:
            seen.setdefault(e["classname"].lower(), e)
        rep.ran("L6", len(seen))
        for cls, e in sorted(seen.items()):
            if cls not in van and cls not in allowed and cls != "worldspawn":
                rep.add("L6", f"实体类型 {cls} 原版战役没有用过（例：{e['targetname'] or e['hammerid']}）",
                        "FGD 里有不等于在 L4D2 里能正常工作（引擎留着早期游戏的类型）。", "换成原版用过的类型；确实要用，写理由并加进 decisions.json 的 verify_allow_classes。",
                        key=design.locate(vmap_vec(e["origin"])) if design else None, where=vmap_vec(e["origin"]), entity=ent_ref(e), severity="WARN")


def downstream_inputs(graph, ent, depth=12):
    out, seen, stack = [], set(), [(ent, 0)]
    while stack:
        e, d = stack.pop()
        if id(e) in seen or d > depth:
            continue
        seen.add(id(e))
        for ed in graph.outs(e):
            for t in graph.targets(ed[2], e):
                out.append((t, ed[3]))
                stack.append((t, d + 1))
    return out


def check_order(c, md, design, graph):
    """Design causes vs the map's causes (L4).

    For each event E the design says what may cause it: objects that fire it (fires; an event door fires through
    its door entity), the event whose then is E, a vehicle stop or pass, a passage. Walking the map's output graph
    back from E's relay through relays, counters and movers reaches the entities that start a chain (a button, a
    trigger, a door, a breakable, a path_track, logic_auto). Every such start must be the map entity of one of E's
    design causes or the relay of a design cause event; anything else fires E early or wrongly.

    Once-only outputs (times 1, trigger_once, relays marked 'only trigger once') reached from the chains of two
    different design elements are used up by whichever happens first; the later one then does nothing."""
    import vlogic
    rep = c.rep
    causes = {}
    for key, owner, o, p, lv in design.objects():
        for ev in o.get("fires", []) or []:
            causes.setdefault(ev, []).append((owner, o["id"], key))
            if o.get("door"):
                causes[ev].append((owner, o["door"].split("/")[-1], key))
        if o.get("kind") == "vehicle":
            for s in (o.get("stops") or []) + (o.get("passes") or []):
                for ev in s.get("fires", []) or []:
                    causes.setdefault(ev, []).append((owner, o["id"], key))
    for aid, a in design.areas.items():
        for ps in a["data"].get("passages", []):
            for ev in ps.get("fires", []) or []:
                causes.setdefault(ev, []).append((aid, ps["id"], f"{aid}/passage/-/{ps['id']}"))
    then_of = {}
    for ev in design.spec.get("events", []):
        if ev.get("then"):
            then_of.setdefault(ev["then"], []).append(ev["id"])
            # 'then' follows the end of the event: what ends it (until button:X / door:X) causes the next one too
            kind_, _, tgt = (ev.get("until") or "").partition(":")
            if kind_ in ("button", "door") and tgt:
                for key, owner, o, p, lv in design.objects():
                    if o["id"] == tgt or o.get("door", "").split("/")[-1] == tgt.split("/")[-1]:
                        causes.setdefault(ev["then"], []).append((owner, o["id"], key))
                        if kind_ == "door":
                            causes[ev["then"]].append((owner, tgt.split("/")[-1], key))
    relays = {vlogic.relay_name(e["id"]).lower(): e["id"] for e in design.spec.get("events", [])}
    trains = vlogic.train_paths(md)
    for ev in design.spec.get("events", []):
        eid = ev["id"]
        rr = md.named(vlogic.relay_name(eid))
        if not rr:
            continue
        rep.ran("L4")
        allowed_rel = {vlogic.relay_name(x).lower() for x in then_of.get(eid, [])}
        allowed_obj = causes.get(eid, [])
        if not allowed_rel and not allowed_obj:
            continue
        cause_pts = [p for key, owner, o, p, lv in design.objects() for own, oid, k in allowed_obj if k == key and p is not None]

        def is_cause(e, depth=0):
            n = e["targetname"].lower()
            if n in allowed_rel:
                return True
            if id(e) in trains:  # a path_track of a vehicle counts as the vehicle, and as the object it reaches
                if any(np.linalg.norm(vmap_vec(e["origin"])[:2] - q[:2]) < 300 for q in cause_pts):
                    return True
                n = trains[id(e)]["targetname"].lower()
            if any(vlogic.matches(n, own, oid) for own, oid, _ in allowed_obj):
                return True
            # an entity a player uses or touches right at the design cause is that cause even when it is not named
            # by the convention (I1 / E1 ask for the name); one far from it is not
            if e["classname"].lower() in USABLE + ("trigger_once", "trigger_multiple", "func_breakable", "prop_car_alarm") and \
                    any(np.linalg.norm(vmap_vec(e["origin"])[:2] - q[:2]) < 128 for q in cause_pts):
                return True
            # a trigger or button that starts disabled (or locked) and is switched on only by a cause is a gate
            # that waits for the cause plus something else (everyone aboard): allowed
            if depth < 2 and (e["startdisabled"] == "1" or int(e["spawnflags"] or 0) & 2048):
                ons = [ed for ed in graph.into.get(id(e), []) if ed[3] in ("enable", "unlock", "toggle")]
                if ons and all(all(is_cause(org, depth + 1) or org["targetname"].lower() in allowed_rel
                                   for org, _ in vlogic.chain_origins(graph, ed[0], lambda x: is_cause(x, depth + 1)) or [(ed[0], [])])
                               for ed in ons):
                    return True
            return False

        def stop(e):
            return is_cause(e) or e["targetname"].lower() in relays
        for origin, path in vlogic.chain_origins(graph, rr[0], stop):
            if is_cause(origin):
                continue
            n = origin["targetname"].lower()
            if n in relays and relays[n] != eid:
                what = f"设计事件 {relays[n]}"
            elif origin["classname"].lower() == "logic_auto":
                what = "地图一载入"
            else:
                what = f"{origin['classname']} {origin['targetname'] or origin['hammerid']}"
            chain = " ；".join(vlogic.fmt_edge(ed) for ed in reversed(path))
            want = "、".join([f"{o}/{i}" for o, i, _ in allowed_obj] + [f"事件 {x}" for x in then_of.get(eid, [])])
            rep.add("L4", f"事件 {eid}（{ev.get('name', '')}）会被 {what} 触发，设计里触发它的是 {want}；链路：{chain}",
                    "事件提前或被别的东西触发，玩法顺序乱掉（例：多步互动的第一步就触发了最后的结果、要等人上车的地方不等人）；一次性的输出被提前用掉后，真正该触发时什么也不发生。",
                    f"去掉这条链路，只让 {want} 触发 {vlogic.relay_name(eid)}；要等多个条件时用 logic_branch 或 math_counter 汇合。",
                    key=f"events/event/-/{eid}", where=vmap_vec(origin["origin"]), entity=ent_ref(origin))
            break
    obj_names = [(own, o["id"], key) for key, own, o, p, lv in design.objects()]
    obj_names += [(own, o["door"].split("/")[-1], key) for key, own, o, p, lv in design.objects() if o.get("door")]

    def ident(e):
        n = e["targetname"].lower()
        if n in relays:
            return f"事件 {relays[n]}"
        if id(e) in trains:
            n = trains[id(e)]["targetname"].lower()
        for own, oid, key in obj_names:
            if vlogic.matches(n, own, oid):
                return key
        return e["targetname"] or f"{e['classname']} #{e['hammerid']}"
    seen = set()
    for ed in graph.edges:
        once = ed[6] == 1 or ed[0]["classname"].lower() == "trigger_once" or (ed[0]["classname"].lower() == "logic_relay" and int(ed[0]["spawnflags"] or 0) & 1)
        if not once or id(ed[0]) in seen:
            continue
        users = {}
        for origin, path in vlogic.chain_origins(graph, ed[0], lambda e: e["targetname"].lower() in relays):
            users.setdefault(ident(origin), origin)
        if len(users) > 1:
            seen.add(id(ed[0]))
            rep.ran("L4")
            rep.add("L4", f"只触发一次的 {vlogic.fmt_edge(ed)} 被 {len(users)} 个不同的设计元素共用：{', '.join(sorted(users))}",
                    "谁先发生谁用掉它，后发生的那条链路到这里就断了。", "每个设计元素用自己的输出，或去掉“只触发一次”。",
                    key=design.locate(vmap_vec(ed[0]["origin"])), where=vmap_vec(ed[0]["origin"]), entity=ent_ref(ed[0]))


# ---------------------------------------------------------------- interaction, entities, level

def element_ents(md, owner, eid):
    import vlogic
    return [e for e in md.ents if e["targetname"] and vlogic.matches(e["targetname"], owner, eid)]


def needs_use(o):
    """Existing design semantics: breakable clutter fires on break, other firing clutter on use."""
    return o.get("kind") in ("button", "elevator") or (
        o.get("kind") == "clutter_block" and bool(o.get("fires")) and o.get("breakable") is not True)


def check_interact(c, md, design, W, reach, sim, graph):
    import vmap
    rep = c.rep
    if not any(e["classname"].lower().startswith(("prop_door", "func_door")) and int(e["spawnflags"] or 0) & 2048 for e in md.ents):
        rep.inapplicable("I2", "完整 BSP 实体母表没有开局锁定的门")
    uncovered_i1 = {r.get("object") for r in rep.coverage.get("I1", []) if r.get("state") == "unsupported"}
    for key, owner, o, p, lv in design.objects():
        if not needs_use(o):
            continue
        rep.object_checked("I1", key)
        use = [e for e in element_ents(md, owner, o["id"]) if e["classname"].lower() in USABLE]
        if not use:
            near = [e for e in md.ents if e["classname"].lower() in USABLE and p is not None and np.linalg.norm(vmap_vec(e["origin"]) - p) < 256]
            rep.add("I1", f"{key} 要玩家按（{(o.get('what') or '')[:40]}），地图里没有按约定命名的按钮（名字是 {owner}-{o['id']} 或 {o['id']}，可加 _后缀）"
                    + (f"；附近有 {', '.join(e['classname'] + ' ' + (e['targetname'] or '?') for e in near[:3])}，如果就是它，改成约定的名字" if near else ""),
                    "kit verify 靠名字把地图和设计对上；对不上就查不了它按不按得到、触发的对不对。", "做出按钮并按 references/verify.md 的命名约定命名。", key=key, where=p)
            continue
        if all(use_from(W, md, e, reach) is None for e in use):
            # If the area's walkable search domain was not covered, inability to reach/use from the partial
            # search domain cannot prove an in-map failure; keep the object conservatively uncovered only.
            if key in uncovered_i1:
                continue
            e = use[0]
            lo, hi = ent_box(md, e)
            near = []
            for s in W.grid.query(lo - USE_RADIUS, hi + USE_RADIUS, mask=vmap_mask(), keep=W.active):
                if isinstance(s, vmap.DispMesh) and not s.has_tris_near(lo - 8, hi + 8):
                    continue
                if s.group is not e and (s.lo <= hi + 8).all() and (s.hi >= lo - 8).all():
                    r_ = solid_ref(s)
                    if r_ not in near:
                        near.append(r_)
            rep.add("I1", f"{key} 的按钮 {e['targetname']} 从玩家能站的地方按不到（站位离它不超过 {USE_RADIUS:.0f} 单位、视线不被挡的位置一个也没有）",
                    "按不到就等于没有：原版的按钮都在玩家站着伸手够得到、前面没有遮挡的地方。",
                    "把按钮挪到玩家站得到的一侧，挡在前面的东西（下面列出）让开；被实心阻挡体压住的改成阻挡体不盖住按钮。",
                    key=key, where=(lo + hi) / 2, entity=ent_ref(e), extra={"covering": near[:6]})
    for e in md.ents:
        cls = e["classname"].lower()
        if not cls.startswith(("prop_door", "func_door")) or not (int(e["spawnflags"] or 0) & 2048):
            continue
        rep.ran("I2")
        if id(e) in sim.unlocked:
            continue
        dk = door_key(design, e)
        if dk and dk[1] in ("blocked", "locked"):
            continue
        p = vmap_vec(e["origin"])
        key = dk[0] if dk else (design.locate(p) if design else None)
        ins = [ed for ed in graph.into.get(id(e), []) if ed[3] in ("unlock", "open", "openawayfrom")]
        if not ins:
            rep.add("I2", f"门 {e['targetname'] or e['hammerid']} 出生锁着，地图里没有任何东西开它的锁", "锁着又没有开锁路径的门永远打不开。",
                    "设计里这扇门是 open 就别锁；是事件门就从开锁事件的 relay 接 Unlock。", key=key, where=p, entity=ent_ref(e))
        else:
            srcs = ", ".join(sorted({ed[0]["targetname"] or ed[0]["classname"] for ed in ins}))
            rep.add("I2", f"门 {e['targetname'] or e['hammerid']} 出生锁着，开锁的 {srcs} 在玩家走得到、按得到的范围里没有被触发",
                    "开锁路径存在但玩家触发不了（按钮按不到、触发区在走不到的地方、前置事件没发生），门还是打不开。",
                    "顺着开锁的链路查：触发物玩家够不够得着、前置事件能不能发生。", key=key, where=p, entity=ent_ref(e))


def door_key(design, e):
    import vlogic
    if not design:
        return None
    for key, ctr, t, w, h, z, state, kind, sid, dr in design.doors():
        if vlogic.matches(e["targetname"], sid, dr["id"]):
            return key, state
    return None


def check_entities(c, md, design):
    import vlogic
    rep = c.rep
    if not any(o.get("kind") == "vehicle" for _, _, o, _, _ in design.objects()):
        rep.inapplicable("E2", "完整设计对象母表没有 vehicle 路径要求")
    for key, owner, o, p, lv in design.objects():
        kind = o.get("kind")
        need = REAL_CLASSES.get(kind)
        if kind == "clutter_block" and o.get("breakable"):
            need = ("func_breakable", "prop_physics", "prop_physics_override", "prop_dynamic", "prop_dynamic_override", "func_brush")
        if not need:
            continue
        ents = element_ents(md, owner, o["id"])
        if kind in ("saferoom_door", "event_door") and o.get("door"):
            ents += element_ents(md, owner, o["door"].split("/")[-1])
        rep.ran("E1")
        real = [e for e in ents if e["classname"].lower() in need]
        if kind in ("elevator", "vehicle"):
            real = [e for e in real if any(s.group is e for s in md.solids())]
        if not real:
            have = ", ".join(sorted({f"{e['classname']} {e['targetname']}" for e in ents}))[:200] or "没有"
            rep.add("E1", f"{key}（{kind}：{(o.get('what') or '')[:40]}）在地图里没有对应的实体；要的是 {' / '.join(need)}，现在有：{have}",
                    "做不出的玩法实体不得换成静态模型、实心外壳或行为不同的实体（G4 第 8 条）：玩家以为能用，实际不能。",
                    "做成会动、有碰撞的对应实体并按约定命名；做不出就写进 gaps.json 交回，不要替代。", key=key, where=p,
                    entity=ent_ref(ents[0]) if ents else None)
        elif kind == "vehicle":
            check_vehicle_path(c, md, design, key, o, real[0], owner)


def check_vehicle_path(c, md, design, key, o, train, owner):
    import vmap
    rep = c.rep
    rep.ran("E2")
    path, seen, nm = [], set(), train["target"]
    while nm and nm.lower() not in seen:
        seen.add(nm.lower())
        pt = md.named(nm)
        if not pt:
            break
        path.append(vmap.vec(pt[0]["origin"]))
        nm = pt[0]["target"]
    if len(path) < 2:
        rep.add("E2", f"载具 {train['targetname']} 没有 path_track 链", "func_tracktrain 没有路线就不会动。", "按设计路线放 path_track 并首尾相接。",
                key=key, entity=ent_ref(train))
        return
    a = design.areas.get(owner)
    want = o.get("path_m") or o.get("path")
    if isinstance(want, str) and a:
        rt = a["data"].get("route", {})
        want = rt.get("main") if want == "route:main" else next((x["path"] for x in rt.get("alts", []) if f"route:{x.get('name')}" == want), None)
    if not isinstance(want, list):
        return
    P = np.array(path)
    tol = float(c.dec("vehicle_path_tol_u"))
    for i, (x, y) in enumerate(want):
        q = design.area_pt(x, y)
        d = segdist(P[:, :2], q[:2])
        if d > tol:
            rep.add("E2", f"载具 {train['targetname']} 的路线离设计路线第 {i + 1} 点 {d * 0.0254:.1f} m（容差 {tol * 0.0254:.1f} m）",
                    "车要沿设计路线开，停车点和触发点都在那条线上。", "按设计路线重放 path_track。", key=key, where=q, entity=ent_ref(train))
            break


def segdist(P, q):
    best = 1e18
    for a, b in zip(P[:-1], P[1:]):
        ab = b - a
        t = np.clip(((q - a) @ ab) / (ab @ ab or 1), 0, 1)
        best = min(best, float(np.linalg.norm(a + ab * t - q)))
    return best


def find_map(name):
    for p in (root() / "build").glob(f"*/{name}.bsp"):
        return p
    p = root() / "build" / f"{name}.bsp"
    return p if p.exists() else None


SUPPLY_FGD_MODELS = {
    "upgrade_ammo_explosive": "models/props/terror/exploding_ammo.mdl",
    "upgrade_ammo_incendiary": "models/props/terror/incendiary_ammo.mdl",
    "upgrade_laser_sight": "models/w_models/Weapons/w_laser_sights.mdl",
    "weapon_pistol_spawn": "models/w_models/Weapons/w_pistol_a.mdl",
    "weapon_pistol_magnum_spawn": "models/w_models/Weapons/w_desert_eagle.mdl",
    "weapon_smg_spawn": "models/w_models/Weapons/w_smg_uzi.mdl",
    "weapon_pumpshotgun_spawn": "models/w_models/Weapons/w_shotgun.mdl",
    "weapon_autoshotgun_spawn": "models/w_models/Weapons/w_autoshot_m4super.mdl",
    "weapon_rifle_spawn": "models/w_models/Weapons/w_rifle_m16a2.mdl",
    "weapon_hunting_rifle_spawn": "models/w_models/Weapons/w_sniper_mini14.mdl",
    "weapon_smg_silenced_spawn": "models/w_models/Weapons/w_smg_a.mdl",
    "weapon_shotgun_chrome_spawn": "models/w_models/Weapons/w_pumpshotgun_A.mdl",
    "weapon_shotgun_spas_spawn": "models/w_models/Weapons/w_shotgun_spas.mdl",
    "weapon_rifle_desert_spawn": "models/w_models/Weapons/w_rifle_B.mdl",
    "weapon_rifle_ak47_spawn": "models/w_models/Weapons/w_rifle_ak47.mdl",
    "weapon_sniper_military_spawn": "models/w_models/Weapons/w_sniper_military.mdl",
    "weapon_chainsaw_spawn": "models/weapons/melee/w_chainsaw.mdl",
    "weapon_grenade_launcher_spawn": "models/w_models/weapons/w_grenade_launcher.mdl",
    "weapon_rifle_m60_spawn": "models/w_models/Weapons/w_m60.mdl",
    "weapon_smg_mp5_spawn": "models/w_models/Weapons/w_smg_mp5.mdl",
    "weapon_rifle_sg552_spawn": "models/w_models/Weapons/w_rifle_sg552.mdl",
    "weapon_sniper_awp_spawn": "models/w_models/Weapons/w_sniper_awp.mdl",
    "weapon_sniper_scout_spawn": "models/w_models/Weapons/w_sniper_scout.mdl",
    "weapon_pipe_bomb_spawn": "models/w_models/weapons/w_eq_pipebomb.mdl",
    "weapon_molotov_spawn": "models/w_models/weapons/w_eq_molotov.mdl",
    "weapon_vomitjar_spawn": "models/w_models/weapons/w_eq_bile_flask.mdl",
    "weapon_first_aid_kit_spawn": "models/w_models/weapons/w_eq_Medkit.mdl",
    "weapon_pain_pills_spawn": "models/w_models/weapons/w_eq_painpills.mdl",
    "weapon_adrenaline_spawn": "models/w_models/weapons/w_eq_adrenaline.mdl",
    "weapon_defibrillator_spawn": "models/w_models/weapons/w_eq_defibrillator.mdl",
    "weapon_gascan_spawn": "models/props_junk/gascan001a.mdl",
    "weapon_upgradepack_incendiary_spawn": "models/w_models/weapons/w_eq_incendiary_ammopack.mdl",
    "weapon_upgradepack_explosive_spawn": "models/w_models/weapons/w_eq_explosive_ammopack.mdl",
    "weapon_first_aid_kit": "models/w_models/weapons/w_eq_Medkit.mdl",
    "weapon_grenade_launcher": "models/w_models/weapons/w_grenade_launcher.mdl",
    "weapon_scavenge_item_spawn": "models/props_junk/gascan001a.mdl",
    "weapon_spawn": "models/w_models/Weapons/w_rifle_m16a2.mdl",
    "weapon_ammo_spawn": "models/props/terror/ammo_stack.mdl",
}
SUPPLY_PLACEMENT_ENTITIES = set(SUPPLY_FGD_MODELS) | {"weapon_item_spawn", "upgrade_spawn", "weapon_melee_spawn"}
SUPPLY_PHYSICS_CAPABLE = SUPPLY_PLACEMENT_ENTITIES - {
    "weapon_item_spawn", "upgrade_ammo_explosive", "upgrade_ammo_incendiary", "upgrade_laser_sight"
}


def check_supply(c, md, design):
    """S1: every designed item_spawn (special/easter_egg aside, or checked if placed) has matching supply entities
    near its designed point whose total count reaches the designed count."""
    import fmt
    rep = c.rep
    if not design:
        return
    r_u = float(c.dec("supply_match_r_u"))
    sp_ents = [(e, vmap_vec(e["origin"])) for e in md.ents if e["classname"].lower() in fmt.SUPPLY_ENTITIES]
    for key, owner, o, p, lv in design.objects():
        if o.get("kind") != "item_spawn" or p is None:
            continue
        items = o.get("items") or []
        if not items:
            continue
        rep.ran("S1")
        near = [(e, pos) for e, pos in sp_ents if np.linalg.norm(pos[:2] - p[:2]) <= r_u and abs(pos[2] - p[2]) <= 96.0]
        by_item = []
        for it in items:
            want_ent = str(it.get("entity") or "")
            want_opt = str(it.get("options") or "")
            want_n = int(it.get("count", 1))
            have = sum(fmt.ent_supply_raw_count(e) for e, _ in near if fmt.ent_matches_item(e, want_ent, want_opt))
            by_item.append((it, want_n, have))
        if o.get("pick"):
            ok_all = any(have >= want_n for _, want_n, have in by_item)
        else:
            ok_all = all(have >= want_n for _, want_n, have in by_item)
        if not ok_all:
            parts = []
            for it, wn, hv in by_item:
                if hv < wn:
                    opt_s = f"({it.get('options')})" if it.get("options") else ""
                    parts.append(f"{it.get('entity')}{opt_s} 要 {wn} 个、地图有 {hv} 个")
            miss = "；".join(parts)
            found = ", ".join(sorted({f"{e['classname']}({fmt.ent_supply_raw_count(e)})" for e, _ in near})) or "附近没有补给实体"
            rep.add("S1", f"{key} 设计要求的补给在地图里不够或缺失（{miss}）",
                    "设计里安全屋、大事件前和路线上的补给刷点（weapon_*_spawn、weapon_spawn 等）数量和种类要按设计做进地图。",
                    f"在设计点位 {r_u:.0f} u 内放齐对应类名的补给实体并设好 count（当前附近：{found}）。", key=key, where=p)


def melee_model(md, e):
    """Resolve the selected melee script's third-person model, without guessing a random selection."""
    import re
    import vlogic
    from srctools import Keyvalues
    from srctools.keyvalues import KeyValError
    name = (e["melee_weapon"] or "").strip().lower()
    if not name:
        f = vlogic.fgd()
        if f is None or "weapon_melee_spawn" not in f.entities:
            return None, "缺 melee_weapon 且无法读取 FGD 默认值"
        name = str(f["weapon_melee_spawn"].kv["melee_weapon"].default).strip().lower()
    if name in ("any", "random"):
        return None, f"melee_weapon={name} 为随机选择，无法确定世界模型"
    if "," in name:
        return None, f"melee_weapon={name} 包含多个名称，无法确定世界模型"
    if not re.fullmatch(r"[a-z0-9_]+", name):
        return None, f"melee_weapon={name!r} 不是可解析的单个脚本名称"
    path = f"scripts/melee/{name}.txt"
    data = md.content.read(path)
    if data is None:
        return None, f"melee_weapon={name} 的脚本 {path} 不存在或未覆盖"
    try:
        kv = Keyvalues.parse(data.decode("utf-8-sig"), path).find_key("MeleeWeaponData")
        model = kv["playermodel", ""].strip()
    except (ValueError, LookupError, UnicodeError, KeyValError) as exc:
        return None, f"近战脚本 {path} 无法解析：{exc}"
    if not model.lower().endswith(".mdl"):
        return None, f"近战脚本 {path} 缺有效 playermodel 世界模型"
    return model, ""


def check_supply_support(c, md, design):
    """S2: every weapon/supply/upgrade spawn entity must rest on a real visible surface (floor, table, shelf, crate),
    not floating or sunk. Physics drop (spawnflags & 1 on FGD-capable classes) only relaxes floating when a real
    landing surface exists within 96 u below."""
    import vmap
    rep = c.rep
    snap = float(c.dec("ground_snap_tol_u"))
    sp_ents = [e for e in md.ents if e["classname"].lower() in SUPPLY_PLACEMENT_ENTITIES]
    if not sp_ents:
        return
    vis = md.visible_models()
    terrain = md.displacements()
    brushes = [s for s in md.solids() if s.src.get("kind") in ("brush", "brush_entity") and s.contents & vmap.C_SOLID
               and not (s.src.get("materials") and all(str(t).lower().startswith("tools/") for t in s.src["materials"]))]
    g_brush = vmap.Grid(brushes, 256)
    meshes = vis + terrain
    g_mesh = vmap.Grid([vmap.Solid(vmap.axial(m["lo"], m["hi"]), m["lo"], m["hi"], 0, m["src"]) for m in meshes], 128)
    is_brush = lambda x: isinstance(x, vmap.Solid)  # noqa: E731
    label = lambda x: "结构" if is_brush(x) else "地形" if x.get("terrain") else str(x["src"].get("model"))  # noqa: E731
    ref = lambda x: solid_ref(x) if is_brush(x) else {k: v for k, v in x["src"].items() if v not in (None, "", [])}  # noqa: E731

    def spans(x, P, axis):
        if is_brush(x):
            return vmap.solid_spans(x, P, axis)
        pad = np.array([1e5 if k == axis else 1.0 for k in range(3)])
        T = vmap.near_tris(x["verts"], x["tris"], P.min(0) - pad, P.max(0) + pad)
        return vmap.mesh_spans(x["verts"], T, P, axis, x["lo"][axis])

    for e in sp_ents:
        rep.ran("S2")
        cls = e["classname"].lower()
        o = vmap.vec(e["origin"])
        M = vmap.rot(e["angles"] or "0 0 0")
        if cls == "weapon_melee_spawn":
            mdl_key, reason = melee_model(md, e)
            if reason:
                rep.uncovered("S2", str(ent_ref(e)) + " @ " + e["origin"], reason)
                continue
        else:
            mdl_key = e["model"] if (e["model"] or "").lower().endswith(".mdl") else SUPPLY_FGD_MODELS.get(cls)
        mi = md.content.model(mdl_key) if mdl_key else None
        if cls == "weapon_melee_spawn" and not (mi and "broken" not in mi and mi.get("mesh") and len(mi["mesh"][1])):
            rep.uncovered("S2", str(ent_ref(e)) + " @ " + e["origin"], f"近战世界模型 {mdl_key} 无可解析可见网格，无法计算底面")
            continue
        mesh_obj = None
        if mi and "broken" not in mi and mi.get("mesh") and len(mi["mesh"][1]):
            V, T = mi["mesh"]
            W = V @ M + o
            used = W[np.unique(T)]
            lo, hi = used.min(0), used.max(0)
            bot = used[used[:, 2] <= lo[2] + 1.0]
            if len(bot) > 32:
                bot = bot[np.linspace(0, len(bot) - 1, 32).astype(int)]
            B = bot.copy()
            B[:, :2] += np.sign(used[:, :2].mean(0) - B[:, :2]) * 0.5
            mesh_obj = {"verts": W, "tris": T, "lo": lo, "hi": hi}
        else:
            lo = o + np.array([-6.0, -6.0, 0.0])
            hi = o + np.array([6.0, 6.0, 8.0])
            B = np.array([
                o,
                o + np.array([-4.0, -4.0, 0.0]),
                o + np.array([4.0, -4.0, 0.0]),
                o + np.array([-4.0, 4.0, 0.0]),
                o + np.array([4.0, 4.0, 0.0]),
            ])
        z0, height = float(lo[2]), float(hi[2] - lo[2])
        try:
            flags = int(e["spawnflags"] or 0)
        except ValueError:
            flags = 0
        physics_on = (cls in SUPPLY_PHYSICS_CAPABLE) and bool(flags & 1)
        q_lo = np.r_[lo[:2] - 1.0, z0 - 512.0]
        q_hi = np.r_[hi[:2] + 1.0, hi[2] + 1.0]
        cands = g_brush.query(q_lo, q_hi) + [meshes[b.idx] for b in g_mesh.query(q_lo, q_hi)]
        rest, sunk = [], []
        for x in cands:
            for k, sp in enumerate(spans(x, B, 2)):
                for a, b in sp:
                    if b <= z0 + snap:
                        rest.append(b)
                    elif a <= z0 + snap and (is_brush(x) or x["solid"]):
                        if b - z0 <= max(height, 4.0) + snap or (a <= z0 and b >= hi[2]):
                            sunk.append((b - z0, k, x))
        key = design.locate(o) if design else None
        if sunk and len({k for _, k, _ in sunk}) * 4 > len(B):
            d, _, sx = max(sunk, key=lambda t: t[0])
            rep.add("S2", f"补给刷点 {cls}（{mdl_key or '标准包络'}）底面陷进{label(sx)} {d:.1f} 单位（允许 {snap:.0f}）",
                    "补给刷点陷进桌面、货架或地面里，既穿模又可能导致拾取或视觉异常。",
                    "把刷点 Z 抬高到支撑物真实可见顶面（或地面）上，或按 G6 第 3 条从支撑模型重新推算高度。",
                    key=key, where=o, entity={"supply": ent_ref(e), "support": ref(sx)}, extra={"depth": round(float(d), 1)})
            continue
        if mesh_obj is not None:
            P = vmap.ray_points(lo, hi, 2)
            own = spans(mesh_obj, P, 2)
            body = max(1, sum(1 for sp in own if sp))
            pierced = None
            for x in cands:
                if not is_brush(x) and x.get("terrain"):
                    continue
                hit, lines = None, 0
                for k, sp in enumerate(spans(x, P, 2)):
                    found = False
                    for a, b in sp:
                        if b - a >= 0.25 and a > z0 + snap and any(a > oa + 1 and b < ob - 1 for oa, ob in own[k]):
                            hit, found = (a, b), True
                    lines += found
                if hit and lines * 4 >= body:
                    pierced = (x, hit)
                    break
            if pierced:
                sx, (a, b) = pierced
                rep.add("S2", f"{label(sx)} 在 z {a:.0f}–{b:.0f} 横穿补给刷点 {cls}",
                        "桌面或层板从补给物件中间穿过去，通常是手写高度落在层板之间或支撑物挪动后刷点没跟着变。",
                        "放到支撑物某一层真实可见顶面上（G4/G6 规则）。",
                        key=key, where=o, entity={"supply": ent_ref(e), "support": ref(sx)})
                continue
        best = max(rest) if rest else None
        gap = z0 - best if best is not None else None
        if physics_on:
            if gap is None or gap > 96.0:
                rep.add("S2", (f"补给刷点 {cls} 即使开了物理下落（spawnflags={flags}），下方最近落点也在 {gap:.1f} 单位以下（超 96 u）"
                               if gap is not None else f"补给刷点 {cls} 下方 512 单位内没有可落地的可见表面"),
                        "落差过大或下方没有支撑地面/桌面，物品会掉进深坑或穿出预期位置。",
                        "放到下方真实可见承载面上，或确保下方 96 u 内有地面/桌面落点。",
                        key=key, where=o, entity=ent_ref(e), extra={"gap": round(float(gap), 1) if gap is not None else None})
        elif gap is None or gap > snap:
            rep.add("S2", (f"补给刷点 {cls}（spawnflags={flags}，未开物理下落）悬空，底面离下方最近承载面高 {gap:.1f} 单位（允许 {snap:.0f}）"
                           if gap is not None else f"补给刷点 {cls} 下方 512 单位内没有承载面"),
                    "L4D2 武器/补给刷点在未开启物理下落（spawnflags=1）时进游戏会一直浮在半空，例如按桌面高度摆了刷点但下方没有桌子。",
                    "若有支撑家具则取支撑物真实可见层板/台面顶面高度（支撑物删了跟着删），无支撑家具则直接贴下方真实地面。",
                    key=key, where=o, entity=ent_ref(e), extra={"gap": round(float(gap), 1) if gap is not None else None})


def survivor_filter(md, name, stack=()):
    """Initial FGD activator filter result for all survivors: True, False, or unknown.

    Survivor team is 2 and classname is player. Runtime targetnames are not
    inferable from the BSP; only an unrestricted name pattern is provable.
    """
    key = name.lower()
    if key in stack:
        return None, f"过滤器 {name} 循环引用"
    matches = md.by_name.get(key, [])
    if len(matches) != 1:
        return None, f"过滤器 {name} {'找不到' if not matches else '多个同名'}"
    ent = matches[0]
    cls = ent["classname"].lower()
    try:
        negated = int(ent["Negated"] or 0)
        if negated not in (0, 1):
            raise ValueError("Negated 必须为 0/1")
        if cls == "filter_activator_team":
            team = int(ent["filterteam"] or 2)
            if team not in (2, 3):
                raise ValueError("filterteam 不是 FGD 的 2/3")
            result = team == 2
        elif cls == "filter_activator_class":
            pattern = ent["filterclass"].lower()
            if not pattern or "?" in pattern or "[" in pattern or ("*" in pattern and not (pattern.endswith("*") and pattern.count("*") == 1)):
                raise ValueError("filterclass 为空或匹配方式无法静态判定")
            result = "player".startswith(pattern[:-1]) if pattern.endswith("*") else pattern == "player"
        elif cls == "filter_activator_name":
            if ent["filtername"] != "*":
                return None, f"过滤器 {name} 的生还者运行 targetname 无法静态判定"
            result = True
        elif cls == "filter_multi":
            mode = int(ent["filtertype"] or 0)
            if mode not in (0, 1):
                raise ValueError("filtertype 必须为 0/1")
            children = [ent[f"Filter{i:02d}"] for i in range(1, 11) if ent[f"Filter{i:02d}"]]
            if not children:
                raise ValueError("filter_multi 缺子过滤器")
            values, unknown = [], []
            for child in children:
                value, why = survivor_filter(md, child, stack + (key,))
                if value is None:
                    unknown.append(why)
                else:
                    values.append(value)
            if unknown:
                return None, "；".join(unknown)
            result = all(values) if mode == 0 else any(values)
        else:
            return None, f"过滤器 {name} 类型 {cls} 无法静态判定"
    except ValueError as exc:
        return None, f"过滤器 {name} 键值无法静态判定：{exc}"
    return (not result if negated else result), ""


def check_hazard(c, md, design):
    """H1 uses true vertical touch geometry, retaining the existing 4/36u and 98% semantics."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    import watercheck
    rep = c.rep
    surfaces = {g["id"]: g for g in c.dec("ground_types")}
    hazards = {k: v["hazard"] for k, v in surfaces.items() if isinstance(v.get("hazard"), dict)}
    count = 0
    for aid, area in design.areas.items() if design else []:
        for gz in area["data"].get("ground", []):
            hz = hazards.get(gz.get("surface"))
            if not hz:
                continue
            count += 1
            key = f"{aid}/ground/-/{gz['id']}"
            rep.object_checked("H1", key)
            g_poly = watercheck.ground_poly(gz.get("polys", []), design)
            if not g_poly.is_valid or g_poly.area <= 0:
                rep.uncovered("H1", key, "缺有效地面分区几何")
                continue
            elev = gz.get("elev_m")
            if elev is None:
                elev = surfaces[gz["surface"]].get("elev_m", design.ground0)
            z = float(elev or 0) / .0254
            cls = str(hz.get("trigger") or "trigger_hurt").lower()
            if cls != "trigger_hurt":
                rep.uncovered("H1", key, "非 trigger_hurt 伤害对象语义未覆盖")
                continue
            polys, unknown = [], []
            groups = md.entity_solids(cls)
            represented = {id(e) for e, _ in groups}
            for ent in md.ents:
                if ent["classname"].lower() == cls and id(ent) not in represented:
                    unknown.append("伤害实体缺可解析 brush 模型")
            for ent, shapes in groups:
                if ent["filtername"]:
                    affects, reason = survivor_filter(md, ent["filtername"])
                    if affects is None:
                        unknown.append(reason)
                        continue
                    if not affects:
                        continue
                try:
                    flags = int(ent["spawnflags"] or 1)
                    damage = float(ent["damage"] or 0)
                    dtype = int(ent["damagetype"] or 0)
                    disabled = int(ent["StartDisabled"] or 0)
                    if not math.isfinite(damage):
                        raise ValueError("非有限伤害参数")
                except ValueError:
                    unknown.append("伤害实体参数无法解析")
                    continue
                # Clients bit 1; project may additionally require NPCs bit 2.
                required_flags = int(hz.get("spawnflags", 1))
                if disabled or flags & required_flags != required_flags or damage < float(hz.get("damage") or 0):
                    continue
                if hz.get("damagetype") is not None and dtype != int(hz["damagetype"]):
                    continue
                if any(str(ent[k] or 0) != str(hz[k]) for k in ("damagemodel", "damagecap") if k in hz):
                    continue
                for shape in shapes:
                    try:
                        if watercheck.cell(shape.planes) is None:
                            unknown.append("非有限/退化伤害凸体")
                            continue
                        hp = watercheck.touch_projection(shape, z)
                        if hp.area > 0:
                            polys.append(hp)
                    except (ValueError, watercheck.UnsupportedGeometry) as exc:
                        unknown.append(str(exc))
            if unknown:
                rep.uncovered("H1", key, "；".join(sorted(set(unknown))))
            cov_union = unary_union(polys) if polys else Polygon()
            cov = g_poly.intersection(cov_union).area / g_poly.area
            if cov < .98 and not unknown:
                gap = g_poly.difference(cov_union)
                rp = gap.representative_point()
                rep.add("H1", f"{key} 匹配伤害体在既定玩家高度仅触及 {cov:.1%}（要求 98%）",
                        "整个凸体投影和整体包围盒高度会掩盖斜体在玩家高度的缺口。",
                        "按既有参数与 hi_z > z+4u、lo_z <= z+36u 补齐有效 XY 触及；不要求每层填满。",
                        key=key, where=[rp.x, rp.y, z], extra={"coverage_xy": cov, "geometry_error_u": watercheck.ERROR_U})
            rep.runtime("H3", key, "初始伤害配置与触及仅是必要条件，实际伤害/启停待运行")
    if not count:
        rep.inapplicable("H1", "完整设计地面母表无 hazard 要求")


def check_level(c, md, design):
    from srctools.bsp import BSP
    rep = c.rep
    try:
        total = rd(root() / "design" / "plan" / "campaign.json").get("levels")
    except (OSError, ValueError):
        total = None
    built = sorted(int(p.name[1:]) for p in (root() / "build").glob("L[0-9][0-9]") if p.is_dir() and any(p.glob("*.bsp")))
    last = c.level >= (max(built) if built else c.level)
    cls = [e for e in md.ents if e["classname"] == "info_changelevel"]
    endkey = (design.spec.get("end_room") or {}).get("piece") if design else None
    rep.ran("V1")
    for e in cls:
        tgt = e["map"]
        if tgt.lower() == md.name.lower():
            rep.add("V1", f"换关 {e['targetname'] or e['hammerid']} 指向本图 {tgt}", "换关目标是当前地图时引擎可能不生成实体、过不了关；原版只有回程图这样做。",
                    "指向下一关的地图；下一关还没做出来时按临时终局做（V2）。", key=endkey, where=vmap_vec(e["origin"]), entity=ent_ref(e))
            continue
        lm = e["landmark"]
        if not lm or not [x for x in md.ents if x["classname"] == "info_landmark" and x["targetname"].lower() == lm.lower()]:
            rep.add("V1", f"换关 {e['targetname']} 的 landmark {lm or '（空）'} 在本图找不到", "没有同名 landmark 时玩家和物品带不过去，位置也会错。",
                    "在终点安全屋放 info_landmark，名字和换关的 landmark 一致。", key=endkey, where=vmap_vec(e["origin"]), entity=ent_ref(e))
        nxt = find_map(tgt)
        if nxt is None:
            rep.add("V1", f"换关 {e['targetname']} 指向的 {tgt}.bsp 在 build/ 下找不到", "下一张图不存在就换不过去。", "确认地图名和下一关的 BSP 文件名一致。",
                    key=endkey, where=vmap_vec(e["origin"]), entity=ent_ref(e), severity="WARN")
        elif lm and not [x for x in BSP(nxt).ents.entities if x["classname"] == "info_landmark" and x["targetname"].lower() == lm.lower()]:
            rep.add("V1", f"下一张图 {tgt} 里没有 landmark {lm}", "两边的 landmark 要同名才能把人和物品带过去。",
                    "在下一关起点安全屋放同名 info_landmark（两关共用的安全屋放在同一位置）。", key=endkey, where=vmap_vec(e["origin"]), entity=ent_ref(e))
    rep.ran("V2")
    fin = [e for e in md.ents if e["classname"] == "trigger_finale"]
    if last and not fin and (not cls or all(find_map(e["map"]) is None for e in cls)) and (total is None or c.level <= total):
        rep.add("V2", f"第 {c.level} 关是已做出的最后一关，没有临时终局" + (f"（换关指向还不存在的 {cls[0]['map']}）" if cls else ""),
                "最后一关要能玩完：全员到终点就结束战役（G4 第 6 条）；换到不存在的地图会卡在加载。",
                "终点房放全员到达的触发区（trigger_multiple entireteam 2）接 trigger_finale 的 FinaleEscapeFinished。", key=endkey)
    if fin and not any(e["classname"] in ("trigger_multiple", "trigger_once") and (e["entireteam"] or "0") != "0" for e in md.ents):
        rep.add("V2", "有 trigger_finale 但没有“全员到达”的触发区接它", "临时终局要全员到终点才结束。", "终点房放 trigger_multiple（entireteam 2）接到终局。",
                key=endkey, entity=ent_ref(fin[0]), where=vmap_vec(fin[0]["origin"]), severity="WARN")


# ---------------------------------------------------------------- placement

def hanging_entries(c):
    """Accept both the legacy pattern list and declarations with a mount."""
    return [(item.lower(), None) if isinstance(item, str) else (item["model"].lower(), item.get("mount"))
            for item in c.dec("hanging_models") if isinstance(item, str) or
            (isinstance(item, dict) and isinstance(item.get("model"), str))]


def check_placement(c, md, design, settled=None, vis_attached=None):
    """Models against models and structure in the final map. vbsp has already merged the main map and every
    func_instance into one world, so main-map props against instance props are compared like any others.
    A model resting on another (its bottom at the other's top, within ground_snap_tol_u) is not an overlap; two
    models side by side in each other are, measured over their side faces."""
    import vmap
    rep = c.rep
    pen_max = float(c.dec("model_overlap_max_u"))
    wall_max = float(c.dec("model_brush_intersect_max_u"))
    snap = float(c.dec("ground_snap_tol_u"))
    tol = max(2.0, snap)
    hang = [pattern for pattern, _ in hanging_entries(c)]
    solids = md.solids()
    # door leaves sit in their frames and hang on hinges by design; D1 measures them
    props = [s for s in solids if s.src.get("kind") in ("prop_static", "prop_entity") and not str(s.src.get("entity", "")).startswith("prop_door")]
    brushes = [s for s in solids if s.src.get("kind") == "brush" and s.contents & vmap.C_SOLID]
    vis_brushes = [s for s in solids if _is_visible_brush(s)]
    g_props = vmap.Grid(props, 128)
    g_brush = vmap.Grid(brushes, 256)
    g_vis_brush = vmap.Grid(vis_brushes, 256)
    gid = lambda s: (s.src.get("kind"), s.src.get("index"), s.src.get("hammerid"))  # noqa: E731
    groups = {}
    for s in props:
        groups.setdefault(gid(s), []).append(s)
    for k in ("P1", "P2", "P3"):
        rep.ran(k, len(groups))
    gbox0 = {g: (np.min([s.lo for s in ss], axis=0), np.max([s.hi for s in ss], axis=0)) for g, ss in groups.items()}
    pairs = {}
    for s in props:
        for t in g_props.query(s.lo, s.hi):
            if t.idx <= s.idx or gid(t) == gid(s):
                continue
            if min(s.hi[2], t.hi[2]) - max(s.lo[2], t.lo[2]) <= 0.5:
                continue
            upper, lower = (s, t) if s.lo[2] > t.lo[2] else (t, s)
            if upper.lo[2] >= lower.hi[2] - snap and upper.lo[2] > lower.lo[2] + snap:
                continue  # one rests on the other
            gu, gl = gbox0[gid(upper)], gbox0[gid(lower)]
            if (gu[1] - gu[0]).max() < 48 and gu[0][2] > gl[0][2] + snap and (gu[0][:2] >= gl[0][:2] - 1).all() and (gu[1][:2] <= gl[1][:2] + 1).all():
                continue  # a small item placed on a piece of furniture whose collision is one coarse box
            d = vmap.overlap_plan(s, t)
            if d <= pen_max:
                continue
            k = tuple(sorted([str(gid(s)), str(gid(t))]))
            if k not in pairs or pairs[k][0] < d:
                pairs[k] = (d, s, t)
    for d, s, t in sorted(pairs.values(), key=lambda x: -x[0]):
        p = (np.maximum(s.lo, t.lo) + np.minimum(s.hi, t.hi)) / 2
        rep.add("P1", f"{s.src.get('model')} 和 {t.src.get('model')} 的碰撞体互相插进 {d:.0f} 单位（容许 {pen_max:.0f}）",
                "两个东西占同一块地方，看起来穿模；挡路的话玩家会被卡。", "按房间的平面布置挪开其中一个（不要叠在同一位置）；放在台面上的东西底面落在台面顶上。",
                key=design.locate(p) if design else None, where=p, entity={"a": solid_ref(s), "b": solid_ref(t)}, extra={"depth": round(d, 1)})
    walls, sinks = {}, {}
    for g, ss in groups.items():
        for s in ss:
            for b in g_brush.query(s.lo, s.hi):
                d, ax = vmap.overlap(s, b)
                if d <= 0.5:
                    continue
                if abs(ax[2]) > 0.7:
                    if d > snap and d > sinks.get(g, (0,))[0]:
                        sinks[g] = (d, s, b)
                elif d > wall_max and d > walls.get(g, (0,))[0]:
                    walls[g] = (d, s, b)
    for g, (d, s, b) in walls.items():
        p = (np.maximum(s.lo, b.lo) + np.minimum(s.hi, b.hi)) / 2
        rep.add("P2", f"{s.src.get('model')} 插进墙或结构 {d:.0f} 单位（容许 {wall_max:.0f}）", "模型穿墙：从墙另一面能看到它，或把通道堵上。",
                "沿墙的法线把它挪出来；贴墙摆的背面贴着墙面即可。", key=design.locate(p) if design else None, where=p,
                entity={"model": solid_ref(s), "brush": solid_ref(b)}, extra={"depth": round(d, 1)})
    for g, (d, s, b) in sinks.items():
        lo = np.min([x.lo for x in groups[g]], axis=0)
        hi = np.max([x.hi for x in groups[g]], axis=0)
        p = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        rep.add("P2", f"{s.src.get('model')} 陷进地面或台面 {d:.0f} 单位（容许 {snap:.0f}）", "陷地的东西看起来半截没了。", "把它抬到地面或台面上。",
                key=design.locate(p) if design else None, where=p, entity=solid_ref(s), extra={"depth": round(d, 1)})
    allg = vmap.Grid(brushes + props, 256)
    terrain = Terrain(md, displacements_only=True) if hasattr(md, "displacements") else None
    # a model's overall box top counts as a surface too: furniture collision is often hollow (a counter is a front,
    # a back and a lip), while what sits on it rests on what the player sees
    anchored_p3, pending_hang = set(), []
    visible_by_group = {(v["src"].get("kind"), v["src"].get("index"), v["src"].get("hammerid")): v
                        for v in md.visible_models()} if hasattr(md, "visible_models") else {}
    for g, ss in groups.items():
        m = (ss[0].src.get("model") or "").lower()
        is_hang = any(fnmatch.fnmatch(m, pat) for pat in hang)
        lo = np.min([s.lo for s in ss], axis=0)
        hi = np.max([s.hi for s in ss], axis=0)
        bottom = [s for s in ss if s.lo[2] <= lo[2] + 1]
        blo = np.min([s.lo for s in bottom], axis=0)
        bhi = np.max([s.hi for s in bottom], axis=0)
        # sample the footprint of the lowest pieces: a support anywhere under it holds the model
        pts = np.array([[x, y, lo[2]] for x in np.linspace(blo[0] + 0.5, bhi[0] - 0.5, 5) for y in np.linspace(blo[1] + 0.5, bhi[1] - 0.5, 5)])
        best, inside = None, False
        for t in allg.query(np.array([lo[0], lo[1], lo[2] - 512]), np.array([hi[0], hi[1], lo[2] + snap])):
            if gid(t) == g:
                continue
            if t.src.get("kind") != "brush":
                blo_t, bhi_t = gbox0[gid(t)]
                top = bhi_t[2]
                if top <= lo[2] + snap and any(blo_t[0] <= x <= bhi_t[0] and blo_t[1] <= y <= bhi_t[1] for x, y, _ in pts):
                    best = top if best is None else max(best, top)
            for x, y, _ in pts:
                z = vmap.top_at(t, x, y)
                if z is None:
                    continue
                if z <= lo[2] + snap and (best is None or z > best):
                    best = z
                elif t.lo[2] <= lo[2] + snap < z:
                    inside = True  # its bottom is sunk into something below it: P1 or P2 reports that, not P3
        if terrain and terrain.meshes:
            ground = [z for x, y, _ in pts for z in terrain.heights(x, y, lo[2] - 512, lo[2] + snap)]
            if ground:
                best = max(ground + ([] if best is None else [best]))
        import capabilities
        stock = capabilities.model_provenance(md.content.source(m) if hasattr(md, "content") else None) == "stock_archive"
        visible = visible_by_group.get(g)
        if stock and (visible is None or (visible["hi"] - visible["lo"]).max() > 1024
                      or (visible["hi"] - visible["lo"]).min() < .5):
            rep.uncovered("P3", str(g), "原版模型可见承托判定不在现有网格支持范围（缺网格、整栋建筑或薄片），不能用 PHY 底代替")
            continue
        if inside and not stock:
            anchored_p3.add(g)
            continue
        gap = lo[2] - best if best is not None else None
        on_surf = gap is not None and gap <= snap
        is_phys = (ss[0].src.get("kind") == "prop_entity"
                   and str(ss[0].src.get("entity", "")).lower().startswith("prop_physics"))
        vis_lo = settled.get(g) if settled else None
        vis_ok = (stock or not is_phys) and ((vis_lo is not None and (stock or vis_lo < lo[2] - 0.1))
                                  or (vis_attached is not None and g in vis_attached))
        if stock and vis_lo is not None and abs(lo[2] - vis_lo) > snap:
            rep.add("P3", f"{ss[0].src.get('model')} 可见底已落位，碰撞底面与可见底相差 {lo[2] - vis_lo:.1f} 单位",
                    "原版简化碰撞底面与外观不同。", "保持可见底贴承托面，保持原版模型。",
                    severity="WARN", entity=solid_ref(ss[0]),
                    extra={"visible_bottom_u": vis_lo, "collision_bottom_u": float(lo[2])})
        if stock and is_phys and vis_lo is not None:
            rep.runtime("A7", str(g), "运行时按 PHY 沉降，可见部分可能陷地；原版物理道具可见底已落位，仍待运行验证")
        if vis_ok or (not stock and (on_surf or _pieces_touch_brush(ss, g_vis_brush, tol))):
            anchored_p3.add(g)
            continue
        if is_hang and not stock:
            pending_hang.append((g, ss, lo, hi, gap))
        else:
            p = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
            rep.add("P3", (f"{ss[0].src.get('model')} 可见底未落在承托面或贴附墙顶；可见底 z={visible['lo'][2]:.1f}，碰撞底 z={lo[2]:.1f}" if stock else
                          f"{ss[0].src.get('model')} 悬空：底面比下面的地面或台面高 {gap:.0f} 单位（容许 {snap:.0f}）" if gap is not None else
                           f"{ss[0].src.get('model')} 下面 512 单位内没有能放它的东西"),
                    "悬空的东西一眼就假；能推的物理道具掉下去还会砸人。", "落到下面的地面或台面上；挂墙、吊顶的模型写进 decisions.json 的 hanging_models 并紧贴墙面、顶棚或挂架。",
                    key=design.locate(p) if design else None, where=p, entity=solid_ref(ss[0]), extra={"gap": round(gap, 1) if gap is not None else None})

    while pending_hang:
        progressed = False
        nxt = []
        for item in pending_hang:
            g, ss, lo, hi, gap = item
            pad_z = min(4.0, max(0.25, float(hi[2] - lo[2]) * 0.25))
            ok = False
            for t in g_props.query(lo - tol, hi + tol):
                vg = gid(t)
                if vg == g or vg not in anchored_p3:
                    continue
                v_lo, v_hi = gbox0[vg]
                if v_hi[2] <= lo[2] + pad_z or v_lo[2] > hi[2] + tol:
                    continue
                if any(vmap.overlap(su, sv)[0] >= -tol for su in ss for sv in groups[vg]):
                    ok = True
                    break
            if ok:
                anchored_p3.add(g)
                progressed = True
            else:
                nxt.append(item)
        pending_hang = nxt
        if not progressed:
            break
    for g, ss, lo, hi, gap in pending_hang:
        p = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        dist, kind = _nearest_attach_p3(ss, lo, hi, vis_brushes, g_vis_brush, anchored_p3, groups, gbox0)
        dist_txt = f"离最近{kind} {dist:.0f} 单位，容许 {tol:.0f}" if dist is not None else "附近未找到可贴附的墙面、顶棚或支撑模型"
        rep.add("P3",
                f"{ss[0].src.get('model')} 虽列入 hanging_models，但四周与上方均未贴附墙面、顶棚或已落位支撑模型，孤立悬空（{dist_txt}）",
                "hanging_models 仅声明该模型按挂墙、吊顶或挂架方式安装（无需下方水平承托面），仍必须紧贴墙面、顶棚或已落位支撑架；孤立悬浮在半空一眼就假。",
                f"将其贴紧墙面、柱面、顶棚或已落位支撑架模型（间距 ≤ {tol:.0f} 单位）；若本应落地或放在家具上，放到下方承载面并从 hanging_models 移除。",
                key=design.locate(p) if design else None, where=p, entity=solid_ref(ss[0]),
                extra={"gap": round(gap, 1) if gap is not None else None, "attach_dist": round(dist, 1) if dist is not None else None, "hanging": True})


def _is_visible_brush(s):
    import vmap
    return (s.src.get("kind") in ("brush", "brush_entity")
            and bool(s.contents & vmap.C_SOLID)
            and not (s.src.get("materials") and all(str(t).lower().startswith("tools/") for t in s.src["materials"])))


def _pieces_touch_brush(pieces, g_brush, tol=2.0):
    """Mounted on a visible solid brush: within `tol` of a brush beside it (wall/column) or right above its top (ceiling/beam)."""
    import vmap
    for s in pieces:
        pad_z = min(4.0, max(0.25, float(s.hi[2] - s.lo[2]) * 0.25))
        for b in g_brush.query(s.lo - tol, s.hi + tol):
            d, _ = vmap.overlap(s, b)
            if d < -tol:
                continue
            if b.hi[2] > s.lo[2] + pad_z and b.lo[2] < s.hi[2] - pad_z:
                return True
            if b.lo[2] >= s.lo[2] + pad_z and b.lo[2] <= s.hi[2] + tol and b.hi[2] >= s.hi[2] - tol:
                return True
    return False


def _any_tri_hits_box(V, T, lo, hi):
    """Exact SAT test whether any triangle of (V, T) intersects or lies inside AABB lo..hi."""
    import vmap
    T_near = vmap.near_tris(V, T, lo, hi)
    if not len(T_near):
        return False
    c = (lo + hi) * 0.5
    e = (hi - lo) * 0.5
    v0 = V[T_near[:, 0]] - c
    v1 = V[T_near[:, 1]] - c
    v2 = V[T_near[:, 2]] - c
    f0, f1, f2 = v1 - v0, v2 - v1, v0 - v2
    n = np.cross(f0, f1)
    r_n = np.abs(n[:, 0]) * e[0] + np.abs(n[:, 1]) * e[1] + np.abs(n[:, 2]) * e[2]
    keep = np.abs(np.sum(n * v0, axis=1)) <= r_n + 1e-5
    if not keep.any():
        return False
    v0, v1, v2 = v0[keep], v1[keep], v2[keep]
    f0, f1, f2 = f0[keep], f1[keep], f2[keep]
    for idx_f in range(3):
        for axis in range(3):
            f = (f0, f1, f2)[idx_f]
            if axis == 0:
                p0, p1, p2 = -v0[:, 1] * f[:, 2] + v0[:, 2] * f[:, 1], -v1[:, 1] * f[:, 2] + v1[:, 2] * f[:, 1], -v2[:, 1] * f[:, 2] + v2[:, 2] * f[:, 1]
                r = e[1] * np.abs(f[:, 2]) + e[2] * np.abs(f[:, 1])
            elif axis == 1:
                p0, p1, p2 = v0[:, 0] * f[:, 2] - v0[:, 2] * f[:, 0], v1[:, 0] * f[:, 2] - v1[:, 2] * f[:, 0], v2[:, 0] * f[:, 2] - v2[:, 2] * f[:, 0]
                r = e[0] * np.abs(f[:, 2]) + e[2] * np.abs(f[:, 0])
            else:
                p0, p1, p2 = -v0[:, 0] * f[:, 1] + v0[:, 1] * f[:, 0], -v1[:, 0] * f[:, 1] + v1[:, 1] * f[:, 0], -v2[:, 0] * f[:, 1] + v2[:, 1] * f[:, 0]
                r = e[0] * np.abs(f[:, 1]) + e[1] * np.abs(f[:, 0])
            lo_p = np.minimum(p0, np.minimum(p1, p2))
            hi_p = np.maximum(p0, np.maximum(p1, p2))
            m = (lo_p <= r + 1e-5) & (hi_p >= -r - 1e-5)
            if not m.any():
                return False
            v0, v1, v2 = v0[m], v1[m], v2[m]
            f0, f1, f2 = f0[m], f1[m], f2[m]
    return True


def _nearest_attach_p3(ss, lo, hi, vis_brushes, g_vis_brush, anchored_p3, groups, gbox0):
    import vmap
    pad_z = min(4.0, max(0.25, float(hi[2] - lo[2]) * 0.25))
    best_d, best_kind = None, None
    cands = g_vis_brush.query(lo - 1024, hi + 1024) or vis_brushes
    for b in cands:
        if b.hi[2] <= lo[2] + pad_z:
            continue
        d = min(max(0.0, -float(vmap.overlap(s, b)[0])) for s in ss)
        kind = "顶棚" if b.lo[2] >= hi[2] - 1 else "墙面或顶棚"
        if best_d is None or d < best_d:
            best_d, best_kind = d, kind
    for vg in anchored_p3:
        v_lo, v_hi = gbox0[vg]
        if v_hi[2] <= lo[2] + pad_z:
            continue
        d = min(max(0.0, -float(vmap.overlap(su, sv)[0])) for su in ss for sv in groups[vg])
        if best_d is None or d < best_d:
            best_d, best_kind = d, "已落位支撑模型"
    return best_d, best_kind


def _nearest_attach_p4(m, brushes, g_brush, vis, anchored):
    import vmap
    lo, hi = m["lo"], m["hi"]
    pad_z = min(4.0, max(0.25, float(hi[2] - lo[2]) * 0.25))
    box_m = vmap.Solid(vmap.axial(lo, hi), lo, hi, 0, m["src"])
    best_d, best_kind = None, None
    cands = g_brush.query(lo - 1024, hi + 1024) or brushes
    for b in cands:
        if b.hi[2] <= lo[2] + pad_z:
            continue
        d = max(0.0, -float(vmap.overlap(box_m, b)[0]))
        kind = "顶棚" if b.lo[2] >= hi[2] - 1 else "墙面或顶棚"
        if best_d is None or d < best_d:
            best_d, best_kind = d, kind
    for v_idx in anchored:
        v = vis[v_idx]
        if v.get("terrain") or v["hi"][2] <= lo[2] + pad_z:
            continue
        d = float(np.maximum(0.0, np.maximum(lo - v["hi"], v["lo"] - hi)).max())
        if d <= 0.5:
            pts = v["verts"][np.unique(v["tris"])]
            if len(pts):
                d = float(np.linalg.norm(np.maximum(0.0, np.maximum(lo - pts, pts - hi)), axis=1).min())
        if best_d is None or d < best_d:
            best_d, best_kind = d, "已落位支撑模型"
    return best_d, best_kind


def touches_wall(ss, g_brush, tol=2.0):
    """Mounted on a wall or ceiling: some solid of the model is within `tol` of a brush beside or above it."""
    return _pieces_touch_brush(ss, g_brush, tol)


def check_visible(c, md, design, attached_out=None):
    """P4, P5 on what the player sees: every model's render mesh (with or without collision) against the visible
    brushes, the terrain (displacements) and the other models' render meshes. Measured along lines through the
    model: where a line is inside a mesh is its crossings paired up (vmap.mesh_spans)."""
    import vmap
    rep = c.rep
    snap = float(c.dec("ground_snap_tol_u"))
    tol = max(2.0, snap)
    pen_max = float(c.dec("model_overlap_max_u"))
    wall_max = float(c.dec("model_brush_intersect_max_u"))
    hang = [pattern for pattern, _ in hanging_entries(c)]
    vis = md.visible_models()
    terrain = md.displacements()
    # brushes the player sees: a brush with tool textures (nodraw, clip, trigger ...) on every face is not a surface
    brushes = [s for s in md.solids() if _is_visible_brush(s)]
    g_brush = vmap.Grid(brushes, 256)
    meshes = vis + terrain
    g_mesh = vmap.Grid([vmap.Solid(vmap.axial(m["lo"], m["hi"]), m["lo"], m["hi"], 0, m["src"]) for m in meshes], 128)
    rep.ran("P4", len(vis))
    rep.ran("P5", sum(1 for m in vis if not m["solid"]))
    if not any(not m["solid"] for m in vis):
        candidates = [r for r in getattr(c, "object_facts", []) if r.get("model") and r["configuration"].get("player") is False]
        if candidates:
            rep.uncovered("P5", "models", "无碰撞模型未进入可解析可见网格母表")
        else:
            rep.inapplicable("P5", "完整 BSP 模型配置母表没有无碰撞装饰对象")
    here = lambda p: design.locate(p) if design else None  # noqa: E731
    is_brush = lambda x: isinstance(x, vmap.Solid)  # noqa: E731
    box = lambda x: (x.lo, x.hi) if is_brush(x) else (x["lo"], x["hi"])  # noqa: E731

    def label(x):
        return "结构" if is_brush(x) else "地形" if x.get("terrain") else str(x["src"].get("model"))

    def ref(x):
        return solid_ref(x) if is_brush(x) else {k: v for k, v in x["src"].items() if v not in (None, "", [])}

    def near(i, lo, hi):
        return g_brush.query(lo, hi) + [meshes[b.idx] for b in g_mesh.query(lo, hi) if b.idx != i]

    def spans(x, P, axis):
        if is_brush(x):
            return vmap.solid_spans(x, P, axis)
        pad = np.array([1e5 if k == axis else 1.0 for k in range(3)])
        T = vmap.near_tris(x["verts"], x["tris"], P.min(0) - pad, P.max(0) + pad)
        return vmap.mesh_spans(x["verts"], T, P, axis, x["lo"][axis])

    def bottom_points(m):
        V = m["verts"]
        used = V[np.unique(m["tris"])]
        bot = used[used[:, 2] <= m["lo"][2] + 1]
        if len(bot) > 48:
            bot = bot[np.linspace(0, len(bot) - 1, 48).astype(int)]
        B = bot.copy()
        B[:, :2] += np.sign(used[:, :2].mean(0) - B[:, :2]) * 0.5  # just inside the model's own bottom edge
        return B

    def on_support(i, m):
        """((problem, support, depth) or None, settled_on_surface: bool, brush_ok: bool, need_hang: bool) for P4."""
        lo, hi = m["lo"], m["hi"]
        z0, height = lo[2], hi[2] - lo[2]
        small = (hi - lo).max() < 48
        B = bottom_points(m)
        cands = near(i, np.r_[lo[:2] - 1, z0 - 512], np.r_[hi[:2] + 1, hi[2]])
        rest, sunk, held = [], [], False
        for x in cands:
            for k, sp in enumerate(spans(x, B, 2)):
                for a, b in sp:
                    if b <= z0 + snap:
                        rest.append(b)
                    elif a <= z0 + snap and (is_brush(x) or x["solid"]):
                        held = True  # its bottom is in something: set into the ground, or sunk (below)
                        if b - z0 <= height / 2:
                            sunk.append((b - z0, k, x))  # in a floor, a top or a terrain, not beside a wall
        # planted on purpose (trees, posts, fences set into the ground, as the original maps do) is not sunk; sunk is
        # a model standing on its collision while its visible bottom is below the surface, or a small item set into a
        # piece of furniture
        bad = [t for t in sunk if (m["phys_lo"] is not None and m["phys_lo"] >= z0 + t[0] - snap)
               or (small and not is_brush(t[2]) and not t[2].get("terrain"))]
        if bad and len({k for _, k, _ in bad}) * 4 > len(B):
            d, _, x = max(bad, key=lambda t: t[0])
            return ((f"{m['src'].get('model')} 看得见的底面陷进{label(x)} {d:.0f} 单位（容许 {snap:.0f}）",
                    "看起来半截埋进地面或台面；碰撞体贴着地面不等于看得见的模型也在地面上。",
                    "按看得见的模型底面把它抬到承载面上（碰撞体底面比网格底面高的模型，按网格算高度）。"), x, d), False, False, False
        model = (m["src"].get("model") or "").lower()
        best = max(rest) if rest else None
        gap = z0 - best if best is not None else None
        on_surf = held or (gap is not None and gap <= snap)
        is_hang = any(fnmatch.fnmatch(model, pat) for pat in hang)
        brush_ok = False
        need_hang = False
        if not on_surf:
            brush_ok = mounted(m, g_brush, tol)
            if not brush_ok and not is_hang:
                return (((f"{m['src'].get('model')} 悬空：看得见的底面比下面的地面、台面、层板高 {gap:.0f} 单位（容许 {snap:.0f}）" if gap is not None else
                         f"{m['src'].get('model')} 下面 512 单位内没有承载面"),
                        "悬空的东西一眼就假；没有碰撞的装饰也一样看得见。常见原因：支撑它的家具被删了它还在，或高度是手写的、没按支撑物的层板算。",
                        "按支撑物看得见的层板、台面顶面定高度（G6 第 3 条）；支撑物删了就一起删；挂墙、吊顶的写进 hanging_models 并紧贴墙面、顶棚或挂架。"), None, gap), False, False, False
            if not brush_ok and is_hang:
                need_hang = True
        # a board, a shelf or a table top through a small item's body: a horizontal slab of something else that lies
        # wholly inside the item's height on a quarter of the lines through it at least
        if not small:
            return None, on_surf, brush_ok, need_hang
        P = vmap.ray_points(lo, hi, 2)
        own = spans(m, P, 2)
        body = max(1, sum(1 for sp in own if sp))
        for x in cands:
            if not is_brush(x) and x.get("terrain"):
                continue
            hit, lines = None, 0
            for k, sp in enumerate(spans(x, P, 2)):
                found = False
                for a, b in sp:
                    if b - a >= 0.25 and a > z0 + snap and any(a > oa + 1 and b < ob - 1 for oa, ob in own[k]):
                        hit, found = (a, b), True
                lines += found
            if hit and lines * 4 >= body:
                a, b = hit
                return ((f"{label(x)} 在 z {a:.0f}–{b:.0f} 横穿 {m['src'].get('model')}",
                        "层板、台面从东西的身体中间穿过去：东西放在了两层层板之间，或支撑物挪了它没跟着挪。",
                        "把它放到支撑物某一层看得见的顶面上（G6 第 3 条），XY 跟着支撑物的位置和朝向走。"), x, b - a), False, False, False
        return None, on_surf, brush_ok, need_hang

    def clipping(i, m):
        """[(other, depth)] for P5: a decoration without collision side by side in a wall or in a model with collision.
        Depth along each axis is the longest stretch of a line inside both; the clip depth is the smallest of the three
        (how far they would have to move apart). Shallowest upward is resting or sinking, which P4 measures."""
        lo, hi = m["lo"], m["hi"]
        out = []
        for x in near(i, lo - 1, hi + 1):
            if not is_brush(x) and (not x["solid"] or x.get("terrain")):
                continue  # decorations among themselves (foliage clumps, fence runs) overlap by design; terrain is P4's
            xl, xh = box(x)
            ilo, ihi = np.maximum(lo, xl), np.minimum(hi, xh)
            if (ihi - ilo <= 0.5).any():
                continue
            if is_brush(x):
                # the original maps set debris and pipes a little into walls and hang door and window frames across
                # them; what is wrong is a thing whose middle is in the wall
                ctr = (lo + hi) / 2
                if not vmap.point_in(ctr[None, :], x, 0.5)[0]:
                    continue
                ax = int(np.argmin(xh - xl))
                out.append((x, float(min(hi[ax], xh[ax]) - max(lo[ax], xl[ax])), ctr))
                continue
            depth = []
            for axis in range(3):
                P = vmap.ray_points(ilo, ihi, axis, 5)
                best = 0.0
                for sa, sb in zip(spans(m, P, axis), spans(x, P, axis)):
                    for a, b in sa:
                        for e, f in sb:
                            best = max(best, min(b, f) - max(a, e))
                depth.append(best)
            d = min(depth)
            if d > pen_max and int(np.argmin(depth)) != 2:
                out.append((x, d, (ilo + ihi) / 2))
        return out

    settled = {}
    anchored = set()
    pending_hang = []
    vis_gid = lambda m: (m["src"].get("kind"), m["src"].get("index"), m["src"].get("hammerid"))  # noqa: E731
    for i, m in enumerate(vis):
        size = m["hi"] - m["lo"]
        if size.max() > 1024 or size.min() < 0.5:
            if size.max() > 1024 and size.min() >= 0.5 and m["solid"]:
                anchored.add(i)
            continue  # whole buildings and flat cards are structure, not things set on a surface
        r, on_surf, brush_ok, need_hang = on_support(i, m)
        if r is not None:
            (what, why, fix), x, d = r
            p = np.array([(m["lo"][0] + m["hi"][0]) / 2, (m["lo"][1] + m["hi"][1]) / 2, m["lo"][2]])
            ent = {"model": ref(m)} if x is None else {"model": ref(m), "support": ref(x)}
            rep.add("P4", what, why, fix, key=here(p), where=p, entity=ent, extra={"depth": round(float(d), 1) if d is not None else None})
        elif need_hang:
            pending_hang.append((i, m))
        elif on_surf:
            anchored.add(i)
            settled[vis_gid(m)] = float(m["lo"][2])
        elif brush_ok:
            anchored.add(i)
            if attached_out is not None:
                attached_out.add(vis_gid(m))
        if m["solid"]:
            continue
        for x, d, p in clipping(i, m):
            lim = wall_max if is_brush(x) else pen_max
            rep.add("P5", (f"不做碰撞的 {m['src'].get('model')} 的中心在墙或结构里（插进 {d:.0f} 单位）" if is_brush(x) else
                           f"不做碰撞的 {m['src'].get('model')} 插进 {label(x)} {d:.0f} 单位（容许 {lim:.0f}）"),
                    "没有碰撞只是玩家穿得过去，看起来照样穿模。", "按看得见的模型挪开：贴墙摆的背面贴着墙面，放在家具旁的不插进家具。",
                    key=here(p), where=p, entity={"model": ref(m), "other": ref(x)}, extra={"depth": round(float(d), 1)})

    while pending_hang:
        progressed = False
        nxt = []
        for i, m in pending_hang:
            u_lo, u_hi = m["lo"], m["hi"]
            pad_z = min(4.0, max(0.25, float(u_hi[2] - u_lo[2]) * 0.25))
            ok = False
            for b in g_mesh.query(u_lo - tol, u_hi + tol):
                if b.idx == i or b.idx >= len(vis) or b.idx not in anchored:
                    continue
                v = vis[b.idx]
                if v["hi"][2] <= u_lo[2] + pad_z or v["lo"][2] > u_hi[2] + tol:
                    continue
                if (_any_tri_hits_box(v["verts"], v["tris"], u_lo - tol, u_hi + tol)
                        and _any_tri_hits_box(m["verts"], m["tris"], v["lo"] - tol, v["hi"] + tol)):
                    ok = True
                    break
            if ok:
                anchored.add(i)
                if attached_out is not None:
                    attached_out.add(vis_gid(m))
                progressed = True
            else:
                nxt.append((i, m))
        pending_hang = nxt
        if not progressed:
            break
    for i, m in pending_hang:
        p = np.array([(m["lo"][0] + m["hi"][0]) / 2, (m["lo"][1] + m["hi"][1]) / 2, m["lo"][2]])
        dist, kind = _nearest_attach_p4(m, brushes, g_brush, vis, anchored)
        dist_txt = f"离最近{kind} {dist:.0f} 单位，容许 {tol:.0f}" if dist is not None else "附近未找到可贴附的墙面、顶棚或支撑模型"
        rep.add("P4",
                f"{m['src'].get('model')} 虽列入 hanging_models，但四周与上方均未贴附墙面、顶棚或已落位支撑模型，孤立悬空（{dist_txt}）",
                "hanging_models 仅声明该模型按挂墙、吊顶或挂架方式安装（无需下方水平承托面），仍必须紧贴墙面、顶棚或已落位支撑架；孤立悬浮在半空一眼就假。",
                f"将其贴紧墙面、柱面、顶棚或已落位支撑架模型（间距 ≤ {tol:.0f} 单位）；若本应落地或放在家具上，放到下方承载面并从 hanging_models 移除。",
                key=here(p), where=p, entity={"model": ref(m)},
                extra={"attach_dist": round(float(dist), 1) if dist is not None else None, "hanging": True})
    return settled


def check_mount_heights(c, md, design, anchored):
    from groundz import finite
    from vdesign import U
    import vmap

    rep = c.rep
    entries = hanging_entries(c)
    configured = {}
    for pattern, mount in entries:
        if mount is None:
            rep.add("P6", f"{pattern} 缺挂高声明", "旧挂件条目没有高度要求。", "在 hanging_models 补 mount。", severity="WARN")
            continue
        if isinstance(mount, dict) and mount.get("kind") in ("wall", "ceiling", "bracket"):
            if "bottom_m" in mount and "bottom_range_m" not in mount and finite(mount["bottom_m"]):
                configured[pattern] = (mount["kind"], mount["bottom_m"], None)
                continue
            interval = mount.get("bottom_range_m")
            if ("bottom_m" not in mount and isinstance(interval, list) and len(interval) == 2
                    and all(finite(v) for v in interval) and interval[0] <= interval[1]):
                configured[pattern] = (mount["kind"], *interval)
                continue
        rep.add("P6", f"{pattern} mount 声明无效", "需要安装类型和单值或范围。", "按 G6 修正挂高声明。")
    if not configured:
        rep.inapplicable("P6", "没有可按声明高度量测的挂件模式")
        return
    vis = md.visible_models()
    checked = set()
    terrain = Terrain(md)
    tol = float(c.dec("ground_snap_tol_u"))
    clearance = float(c.dec("hang_min_clear_m"))
    for i, m in enumerate(vis):
        src = m["src"]
        model = src["model"].lower()
        matches = [(pattern, rule) for pattern, rule in configured.items() if fnmatch.fnmatch(model, pattern)]
        if not matches:
            continue
        # Exact model declarations override a broad wildcard.
        _, (kind, low, high) = next((entry for entry in matches if entry[0] == model), matches[0])
        identity = (src["kind"], src.get("index"), src.get("hammerid"))
        checked.add(identity)
        key = f"{src['kind']}:{src.get('index', src.get('hammerid'))}"
        rep.object_checked("P6", key)
        lo, hi = m["lo"], m["hi"]
        p = np.r_[(lo[:2] + hi[:2]) / 2, lo[2]]
        center = design.locate(p) if design else None
        heights = [terrain.heights(x, y, -COORD_MAX_U, lo[2] + tol)
                   for x in np.linspace(lo[0], hi[0], 5)[1:-1] for y in np.linspace(lo[1], hi[1], 5)[1:-1]]
        floor = [max(h) for h in heights if h]
        if floor:
            bottom = (lo[2] - max(floor)) / U
            extra = {"bottom_m": float(bottom), "ground_z_m": float(max(floor) / U)}
            outside = abs(bottom - low) > tol / U if high is None else not low - 1e-6 <= bottom <= high + 1e-6
            if outside:
                want = f"{low} m（容差 {tol / U:.3f} m）" if high is None else f"[{low}, {high}] m"
                rep.add("P6", f"{model} 挂高实测 {bottom:.3f} m，设计要求 {want}", "底面高度按可见网格和地面量测。",
                        "调到声明的安装高度。", key=center, where=p, entity=src, extra=extra)
            if kind == "wall" and bottom < clearance and len(floor) == len(heights) and max(floor) - min(floor) <= tol:
                rep.add("P6", f"{model} 按落地摆放，与挂墙声明不符", f"连续地面上底面离地不足 {clearance} m。",
                        "抬到挂装高度，或按设计改为落地件。", key=center, where=p, entity=src, extra=extra)
        else:
            rep.add("P6", f"{model} 无法量到当地地面或踏步", "需要从最终地图量到参考地面。", "核对挂件下方的地面。", key=center, where=p, entity=src)
        if kind == "bracket":
            contact = any(j != i and (rack["src"]["kind"], rack["src"].get("index"), rack["src"].get("hammerid")) in anchored
                          and _any_tri_hits_box(rack["verts"], rack["tris"], lo - tol, hi + tol)
                          and _any_tri_hits_box(m["verts"], m["tris"], rack["lo"] - tol, rack["hi"] + tol)
                          for j, rack in enumerate(vis))
            if not contact:
                rep.add("P6", f"{model} 没有接触已落位的挂架", "挂架应实际承托挂件。", "让挂件网格接触挂架。", key=center, where=p, entity=src)
    for i, prop in enumerate(md.bsp.props):
        if ("prop_static", i, None) not in checked and any(fnmatch.fnmatch(prop.model.lower(), p) for p in configured):
            rep.uncovered("P6", f"prop_static:{i}", "声明了挂高的模型没有可解析的可见网格")
    for ent in md.ents:
        if (("prop_entity", None, ent["hammerid"]) not in checked and ent["classname"].startswith("prop_")
                and any(fnmatch.fnmatch(ent["model"].lower(), p) for p in configured)):
            rep.uncovered("P6", f"prop_entity:{ent['hammerid']}", "声明了挂高的实体没有可解析的可见网格")
    if not checked and "P6" not in rep.coverage:
        rep.inapplicable("P6", "最终 BSP 没有匹配挂高声明的模型")


def check_conclusions(c):
    """Every object A5 could not cover needs a stated conclusion. Delivery must not pass on a blanket
    "supported boundary": each uncovered key is either proven supported, exempt with a reason, or an open gap."""
    rep = c.rep
    if str(getattr(c, "step", "")) not in ("G9", "G10"):
        return
    uncovered = [row["object"] for row in rep.coverage.get("A5", []) if row.get("state") == "unsupported"]
    if not uncovered:
        return
    p = root() / "work" / f"L{c.level:02d}" / "uncovered-conclusions.json"
    c.rule_input_paths = getattr(c, "rule_input_paths", set()) | {p}
    rows = {}
    if p.is_file():
        try:
            body = rd(p)
        except (OSError, ValueError) as e:
            rep.add("A5", f"work/L{c.level:02d}/uncovered-conclusions.json 读不了：{e}",
                    "没有结论清单，未覆盖对象就没法逐个交代。", "按 verify.md 的 A5 条重写。")
            return
        for row in (body.get("rows") if isinstance(body, dict) else body) or []:
            if isinstance(row, dict) and row.get("key"):
                rows[row["key"]] = row
    missing = [k for k in uncovered if k not in rows]
    if missing:
        shown = "、".join(missing[:8]) + ("…" if len(missing) > 8 else "")
        rep.add("A5", f"{len(missing)} 个未覆盖对象还没有结论：{shown}",
                "未覆盖不算通过，也不该用一句“支持边界”代替逐个结论。",
                "在 work/L<nn>/uncovered-conclusions.json 里每个 key 写 conclusions：supported（有证据）、exempt（写理由）、gap（还缺什么）。")
    for key in sorted(set(rows) - set(uncovered)):
        rep.add("A5", f"结论清单里的 {key} 没有对应的未覆盖对象", "多出来的行说明 key 写错或对象已经查掉了。",
                "删掉这一行或改成实际的 key。", key=key)
    for key, row in sorted(rows.items()):
        verdict = str(row.get("conclusion") or "").strip()
        if verdict not in ("supported", "exempt", "gap"):
            rep.add("A5", f"{key} 的结论写成 {verdict or '空'}", "只能是 supported、exempt、gap。",
                    "改成其中之一。", key=key)
        elif verdict == "gap":
            rep.add("A5", f"{key} 仍登记为 gap：{row.get('reason') or '没有写原因'}",
                    "还有没补完的缺口，交付前要补掉或由负责人接受。", "补上实现，或把结论改成有证据的 supported/exempt。", key=key)
        elif verdict == "exempt" and not str(row.get("reason") or "").strip():
            rep.add("A5", f"{key} 判为豁免但没写理由", "豁免要有依据。", "补 reason。", key=key)


def check_guidance(c, md, design):
    """K1: every interaction the player must know about has a row in work/L<nn>/guidance.json, and the cue the
    row names is really in the compiled map. A missing row stays uncovered (not silently passed)."""
    rep = c.rep
    wanted = [row for row in design.objects()
              if row[2].get("kind") in ("button", "event_door", "alarm", "elevator")
              or any(row[2].get(k) for k in ("fires", "opened_by", "enabled_by"))]
    if not wanted:
        rep.inapplicable("K1", "设计里没有要玩家知道怎么用的互动")
        return
    p = root() / "work" / f"L{c.level:02d}" / "guidance.json"
    c.rule_input_paths = getattr(c, "rule_input_paths", set()) | {p}
    table = {}
    if p.is_file():
        try:
            body = rd(p)
        except (OSError, ValueError) as e:
            rep.add("K1", f"work/L{c.level:02d}/guidance.json 读不了：{e}", "读不到引导表就无法核提示是否真的存在。",
                    "按 G4 第 10 条重写这张表。")
            return
        rows = body.get("rows") if isinstance(body, dict) else body
        for row in rows or []:
            if isinstance(row, dict) and row.get("key"):
                table[row["key"]] = row
    named = {}
    for e in md.ents:
        if e.get("targetname"):
            named.setdefault(e["targetname"], []).append(e)

    def cue_exists(kind, ev, ents):
        if kind == "field":
            field = ev.get("field")
            pool = named.get(ev.get("target"), []) if ev.get("target") else ents
            return bool(field) and any(str(e.get(field) or "").strip() for e in pool)
        if kind == "hint":
            t = ev.get("target")
            return bool(t) and any(e["classname"].lower() == "env_instructor_hint" and e.get("target") == t
                                   for e in md.ents)
        if kind == "glow":
            return any(str(e.get("glowstate") or "").strip() and str(e.get("glowstate")) != "0"
                       or str(e.get("glow") or "").strip() for e in ents)
        if kind == "locked":
            return any(str(e.get("OnUseLocked") or "").strip() or str(e.get("OnLockedUse") or "").strip()
                       for e in ents)
        if kind == "arrow":
            t = ev.get("target")
            return bool(t) and any(e["classname"].lower() == "info_overlay" and e.get("targetname") == t
                                   for e in md.ents)
        return False

    design_keys = {row[0] for row in wanted}
    for key, owner, obj, point, _ in wanted:
        row = table.get(key)
        if row is None:
            rep.uncovered("K1", key, f"work/L{c.level:02d}/guidance.json 里没有这一条")
            continue
        ents = element_ents(md, owner, obj["id"])
        if not ents:
            rep.uncovered("K1", key, "编译后的地图里找不到能对上的实体")
            continue
        cls = str(row.get("class") or "").lower()
        actual = sorted({e["classname"].lower() for e in ents})
        if cls and cls not in actual:
            rep.add("K1", f"{key} 引导表写的类名 {row.get('class')}，地图里是 {'、'.join(actual)}",
                    "表里的类名和实际实体不一致，引导核对就没有依据。", "按地图实际实体改这一行的 class。", key=key)
            continue
        how = str(row.get("how") or "").strip()
        if how not in ("hint", "locked", "use_string", "glow", "arrow", "none"):
            rep.add("K1", f"{key} 的 how 写成 {how or '空'}", "how 只能是 hint、locked、use_string、glow、arrow、none。",
                    "改成其中之一。", key=key)
            continue
        if how == "none":
            if not str(row.get("why") or "").strip():
                rep.add("K1", f"{key} 选了不提示，但没写理由", "不提示也是决定，要说清为什么玩家不需要知道。",
                        "补 why。", key=key)
            continue
        ev = row.get("evidence") or {}
        kind = str(ev.get("kind") or (how if how in ("hint", "arrow") else ""))
        if how == "use_string":
            ev = {**ev, "kind": "field", "field": ev.get("field") or "use_string"}
            kind = "field"
        if not cue_exists(kind, ev, ents):
            rep.add("K1", f"{key} 的提示在地图里找不到：how={how}，证据={ev or '空'}",
                    "表说这里有提示，编译出来的地图里没有，玩家还是不知道要干什么。",
                    "在生成器里真正做出这个提示，或把 how 改成 none 并写理由。", key=key)
            continue
        rep.object_checked("K1", key)
    for key in sorted(set(table) - design_keys):
        rep.add("K1", f"引导表里的 {key} 在设计里没有", "表里的条目对不上任何设计物件，说明 key 写错了或设计已改。",
                "删掉这一行或改成设计里的 key。", key=key)


def check_orientation(c, md, design):
    import vmap
    from groundz import finite
    from vdesign import U

    rep = c.rep
    targets = [row for row in design.objects() if "face_deg" in row[2]]
    if not targets:
        rep.inapplicable("P7", "设计没有显式声明 face_deg 的物件")
        return
    manifest = root() / "work" / "models.json"
    c.rule_input_paths = getattr(c, "rule_input_paths", set()) | {manifest}
    try:
        rows = rd(manifest) if manifest.is_file() else []
    except (OSError, ValueError):
        rows = []
    axes = {row["path"].lower(): row.get("front_axis") for row in rows if isinstance(row, dict)
            and isinstance(row.get("path"), str)} if isinstance(rows, list) else {}
    axis_vectors = {"+x": (1, 0, 0), "+y": (0, 1, 0), "-x": (-1, 0, 0), "-y": (0, -1, 0)}
    tol = float(c.dec("placement_yaw_tol_deg"))
    props = [(p.model.lower(), np.array([p.origin.x, p.origin.y, p.origin.z]),
              vmap.rot((p.angles.pitch, p.angles.yaw, p.angles.roll)), {"model": p.model, "index": i})
             for i, p in enumerate(md.bsp.props)]
    for key, owner, obj, point, _ in targets:
        if not finite(obj["face_deg"]) or ("yaw_deg" in obj and not finite(obj["yaw_deg"])):
            rep.add("P7", f"{key} 朝向声明无效", "角度必须是有限数值。", "修正物件的 yaw_deg / face_deg。", key=key)
            continue
        ents = element_ents(md, owner, obj["id"])
        models = [(e["model"].lower(), vmap.vec(e["origin"]), vmap.rot(e["angles"] or "0 0 0"), ent_ref(e))
                  for e in ents if e["model"].lower().endswith(".mdl") and e["classname"].startswith("prop_")]
        if not models and point is not None:
            # BSP static props have no targetname. Only a unique prop near the design or named interaction anchor is attributable.
            anchors = [vmap.vec(e["origin"]) for e in ents if e["classname"] in USABLE] or [point]
            radius = 0.9 * U
            models = [item for item in props if any(np.linalg.norm(item[1] - anchor) <= radius for anchor in anchors)]
        if len(models) != 1:
            rep.uncovered("P7", key, "最终地图未找到能唯一对应设计物件的模型")
            continue
        model, origin, rotation, ref = models[0]
        name = axes.get(model)
        axis = axis_vectors.get(name.lower()) if isinstance(name, str) else None
        if axis is None:
            rep.uncovered("P7", key, f"{model} 的模型正面轴缺声明，无法从 BSP 位姿推出正面")
            continue
        front = np.asarray(axis) @ rotation
        expected = design.object_world_yaw(owner, obj, obj["face_deg"])
        actual = math.degrees(math.atan2(front[1], front[0])) % 360
        gap = abs((actual - expected + 180) % 360 - 180)
        rep.object_checked("P7", key)
        if np.linalg.norm(front[:2]) < 1e-6 or gap > tol:
            rep.add("P7", f"{key} 成品正面 {actual:.2f}°，设计要求 {expected:.2f}°（容差 {tol}°）",
                    "最终交互面的朝向须与 face_deg 一致。", "按物件坐标框架换算设计角，再按模型正面轴摆放。",
                    key=key, where=origin, entity=ref, extra={"design_face_deg": expected, "map_face_deg": actual})


def mounted(m, g_brush, tol=2.0):
    """Hung on a wall or a ceiling, by the visible mesh's box: a brush beside it (not under it) or right above its top."""
    import vmap
    lo, hi = m["lo"], m["hi"]
    box = vmap.Solid(vmap.axial(lo, hi), lo, hi, 0, m["src"])
    return _pieces_touch_brush([box], g_brush, tol)


# ---------------------------------------------------------------- looks and dressing (a quick compile is the real map)

def check_looks(c, md, design):
    """Q1: visible faces of the compiled map with a white-box material (whitebox_materials). A map checked without
    its looks passes the walk, door and logic checks and hides every look problem until the full compile."""
    rep = c.rep
    pats = [p.lower() for p in c.dec("whitebox_materials")]
    by = {}
    n = 0
    for f, pts, nout, ti in md.faces():
        n += 1
        m = ti.mat.lower()
        if any(fnmatch.fnmatch(m, p) for p in pats):
            by.setdefault(m, []).append(pts.mean(0))
    rep.ran("Q1", n)
    for m, ctrs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        p = ctrs[0]
        rep.add("Q1", f"{len(ctrs)} 个看得见的面还是白盒材质 {m}", "白盒的地图过了走路、门、接线的检查，外观、文字、贴图的问题全藏到完整编译以后才暴露。",
                "按外观规则把这些面换成成品材质（G5），带着外观和摆件重新快速编译再跑 kit verify；白盒材质的范围写在 decisions.json 的 whitebox_materials。",
                key=design.locate(p) if design else None, where=p, entity={"material": m},
                extra={"faces": len(ctrs), "sample_points": [[round(float(v), 1) for v in pt] for pt in ctrs[:16]]})


def _interior_rows(data):
    """interior-review.json 的两种历史写法都收：{"rooms": [...]} 或 [...]。"""
    if isinstance(data, dict):
        rows = data.get("rooms")
        return (rows if isinstance(rows, list) else []), data.get("bsp_sha256")
    return (data if isinstance(data, list) else []), None


def _work_image(work, name):
    """记录里的图名 -> 项目里的文件。先后按：绝对路径、项目根、work/L<nn>、work/L<nn> 下同名唯一文件。"""
    if not isinstance(name, str) or not name.strip():
        return None
    base = root()
    p = Path(name)
    cands = [p] if p.is_absolute() else [base / p, work / p]
    for q in cands:
        try:
            q = q.resolve()
        except OSError:
            continue
        if q.is_file() and q.is_relative_to(base.resolve()):
            return q
    same = [q for q in work.rglob(p.name) if q.is_file()]
    return same[0].resolve() if len(same) == 1 else None


def check_interior_review(c, design):
    """R4: 每一间建出来的空间都在当前画面上盲审过，而且这个结论是 Kit 自己从原始答案里算的。

    `work/L<nn>/interior-review.json` 由 `kit blind collect` 写出，只记 round、visual_sha、geom_sha；判定不在记录里。
    这里按记录里的 round 重读 `blind/<round>/plan.json` 和 `handed/answers.json`，重算每一间的 use_ok / form_ok /
    view_ok 和 canary，不对的地方逐条报。记录里出现 `match` / `match_count` / `result` / `passed`，或者不是这一版
    的格式（没有原始答案，重算不了），直接失败——会话写死一个结论不再算数。"""
    import blind
    import vmap
    from checkcontract import file_hash
    rep = c.rep
    spaces = design.spaces() if design else []
    if not spaces:
        rep.inapplicable("R4", "本关没有建出来的室内空间")
        return
    work = root() / "work" / f"L{c.level:02d}"
    path = work / "interior-review.json"
    waivers_p = blind._waivers_path(c.level)
    hist_p = blind._history_path(c.level)
    c.rule_input_paths = getattr(c, "rule_input_paths", set()) | {path}
    if waivers_p.is_file():
        c.rule_input_paths.add(waivers_p)
    if hist_p.is_file():
        c.rule_input_paths.add(hist_p)
    rep.ran("R4", len(spaces) + 1)
    targets = set(blind.targets(design))
    if not path.exists():
        rep.add("R4", "缺 interior-review.json：这一关没有室内盲审记录",
                "没有记录，就证明不了每一间都在这张图上盲审过；上一轮的记录换个图也照样能交。",
                "按 G6 第 9 条：kit blind poses 出机位，渲染后 kit blind plan 匿名出题，收回答案跑 kit blind collect。")
        return
    try:
        data = rd(path)
    except (OSError, ValueError) as e:
        rep.add("R4", f"interior-review.json 读不出来：{e}", "记录坏了等于没有。", "重跑 kit blind collect。")
        return
    def typed(x):
        found = []
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("match", "match_count", "result", "passed"):
                    found.append(k)
                found += typed(v)
        elif isinstance(x, list):
            for v in x:
                found += typed(v)
        return found
    written = sorted(set(typed(data)))
    if written:
        rep.add("R4", f"interior-review.json 里写了判定字段（{', '.join(written)}）",
                "记录里只许有原始回答和指纹；判定由 Kit 从答案和设计算，会话写死也不作数。",
                "删掉这些字段，重新跑 kit blind collect。")
        return
    if not isinstance(data, dict) or data.get("schema") != blind.SCHEMA_RECORD:
        old = "、".join(sorted(data)) if isinstance(data, dict) else type(data).__name__
        rep.add("R4", f"interior-review.json 不是这一版的记录（有 {old}）",
                "旧记录只有结论没有原始答案，Kit 重算不了，也就证明不了这轮审的是这张图。",
                "按 G6 第 9 条重新出题、收回答案，跑 kit blind collect 写新记录。")
        return
    rnd = data.get("round")
    if not isinstance(rnd, str) or not rnd.strip():
        rep.add("R4", "interior-review.json 没写 round", "不知道审的是哪一轮，重算不了。", "重跑 kit blind collect。")
        return
    review_map = getattr(c, 'md', None)
    if review_map is not None and blind._has_features(blind.review_projection(design)):
        # srctools lazily expands entity brush models in place. Fingerprint the pristine BSP,
        # exactly as `blind plan` does, before reading its transformed occluding geometry.
        review_map = vmap.MapData(review_map.path)
    visual = vmap.visual_sha(review_map) if review_map is not None else {
        "visual_sha": file_hash(c.bsp_path), "geom_sha": "", "unresolved": []}
    if data.get("visual_sha") != visual["visual_sha"]:
        rep.add("R4", f"室内盲审不是这张画面（记录 {str(data.get('visual_sha') or '没写')[:8]}，当前 {visual['visual_sha'][:8]}）",
                "几何或可见材质变了，旧答案不作数。",
                "在当前地图上 kit blind poses 重出机位、重审一轮，再 kit blind collect。")
        return
    ev = blind.evaluate(c.level, rnd, design, visual, review_map)
    c.rule_input_paths.update(ev.get("input_files") or [])
    if ev.get("reused_rooms"):
        rep.notes.append(f"R4 增量复用 {len(ev['reused_rooms'])} 间上轮已通过且进门图无实质变化的房间（免重审）：{'、'.join(ev['reused_rooms'][:6])}{'…' if len(ev['reused_rooms']) > 6 else ''}")
    for s in ev["stale"]:
        rep.add("R4", f"这一轮过期了：{s}", "过期的一轮不能代表现在的图或现在的设计。", "重出机位重审一轮。")
    for p in ev["problems"][:20]:
        rep.add("R4", p, "这一轮的题目和答案对不上，Kit 判不了谁对谁错。", "按 G6 第 9 条重新出题、收回答案。")
    rooms = ev.get("rooms") or {}
    waivers = blind.load_waivers(c.level)
    proj_now = blind.review_projection(design)
    step_now = str(getattr(c, "step", "G9") or "G9").upper()
    r4_stopped, r4_deferred, r4_dropped, r4_round2 = [], [], [], []
    for key in sorted(targets):
        r = rooms.get(key)
        if r is None:
            rep.add("R4", f"{key} 这一轮没有审到", "建出来的空间都要审，空着不算过。",
                    "按 G6 第 9 条重新出机位，这一间也要交。", key=key)
            continue
        rep.object_checked("R4", key)
        if not blind.room_ok(r):
            r_dsha = blind._room_design_sha(proj_now, key)
            fail_cnt = len(blind.room_failed_rounds(c.level, key, r_dsha))
            wv = waivers.get(key)
            if wv is not None:
                ok_w, wmode, werr = blind.check_waiver(key, wv, r, fail_cnt)
                if ok_w:
                    if wmode == "dropped":
                        r4_dropped.append({"id": key, "reason": wv["reason"], "approval": wv["approval"]})
                        continue
                    r4_deferred.append({"id": key, "reason": wv["reason"], "approval": wv["approval"]})
                    if step_now == "G9":
                        rep.uncovered("R4", key, f"已获批带入 G9 终验，待负责人最终拍板：{wv['reason']}")
                    continue
                rep.add("R4", f"{key} 室内盲审豁免不合规：{werr}",
                        "R4 豁免严禁绕过进门读字（view_ok=False），且须有 REVIEW-LOG 留痕与满 3 轮熔断前提。",
                        "修正 work/L<nn>/blind/waivers.json 或先按设计消除进门读字。", key=key)
                continue
            if fail_cnt >= blind.STOP_ROUNDS:
                r4_stopped.append({"id": key, "failed_rounds": fail_cnt, "reasons": r.get("reasons") or []})
                rep.add("R4", f"{key} 室内盲审已连续 {fail_cnt} 轮不同画面未通过，触发熔断硬停：" + "；".join(r.get("reasons") or ["没写出理由"]),
                        "同一间房改了 3 版不同画面仍盲审不过，触发熔断硬停（绝不自动放行）。",
                        "交负责人逐条裁决：① 继续返工；② 批准写入 work/L<nn>/blind/waivers.json（dropped 或 deferred_to_g9，并在 design/REVIEW-LOG.md 留痕；进门读字严禁豁免）。", key=key)
            else:
                round2_tip = ""
                if fail_cnt == 2:
                    r4_round2.append(key)
                    round2_tip = (
                        " 【第2轮失败提醒】已连续 2 轮不同画面未过（下轮将触发 3 轮熔断）：先派 agents.main 看当前进门图与参照照开像素级整改单，"
                        "诊断子 agent 须与下轮匿名盲审严格隔离、整改单严禁写入 handed/。"
                    )
                rep.add("R4", f"{key} 室内盲审没过：" + "；".join(r.get("reasons") or ["没写出理由"]),
                        "认不出这间是什么房间、像不像对不上、或进门机位读得到字，都说明玩家看到的不是设计的那间。",
                        "按 G6 第 9 条改布景或改设计里的 accept / 比对项，再重审这一间。" + round2_tip, key=key)
    for key in sorted(set(rooms) - targets):
        rep.add("R4", f"{key} 审了，但设计里没有这个空间", "记录和设计对不上。", "按设计里的空间 key 重审。", key=key)
    if r4_round2:
        rep.notes.append(
            f"R4 第 2 轮失败提醒（{len(r4_round2)} 间，下轮将触发 3 轮熔断）：先派 agents.main 看图开像素级整改单（与下轮盲审隔离、严禁写入 handed/）："
            f"{'、'.join(r4_round2[:8])}{'…' if len(r4_round2) > 8 else ''}"
        )
    if r4_deferred and step_now != "G9":
        rep.notes.append(f"R4（{step_now}）：{len(r4_deferred)} 间房经负责人批准暂带入 G9 终验（G9 强制单列）：{'、'.join(x['id'] for x in r4_deferred[:6])}")
    c.blind_summary = {"stopped": r4_stopped, "deferred_to_g9": r4_deferred, "dropped": r4_dropped,
                       "reused": ev.get("reused_rooms") or []}


def check_dressing(c, md, design):
    """Q2: every designed room, hall and service space has at least one model in it (by the visible mesh's centre),
    and the map has models at all. A map compiled without its dressing cannot show floating, sunk or clipping
    models; they turn up after the full compile."""
    from shapely.geometry import Point
    rep = c.rep
    vm = md.visible_models()
    C = np.array([(m["lo"] + m["hi"]) / 2 for m in vm]).reshape(-1, 3)
    bare = [k.lower() for k in c.dec("verify_bare_keys")]
    sp = [s for s in (design.spaces() if design else []) if (s[6].get("kind") in ("room", "hall", "service"))
          and not s[6].get("void") and not s[6].get("visible_only")]
    rep.ran("Q2", len(sp) + 1)
    if not len(C):
        rep.add("Q2", "地图里一个模型都没有（静态道具和 prop_* 实体都是 0）", "没有摆件的地图查不出悬空、陷进去、穿插；问题全藏到完整编译以后才暴露。",
                "把摆件（G6）放进地图，重新快速编译再跑 kit verify。")
        return
    for key, poly, z0, z1, sid, lv, s in sp:
        if any(key.lower().startswith(k) for k in bare):
            continue
        inside = [i for i, p in enumerate(C) if z0 - 8 <= p[2] <= z1 and poly.contains(Point(p[0], p[1]))]
        if not inside:
            q = poly.representative_point()
            rep.add("Q2", f"设计空间 {key}（{s.get('use') or s.get('kind')}）里一个模型都没有", "空房间看不出是什么房间；编译时没带摆件的话，摆件的问题要到完整编译以后才暴露。",
                    "按 G6 布景给这个空间摆东西；设计本来就空的，把它的 key 写进 decisions.json 的 verify_bare_keys 并在 manual-checks.md 写理由。",
                    key=key, where=[q.x, q.y, z0])


# ---------------------------------------------------------------- light, sound, vis

def check_light(c, md, design, runs):
    import struct as st_
    from srctools.bsp import BSP_LUMPS
    rep = c.rep
    rep.ran("G1")
    if len(md.bsp.lumps[BSP_LUMPS.LIGHTING].data) + len(md.bsp.lumps[BSP_LUMPS.LIGHTING_HDR].data) == 0:
        rep.add("G1", "BSP 里没有光照数据：这张图没跑 vrad（或 vrad 失败）", "没光照的地图进游戏全亮或全黑，看不出布光。", "跑 vrad（日常 -fast，交付整关不用 -final）。")
    else:
        m = re.findall(r"(\d+) patches after subdivision", runs.get("vrad", ""))
        cap = float(c.dec("vrad_patch_max"))
        if m and int(m[-1]) > cap:
            rep.add("G1", f"vrad 补丁 {m[-1]} 个，超过 {cap:.0f}", "补丁太多 vrad 会退出或极慢。", "室外大面降低光照密度（lightmapscale_out）。")
    lights = []
    d = md.bsp.lumps[BSP_LUMPS.WORLDLIGHTS].data
    for i in range(len(d) // 100):
        if st_.unpack_from("<i", d, i * 100 + 52)[0] != 3:  # skip the sky light
            lights.append(np.array(st_.unpack_from("<3f", d, i * 100)))
    if not lights:
        lights = [vmap_vec(e["origin"]) for e in md.ents if e["classname"] in ("light", "light_spot")]
    L = np.array(lights) if lights else np.zeros((0, 3))
    rep.ran("G2")
    gap = float(c.dec("light_gap_max_u"))
    evr = float(c.dec("event_light_r_u"))
    dark = [k.lower() for k in c.dec("verify_dark_keys")]
    if design:
        # one standard (references/verify.md G2): along the route, lights at most light_gap_max_u apart; measured as
        # every point of the route line (at eye height, sampled every gap / 8) having a light within gap / 2
        lines = {}
        for key, lab, p, kind in design.waypoints():
            if kind == "route" and not any(key.lower().startswith(k) for k in dark):
                lines.setdefault(key, []).append((lab, p))
        step = gap / 8
        for key, pts in lines.items():
            samples = []
            for (la, a), (_, b) in zip(pts, pts[1:]):
                n = max(1, int(np.ceil(np.linalg.norm(b - a) / step)))
                samples += [(la, a + (b - a) * t) for t in np.linspace(0, 1, n, endpoint=False)]
            samples.append(pts[-1])
            P = np.array([p for _, p in samples]) + [0, 0, EYE_H]
            dd = np.linalg.norm(L[None, :, :] - P[:, None, :], axis=2).min(1) if len(L) else np.full(len(P), 1e9)
            dark_s = dd > gap / 2
            i = 0
            while i < len(P):
                if not dark_s[i]:
                    i += 1
                    continue
                j = i
                while j + 1 < len(P) and dark_s[j + 1]:
                    j += 1
                run = float(np.linalg.norm(np.diff(P[i:j + 1], axis=0), axis=1).sum())
                k = i + int(np.argmax(dd[i:j + 1]))
                rep.add("G2", f"{samples[i][0]} 起的一段路线（约 {(run + step) * 0.0254:.0f} m）离光源都超过 {gap / 2 * 0.0254:.0f} m："
                              f"这一段两侧的光源间距超过上限 {gap * 0.0254:.0f} m（最暗处离最近光源 {dd[k] * 0.0254:.0f} m）",
                        "路线上太暗，玩家看不清路和感染者。",
                        "在这一段补光源（配灯具），沿路线相邻光源不超过上限；这一段设计本该暗的，把它的 key 写进 decisions.json 的 verify_dark_keys 并写理由。",
                        key=key, where=P[k] - [0, 0, EYE_H], severity="WARN", extra={"dark_m": round((run + step) * 0.0254, 1)})
                i = j + 1
        for key, owner, o, p, lv in design.objects():
            if p is None or not (o.get("fires") or o.get("kind") in ("button", "event_door", "saferoom_door")) or any(key.lower().startswith(k) for k in dark):
                continue
            dd = np.linalg.norm(L - p, axis=1).min() if len(L) else 1e9
            if dd > evr:
                rep.add("G2", f"互动物 {key} 周围 {evr * 0.0254:.0f} m 内没有光源（最近 {dd * 0.0254:.0f} m）", "玩家要找到它、看清它。", "在旁边补光源，或给它发光（glow）。",
                        key=key, where=p, severity="WARN")
    rep.ran("G3")
    fix = [p.lower() for p in c.dec("light_fixture_models")]
    if fix:
        mods = [(np.array([p.origin.x, p.origin.y, p.origin.z]), p.model.lower()) for p in md.bsp.props] + \
               [(vmap_vec(e["origin"]), e["model"].lower()) for e in md.ents if e["model"].endswith(".mdl")]
        fx = np.array([o for o, m in mods if any(fnmatch.fnmatch(m, pat) for pat in fix)]).reshape(-1, 3)
        r = float(c.dec("light_fixture_r_u"))
        for e in md.ents:
            if e["classname"] not in ("light", "light_spot"):
                continue
            p = vmap_vec(e["origin"])
            if not len(fx) or np.linalg.norm(fx - p, axis=1).min() > r:
                rep.add("G3", f"光源 {e['targetname'] or e['hammerid']} 附近 {r:.0f} 单位内没有灯具模型", "有光没灯：光从空气里发出来。", "在光源处放灯具，或删掉这个光源。",
                        key=design.locate(p) if design else None, where=p, entity=ent_ref(e), severity="WARN")
    rep.ran("G4")
    if not any(e["classname"].startswith("env_soundscape") for e in md.ents):
        rep.add("G4", "地图里没有 env_soundscape", "没有音景的地方一片死寂。", "按美术规范的音景对照表给每种空间类型放 env_soundscape。")


def check_vis(c, md, runs):
    rep = c.rep
    rep.ran("X1")
    v = md.bsp.visibility
    if v is None:
        rep.add("X1", "BSP 里没有可见性数据：这张图没跑 vvis（或 vvis 失败、有漏点）", "没有可见性时整张图每帧都画，帧率很差。", "修好漏点后跑 vvis。")
        return
    pv = v.potentially_visible
    n = len(pv)
    if not n:
        return
    ratio = sum(sum(bin(x).count("1") for x in row) for row in pv) / (n * n)
    lim = float(c.dec("vis_ratio_max"))
    if ratio > lim:
        rep.add("X1", f"平均每个分区看得到 {ratio:.0%} 的分区（上限 {lim:.0%}）", "看得到的越多，每帧画的越多。", "按 G3 第 6 条补 areaportal、hint，不挡视线的构件改 func_detail。")


# ---------------------------------------------------------------- run

def find_files(level, a):
    bd = root() / "build" / f"L{level:02d}"
    bsp = Path(a.bsp).resolve() if a.bsp else None
    if bsp is None:
        cands = sorted(bd.glob("*.bsp"))
        named = [p for p in cands if re.search(rf"c\d+m{level}$", p.stem)]
        cands = named or cands
        if len(cands) != 1:
            raise KitError(f"build/L{level:02d}/ 里{'没有' if not cands else '有不止一个'} BSP：用 --bsp 指定最终编译用的那一张")
        bsp = cands[0]
    if not bsp.exists():
        raise KitError(f"找不到 {bsp}")
    vmf = Path(a.vmf).resolve() if a.vmf else bsp.with_suffix(".vmf")
    log = Path(a.log).resolve() if a.log else bsp.with_suffix(".log")
    return bsp, vmf, log


def run(level, a) -> int:
    c, ctx = _prepare(level, a)
    if c is None:
        return ctx
    _run_checks(c, *ctx)
    return write(c, level, c.step, ctx[2], c.bsp_p, c.vmf_p, c.log_p, a, time.time() - c.t0)


def recompute(level, step="G9", bsp=None, build=None):
    """Re-run verify in memory and return the result dict; nothing on disk changes.

    approve() uses this instead of reading verify.json, which anyone can edit."""
    from types import SimpleNamespace
    a = SimpleNamespace(bsp=str(bsp) if bsp else None, vmf=None, log=None, generator=None, set=None, step=step,
                        out=None, only=None, build=build)
    c, ctx = _prepare(level, a, quiet=True)
    if c is None:
        return ctx
    _run_checks(c, *ctx)
    return report(c, level, c.step, ctx[2], c.bsp_p, c.vmf_p, c.log_p, a, time.time() - c.t0)


def _prepare(level, a, quiet=False):
    """Shared set-up of run() and recompute(): (ctx, (md, log_text, groups, design)), or (None, result) when the
    element gate stops it (run gets an exit code, recompute the gate dict)."""
    import vdesign
    import vmap
    vmap.need_srctools()
    t0 = time.time()
    lv = level_dir(level)
    spec_p, el_p = lv / "spec.json", lv / "elements.json"
    if not spec_p.exists():
        raise KitError(f"没有 {rel(spec_p)}：先跑 kit spec {level}")
    spec = rd(spec_p)
    design = vdesign.Design(spec, rd(el_p)["elements"] if el_p.exists() else [])
    bsp, vmf, log = find_files(level, a)
    gen = a.generator or (local().get("verify", {}) or {}).get("generator") or []
    gen = [gen] if isinstance(gen, str) else gen
    over = {}
    for kv in a.set or []:
        k, _, v = kv.partition("=")
        try:
            over[k] = json.loads(v)
        except ValueError:
            over[k] = v
    c = Ctx(level, bsp, vmf, log, over, gen)
    c.spec, c.spec_p, c.el_p = spec, spec_p, el_p
    c.bsp_p, c.vmf_p, c.log_p, c.t0 = bsp, vmf, log, t0
    import stepgate
    if getattr(a, "step", None):
        step = a.step.upper()
    else:
        L = f"L{level:02d}"
        if stepgate.state_path(root(), L).exists() or any(stepgate.stamp_path(root(), L, s).exists() for s in stepgate.STEPS):
            step = stepgate.compute_state(level)["current_step"]
        else:
            step = "G9"
    c.step = step
    c.out_dir = Path(a.out).resolve() if a.out else root() / "work" / f"L{level:02d}"
    if not getattr(a, "diagnose", False) and not a.only and not quiet:
        gate_errs = stepgate.check_gate(level, step)
        if gate_errs:
            raise KitError("步骤顺序硬闸拦截：" + "；".join(gate_errs))
    groups = []
    for s, gs in STEP_GROUPS:
        groups += gs
        if s == step:
            break
    else:
        raise KitError(f"--step 只能是 {', '.join(s for s, _ in STEP_GROUPS)}")
    if a.only:
        want = a.only.split(",")
        groups = [g for g in groups if g in want]
    # element table first: technical checks on a map whose required elements are not built yet are not progress
    import ident as ident_mod
    short = ident_mod.gate(level, vmf, step)
    if short:
        out = {"schema": "kit.verify/2.0", "level": level, "step": step, "groups": groups,
               "map": {"bsp": rel(bsp), "vmf": rel(vmf)}, "kit": kit_version(), "passed": False, "coverage_complete": False,
               "technical_passed": False, "fail": len(short), "warn": 0, "checks": [], "findings": [],
               "static_uncovered": [], "pending_full": [], "ident_gate": short}
        if quiet:
            return None, out
        c.out_dir.mkdir(parents=True, exist_ok=True)
        wr(c.out_dir / "verify.json", out)
        (c.out_dir / "VERIFY.md").write_text("\n".join([f"# kit verify L{level:02d}（到 {step}）", "",
                                                        "没跑技术检查：要素表还没做齐。先补完、跑 kit ident 通过，再编译、再跑 kit verify。", ""]
                                                       + [f"- {x}" for x in short]) + "\n", encoding="utf-8")
        print(f"kit verify L{level:02d}：要素表还没做齐，技术检查没跑")
        for x in short:
            print("  " + x)
        return None, 1
    md = vmap.MapData(bsp)
    c.md = md
    log_text = log.read_text(encoding="utf-8", errors="ignore") if log.exists() else ""
    # quick or full compile: --build says which one this is meant to be; without it, read from the log
    mode, why = build_mode(vmap.last_runs(log_text))
    c.build_why = why
    if getattr(a, "build", None):
        c.build, c.build_from = a.build, "--build"
    else:
        c.build, c.build_from = mode, "日志"
    return c, (md, log_text, groups, design)


def _run_checks(c, md, log_text, groups, design):
    """Every check for these groups, in order. Nothing is written here: run() and recompute() share it."""
    import vlogic
    import vmap
    if "fresh" in groups:
        check_fresh(c, md, [c.spec_p, c.el_p, root() / "standards" / "decisions.json"], c.spec)
    runs = check_compile(c, md, log_text, design) if "compile" in groups else vmap.last_runs(log_text)
    if "geometry" in groups:
        check_geometry(c, md, design)
        check_ground(c, md, design)
    graph = vlogic.Graph(md)
    W = reach = sim = start = None
    if {"walk", "doors", "interact"} & set(groups):
        W, reach, sim, _, start = play(c, md, design, graph)
    if "walk" in groups:
        check_walk(c, md, design, W, reach, sim, start)
        check_corridors(c, md, design, W)
    if "doors" in groups:
        check_doors(c, md, design, W)
    if "logic" in groups:
        check_logic(c, md, design, graph)
    if "interact" in groups:
        check_interact(c, md, design, W, reach, sim, graph)
    if "entities" in groups:
        check_entities(c, md, design)
        check_guidance(c, md, design)
    if "entities" in groups or "placement" in groups:
        import capabilities
        capabilities.check(c, md, design)
        check_conclusions(c)
    if "supply" in groups:
        check_supply(c, md, design)
    if "supply_support" in groups:
        check_supply_support(c, md, design)
    if "hazard" in groups:
        check_hazard(c, md, design)
        import watercheck
        watercheck.check(c, md, design)
    if "level" in groups:
        check_level(c, md, design)
    if "resources" in groups:
        check_resources(c, md, design)
        check_ident(c)
    if "text" in groups:
        check_text(c, md, design)
    if "models" in groups:
        check_models(c, md, design)
    if "placement" in groups:
        vis_attached = set()
        settled = check_visible(c, md, design, vis_attached)
        check_placement(c, md, design, settled, vis_attached)
        check_mount_heights(c, md, design, set(settled) | vis_attached)
        check_orientation(c, md, design)
    if "looks" in groups:
        check_looks(c, md, design)
    if "dressing" in groups:
        check_dressing(c, md, design)
        check_interior_review(c, design)
    if {"scenery_plan", "scenery_geo", "scenery_view", "scenery_surface", "scenery_visual"} & set(groups):
        import scenery
        want = set()
        for g in ("scenery_plan", "scenery_geo", "scenery_view", "scenery_surface", "scenery_visual"):
            if g in groups:
                want |= set(scenery.GROUPS[g])
        scenery.check(c, md, design, want)
    if "light" in groups:
        check_light(c, md, design, runs)
    if "vis" in groups:
        check_vis(c, md, runs)
    if "looks" in groups and not getattr(c, "skip_deliverables", False):
        import deliverables
        deliverables.check_bsp(c, md, design, c.step)


def plain(x):
    """numpy scalars and arrays to JSON types."""
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if isinstance(x, np.ndarray):
        return [plain(v) for v in x.tolist()]
    if isinstance(x, np.generic):
        return x.item()
    return x


def kit_version():
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(KIT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def report(c, level, step, groups, bsp, vmf, log, a, secs):
    """The verify result for these groups, as one dict. Writes nothing: run() persists it, approve() reads it."""
    import checkcontract
    rep = c.rep
    encoding = getattr(getattr(c, "md", None), "entity_encoding", [])
    if encoding:
        rep.notes.append("实体文字含非法 UTF-8；显示使用反斜杠字节转义，原始字节见 entity_encoding.raw_hex："
                         + json.dumps(encoding, ensure_ascii=False))
    pending = {}
    if c.build == "quick":
        # what only a full compile can judge: neither failed nor passed on a quick compile
        pending = {cid: why for cid, why in FULL_ONLY.items() if CHECKS[cid][0] in groups}
        rep.findings = [f for f in rep.findings if f["check"] not in pending]
    fails = [f for f in rep.findings if f["severity"] == "FAIL"]
    warns = [f for f in rep.findings if f["severity"] == "WARN"]
    checks = []
    inputs = checkcontract.input_manifest(c, getattr(c, "md", None))
    for cid, (g, title) in CHECKS.items():
        if g in groups:
            n_f = sum(1 for f in fails if f["check"] == cid)
            n_w = sum(1 for f in warns if f["check"] == cid)
            coverage = checkcontract.result(cid, rep, cid in pending)
            labels = {"pass": "通过", "fail": "失败", "not_applicable": "不适用（已证）", "unsupported": "未覆盖", "pending_runtime": "运行待验"}
            st = "待完整编译" if cid in pending else labels[coverage["state"]]
            checks.append({"id": cid, "group": g, "title": title, "checked": rep.counts.get(cid, 0), "fail": n_f, "warn": n_w,
                           "pass": coverage["state"] == "pass", "status": st, **coverage,
                           "rule_version": checkcontract.rule_version(cid), "inputs": inputs,
                           "input_sha256": checkcontract.fingerprint(inputs)})
    uncovered = [r["id"] for r in checks if r["state"] == "unsupported" and r["id"] not in pending]
    passed = not fails
    coverage_complete = not uncovered
    build = {"mode": c.build, "from": c.build_from, "log_says": "quick" if c.build_why else "full", "why": c.build_why,
             "vmf_sha": vmf_sha(vmf)}
    out = plain({
        "schema": "kit.verify/2.0", "level": level, "step": step, "groups": groups,
        "map": {"bsp": rel(bsp), "vmf": rel(vmf), "log": rel(log), "bsp_mtime": int(bsp.stat().st_mtime), "bsp_size": bsp.stat().st_size,
                "bsp_sha256": checkcontract.file_hash(bsp)},
        "kit": kit_version(), "seconds": round(secs, 1), "build": build, "only": a.only or None,
        "passed": passed, "coverage_complete": coverage_complete,
        "technical_passed": passed and coverage_complete and c.build == "full" and not pending and not a.only,
        "runtime": "pending_runtime", "static_uncovered": uncovered, "fail": len(fails), "warn": len(warns),
        "pending_full": sorted(pending),
        "provisional": rep.provisional, "decisions_used": sorted(c.used), "notes": rep.notes,
        "checks": checks, "findings": fails + warns,
        **({"ident": c.ident} if hasattr(c, "ident") else {}),
        **({"blind_summary": c.blind_summary} if hasattr(c, "blind_summary") else {}),
        "entity_encoding": encoding,
    })
    return out


def write(c, level, step, groups, bsp, vmf, log, a, secs):
    if getattr(c, "ident_ledger", None) and not getattr(a, "out", None):
        from ident import write_review_status
        write_review_status(*c.ident_ledger)
    out = report(c, level, step, groups, bsp, vmf, log, a, secs)
    passed, uncovered = out["passed"], out["static_uncovered"]
    n_fail, n_warn, pending, checks = out["fail"], out["warn"], out["pending_full"], out["checks"]
    encoding = out["entity_encoding"]
    od = c.out_dir
    if hasattr(c, "object_facts"):
        import capabilities
        wr(od / "object-facts.json", plain({"schema": "kit.object-facts/1", "bsp": rel(bsp),
                                            "objects": capabilities.public_facts(c.object_facts),
                                            "entity_encoding": encoding}))
    wr(od / "verify.json", out)
    if c.build == "quick":
        wr(od / "verify-quick.json", out)
    (od / "VERIFY.md").write_text(markdown(out), encoding="utf-8")
    print(f"kit verify L{level:02d}（到 {step}，{'快速档' if c.build == 'quick' else '完整编译'}）：{'静态核验通过，运行待验' if passed else f'{n_fail} 条错误'}"
          + (f"，{len(uncovered)} 项静态未覆盖（覆盖未完成）" if uncovered else "")
          + (f"，{n_warn} 条提醒" if n_warn else "") + (f"，待完整编译 {'、'.join(sorted(pending))}" if pending else "")
          + f"；{rel(od / 'verify.json')}、{rel(od / 'VERIFY.md')}（{secs:.0f} 秒）")
    for ch in checks:
        if ch["id"] in pending:
            if "-v" in sys.argv:
                print(f"  WAIT {ch['id']} {ch['title']}：待完整编译（{pending[ch['id']]}）")
        elif ch["fail"] or ch["warn"] or ch["state"] in ("unsupported", "pending_runtime") or "-v" in sys.argv:
            print(f"  {ch['state'].upper()} {ch['id']} {ch['title']}：查了 {ch['checked']}，错 {ch['fail']}" + (f"，提醒 {ch['warn']}" if ch["warn"] else "")
                  + ("；" + "；".join(r["reason"] for r in ch["reasons"][:3]) if ch["reasons"] else ""))
    if n_fail or n_warn:
        print(f"  完整全量明细（含全部坐标/方位/材质）已写入 {rel(od / 'verify.json')}；修复前请先离线读全量列表攒批一次改齐")
    if out["provisional"]:
        print("  待补的待决定项（用了 Kit 起始值）：" + "、".join(sorted(out["provisional"])))
    try:
        in_project = bsp.resolve().is_relative_to(root().resolve())
    except Exception:
        in_project = False
    if in_project and not a.only and not getattr(a, "out", None) and not getattr(a, "diagnose", False):
        import stepgate
        step_passed = (passed and out["coverage_complete"]) if step.upper() == "G9" else passed
        stepgate.record_stamp(level, step, step_passed, vmf_sha=out["build"]["vmf_sha"],
                              bsp_sha=out["map"]["bsp_sha256"], build_mode=c.build,
                              coverage_complete=out["coverage_complete"])
    return 0 if passed else 1


def markdown(o):
    L = [f"# kit verify L{o['level']:02d}（到 {o['step']}）", "",
         f"地图 {o['map']['bsp']}；结果：{'通过' if o['passed'] else '没通过'}，错误 {o['fail']} 条，提醒 {o['warn']} 条。"
         + ("" if o.get("coverage_complete") else f"静态覆盖未完成：{len(o.get('static_uncovered') or [])} 项未覆盖（{'、'.join(o['static_uncovered'])}），交付前逐个给结论。")
         + f"Kit {o['kit']}。", "",
         "静态核验与技术发布门槛、运行验收分开；运行待验：" + o.get("runtime", "pending_runtime") + "。", "",
         f"编译：{'快速档' if o['build']['mode'] == 'quick' else '完整编译'}（按{o['build']['from']}）"
         + (f"；日志里：{'；'.join(o['build']['why'])}" if o["build"]["why"] else "")
         + (f"。待完整编译（快速档上不判，完整编译后再跑一次 kit verify）：{'、'.join(o['pending_full'])}" if o["pending_full"] else "") + "。", "",
         "每条错误写了：哪一项检查、设计元素 key、Hammer 坐标、地图里的实体、错在哪、为什么要紧、怎么改。改完重新生成、编译，再跑 kit verify。"
         "检查项的说明见 Kit 的 references/verify.md。", ""]
    if o["provisional"]:
        L += ["## 待补的待决定项", "", "下面这些值项目还没定，这次用了 Kit 的起始值。按 G0 第 7 条加进 standards/decisions.json（暂定，写 why 和 verify）：", ""]
        L += [f"- {k} = {json.dumps(v['value'], ensure_ascii=False)}（{v['from']}）" for k, v in sorted(o["provisional"].items())]
        L.append("")
    L += ["## 各项检查", "", "| 编号 | 检查 | 结果 | 查了 | 错 | 提醒 |", "|---|---|---|---|---|---|"]
    L += [f"| {c['id']} | {c['title']} | {c['status']} | {c['checked']} | {c['fail']} | {c['warn']} |" for c in o["checks"]]
    L.append("")
    for ch in o["checks"]:
        if ch.get("reasons"):
            L += [f"- {ch['id']} {ch['state']}：" + "；".join(f"{r.get('object') or ''} {r['reason']}" for r in ch["reasons"])]
    L.append("")
    if o["notes"]:
        L += ["说明：" + "；".join(o["notes"]), ""]
    if "ident" in o:
        ident = o["ident"]
        title = "要素表（设计）" if ident.get("source") == "design" else "外观识别要素"
        L += [f"## {title}", ""]
        if ident.get("source") == "design":
            L += [f"必做 {ident['must']} 条，通过 {ident['complete']} 条，不一样 {len(ident['different'])} 条，"
                  f"含不可比项 {len(ident['incomparable'])} 条，放弃 {len(ident['dropped'])} 条，"
                  f"其余未完成 {len(ident['pending'])} 条。"
                  "同一条可同时有不一样项和不可比项。", ""]
        else:
            L += [f"必做 {ident['must']} 项，完成 {ident['complete']} 项。", ""]
        if ident["dropped"]:
            L += ["已放弃的条目", ""]
            L += [f"- {row['id']}（{row['reason'] or '缺理由'}，{row['approval'] or '缺用户同意记录'}）"
                  for row in ident["dropped"]]
            L.append("")
        if ident.get("deferred_to_g9"):
            L += ["已获负责人批准带入 G9 终验的条目（G9 须最终拍板：补修或改为 dropped）", ""]
            L += [f"- {row['id']}（{row.get('what', '')}）：{row['reason']}（批准：{row['approval']}）"
                  for row in ident["deferred_to_g9"]]
            L.append("")
        if ident.get("stopped"):
            L += ["比对三轮仍不一样、已停止重试的条目（G9 消息单列，交负责人定）", ""]
            L += [f"- {row['id']}（{row['what']}）：{row['diff']}" for row in ident["stopped"]]
            L.append("")
        all_incomparable = {row["id"] for row in ident.get("all_incomparable", [])}
        for title, rows in (("含部分不可比项的要素", [r for r in ident.get("incomparable", []) if r["id"] not in all_incomparable]),
                            ("无任何可比项的要素", ident.get("all_incomparable", []))):
            if not rows:
                continue
            L += [f"### {title}（{len(rows)} 条）", "", "交负责人决定补素材、改设计或同意放弃。", ""]
            for row in rows:
                L.append(f"- `{row['id']}`")
                for item, detail in row["items"].items():
                    why = "；".join(f"{ref} {reason}" for ref, reason in detail["reasons"].items())
                    L.append(f"  - {item}。{why}。缺 {detail['needed']}。")
            L.append("")
    if o["findings"]:
        L += ["## 问题", ""]
        for i, f in enumerate(o["findings"], 1):
            L += [f"### {i}. [{f['severity']}] {f['check']} {f['title']}", ""]
            if f.get("key"):
                L.append(f"- 设计元素：{f['key']}")
            if f.get("where"):
                L.append(f"- 位置（Hammer）：{f['where']}")
            if f.get("entity"):
                L.append(f"- 地图里：{json.dumps(f['entity'], ensure_ascii=False)}")
            L += [f"- 错在哪：{f['what']}", f"- 为什么：{f['why']}", f"- 怎么改：{f['fix']}"]
            for k, lab in (("stuck_at", "卡住的位置"), ("stuck_key", "卡住处的设计元素"), ("near", "附近挡路的"), ("blocking", "挡住的"), ("covering", "盖住按钮的")):
                if f.get(k):
                    L.append(f"- {lab}：{json.dumps(f[k], ensure_ascii=False)}")
            L.append("")
    return "\n".join(L) + "\n"
