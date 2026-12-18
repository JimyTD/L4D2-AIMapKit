"""Deterministic planning & detail-design automation helpers (KIT-U08 & KIT-U09):
- kit sync-project: render Kit-managed summary block in PROJECT.md
- kit sources add-oral: record oral confirmation + index.json + FACTS.md confirmation header
- kit sources add --clean: deduplicate by URL/SHA256 & remove merged inbox
- kit detail auto-origin: compute centered Hammer origin_m for layout.json
- kit detail visible-faces: compute structure edges visible from routes
- kit detail split-gaps: split gaps.json by affects into design-revision vs build-self buckets
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import re
from pathlib import Path

from project import KitError, level_dir, rd, root, wr

SYNC_BEGIN = "<!-- kit:sync:begin -->"
SYNC_END = "<!-- kit:sync:end -->"


def sync_project(project: Path | None = None) -> int:
    """Render a deterministic Kit-synced summary block inside PROJECT.md without touching manual prose."""
    import manage
    import stepgate
    r = project or root()
    pm = r / "PROJECT.md"
    if not pm.exists():
        raise KitError("找不到 PROJECT.md")
    lines = [SYNC_BEGIN, "## Kit 自动状态同步（由 `kit sync-project` 生成，勿手改）", ""]
    shared = manage.shared_structures()
    if shared:
        lines.append("### 共享结构体")
        for s in shared:
            lines.append(f"- {s['name']}：第 {'、'.join(map(str, s['levels']))} 关共用；写入关 L{int(s['writer']):02d}")
        lines.append("")
    lines.append("### 各关步骤快照")
    for ld in sorted((r / "design" / "detail").glob("L[0-9]*")):
        L = ld.name
        n = int(L[1:])
        st = stepgate.compute_state(n, project=r)
        dl = len(rd(ld / "deliverables.json").get("items", [])) if (ld / "deliverables.json").exists() else 0
        lines.append(f"- {L}：当前步 `{st['current_step']}`；交付细目 {dl} 条")
    lines.append(SYNC_END)
    block = "\n".join(lines)
    text = pm.read_text(encoding="utf-8")
    if SYNC_BEGIN in text and SYNC_END in text:
        new_text = re.sub(re.escape(SYNC_BEGIN) + r".*?" + re.escape(SYNC_END), block, text, flags=re.S)
    else:
        sep = "" if text.endswith("\n") else "\n"
        new_text = text + sep + "\n" + block + "\n"
    pm.write_text(new_text, encoding="utf-8")
    print("已同步 PROJECT.md 的 Kit 自动状态块")
    return 0


def sources_add_oral(level: int, subject: str, text: str, project: Path | None = None) -> int:
    """Record user oral reply to sources/oral/, assign Sxxxx in sources/index.json, and stamp FACTS.md."""
    r = project or root()
    idx_p = r / "sources" / "index.json"
    idx = rd(idx_p) if idx_p.exists() else []
    nxt = max((int(s["id"][1:]) for s in idx if re.fullmatch(r"S\d{4}", str(s.get("id", "")))), default=0) + 1
    sid = f"S{nxt:04d}"
    today = datetime.date.today().isoformat()
    oral_dir = r / "sources" / "oral"
    oral_dir.mkdir(parents=True, exist_ok=True)
    rel_path = f"oral/{sid}-L{level:02d}.md"
    (r / "sources" / rel_path).write_text(f"# {sid} 口述确认（L{level:02d} · {today}）\n\n{text}\n", encoding="utf-8")
    idx.append({
        "id": sid,
        "type": "oral",
        "path": rel_path,
        "subject": subject,
        "grade": "确认",
        "use": ["structure"],
        "date": today,
        "note": text[:80],
    })
    wr(idx_p, idx)
    facts = r / "design" / "detail" / f"L{level:02d}" / "FACTS.md"
    if facts.exists():
        ft = facts.read_text(encoding="utf-8")
        if "确认：" not in ft[:300]:
            facts.write_text(f"确认：{today}（{sid}）\n\n" + ft, encoding="utf-8")
    print(f"已录入口述资料 {sid} -> sources/{rel_path}")
    return 0


def sources_add_clean(inbox: Path, project: Path | None = None) -> int:
    """Deduplicate inbox entries by url or file sha256, merge into sources/index.json, and remove inbox."""
    import manage
    r = project or root()
    idx_p = r / "sources" / "index.json"
    idx = rd(idx_p) if idx_p.exists() else []
    seen_urls = {str(s.get("url") or "").strip() for s in idx if s.get("url")}
    seen_hashes = set()
    for s in idx:
        p = r / "sources" / str(s.get("path") or "")
        if p.is_file():
            seen_hashes.add(hashlib.sha256(p.read_bytes()).hexdigest())
    nxt = max((int(s["id"][1:]) for s in idx if re.fullmatch(r"S\d{4}", str(s.get("id", "")))), default=0) + 1
    cand = rd(inbox)
    added, skipped = 0, 0
    for c in cand:
        url = str(c.get("url") or "").strip()
        fp = r / "sources" / str(c.get("path") or "")
        fhash = hashlib.sha256(fp.read_bytes()).hexdigest() if fp.is_file() else ""
        if (url and url in seen_urls) or (fhash and fhash in seen_hashes):
            skipped += 1
            continue
        entry = {k: v for k, v in c.items() if k != "id"}
        entry["id"] = f"S{nxt:04d}"
        entry.setdefault("date", datetime.date.today().isoformat())
        idx.append(entry)
        if url:
            seen_urls.add(url)
        if fhash:
            seen_hashes.add(fhash)
        nxt += 1
        added += 1
    wr(idx_p, idx)
    inbox.unlink(missing_ok=True)
    print(f"sources add --clean: 合并 {added} 条，去重跳过 {skipped} 条，已删除 {inbox.name}")
    return manage.sources_check()


def auto_origin(level: int, write_back: bool = False, project: Path | None = None) -> int:
    """D5 deterministic origin_m calculator centering all level geometry inside Hammer bounds."""
    r = project or root()
    ld = r / "design" / "detail" / f"L{level:02d}"
    xs, ys = [], []
    for f in sorted((ld / "areas").glob("*.json")):
        if f.name.endswith((".check.json", ".build.json")):
            continue
        d = rd(f)
        for pt in d.get("area") or []:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
    for f in sorted((ld / "structures").glob("*.json")):
        if f.name.endswith((".check.json", ".build.json")):
            continue
        d = rd(f)
        orig = (d.get("frame") or {}).get("origin")
        if isinstance(orig, (list, tuple)) and len(orig) >= 2:
            xs.append(float(orig[0]))
            ys.append(float(orig[1]))
    if not xs:
        raise KitError(f"L{level:02d} 找不到任何开放区或结构体坐标")
    ox = round((min(xs) + max(xs)) / 2.0, 1)
    oy = round((min(ys) + max(ys)) / 2.0, 1)
    span_u = max((max(xs) - min(xs)) / 0.0254, (max(ys) - min(ys)) / 0.0254) / 2.0
    print(f"L{level:02d} 建议 origin_m: [{ox}, {oy}]（半跨约 {span_u:.0f} u，距 ±16384 余量 {16384 - span_u:.0f} u）")
    if write_back and (ld / "layout.json").exists():
        lay = rd(ld / "layout.json")
        lay["origin_m"] = [ox, oy]
        lay.setdefault("origin_why", "kit detail auto-origin 按整关外接框中心自动计算")
        wr(ld / "layout.json", lay)
        print("已回写 layout.json 的 origin_m")
    return 0


def split_gaps(level: int, project: Path | None = None) -> int:
    """D7 deterministic triage of work/L<nn>/gaps.json by affects into design-revision vs build-self."""
    r = project or root()
    L = f"L{level:02d}"
    gp = r / "work" / L / "gaps.json"
    if not gp.exists():
        print(f"{L} 无 gaps.json")
        return 0
    allowed = {"walk", "vault", "sight", "trigger"}
    rows = rd(gp)
    to_design, to_build, bad = [], [], []
    for row in rows:
        if row.get("status") in ("已关闭", "已驳回"):
            continue
        aff = row.get("affects") or []
        if not isinstance(aff, list) or any(a not in allowed for a in aff):
            bad.append(f"{row.get('id', '?')}: affects 非法（须属 walk/vault/sight/trigger）")
            continue
        if aff:
            to_design.append(row)
        else:
            to_build.append(row)
    for b in bad:
        print("FAIL " + b)
    print(f"# {L} gaps 分流：交设计修订 {len(to_design)} 条 | 生成线自决 {len(to_build)} 条")
    for x in to_design:
        print(f"  [设计] {x.get('id')} ({','.join(x.get('affects', []))})：{x.get('problem', '')}")
    for x in to_build:
        print(f"  [生成] {x.get('id')}：{x.get('problem', '')}")
    return 1 if bad else 0
