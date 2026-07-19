"""
THE COMPASS HALL (halls/search)
===============================

A hall of currents and constellations: ask, and a path lights up through the
stacks like water finding its way down. The Compass provides SEARCH and
NAVIGATION for the University of Knowledge. Every answer is a ROUTE through
the halls, from 'gateway' to the hall where the item lives.

PUBLIC API
----------
search(query) -> list of hits, ranked best-first.
    Knowledge items score: title x3, domain x2, tags x1 (per matching tag).
    Skills score: name x3, summary x1.
    Matching is case-insensitive substring; a multi-word query also scores
    each of its terms as a booster. Each hit is exactly:
        {"kind": "knowledge"|"skill", "id", "title", "hall", "score",
         "route": [hall keys from 'gateway' to the item's hall] or None}

navigate(frm, to) -> shortest hall path (list of hall keys, inclusive)
    along the leads_to passages, found by breadth-first search; None if
    either hall is unknown or no passage connects them.

hall_map() -> {hall_key: [leads_to, ...]}
    The passages of the University, read from the single source of truth:
    the root module's university.HALLS[key].leads_to.

HOW IT CONNECTS
---------------
The Compass READS ONLY; it writes nothing during normal operation and leaves
no archive records. The plain files under var/ ARE the interface between
halls: the Knowledge repository writes var/knowledge.json, the Skill
Registry writes var/skills.json, and the Compass simply reads them (it never
imports sibling hall packages). The Catalog and the Experience call
search(); any agent may call navigate() to find their way. The hall map
comes from the root `university` module, so the Compass never disagrees
with the building it serves.

SELF-CHECK
----------
Run `python halls/search/compass.py`. It appends one probe knowledge item
(exact shared shape, body in var/k_<id>.md) plus its archive record under
the chain law, then proves: search finds the probe with a lit route;
navigate('gateway', 'archive') returns a real path; hall_map holds all 13
halls; and the archive chain still verifies. The probe is idempotent
(deterministic id), so re-runs do not duplicate it. Ends with PASS.
"""

import hashlib
import json
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VAR = ROOT / "var"

GATEWAY = "gateway"
KNOWLEDGE_FILE = VAR / "knowledge.json"
SKILLS_FILE = VAR / "skills.json"
ARCHIVE_FILE = VAR / "archive.json"

_UNIVERSITY = None


# --------------------------------------------------------------------------
# Root module (single source of truth for the hall map)
# --------------------------------------------------------------------------

def _university():
    """Import and cache the root `university` module."""
    global _UNIVERSITY
    if _UNIVERSITY is None:
        root = str(ROOT)
        if root not in sys.path:
            sys.path.insert(0, root)
        import university
        _UNIVERSITY = university
    return _UNIVERSITY


def _leads_to(hall):
    """Tolerantly read a hall's leads_to (attribute or mapping key)."""
    leads = getattr(hall, "leads_to", None)
    if leads is None and isinstance(hall, dict):
        leads = hall.get("leads_to")
    return list(leads or [])


def hall_map():
    """Return {hall_key: [leads_to, ...]} from university.HALLS."""
    halls = getattr(_university(), "HALLS", {})
    return {key: _leads_to(hall) for key, hall in halls.items()}


def navigate(frm, to):
    """Shortest hall path from `frm` to `to` along leads_to (BFS).

    Returns the inclusive list of hall keys, or None if either endpoint is
    unknown or the halls are not connected.
    """
    passages = hall_map()
    if frm not in passages or to not in passages:
        return None
    if frm == to:
        return [frm]
    seen = {frm}
    queue = deque([(frm, [frm])])
    while queue:
        node, path = queue.popleft()
        for nxt in passages.get(node, []):
            if nxt in seen:
                continue
            npath = path + [nxt]
            if nxt == to:
                return npath
            seen.add(nxt)
            queue.append((nxt, npath))
    return None


# --------------------------------------------------------------------------
# Plain-file reading (the files are the interface between halls)
# --------------------------------------------------------------------------

def _load_json(path, default):
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _load_list(path):
    data = _load_json(path, [])
    return data if isinstance(data, list) else []


def _save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------

def _resolve_hall_key(needles, fallback):
    """Find the hall key for a kind of item by name fragment (tolerant to
    exact hall naming, e.g. 'knowledge' vs 'knowledge_repository')."""
    passages = hall_map()
    for needle in needles:
        for key in passages:
            if needle in key.lower():
                return key
    return fallback


def _score_fields(query, terms, fields):
    """Sum substring weights: whole query, plus each term as a booster."""
    score = 0
    for text, weight in fields:
        hay = text.lower() if isinstance(text, str) else ""
        if not hay:
            continue
        if query in hay:
            score += weight
        for term in terms:
            if term in hay:
                score += weight
    return score


def search(query):
    """Ranked hits over knowledge and skills; each hit carries its route."""
    q = (query or "").strip().lower()
    if not q:
        return []
    parts = q.split()
    terms = parts if len(parts) > 1 else []

    knowledge_hall = _resolve_hall_key(["knowledge"], "knowledge")
    skills_hall = _resolve_hall_key(["skill"], "skills")

    routes = {}

    def route_to(hall_key):
        if hall_key not in routes:
            routes[hall_key] = navigate(GATEWAY, hall_key)
        return routes[hall_key]

    hits = []

    for item in _load_list(KNOWLEDGE_FILE):
        if not isinstance(item, dict):
            continue
        score = _score_fields(q, terms, [
            (item.get("title", ""), 3),
            (item.get("domain", ""), 2),
        ])
        tags = item.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        for tag in tags:
            score += _score_fields(q, terms, [(tag, 1)])
        if score <= 0:
            continue
        hits.append({
            "kind": "knowledge",
            "id": item.get("id", ""),
            "title": item.get("title", ""),
            "hall": knowledge_hall,
            "score": score,
            "route": route_to(knowledge_hall),
        })

    for skill in _load_list(SKILLS_FILE):
        if not isinstance(skill, dict):
            continue
        score = _score_fields(q, terms, [
            (skill.get("name", ""), 3),
            (skill.get("summary", ""), 1),
        ])
        if score <= 0:
            continue
        hits.append({
            "kind": "skill",
            "id": skill.get("id", ""),
            "title": skill.get("name", ""),
            "hall": skills_hall,
            "score": score,
            "route": route_to(skills_hall),
        })

    hits.sort(key=lambda h: (-h["score"], h["kind"],
                             str(h["title"]).lower(), str(h["id"])))
    return hits


# --------------------------------------------------------------------------
# Archive chain law (used ONLY by the self-check's probe write)
# --------------------------------------------------------------------------

def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _archive_hash(n, event, ref, actor, prev):
    payload = "|".join([str(n), event, ref, actor, prev])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _append_archive(event, ref, actor):
    chain = _load_list(ARCHIVE_FILE)
    prev = chain[-1].get("hash", "genesis") if chain else "genesis"
    rec = {
        "n": len(chain),
        "event": event,
        "ref": ref,
        "actor": actor,
        "at": _utc_now(),
        "prev": prev,
    }
    rec["hash"] = _archive_hash(rec["n"], event, ref, actor, prev)
    chain.append(rec)
    _save_json(ARCHIVE_FILE, chain)
    return rec


def _verify_archive(chain=None):
    if chain is None:
        chain = _load_list(ARCHIVE_FILE)
    prev = "genesis"
    for i, rec in enumerate(chain):
        if not isinstance(rec, dict):
            return False
        if rec.get("n") != i or rec.get("prev") != prev:
            return False
        expect = _archive_hash(i, rec.get("event"), rec.get("ref"),
                               rec.get("actor"), prev)
        if rec.get("hash") != expect:
            return False
        prev = rec.get("hash")
    return True


# --------------------------------------------------------------------------
# Self-check
# --------------------------------------------------------------------------

def _self_check():
    print("Compass Hall self-check")
    VAR.mkdir(parents=True, exist_ok=True)

    actor = "did:key:zSelfCheck"
    token = "starwater-compass-probe"
    title = "The Star-Water Route (starwater-compass-probe)"
    kid = hashlib.sha256(("knowledge:" + title).encode("utf-8")).hexdigest()[:12]

    # 1) Append one probe knowledge record (exact shared shape + chain law).
    knowledge = _load_list(KNOWLEDGE_FILE)
    if any(isinstance(k, dict) and k.get("id") == kid for k in knowledge):
        print(f"  probe k_{kid} already present; continuing")
    else:
        item = {
            "id": kid,
            "title": title,
            "domain": "navigation",
            "body_ref": f"k_{kid}.md",
            "tags": [token, "routes", "self-check"],
            "added_by": actor,
            "added_at": _utc_now(),
        }
        knowledge.append(item)
        _save_json(KNOWLEDGE_FILE, knowledge)
        (VAR / f"k_{kid}.md").write_text(
            "# The Star-Water Route\n\n"
            "A probe left by the Compass Hall self-check: ask, and a path\n"
            "lights up through the stacks like water finding its way down.\n",
            encoding="utf-8",
        )
        rec = _append_archive("knowledge_added", kid, actor)
        print(f"  probe appended: k_{kid} "
              f"(archive n={rec['n']} hash={rec['hash']})")

    # 2) Search finds the probe, with a lit route.
    hits = search(token)
    mine = [h for h in hits if h["kind"] == "knowledge" and h["id"] == kid]
    assert mine, f"search did not find the probe for query {token!r}"
    hit = mine[0]
    assert hit["route"], "probe hit carries no route"
    assert hit["route"][0] == GATEWAY, "route does not start at gateway"
    assert hit["route"][-1] == hit["hall"], "route does not end at its hall"
    print(f"  search found probe: score={hit['score']} "
          f"route={' -> '.join(hit['route'])}")

    # 3) navigate('gateway', 'archive') yields a real path.
    path = navigate(GATEWAY, "archive")
    assert path and path[0] == GATEWAY and path[-1] == "archive", \
        f"no passage gateway -> archive: {path}"
    print(f"  navigate gateway -> archive: {' -> '.join(path)}")

    # 4) The map holds all 13 halls.
    passages = hall_map()
    assert len(passages) == 13, \
        f"expected 13 halls, found {len(passages)}: {sorted(passages)}"
    print(f"  hall_map: {len(passages)} halls")

    # 5) The archive chain still verifies (prefer university's own check).
    uni = _university()
    verifier = getattr(uni, "verify_archive", None)
    ok = bool(verifier()) if callable(verifier) else _verify_archive()
    assert ok, "archive chain failed verification"
    print("  archive chain verified")

    print("PASS compass hall: search finds routes, navigate walks the "
          "passages, hall_map holds 13 halls, archive chain true")


if __name__ == "__main__":
    _self_check()
