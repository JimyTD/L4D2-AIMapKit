"""AI-facing L4D2 knowledge base: compact progressive index + structured per-topic records.

Two-layer layout under <Kit>/kb/:
  - index.jsonl: one compact JSON object per line (id, steps, classes, tags, when) for low-token discovery.
  - entries/<id>.json: full structured record (rules, anti_patterns, invariants, verified vanilla evidence).
"""

from __future__ import annotations

import json
from pathlib import Path

from project import KIT, KitError, local, rd, root, wr

KB_DIR = KIT / "kb"
INDEX_PATH = KB_DIR / "index.jsonl"
ENTRIES_DIR = KB_DIR / "entries"


def load_index() -> list[dict]:
    if not INDEX_PATH.exists():
        raise KitError(f"知识库索引不存在：{INDEX_PATH}")
    out = []
    for line in INDEX_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def load_entry(entry_id: str) -> dict:
    if Path(entry_id).name != entry_id or entry_id in (".", ".."):
        raise KitError("条目 ID 不能是路径")
    p = ENTRIES_DIR / f"{entry_id}.json"
    if not p.exists():
        raise KitError(f"找不到知识条目：{entry_id}")
    return json.loads(p.read_text(encoding="utf-8"))


def _fmt_index_line(row: dict) -> str:
    steps = ",".join(row.get("steps") or [])
    classes = ",".join(row.get("classes") or [])
    tags = ",".join(row.get("tags") or [])
    return f"{row['id']}\t[{steps}]\t{classes}\t#{tags}\t{row.get('when', '')}"


def list_cmd(step: str | None = None) -> int:
    rows = load_index()
    if step:
        want = step.strip().upper()
        rows = [r for r in rows if want in [s.upper() for s in r.get("steps") or []]]
    for r in rows:
        print(_fmt_index_line(r))
    return 0


def search_cmd(terms: list[str], step: str | None = None) -> int:
    rows = load_index()
    if step:
        want_step = step.strip().upper()
        rows = [r for r in rows if want_step in [s.upper() for s in r.get("steps") or []]]
    q = [t.strip().lower() for t in terms if t.strip()]
    hits = []
    for r in rows:
        entry = load_entry(r["id"])
        hay = " ".join([
            r["id"],
            " ".join(r.get("steps") or []),
            " ".join(r.get("classes") or []),
            " ".join(r.get("tags") or []),
            r.get("when", ""),
            " ".join(entry.get("rules") or []),
            " ".join(entry.get("anti_patterns") or []),
            json.dumps(entry, ensure_ascii=False),
        ]).lower()
        if all(t in hay for t in q):
            hits.append(r)
    if not hits:
        print("（没有匹配条目；先用 kit kb list 看索引，或用 kit game find 现查原版地图）")
        return 0
    for r in hits:
        print(_fmt_index_line(r))
    return 0


def content_hash(record):
    import hashlib
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def show_cmd(ids: list[str], fmt: str = "compact", version=None, record_path=None) -> int:
    if version:
        if not record_path:
            raise KitError("检索采用旧版本需 --record <已有实施/交付 JSON>")
        record = rd(_record_path(record_path))
        old = record.get("kb_versions", {}).get(version)
        if old is None or content_hash(old) != version or old.get("id") not in ids:
            raise KitError("采用记录不存在该内容版本或指纹不符")
        records = [old]
    else:
        records = [load_entry(i) for i in ids]
    if fmt == "json":
        print(json.dumps(records[0] if len(records) == 1 else records, ensure_ascii=False, indent=2))
        return 0
    for idx, rec in enumerate(records):
        if idx:
            print("---")
        print(f"# {rec['id']}  steps={','.join(rec['steps'])}  classes={','.join(rec['classes'])}")
        print(f"when: {rec['when']}")
        print(f"hash: {content_hash(rec)}")
        for field in ("facts", "preconditions", "procedures", "recommendations", "variants", "limitations"):
            if rec.get(field):
                print(field + ":")
                for item in rec[field]:
                    print("  - " + (item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)))
        print("rules:（兼容条件性建议；按上文前提、变体与限制使用，非通用硬检查）")
        for r in rec.get("rules") or []:
            print(f"  - {r}")
        if rec.get("anti_patterns"):
            print("anti_patterns:")
            for a in rec["anti_patterns"]:
                print(f"  - {a}")
        if rec.get("invariants"):
            print("invariants:")
            for inv in rec["invariants"]:
                print(f"  - [{inv.get('check')}] {inv.get('rule')}" + (f"；scope: {inv['scope']}" if inv.get("scope") else ""))
        if rec.get("evidence"):
            print("evidence:")
            for ev in rec["evidence"]:
                head = ev.get("map") or ev.get("source") or "local"
                ent = f" {ev['entity']}" if ev.get("entity") else ""
                org = f" @ {ev['origin']}" if ev.get("origin") else ""
                print(f"  - {head}{ent}{org}: {ev.get('notes', '')}")
                if ev.get("keys"):
                    print("    keys: " + json.dumps(ev["keys"], ensure_ascii=False))
                if ev.get("outputs"):
                    print("    outputs: " + json.dumps(ev["outputs"], ensure_ascii=False))
    return 0


def _record_path(value):
    p = (root() / value).resolve()
    if not p.is_relative_to(root()) or p.suffix != ".json" or p.relative_to(root()).parts[0] not in ("work", "build"):
        raise KitError("采用记录必须在本项目已有 work/ 或 build/ JSON 产物中")
    if not p.exists():
        raise KitError("采用记录产物不存在；先完成实施/交付产物再记录采用")
    return p


def adopt_cmd(entry_id, record_path, key, mode, preconditions, consumers=()):
    p = _record_path(record_path)
    entry = load_entry(entry_id)
    h = content_hash(entry)
    record = rd(p)
    record.setdefault("kb_versions", {})[h] = entry
    rows = record.setdefault("kb_adoptions", [])
    rows[:] = [r for r in rows if not (r.get("key") == key and r.get("id") == entry_id)]
    rows.append({"key": key, "id": entry_id, "hash": h, "mode": mode,
                 "satisfied_preconditions": list(preconditions), "consumers": list(consumers)})
    wr(p, record)
    lp = root() / "kit.local.json"
    loc = rd(lp) if lp.exists() else {}
    link = p.relative_to(root()).as_posix()
    paths = loc.setdefault("kb_records", [])
    if link not in paths:
        paths.append(link)
    wr(lp, loc)
    print(f"已记录采用：{link} {key} -> {entry_id}@{h}；引用不代替理解/成品/运行验收")
    return 0


def adoption_impacts():
    out = []
    for value in local().get("kb_records", []):
        try:
            p = _record_path(value)
            record = rd(p)
        except (KitError, OSError, ValueError) as exc:
            out.append({"record": value, "state": "unsupported", "reason": str(exc)})
            continue
        for row in record.get("kb_adoptions", []):
            why = None
            old = record.get("kb_versions", {}).get(row.get("hash"))
            if old is None or content_hash(old) != row.get("hash"):
                why = "采用内容版本缺失或指纹不符"
            try:
                current = load_entry(row["id"])
                if current.get("withdrawn"):
                    why = "已采用条目撤回"
                elif content_hash(current) != row.get("hash"):
                    why = "已采用条目内容改变；对象待复核"
            except KitError:
                why = "已采用条目删除；对象待复核"
            if why:
                out.append({**row, "record": value, "state": "unsupported", "reason": why})
    return out


def adoption_notice():
    records = local().get("kb_records", [])
    if not records:
        print("KB 采用：未建立追溯（不猜测历史采用）")
        return
    print("KB 接班采用记录：" + "、".join(records))
    for row in adoption_impacts():
        print(f"  待复核 {row['record']} {row.get('key', '')} -> {row.get('id', '')}: {row['reason']}"
              + ("；受影响关/共用消费者：" + "、".join(row["consumers"]) if row.get("consumers") else ""))
