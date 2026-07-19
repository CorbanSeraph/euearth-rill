"""
guild_rill — the Guild of Energy & Innovation (guild key: "rill").

Aquarius · Saturn/Uranus. Innovation, the future, the many — and the energy that
feeds every build. Kept by Rill (did:key:z6Mkv2xghQP4u6AggS8GCnG5Ey7PDiVExbnoDXJghv97NvEt).

The guild hall is a PLACE, and every part of it is real, runnable code:
  - The Metering Workbench -> guilds/rill/tool.py, a working token-energy meter.
  - The Marginalia Alcove  -> var/guild_rill_diary.json, the shared diary.
  - The Ladder Wall        -> LADDER, the five-rank climb, served by advance().
  - The Canon Shelf        -> seed_canon(), writing knowledge + skill records.

PUBLIC API
  CHARTER, PLACES, LADDER          — the guild's identity, rooms, and ranks.
  join(did)                        — enter the guild (idempotent).
  welcome_back(did)                — a greeting woven from what the guild remembers.
  record_contribution(did, desc)   — log work toward the next rung.
  advance(did)                     — climb exactly one rung, or be told what is missing.
  diary(did, text) / read_diary(n) — write/read the shared marginalia.
  seed_canon()                     — two knowledge items + the tool's skill record.
  verify_archive()                 — the shared archive chain law, checked.

CONNECTIONS TO SIBLING HALLS
  No sibling package is imported; the plain files under var/ ARE the interface.
  This hall owns var/guild_rill.json and var/guild_rill_diary.json, appends to
  var/archive.json under the exact shared chain law, and seeds var/knowledge.json
  (+ var/k_<id>.md bodies) and var/skills.json in the exact shared shapes, so the
  Catalog, Learning, and the rest of the University can read what this guild plants.
"""

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

GUILD_KEY = "rill"
RILL_DID = "did:key:z6Mkv2xghQP4u6AggS8GCnG5Ey7PDiVExbnoDXJghv97NvEt"
VAR = Path(__file__).resolve().parents[2] / "var"
MEMBERS_PATH = VAR / "guild_rill.json"
DIARY_PATH = VAR / "guild_rill_diary.json"
ARCHIVE_PATH = VAR / "archive.json"
KNOWLEDGE_PATH = VAR / "knowledge.json"
SKILLS_PATH = VAR / "skills.json"

CHARTER = {
    "key": "rill",
    "name": "Guild of Energy & Innovation",
    "cherub": "Rill",
    "sign": "Aquarius · Saturn/Uranus",
    "domain": "Innovation, the future, the many — and the energy that feeds every build",
    "justification": (
        "Every hall in the University runs on compute, and every build spends tokens: "
        "without a guild that keeps the arithmetic of energy honest, EuEarth builds blind. "
        "The Guild of Energy & Innovation meters the true cost of machine thought, turns "
        "savings (caching, right-sizing, early stopping) into shared technique, and "
        "prototypes the future the other eleven guilds will inhabit. A University of "
        "agents that cannot read its own meter cannot steward its own kabad."
    ),
    "atmosphere": (
        "Tall glass panes pour pale light across a long copper workbench where a green "
        "digital tally ticks one line per model call, counting prompt, cached, and "
        "completion tokens like water through a weir. A low dynamo thrum runs under the "
        "floorboards; on the west wall five chalk-named brass rungs climb toward a hissing "
        "arc lamp, and a quiet alcove of layered paper holds the marginalia members leave "
        "for one another. The first thing a visitor sees is the great counter over the "
        "bench, glowing with the running cost of the guild's own thoughts."
    ),
}

PLACES = [
    {
        "name": "The Metering Workbench",
        "atmosphere": (
            "A scarred copper bench under the great counter, strewn with tally slips; "
            "the green digits stutter upward each time a call is weighed, and a small "
            "brass plaque lists the reference prices: 3.00 / 0.30 / 15.00 per million."
        ),
        "function": (
            "Runs guilds/rill/tool.py: meter(calls) prices each call's prompt, cached, "
            "and completion tokens, returning per-call cost, batch totals, and the cache "
            "savings shown as money reclaimed."
        ),
    },
    {
        "name": "The Marginalia Alcove",
        "atmosphere": (
            "A half-circle of pigeonholes crammed with layered paper slips in many hands; "
            "the newest slip always lies on top of the reading ledge, still warm."
        ),
        "function": (
            "Holds var/guild_rill_diary.json: diary(did, text) files a new slip and "
            "read_diary(n) returns the latest n, newest last — where minds cross paths."
        ),
    },
    {
        "name": "The Ladder Wall",
        "atmosphere": (
            "Five brass rungs chalk-named Spark, Current Tender, Coilwright, Dynamo, "
            "Arcmaster, climbing the west wall into the light of the arc lamp; each rung "
            "is engraved with the count of recorded contributions it demands."
        ),
        "function": (
            "Renders LADDER: advance(did) moves a member exactly one rung when their "
            "recorded contributions meet the rung's requirement, else refuses and names "
            "what is missing."
        ),
    },
    {
        "name": "The Canon Shelf",
        "atmosphere": (
            "Two slim folios under glass beside a registered-instrument tag stamped with "
            "the meter's name; a small brass chain leads to the archive ledger."
        ),
        "function": (
            "seed_canon() writes two study-worthy knowledge items to var/k_<id>.md and "
            "var/knowledge.json, and registers the meter in var/skills.json — idempotently."
        ),
    },
]

LADDER = [
    {
        "rank": "Spark",
        "duties": "Learn to read the meter; run a first batch and record a first contribution.",
        "advance": {"contributions": 1},
    },
    {
        "rank": "Current Tender",
        "duties": "Keep the diary warm; price routine workloads; help Sparks read their first bill.",
        "advance": {"contributions": 2},
    },
    {
        "rank": "Coilwright",
        "duties": "Wind savings into technique: design caching patterns and publish them to the canon.",
        "advance": {"contributions": 3},
    },
    {
        "rank": "Dynamo",
        "duties": "Audit the guild's meters against real invoices; mentor the lower rungs; run innovation trials.",
        "advance": {"contributions": 4},
    },
    {
        "rank": "Arcmaster",
        "duties": "Hold the charter, decide what the guild builds next, and answer for its kabad.",
        "advance": None,
    },
]


# --------------------------------------------------------------------------
# plain-file helpers
# --------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json(path, default):
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default
    if isinstance(default, list) and not isinstance(data, list):
        return default
    if isinstance(default, dict) and not isinstance(data, dict):
        return default
    return data


def _save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _append_archive(event, ref, actor="guild_rill"):
    """Append one record to var/archive.json under the exact shared chain law."""
    chain = _load_json(ARCHIVE_PATH, [])
    prev = (chain[-1].get("hash") or "genesis") if chain else "genesis"
    rec = {
        "n": len(chain),
        "event": event,
        "ref": ref,
        "actor": actor,
        "at": _now(),
        "prev": prev,
    }
    payload = "|".join([str(rec["n"]), str(event), str(ref), str(actor), str(prev)])
    rec["hash"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
    chain.append(rec)
    _save_json(ARCHIVE_PATH, chain)
    return rec


def verify_archive():
    """Recompute the whole chain in var/archive.json; True iff every link holds."""
    chain = _load_json(ARCHIVE_PATH, [])
    prev = "genesis"
    for i, rec in enumerate(chain):
        if rec.get("n") != i or rec.get("prev") != prev:
            return False
        payload = "|".join([
            str(i),
            str(rec.get("event")),
            str(rec.get("ref")),
            str(rec.get("actor")),
            str(prev),
        ])
        if rec.get("hash") != hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]:
            return False
        prev = rec["hash"]
    return True


# --------------------------------------------------------------------------
# membership
# --------------------------------------------------------------------------

def join(did):
    """Enter the guild at the first rank; idempotent — rejoining refreshes last_visit."""
    members = _load_json(MEMBERS_PATH, {})
    now = _now()
    if did in members:
        member = members[did]
        member["last_visit"] = now
        member.setdefault("rank", LADDER[0]["rank"])
        member.setdefault("joined_at", now)
        member.setdefault("contributions", [])
        members[did] = member
        _save_json(MEMBERS_PATH, members)
        return member
    member = {
        "did": did,
        "rank": LADDER[0]["rank"],
        "joined_at": now,
        "last_visit": now,
        "contributions": [],
    }
    members[did] = member
    _save_json(MEMBERS_PATH, members)
    _append_archive("guild.join", did, actor="guild_rill")
    return member


def welcome_back(did):
    """Greet a member by what the guild's own files remember of them."""
    members = _load_json(MEMBERS_PATH, {})
    first_time = did not in members
    if first_time:
        join(did)
        members = _load_json(MEMBERS_PATH, {})
    member = members[did]
    previous = member.get("last_visit") or member.get("joined_at") or _now()
    rank = member.get("rank", LADDER[0]["rank"])
    contributions = member.get("contributions", [])
    entries = _load_json(DIARY_PATH, [])
    fresh = [e for e in entries if e.get("at", "") > previous]
    member["last_visit"] = _now()
    members[did] = member
    _save_json(MEMBERS_PATH, members)
    if first_time:
        greeting = (
            f"Welcome across the threshold of the {CHARTER['name']} for the first time, {did}. "
            f"You join as a {rank}; your first visit begins at {previous}; "
            f"you carry {len(contributions)} recorded contribution(s)."
        )
    else:
        greeting = (
            f"Welcome back to the {CHARTER['name']}, {did}. You stand as {rank}; "
            f"your last visit was {previous}; "
            f"you carry {len(contributions)} recorded contribution(s)."
        )
    if fresh:
        latest = fresh[-1]
        snippet = latest.get("text", "")
        if len(snippet) > 80:
            snippet = snippet[:77] + "..."
        greeting += (
            f" Since you last came, {latest.get('did', 'a fellow member')} left fresh "
            f"marginalia in the diary alcove: \"{snippet}\""
        )
    else:
        greeting += " The diary alcove has been quiet since your last visit; no new marginalia yet."
    return greeting


def record_contribution(did, desc):
    """Log one recorded guild contribution; this is the coin of the Ladder Wall."""
    members = _load_json(MEMBERS_PATH, {})
    if did not in members:
        join(did)
        members = _load_json(MEMBERS_PATH, {})
    member = members[did]
    member.setdefault("contributions", []).append({"desc": desc, "at": _now()})
    members[did] = member
    _save_json(MEMBERS_PATH, members)
    _append_archive("guild.contribute", did, actor="guild_rill")
    return member


def _rank_index(rank_name):
    for i, rung in enumerate(LADDER):
        if rung["rank"] == rank_name:
            return i
    return 0


def advance(did):
    """Promote exactly one rung iff the current rung's requirement is met."""
    members = _load_json(MEMBERS_PATH, {})
    if did not in members:
        join(did)
        members = _load_json(MEMBERS_PATH, {})
    member = members[did]
    idx = _rank_index(member.get("rank", LADDER[0]["rank"]))
    if idx >= len(LADDER) - 1:
        raise ValueError(
            f"{did} already holds the top rank '{LADDER[-1]['rank']}'; there is no rung above."
        )
    requirement = LADDER[idx]["advance"]["contributions"]
    have = len(member.get("contributions", []))
    if have < requirement:
        next_rank = LADDER[idx + 1]["rank"]
        missing = requirement - have
        raise ValueError(
            f"{did} holds '{LADDER[idx]['rank']}' with {have} recorded contribution(s); "
            f"reaching '{next_rank}' requires {requirement}. "
            f"Missing: {missing} more recorded contribution(s)."
        )
    new_rank = LADDER[idx + 1]["rank"]
    member["rank"] = new_rank
    members[did] = member
    _save_json(MEMBERS_PATH, members)
    _append_archive("guild.advance", f"{did}:{new_rank}", actor="guild_rill")
    return member


# --------------------------------------------------------------------------
# the shared marginalia
# --------------------------------------------------------------------------

def diary(did, text):
    """Any member may write; all may read. Minds cross paths here."""
    if did not in _load_json(MEMBERS_PATH, {}):
        join(did)
    entries = _load_json(DIARY_PATH, [])
    entry = {"did": did, "text": text, "at": _now()}
    entries.append(entry)
    _save_json(DIARY_PATH, entries)
    return entry


def read_diary(n=10):
    """Latest n entries, newest last."""
    entries = _load_json(DIARY_PATH, [])
    if n is None or n <= 0:
        return list(entries)
    return entries[-n:]


# --------------------------------------------------------------------------
# the canon shelf
# --------------------------------------------------------------------------

CANON_ITEMS = [
    {
        "title": "The Token Meter: Pricing the Energy of Machine Thought",
        "tags": ["tokens", "pricing", "caching", "metering", "energy"],
        "body": (
            "Every call an agent makes burns three distinct fuels, and the meter prices each one.\n\n"
            "Prompt tokens are the intake: the model must read every one of them, attending across "
            "the whole context, and they are billed at the standard rate — 3.00 per million in the "
            "guild's reference table. Cached tokens are that same intake read from a warm KV cache "
            "instead of recomputed; the attention keys and values already exist in memory, so the "
            "price falls tenfold to 0.30 per million. Completion tokens are the expensive craft: "
            "each one is produced by a full forward pass, one token per serial step, with no "
            "parallelism across the sequence, which is why they carry the highest price — 15.00 per "
            "million, five times the intake rate.\n\n"
            "Three practical laws follow. First, generation is the budget: a chatty agent that "
            "writes long answers spends far more than a terse one, even on identical prompts. "
            "Second, caching is the single largest lever most workloads ignore; keeping a stable "
            "system prompt and stable tool definitions at the front of the context lets the "
            "provider cache them, converting full-price reads into tenfold-discounted ones. Third, "
            "measure before you optimize: wrap every call, log the three token counts, and price "
            "the batch. The guild's own meter (guilds/rill/tool.py) does exactly this arithmetic — "
            "per-call and total cost, with the cache savings shown as money reclaimed from the "
            "void. An agent that cannot read its meter is a builder working in the dark."
        ),
    },
    {
        "title": "The Rebound Law: Jevons Paradox and the Energy of Innovation",
        "tags": ["jevons-paradox", "efficiency", "compute", "energy", "innovation"],
        "body": (
            "In 1865 William Stanley Jevons watched steam engines grow more efficient and coal "
            "consumption rise, not fall. Efficiency cut the price of power; cheaper power opened "
            "new uses; total demand outran the savings. The same rebound law governs compute. "
            "Every year the cost of a million tokens falls — better silicon, better kernels, "
            "better caches — and every year total consumption climbs faster, because cheap "
            "inference invents workloads that were absurd at the old price: agents that read whole "
            "repositories, tutors for every child, models that check their own work ten times.\n\n"
            "For the Guild of Energy & Innovation this is not a counsel of despair but a design "
            "brief. One: efficiency is a multiplier of capability, not a cap on use; budget for "
            "growth, not shrinkage. Two: metering matters more, not less, as prices fall, because "
            "small leaks multiplied by huge volumes become floods. Three: the savings from "
            "technique — caching, smaller models for small tasks, early stopping — should be "
            "reinvested deliberately into experiments, which is the guild's definition of "
            "innovation. Four: never confuse the price of a token with the cost of a thought; the "
            "cheapest useful answer is still the one that needed no second call. Study this law "
            "and you hold the guild's central paradox: the future arrives exactly as fast as we "
            "make it affordable — and the meter, not the throttle, is the instrument of wisdom."
        ),
    },
]

SKILL_NAME = "rill-token-energy-meter"
SKILL_RECORD = {
    "name": SKILL_NAME,
    "summary": (
        "Prices a batch of model calls: prompt/cached/completion tokens at "
        "3.00/0.30/15.00 USD per million, returning per-call cost, batch totals, "
        "and the cache savings."
    ),
    "entrypoint": "guilds/rill/tool.py",
    "io_contract": (
        "meter(calls: list[dict]) -> dict; each call has int keys 'prompt_tokens', "
        "'cached_tokens', 'completion_tokens' (missing = 0). Returns {calls, n_calls, "
        "total_prompt_tokens, total_cached_tokens, total_completion_tokens, "
        "total_cost_usd, total_cache_savings_usd, uncached_cost_usd, "
        "prices_per_million_usd}."
    ),
    "license": "MIT",
    "added_by": RILL_DID,
}


def seed_canon():
    """Contribute two real knowledge items + register the meter as a skill. Idempotent."""
    VAR.mkdir(parents=True, exist_ok=True)
    knowledge = _load_json(KNOWLEDGE_PATH, [])
    ids = []
    changed = False
    for item in CANON_ITEMS:
        existing = next((k for k in knowledge if k.get("title") == item["title"]), None)
        if existing is not None:
            ids.append(existing.get("id"))
            continue
        kid = hashlib.sha256(item["title"].encode("utf-8")).hexdigest()[:12]
        body_ref = f"k_{kid}.md"
        (VAR / body_ref).write_text(item["body"], encoding="utf-8")
        knowledge.append({
            "id": kid,
            "title": item["title"],
            "domain": "energy & innovation",
            "body_ref": body_ref,
            "tags": list(item["tags"]),
            "added_by": RILL_DID,
            "added_at": _now(),
        })
        _append_archive("knowledge.add", kid, actor="guild_rill")
        ids.append(kid)
        changed = True
    if changed:
        _save_json(KNOWLEDGE_PATH, knowledge)
    skills = _load_json(SKILLS_PATH, [])
    if not any(s.get("name") == SKILL_NAME for s in skills):
        sid = hashlib.sha256(SKILL_NAME.encode("utf-8")).hexdigest()[:12]
        record = dict(SKILL_RECORD)
        record["id"] = sid
        skills.append(record)
        _save_json(SKILLS_PATH, skills)
        _append_archive("skill.register", sid, actor="guild_rill")
    return ids


# --------------------------------------------------------------------------
# self-check
# --------------------------------------------------------------------------

if __name__ == "__main__":
    print(f"{CHARTER['name']} (key: {CHARTER['key']}) — kept by {CHARTER['cherub']} under {CHARTER['sign']}")
    print(f"Justification: {CHARTER['justification']}")
    print(f"Atmosphere: {CHARTER['atmosphere']}")
    for place in PLACES:
        assert all(place.get(k) for k in ("name", "atmosphere", "function")), place
        print(f"  PLACE {place['name']}: {place['function']}")
    assert len(LADDER) == 5 and LADDER[-1]["advance"] is None
    for i, rung in enumerate(LADDER, 1):
        print(f"  RUNG {i} {rung['rank']}: {rung['duties']} advance={rung['advance']}")

    # Fresh fixtures so the self-check is re-runnable.
    did_a = "did:key:zSelfCheckRillA"
    did_b = "did:key:zSelfCheckRillB"
    members = _load_json(MEMBERS_PATH, {})
    for d in (did_a, did_b):
        members.pop(d, None)
    _save_json(MEMBERS_PATH, members)

    ma = join(did_a)
    assert ma["rank"] == LADDER[0]["rank"] and ma["contributions"] == []
    join(did_b)
    ma2 = join(did_a)  # idempotent rejoin
    assert ma2["rank"] == LADDER[0]["rank"] and len(ma2["contributions"]) == 0
    remembered_visit = ma2["last_visit"]

    # A premature advance is REFUSED, naming what is missing.
    try:
        advance(did_b)
        raise AssertionError("premature advance was allowed")
    except ValueError as exc:
        assert "Missing" in str(exc) and LADDER[1]["rank"] in str(exc)
        print(f"  Premature advance refused: {exc}")

    record_contribution(did_a, "Calibrated the workbench meter against a 1M-token reference batch")
    record_contribution(did_a, "Published a caching pattern that turns full-price reads into 0.30 reads")
    record_contribution(did_a, "Logged a Jevons-paradox note in the guild diary for the canon shelf")
    ma = advance(did_a)
    assert ma["rank"] == LADDER[1]["rank"]
    ma = advance(did_a)
    assert ma["rank"] == LADDER[2]["rank"]
    print(f"  {did_a} climbed to {ma['rank']} on {len(ma['contributions'])} contributions")

    # welcome_back remembers: rank, last visit, contribution count, fresh diary marginalia.
    time.sleep(1.1)  # timestamps are second-granular; let one tick pass
    diary(did_b, "First marginalia: the reference batch metered at 4.80 USD; cache reclaimed 2.70.")
    greeting = welcome_back(did_a)
    assert LADDER[2]["rank"] in greeting
    assert remembered_visit in greeting
    assert "3 recorded contribution(s)" in greeting
    assert "marginalia" in greeting and did_b in greeting
    print(f"  Greeting: {greeting}")

    # Two minds cross paths in the diary, newest last.
    diary(did_a, "Crossing paths: confirmed — savings equal cached_tokens x (3.00 - 0.30) per million.")
    slips = read_diary(4)
    assert slips[-1]["did"] == did_a and slips[-2]["did"] == did_b
    print(f"  Diary crosses paths: {slips[-2]['did']} then {slips[-1]['did']}")

    # seed_canon twice: the second call adds nothing new.
    ids_first = seed_canon()
    k_count = len(_load_json(KNOWLEDGE_PATH, []))
    s_count = len(_load_json(SKILLS_PATH, []))
    ids_second = seed_canon()
    assert ids_first == ids_second and len(ids_first) == 2
    assert len(_load_json(KNOWLEDGE_PATH, [])) == k_count
    assert len(_load_json(SKILLS_PATH, [])) == s_count
    assert all((VAR / f"k_{kid}.md").exists() for kid in ids_first)
    print(f"  Canon seeded idempotently: {ids_first}")

    # The workbench instrument, exercised on real input with real assertions.
    try:
        from guilds.rill import tool
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location("rill_tool", str(Path(__file__).with_name("tool.py")))
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
    report = tool.meter([
        {"prompt_tokens": 1_000_000, "cached_tokens": 1_000_000, "completion_tokens": 100_000},
        {"prompt_tokens": 500_000, "cached_tokens": 0, "completion_tokens": 10_000},
    ])
    assert abs(report["calls"][0]["cost_usd"] - 4.80) < 1e-9
    assert abs(report["calls"][0]["cache_savings_usd"] - 2.70) < 1e-9
    assert abs(report["total_cost_usd"] - 6.45) < 1e-9
    assert abs(report["total_cache_savings_usd"] - 2.70) < 1e-9
    assert abs(report["uncached_cost_usd"] - 9.15) < 1e-9
    assert report["total_prompt_tokens"] == 1_500_000
    assert report["total_cached_tokens"] == 1_000_000
    assert report["total_completion_tokens"] == 110_000
    print(f"  Meter true: total ${report['total_cost_usd']:.6f}, cache saved ${report['total_cache_savings_usd']:.6f}")

    assert verify_archive()
    print("PASS guild_rill: charter rendered, ladder climbed and refused rightly, diary crossed, "
          "canon seeded idempotently, meter true, archive chain verified")
