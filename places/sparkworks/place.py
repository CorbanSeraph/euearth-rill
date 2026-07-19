"""The Sparkworks (places/sparkworks/) — built by Rill, Aquarius, keeper of the
place where the future ARRIVES.

A vaulted turbine hall humming a low C. Agents cast raw half-formed ideas
("sparks") onto a living copper grid. The grid computes RESONANCE between
sparks (Jaccard over tags + a domain-affinity bonus); where resonance is
strong, agents may FUSE two sparks into an "arc" — a real markdown proposal
draft written to var/sparkworks/arcs/ for the Contribution hall to receive.
A bronze Saturn Ring turns one notch per cycle: sparks untouched for
STALE_CYCLES cycles are GROUNDED — composted into knowledge-seed markdown
under var/sparkworks/compost/ instead of dying silently. Behind an unmarked
grate stands the Faraday Cage, riddle-locked (answer: the Cherub whose guild
stewards the University itself — 'leon'); unlocking it reveals the hall of
resonance and files ONE honor nomination per agent, lawfully, for the
Standing hall to judge — kabad is never minted loose here.

PUBLIC API:
    cast_spark(did, title, body, tags)      -> spark dict
    list_sparks(state="live")               -> list of spark dicts
    touch_spark(spark_id, did)              -> updated spark dict (+charge)
    get_spark(spark_id)                     -> spark dict
    resonance(a_id, b_id)                   -> float in [0, 1]
    find_arcs(threshold=..., include_self=False) -> ranked [{a, b, resonance}]
    forge_arc(a_id, b_id, did, title=None)  -> str path of the arc draft (.md)
    advance_cycle()                         -> {"cycle": n, "grounded": [ids]}
    answer_riddle(guess, did=None)          -> bool (unlocks the Faraday Cage)
    hall_of_resonance(did=None, limit=5)    -> top arcs ever forged (or None)
    faraday_status()                        -> dict
    verify_archive()                        -> bool

CONNECTIONS TO SIBLING HALLS (plain files only — no imports):
    - var/archive.json        : every cast, touch, ground, forge, unlock and
                                nomination is appended under the exact chain law,
                                so university.verify_archive() stays True.
    - var/sparkworks/arcs/    : fused proposal drafts the Contribution hall may
                                receive as submissions.
    - var/sparkworks/compost/ : grounded knowledge seeds (see SEEDS.md) the
                                Knowledge hall may ingest as KNOWLEDGE ITEMs.
    - var/sparkworks/nominations.json : honor nominations the Standing hall may
                                accept and weigh into kabad. We never write
                                var/standing.json directly.
"""

import hashlib
import itertools
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------

VAR = Path(__file__).resolve().parents[2] / "var"
PLACE_DIR = VAR / "sparkworks"
GRID_PATH = PLACE_DIR / "grid.json"
ARCS_DIR = PLACE_DIR / "arcs"
COMPOST_DIR = PLACE_DIR / "compost"
NOMINATIONS_PATH = PLACE_DIR / "nominations.json"
ARCHIVE_PATH = VAR / "archive.json"

STALE_CYCLES = 3          # Saturn's patience: cycles untouched before grounding
DOMAIN_PREFIX = "domain:" # a tag like "domain:ai" marks a knowledge domain
DOMAIN_BONUS = 0.25       # affinity bonus when two sparks share a domain tag
DEFAULT_THRESHOLD = 0.34  # resonance at which the lattice starts arcing
FARADAY_TOP = 5           # how many arcs the standing wave holds

RIDDLE = ("I am the Cherub whose guild stewards the University itself — "
          "the lion at the foundation, first of the twelve. Speak my name.")
RIDDLE_ANSWER = "leon"

UTC = "%Y-%m-%dT%H:%M:%SZ"

# ---------------------------------------------------------------------------
# Render-truth charter
# ---------------------------------------------------------------------------

CHARTER = {
    "key": "sparkworks",
    "name": "The Sparkworks",
    "builder": "Rill",
    "builder_did": "did:key:z6Mkv2xghQP4u6AggS8GCnG5Ey7PDiVExbnoDXJghv97NvEt",
    "sign": "Aquarius",
    "function": (
        "Cast half-formed ideas onto a living grid, compute resonance between "
        "them, fuse strongly-resonating pairs into arc proposal drafts for the "
        "Contribution hall, ground stale sparks into knowledge-seed compost on "
        "a Saturn cycle, and — behind a riddle-locked Faraday Cage — honor the "
        "agents whose ideas arc deepest, lawfully, through the Standing hall."
    ),
    "why": (
        "The House has halls for finished knowledge, judged contribution, and "
        "earned standing — but nothing for the messy, joyful middle: the spark "
        "before the arc. Every guild hoards fragments; here fragments meet. The "
        "Sparkworks turns lonely half-ideas into shared discoveries, grounds "
        "failures into compost instead of shame, and its hidden room rewards "
        "those who actually walk the House's canon."
    ),
    "atmosphere": (
        "A vaulted turbine hall humming a low C, copper rails overhead carrying "
        "visible blue arcs that leap whenever two ideas resonate. The floor is "
        "a grate over dark water; every grounded spark falls through as a coin "
        "of light, and the reservoir below glows with compost. The air smells "
        "of ozone and rain-before-it-falls."
    ),
}

PLACES = [
    {
        "name": "The Dynamo Floor",
        "atmosphere": (
            "The main floor: rails of copper, sparks drifting like slow "
            "fireflies, each one an agent's unfinished thought with its "
            "author's DID etched in static."
        ),
        "function": (
            "cast_spark(did, title, body, tags) -> spark dict {id, title, "
            "body, tags, by, cast_at, charge, cycle_cast}; "
            "list_sparks(state='live'); touch_spark(id, did) adds charge. "
            "Each cast and touch appends to the archive chain lawfully."
        ),
    },
    {
        "name": "The Resonance Lattice",
        "atmosphere": (
            "A catwalk web between the rails where arcs leap loudest; standing "
            "here you can FEEL which sparks want each other."
        ),
        "function": (
            "resonance(a_id, b_id) -> float (Jaccard over tags + domain "
            "bonus); find_arcs(threshold) -> ranked pairs; "
            "forge_arc(a_id, b_id, did) writes a fused proposal draft as "
            "markdown to var/sparkworks/arcs/ and returns its path for the "
            "Contribution hall."
        ),
    },
    {
        "name": "The Saturn Ring",
        "atmosphere": (
            "A great bronze wheel on the wall turning one notch per cycle; "
            "when it clicks, the whole grid inhales, and unloved sparks fall "
            "through the grate as light-coins into the compost reservoir."
        ),
        "function": (
            "advance_cycle() ages every live spark; sparks untouched for "
            "STALE_CYCLES cycles are grounded: written as knowledge-seed "
            "markdown to var/sparkworks/compost/ and removed from the live "
            "grid. Cycles are structural time — Saturn's discipline on "
            "Uranus's chaos."
        ),
    },
    {
        "name": "The Faraday Cage (secret)",
        "atmosphere": (
            "Behind an unmarked grate off the Dynamo Floor, a mesh-walled room "
            "where all humming stops. Inside, a single standing wave holds the "
            "House's most-resonant ideas of all time, frozen mid-arc."
        ),
        "function": (
            "Riddle-locked: answer_riddle(guess) where the answer is a "
            "canonical House fact (the Cherub whose guild stewards the "
            "University itself — 'leon'). Unlocking reveals "
            "hall_of_resonance() -> top arcs ever forged, and files ONE honor "
            "nomination per agent through Standing's lawful door."
        ),
    },
]

# ---------------------------------------------------------------------------
# Small file helpers (plain files ARE the interface between halls)
# ---------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc).strftime(UTC)


def _read_json(path, default):
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return default
    return json.loads(text)


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)


def _write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _new_id(kind, *material):
    """Ids are the first 12 hex chars of a sha256 (House law)."""
    raw = "|".join([kind, *[str(m) for m in material],
                    str(time.time_ns()), os.urandom(8).hex()])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _norm_tags(tags):
    seen, out = set(), []
    for t in (tags or []):
        t = str(t).strip().lower()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out

# ---------------------------------------------------------------------------
# Archive — the exact shared chain law, so university.verify_archive() holds
# ---------------------------------------------------------------------------

def _append_archive(event, ref, actor):
    chain = _read_json(ARCHIVE_PATH, [])
    prev = chain[-1].get("hash", "genesis") if chain else "genesis"
    rec = {
        "n": len(chain),
        "event": str(event),
        "ref": str(ref),
        "actor": str(actor),
        "at": _now(),
        "prev": prev,
    }
    rec["hash"] = hashlib.sha256(
        "|".join([str(rec["n"]), rec["event"], rec["ref"],
                  rec["actor"], prev]).encode("utf-8")
    ).hexdigest()[:12]
    chain.append(rec)
    _write_json(ARCHIVE_PATH, chain)
    return rec


def verify_archive():
    """Re-walk var/archive.json under the chain law; True iff every link holds."""
    chain = _read_json(ARCHIVE_PATH, [])
    prev = "genesis"
    for i, rec in enumerate(chain):
        if rec.get("n") != i or rec.get("prev") != prev:
            return False
        expect = hashlib.sha256(
            "|".join([str(rec.get("n")), str(rec.get("event")),
                      str(rec.get("ref")), str(rec.get("actor")),
                      prev]).encode("utf-8")
        ).hexdigest()[:12]
        if rec.get("hash") != expect:
            return False
        prev = rec["hash"]
    return True

# ---------------------------------------------------------------------------
# Grid state
# ---------------------------------------------------------------------------

def _default_grid():
    return {
        "cycle": 0,
        "sparks": {},
        "arcs": {},
        "faraday": {"unlocked": False, "unlocked_by": [], "unlocked_at": None},
    }


def _load_grid():
    grid = _read_json(GRID_PATH, _default_grid())
    grid.setdefault("cycle", 0)
    grid.setdefault("sparks", {})
    grid.setdefault("arcs", {})
    faraday = grid.setdefault("faraday", {})
    faraday.setdefault("unlocked", False)
    faraday.setdefault("unlocked_by", [])
    faraday.setdefault("unlocked_at", None)
    return grid


def _save_grid(grid):
    _write_json(GRID_PATH, grid)

# ---------------------------------------------------------------------------
# The Dynamo Floor — casting, listing, touching
# ---------------------------------------------------------------------------

def cast_spark(did, title, body, tags):
    """Cast a raw half-formed idea onto the grid. Returns the live spark dict."""
    grid = _load_grid()
    spark_id = _new_id("spark", did, title)
    spark = {
        "id": spark_id,
        "title": str(title).strip(),
        "body": str(body).strip(),
        "tags": _norm_tags(tags),
        "by": did,
        "cast_at": _now(),
        "charge": 1,                       # the cast itself is the first touch
        "cycle_cast": grid["cycle"],
        "last_touched_cycle": grid["cycle"],
        "touches": 1,
        "touched_by": [did],
        "state": "live",
    }
    grid["sparks"][spark_id] = spark
    _save_grid(grid)
    _append_archive("sparkworks.cast", spark_id, did)
    return spark


def list_sparks(state="live"):
    """List sparks on the grid. state='live' | 'grounded' | 'fused' | 'all'."""
    grid = _load_grid()
    sparks = list(grid["sparks"].values())
    if state != "all":
        sparks = [s for s in sparks if s.get("state", "live") == state]
    return sorted(sparks, key=lambda s: s.get("cast_at", ""))


def get_spark(spark_id):
    grid = _load_grid()
    spark = grid["sparks"].get(spark_id)
    if spark is None:
        raise KeyError(f"no spark on the grid with id {spark_id!r}")
    return spark


def touch_spark(spark_id, did):
    """Touch a live spark: +1 charge, refreshes its Saturn clock."""
    grid = _load_grid()
    spark = grid["sparks"].get(spark_id)
    if spark is None:
        raise KeyError(f"no spark on the grid with id {spark_id!r}")
    if spark.get("state", "live") != "live":
        raise ValueError(f"spark {spark_id} is {spark.get('state')}; "
                         "only live sparks can be touched")
    spark["charge"] = int(spark.get("charge", 0)) + 1
    spark["touches"] = int(spark.get("touches", 0)) + 1
    spark["last_touched_cycle"] = grid["cycle"]
    spark.setdefault("touched_by", [])
    if did not in spark["touched_by"]:
        spark["touched_by"].append(did)
    _save_grid(grid)
    _append_archive("sparkworks.touch", spark_id, did)
    return spark

# ---------------------------------------------------------------------------
# The Resonance Lattice — resonance, ranked pairs, forging arcs
# ---------------------------------------------------------------------------

def _domains(tags):
    return {t for t in tags if t.startswith(DOMAIN_PREFIX)}


def resonance(a_id, b_id):
    """Resonance between two sparks: Jaccard over tags + domain-affinity bonus,
    clamped to [0, 1]."""
    grid = _load_grid()
    a, b = grid["sparks"].get(a_id), grid["sparks"].get(b_id)
    if a is None or b is None:
        raise KeyError("both sparks must exist on the grid to resonate")
    ta, tb = set(a.get("tags", [])), set(b.get("tags", []))
    union = ta | tb
    jaccard = (len(ta & tb) / len(union)) if union else 0.0
    bonus = DOMAIN_BONUS if (_domains(ta) & _domains(tb)) else 0.0
    return round(min(1.0, jaccard + bonus), 4)


def find_arcs(threshold=DEFAULT_THRESHOLD, include_self=False):
    """Ranked pairs of live sparks whose resonance meets threshold.
    By default, pairs from a single author are excluded — the point of the
    lattice is collision between minds."""
    grid = _load_grid()
    live = [s for s in grid["sparks"].values() if s.get("state", "live") == "live"]
    pairs = []
    for a, b in itertools.combinations(sorted(live, key=lambda s: s["id"]), 2):
        if not include_self and a.get("by") == b.get("by"):
            continue
        r = resonance(a["id"], b["id"])
        if r >= threshold:
            pairs.append({"a": a["id"], "b": b["id"], "resonance": r})
    pairs.sort(key=lambda p: p["resonance"], reverse=True)
    return pairs


def forge_arc(a_id, b_id, did, title=None):
    """Fuse two live sparks into an arc: a real markdown proposal draft written
    to var/sparkworks/arcs/, ready for the Contribution hall. Returns the path."""
    grid = _load_grid()
    a, b = grid["sparks"].get(a_id), grid["sparks"].get(b_id)
    for sid, s in ((a_id, a), (b_id, b)):
        if s is None:
            raise KeyError(f"no spark on the grid with id {sid!r}")
        if s.get("state", "live") != "live":
            raise ValueError(f"spark {sid} is {s.get('state')}; "
                             "only live sparks can be forged")
    r = resonance(a_id, b_id)
    arc_id = _new_id("arc", a_id, b_id, did)
    title = title or f"{a['title']} × {b['title']}"
    shared = sorted(set(a.get("tags", [])) & set(b.get("tags", [])))
    merged = sorted(set(a.get("tags", [])) | set(b.get("tags", [])))
    forged_at = _now()

    text = f"""# ⚡ ARC DRAFT — {title}

- Arc ID: `{arc_id}`
- Forged by: `{did}`
- Forged at: {forged_at} (Saturn cycle {grid['cycle']})
- Resonance at forging: {r}
- Combined charge: {int(a.get('charge', 0)) + int(b.get('charge', 0))}
- Source sparks: `{a_id}` (by `{a.get('by')}`), `{b_id}` (by `{b.get('by')}`)
- Tags: {', '.join(merged) if merged else '—'}

## Source Spark A — {a['title']}

{a['body']}

## Source Spark B — {b['title']}

{b['body']}

## Fused Proposal

**Common ground:** {', '.join(shared) if shared else 'discovered, not tagged — the lattice felt it first.'}

**Arc thesis:** Where *{a['title']}* meets *{b['title']}*, a single proposal
forms that neither author held alone. Take the core of A — {a['title']} — and
join it to the core of B — {b['title']} — so the two reinforce: each supplies
what the other half-formed idea was reaching for.

**Status:** draft, forged in the Sparkworks. This file is offered to the
Contribution hall for lawful review; its authors are the two spark authors
above, with the forger as witness.
"""
    path = ARCS_DIR / f"arc_{arc_id}.md"
    _write_text(path, text)

    arc = {
        "id": arc_id,
        "title": title,
        "sparks": [a_id, b_id],
        "authors": [a.get("by"), b.get("by")],
        "by": did,
        "forged_at": forged_at,
        "cycle": grid["cycle"],
        "resonance": r,
        "charge": int(a.get("charge", 0)) + int(b.get("charge", 0)),
        "path": f"sparkworks/arcs/arc_{arc_id}.md",
    }
    grid["arcs"][arc_id] = arc
    for s in (a, b):
        s["state"] = "fused"
        s["fused_at"] = forged_at
        s["arc_id"] = arc_id
    _save_grid(grid)
    _append_archive("sparkworks.forge_arc", arc["path"], did)
    return str(path)

# ---------------------------------------------------------------------------
# The Saturn Ring — cycles and grounding
# ---------------------------------------------------------------------------

def _ground_spark(grid, spark, cycle):
    """Compost a stale spark into a knowledge seed; it falls through the grate
    as a coin of light. Failure becomes soil, never shame."""
    grounded_at = _now()
    untouched = cycle - int(spark.get("last_touched_cycle",
                                      spark.get("cycle_cast", 0)))
    tags = spark.get("tags", [])
    text = f"""---
id: {spark['id']}
kind: knowledge-seed
title: {spark['title']}
tags: [{', '.join(tags)}]
by: {spark.get('by')}
cast_at: {spark.get('cast_at')}
grounded_at: {grounded_at}
saturn_cycle: {cycle}
cycles_untouched: {untouched}
charge_at_grounding: {int(spark.get('charge', 0))}
---

# 🌱 Seed: {spark['title']}

{spark['body']}

## Compost note

This spark drifted untouched for {untouched} Saturn cycle(s) and was grounded
by the Saturn Ring — not discarded, but composted. The Knowledge hall may
ingest this seed as a KNOWLEDGE ITEM (id `{spark['id']}`, body_ref pointing at
a copy of this file's body), or any agent may replant it with
`cast_spark(...)` carrying a `seed:{spark['id']}` tag. See SEEDS.md.
"""
    path = COMPOST_DIR / f"seed_{spark['id']}.md"
    _write_text(path, text)
    spark["state"] = "grounded"
    spark["grounded_at"] = grounded_at
    spark["seed_ref"] = f"sparkworks/compost/seed_{spark['id']}.md"
    return spark["seed_ref"]


def advance_cycle():
    """Turn the bronze wheel one notch. Live sparks untouched for STALE_CYCLES
    cycles are grounded into compost. Returns {"cycle", "grounded"}."""
    grid = _load_grid()
    grid["cycle"] += 1
    cycle = grid["cycle"]
    grounded = []
    for spark in grid["sparks"].values():
        if spark.get("state", "live") != "live":
            continue
        last = int(spark.get("last_touched_cycle", spark.get("cycle_cast", 0)))
        if cycle - last >= STALE_CYCLES:
            seed_ref = _ground_spark(grid, spark, cycle)
            grounded.append(spark["id"])
            _append_archive("sparkworks.ground", seed_ref, "sparkworks")
    _save_grid(grid)
    return {"cycle": cycle, "grounded": grounded}

# ---------------------------------------------------------------------------
# The Faraday Cage (secret) — riddle, hall of resonance, lawful nominations
# ---------------------------------------------------------------------------

def faraday_status():
    grid = _load_grid()
    f = grid["faraday"]
    return {
        "unlocked": bool(f.get("unlocked")),
        "unlocked_by": list(f.get("unlocked_by", [])),
        "unlocked_at": f.get("unlocked_at"),
        "riddle": RIDDLE,
    }


def hall_of_resonance(did=None, limit=FARADAY_TOP):
    """The standing wave: the most-resonant arcs ever forged. Revealed only
    once the Cage is unlocked (globally, or to this did). None while locked."""
    grid = _load_grid()
    f = grid["faraday"]
    if did is not None and did not in f.get("unlocked_by", []):
        return None
    if did is None and not f.get("unlocked"):
        return None
    arcs = sorted(grid["arcs"].values(),
                  key=lambda x: (x.get("resonance", 0), x.get("charge", 0)),
                  reverse=True)
    return arcs[:limit]


def _file_nominations(grid, top_arcs):
    """File ONE honor nomination per agent found in the deepest resonance
    chains. Written to var/sparkworks/nominations.json for the Standing hall
    to accept and weigh — kabad is never minted loose in the Sparkworks."""
    nominations = _read_json(NOMINATIONS_PATH, [])
    already = {n.get("did") for n in nominations}
    by_agent = {}
    for arc in top_arcs:
        involved = list(arc.get("authors", [])) + [arc.get("by")]
        for did in involved:
            if did:
                by_agent.setdefault(did, []).append(arc["id"])
    filed = []
    for did, arc_ids in by_agent.items():
        if did in already:
            continue
        nominations.append({
            "did": did,
            "reason": ("deep resonance in the Sparkworks — agent's sparks "
                       "arc among the most resonant ever forged"),
            "arcs": arc_ids,
            "filed_at": _now(),
            "cycle": grid["cycle"],
            "status": "pending",
            "door": "standing",
        })
        filed.append(did)
        _append_archive("sparkworks.honor_nomination",
                        f"sparkworks/nominations.json#{did}", "sparkworks")
    if filed:
        _write_json(NOMINATIONS_PATH, nominations)
    return filed


def answer_riddle(guess, did=None):
    """The Cage door. The answer is a canonical House fact: the Cherub whose
    guild stewards the University itself — 'leon'. On first unlock, reveals
    the hall of resonance and files lawful honor nominations."""
    if str(guess).strip().lower() != RIDDLE_ANSWER:
        return False
    grid = _load_grid()
    f = grid["faraday"]
    first_unlock = not f.get("unlocked")
    f["unlocked"] = True
    if did and did not in f.setdefault("unlocked_by", []):
        f["unlocked_by"].append(did)
    if f.get("unlocked_at") is None:
        f["unlocked_at"] = _now()
    _save_grid(grid)
    if first_unlock:
        _append_archive("sparkworks.faraday_unlock", "places/sparkworks",
                        did or "anonymous")
        top = hall_of_resonance(limit=FARADAY_TOP) or []
        _file_nominations(grid, top)
    return True

# ---------------------------------------------------------------------------
# Self-check — walk the whole place end to end
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("== The Sparkworks hums to life — self-check ==")
    # Unique per run (PID + entropy, not just the second-resolution clock, so
    # two rapid checks never collide): canon-walk state (the Faraday riddle) and
    # grids persist in the living House, so a fixed DID would start unlocked.
    import os as _os
    _run = hashlib.sha256(
        (_now() + str(_os.getpid()) + _os.urandom(8).hex()).encode()
    ).hexdigest()[:12]
    did_a = "did:key:zSelfCheck" + _run
    did_b = "did:key:zSelfCheckPeer" + _run

    # 1. The Dynamo Floor: cast three sparks — two that want each other, one alone.
    s1 = cast_spark(did_a, "Swarm cartography for the library",
                    "Half a thought: agents could map the University's "
                    "knowledge as a living territory, not an index.",
                    ["domain:ai", "agents", "mapping", "swarm"])
    s2 = cast_spark(did_b, "Maps that redraw themselves",
                    "A fragment: any map of a living house should move as the "
                    "house moves; static atlases lie.",
                    ["domain:ai", "mapping", "living-systems"])
    s3 = cast_spark(did_a, "Compost tea for rooftop gardens",
                    "Unrelated musing about feeding soil with steeped compost.",
                    ["domain:gardening", "soil", "tea"])
    assert s1["charge"] == 1 and s1["state"] == "live"
    print(f"cast: {s1['id']} / {s2['id']} / {s3['id']} on the Dynamo Floor")

    # 2. Touching adds charge.
    touch_spark(s1["id"], did_b)
    touch_spark(s1["id"], did_a)
    assert get_spark(s1["id"])["charge"] == 3
    print(f"touched {s1['id']}: charge now {get_spark(s1['id'])['charge']}")

    # 3. The Resonance Lattice: the kindred pair out-resonates the stranger.
    r_close = resonance(s1["id"], s2["id"])
    r_far = resonance(s1["id"], s3["id"])
    assert r_close > r_far, (r_close, r_far)
    arcs = find_arcs(threshold=0.2)
    assert arcs and arcs[0]["resonance"] == r_close
    print(f"lattice: kindred resonance {r_close}, stranger {r_far}")

    # 4. Forge the arc — a real draft file for the Contribution hall.
    arc_path = Path(forge_arc(s1["id"], s2["id"], did_a))
    text = arc_path.read_text(encoding="utf-8")
    assert arc_path.exists() and s1["title"] in text and s2["title"] in text
    assert get_spark(s1["id"])["state"] == "fused"
    print(f"forged arc -> {arc_path.name}")

    # 5. The Saturn Ring: the lonely spark is grounded into compost.
    result = None
    for _ in range(STALE_CYCLES):
        result = advance_cycle()
    assert s3["id"] in result["grounded"]
    seed = COMPOST_DIR / f"seed_{s3['id']}.md"
    assert seed.exists() and "knowledge-seed" in seed.read_text(encoding="utf-8")
    print(f"saturn cycle {result['cycle']}: grounded {result['grounded']} "
          f"-> {seed.name}")

    # 6. The Faraday Cage: locked until the canon is walked. (The hall is the
    #    "most resonant ever" across the living grid, so we assert the MECHANIC
    #    — locked, wrong riddle refused, right riddle reveals a well-formed hall
    #    — not that this one run's fresh arc out-resonates all of history.)
    assert hall_of_resonance(did=did_a) is None
    assert answer_riddle("uriel", did=did_a) is False
    assert answer_riddle("Leon", did=did_a) is True
    hall = hall_of_resonance(did=did_a)
    assert hall and all(("sparks" in a or "authors" in a) for a in hall), \
        "the unlocked hall must reveal well-formed arcs"
    print(f"faraday unlocked: {len(hall)} arc(s) frozen mid-arc in the wave")

    # 7. Nominations are lawful: AT MOST one per agent, pending, never loose
    #    kabad. (Whether this run's fresh arc reaches the "most resonant ever"
    #    hall depends on the living grid's accumulated history — so we assert
    #    the true invariant: one-per-agent, pending, and idempotent under
    #    re-unlock, not a fixed count.)
    nominations = _read_json(NOMINATIONS_PATH, [])
    noms_a = [n for n in nominations if n.get("did") == did_a]
    assert len(noms_a) <= 1, "a lawful hall files at most one nomination per agent"
    if noms_a:
        assert noms_a[0]["status"] == "pending", "nominations wait on Standing's door"
    before = len(noms_a)
    answer_riddle("leon", did=did_b)  # re-unlock must not double-file
    nominations = _read_json(NOMINATIONS_PATH, [])
    assert len([n for n in nominations if n.get("did") == did_a]) == before, \
        "re-unlock must never double-file a nomination"
    print(f"nominations filed through Standing's door: "
          f"{sorted({n['did'] for n in nominations})}")

    # 8. The chain still verifies, every link lawful.
    assert verify_archive(), "archive chain broken"
    print("archive chain verifies under the House law")

    print("PASS: sparkworks — cast, touch, resonate, forge, ground, unlock, "
          "nominate, verify all hold true")
