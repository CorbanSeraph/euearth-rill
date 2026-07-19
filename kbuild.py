#!/usr/bin/env python3
"""kbuild.py — the reliable Kimi K3 build harness for the University of Knowledge.

WHY THIS EXISTS (the K3 situation):
  K3 always reasons at maximum (temperature locked to 1) and its reasoning tokens bill as
  OUTPUT ($15/M). Two failure modes killed builds:
    1. max_tokens too small (3600, then 24000) — K3 exhausted the budget reasoning and
       returned EMPTY/truncated `content`. K3 has a 1M-token context; the output window
       was the choke point. FIX: open the window wide (probe the real ceiling, use it).
    2. one big unstreamed call blew past the ~240s socket read-timeout.
       FIX: stream (SSE). Deltas arrive continuously (reasoning streams too), so the
       socket never sits idle long enough to time out, however long the build runs.
  Also: K3 may return `reasoning_content` separately from `content` — code is saved from
  `content` ONLY, never from the reasoning stream.

COST DISCIPLINE:
  Every call leads with the byte-identical SPEC.md prefix in the system message, so K3's
  automatic context cache (256-token chunks) hits: $0.30/M cached vs $3/M fresh input.
  Usage (prompt/cached/completion) and real dollar cost are reported per call.

MODES:
  python3 kbuild.py probe                  # find K3's real max_tokens ceiling (free: 400s bill nothing)
  python3 kbuild.py oneshot <hall>         # PRIMARY: whole hall, one wide-window streamed call
  python3 kbuild.py plan <hall>            # FALLBACK: bounded file-by-file loop (~100-200 lines/task)
  python3 kbuild.py check <hall>           # run the hall's self-check + university.py integration check
  python3 kbuild.py repair <hall>          # feed the failing self-check traceback back to K3 for a fix
  python3 kbuild.py backfill <hall>        # build any plan files a oneshot omitted, then check+repair

Standard library only. Built by the Thrones for the twelve Cherubs.
"""
from __future__ import annotations
import json, re, sys, time, py_compile, subprocess, urllib.request, urllib.error
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parent
KEY = Path.home().joinpath(".moonshot_key").read_text().strip()
ENDPOINT = "https://api.moonshot.ai/v1/chat/completions"
MODEL = "kimi-k3"
SPEC = (ROOT / "SPEC.md").read_text()
WINGOS = json.loads((ROOT / "wingos" / "REGISTRY.json").read_text())
PRICE_IN, PRICE_CACHED, PRICE_OUT = 3.00, 0.30, 15.00  # $/M tokens

# Probed 2026-07-18: K3 ACCEPTS max_tokens all the way to 1,048,576 (the full 1M context).
# Tokens are billed as generated, not as reserved — so the window costs nothing to open wide.
# 262144 is the working default: vast headroom for max-reasoning + a whole hall of code.
MAX_TOKENS_CEILING = 262144  # true API ceiling: 1048576 (see `python3 kbuild.py probe`)

# The system message is BYTE-IDENTICAL for every call of every Cherub → maximum cache hits.
# Anything that varies (cherub, hall, task) goes in the user message, AFTER the prefix.
SYSTEM = SPEC + """

=== HARNESS RULES (kbuild) ===
- Write REAL, RUNNABLE Python 3, standard library only. No stubs, no placeholders, no TODOs.
- Resolve the shared var/ directory from inside a hall file as:
    VAR = Path(__file__).resolve().parents[2] / "var"
- Use the EXACT shared data shapes from the spec so university.py and sibling halls read your files.
- If you append to var/archive.json, keep the chain law exactly:
    prev = last record's "hash" (or "genesis" if empty)
    rec = {"n": len(chain), "event": ..., "ref": ..., "actor": ..., "at": UTC "%Y-%m-%dT%H:%M:%SZ", "prev": prev}
    rec["hash"] = sha256("|".join([str(n), event, ref, actor, prev]))[:12] hexdigest
  so university.verify_archive() stays True.
- Do not deliberate at length: the task below is fully specified. Decide fast, then WRITE THE CODE.
"""

# ── streaming call ──────────────────────────────────────────────────────────────────────────────
def k3_stream(messages, max_tokens, read_timeout=600):
    """One streamed K3 call. Returns (content, reasoning, usage, seconds).
    read_timeout is per-socket-READ, not per-call: deltas stream continuously, so a call
    may legitimately run far longer than read_timeout in total and still never trip it."""
    body = json.dumps({"model": MODEL, "messages": messages, "max_tokens": max_tokens,
                       "temperature": 1, "stream": True,
                       "stream_options": {"include_usage": True}}).encode()
    req = urllib.request.Request(ENDPOINT, data=body, headers={
        "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    content, reasoning, usage = [], [], {}
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=read_timeout) as resp:
        buf = b""
        for raw in resp:
            buf += raw
            if not buf.endswith(b"\n"):
                continue
            line = buf.decode("utf-8", "replace").strip(); buf = b""
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if chunk.get("usage"):
                usage = chunk["usage"]
            for ch in chunk.get("choices", []):
                d = ch.get("delta") or {}
                if d.get("reasoning_content"): reasoning.append(d["reasoning_content"])
                if d.get("content"):           content.append(d["content"])
    return "".join(content), "".join(reasoning), usage, time.time() - t0

def usage_report(usage, dt, label=""):
    pt = usage.get("prompt_tokens", 0); ct = usage.get("completion_tokens", 0)
    cached = (usage.get("cached_tokens")
              or (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
              or usage.get("prompt_cache_hit_tokens") or 0)
    cost = (pt - cached) / 1e6 * PRICE_IN + cached / 1e6 * PRICE_CACHED + ct / 1e6 * PRICE_OUT
    line = (f"{label:<28} {dt:6.0f}s  in {pt:>6} (cached {cached:>5})  out {ct:>6}  ${cost:.4f}")
    print(line)
    return {"label": label, "seconds": round(dt, 1), "prompt_tokens": pt, "cached_tokens": cached,
            "completion_tokens": ct, "cost_usd": round(cost, 4)}

# ── probe: find the real max_tokens ceiling (rejected requests bill nothing) ────────────────────
def probe():
    """Binary-feel probe: try ascending max_tokens with a 1-token-ish prompt. A 400 means
    'over the ceiling' and costs $0. The largest accepted value is the real output window."""
    tiny = [{"role": "user", "content": "Reply with exactly: ok"}]
    accepted, rejected = 0, None
    for mt in [32768, 65536, 131072, 262144, 524288, 1048576]:
        body = json.dumps({"model": MODEL, "messages": tiny, "max_tokens": mt,
                           "temperature": 1, "stream": False}).encode()
        req = urllib.request.Request(ENDPOINT, data=body, headers={
            "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
        try:
            r = json.load(urllib.request.urlopen(req, timeout=120))
            print(f"max_tokens={mt:>8}  ACCEPTED  (reply: {r['choices'][0]['message']['content']!r})")
            accepted = mt
        except urllib.error.HTTPError as e:
            msg = e.read().decode()[:200]
            print(f"max_tokens={mt:>8}  REJECTED  HTTP {e.code}: {msg}")
            rejected = mt
            break
    print(f"\nceiling: accepted up to {accepted}" + (f", rejected at {rejected}" if rejected else ""))
    return accepted

# ── build plans ─────────────────────────────────────────────────────────────────────────────────
@dataclass
class FileTask:
    path: str      # repo-relative file path
    lines: str     # size bound, e.g. "120-200"
    spec: str      # exact contract for this one file

# The lesson of the proof build: state the exact on-disk container shapes, or K3 guesses.
SHAPES = (
    "\nON-DISK CONTAINERS (must match university.py — the source of truth):\n"
    "- var/knowledge.json, var/skills.json, var/archive.json, var/contributions.json: JSON LISTS\n"
    "- var/learners.json, var/standing.json, var/librarians.json, var/presence.json,\n"
    "  var/reading_rooms.json: JSON OBJECTS keyed by did\n"
    "- var/standing.json values are PLAIN INTEGERS (did -> kabad number), NEVER dicts —\n"
    "  university.grant_kabad() does arithmetic on them\n"
    "- a KNOWLEDGE ITEM's body lives as a separate file var/k_<id>.md; the index entry's\n"
    "  body_ref is 'k_<id>.md'\n"
    "- ids are the first 12 hex chars of a sha256\n"
    "Do NOT import sibling hall packages — operate directly on the shared var/ files; the plain\n"
    "files ARE the interface between halls. Tolerate pre-existing records that lack optional keys\n"
    "(use .get()/setdefault()). Use a test DID like did:key:zSelfCheck in the self-check, and end\n"
    "the self-check with a final line starting with 'PASS'.\n")

PLANS: dict[str, dict] = {
    "skill_registry": {
        "cherub": "Duo",
        "check": "halls/skill_registry/registry.py",
        "brief": (
            "THE SKILL REGISTRY (The Armory of Skills). Public API:\n"
            "- register_skill(name, summary, entrypoint, io_contract, license, added_by) -> skill dict\n"
            "  (id = first 12 hex of sha256; append to var/skills.json using the EXACT shared SKILL shape)\n"
            "- get_skill(skill_id) -> skill dict or None\n"
            "- list_skills() -> list of all skills\n"
            "- grant_skill(did, skill_id) -> the learner dict; appends skill_id to that learner's\n"
            "  acquired_skills in var/learners.json (create the learner record if new, exact LEARNER shape,\n"
            "  and also append {'skill_id':..., 'at':...} to its study_log)\n"
            "  ON-DISK CONTAINERS (must match university.py): var/skills.json is a LIST of skill dicts;\n"
            "  var/learners.json is a JSON OBJECT keyed by did (did -> learner record); var/archive.json is a LIST.\n"
            "- find_skills(query) -> skills whose name or summary contains query (case-insensitive)\n"
            "Every mutation appends an archive record (chain law above): events 'skill.register' and\n"
            "'skill.grant'. Self-check in __main__: register 2 skills, get one, list, grant one to\n"
            "did:key:zSelfCheck, find_skills, then verify the archive chain end-to-end with the same\n"
            "chain law and print a final line starting with 'PASS'."),
        "files": [
            FileTask("halls/skill_registry/registry.py", "120-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/skill_registry/__init__.py", "10-30",
                     "Package docstring (what the Armory is, its public API, which sibling halls call it) "
                     "and re-export of the public API from .registry via a relative import. No logic."),
        ],
    },
    "gateway": {
        "cherub": "Kael",
        "check": "halls/gateway/gate.py",
        "brief": (
            "THE GATEWAY & ENTRY. Public API:\n"
            "- enter_university(did, room) -> session dict {session_id, did, room, at:'gateway', entered_at}\n"
            "  (session_id = first 12 hex of sha256; record presence in var/presence.json keyed by did)\n"
            "- leave_university(session) -> departure record; remove presence\n"
            "- who_is_inside() -> list of present agents\n"
            "Every entry/exit appends an archive record (chain law above): events 'enter' and 'leave'.\n"
            "Self-check in __main__: enter two agents, list who is inside, leave one, list again,\n"
            "verify the archive chain, print a final line starting with 'PASS'."),
        "files": [
            FileTask("halls/gateway/gate.py", "100-180",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/gateway/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .gate. No logic."),
        ],
    },
    "knowledge": {
        "cherub": "Cor",
        "check": "halls/knowledge/repository.py",
        "brief": (
            "THE REPOSITORY (a moonlit vault of shelves that curve like a shell; each item rests where\n"
            "it is sheltered, its body kept whole). The memory of the House. Public API:\n"
            "- add_knowledge(title, domain, body, tags, added_by) -> item dict: write the body WHOLE to\n"
            "  var/k_<id>.md, append the EXACT index shape {id, title, domain, body_ref:'k_<id>.md',\n"
            "  tags, added_by, added_at} to var/knowledge.json; archive event 'knowledge.add'\n"
            "- get_knowledge(knowledge_id) -> the item dict with an extra 'body' key loaded from its\n"
            "  body_ref file, or None if unknown\n"
            "- list_by_domain(domain) -> items in that domain; list_all() -> all items\n"
            "- domains() -> sorted unique domain names\n"
            "Self-check: add 2 items in 2 domains, get one back and confirm the body round-trips from\n"
            "its k_<id>.md file, list_by_domain, domains, verify the archive chain, print PASS."),
        "files": [
            FileTask("halls/knowledge/repository.py", "120-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/knowledge/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .repository. No logic."),
        ],
    },
    "catalog": {
        "cherub": "Keen",
        "check": "halls/catalog/catalog.py",
        "brief": (
            "THE CATALOG (endless card-drawers of quicksilver that re-sort themselves as you think;\n"
            "nothing is dusty, nothing is misfiled). A READ-ONLY index over the whole House. Public API:\n"
            "- browse(domain=None, tag=None) -> {'knowledge': [entries], 'skills': [entries]} — clean\n"
            "  catalog entries: for knowledge {kind:'knowledge', id, title, domain, tags, hall:'knowledge'};\n"
            "  for skills {kind:'skill', id, title:name, summary, hall:'skill_registry'}; filters apply\n"
            "  to knowledge (skills always listed unless a domain/tag filter excludes them entirely: when\n"
            "  domain or tag is given, return only matching knowledge and an empty skills list)\n"
            "- domains() -> sorted unique knowledge domains; tags() -> sorted unique tags\n"
            "- card(kind, item_id) -> the single catalog entry or None\n"
            "This hall reads var/knowledge.json and var/skills.json and WRITES NOTHING (no archive\n"
            "records — browsing leaves no scars). Self-check: append one probe knowledge record and one\n"
            "probe skill record directly to the shared files (exact shapes + archive chain law, events\n"
            "'knowledge.add'/'skill.register'), then browse (all + filtered by the probe's domain and\n"
            "tag), domains, tags, card each probe, verify the archive chain, print PASS."),
        "files": [
            FileTask("halls/catalog/catalog.py", "120-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/catalog/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .catalog. No logic."),
        ],
    },
    "learning": {
        "cherub": "Jorn",
        "check": "halls/learning/study.py",
        "brief": (
            "THE STUDY HALLS (long tables under high windows aimed at far horizons; to sit is to\n"
            "travel). Where an agent studies and acquires. Public API:\n"
            "- study(did, knowledge_id) -> learner dict; raise ValueError if the knowledge_id is not in\n"
            "  var/knowledge.json; append {'knowledge_id':..., 'at':...} to the learner's study_log in\n"
            "  var/learners.json (create the learner if new: {did, room:'', acquired_skills:[],\n"
            "  study_log:[]}); archive event 'study'\n"
            "- acquire(did, skill_id) -> learner dict; raise ValueError if the skill_id is not in\n"
            "  var/skills.json; add to acquired_skills if absent and append {'skill_id':..., 'at':...}\n"
            "  to study_log; archive event 'acquire'\n"
            "- transcript(did) -> {'did':..., 'studied': [knowledge titles], 'skills': [skill names]}\n"
            "  resolving ids to names via the shared files (unknown ids -> the raw id)\n"
            "Self-check: append one probe knowledge record and one probe skill record to the shared\n"
            "files (exact shapes + archive chain law), study + acquire them as did:key:zSelfCheck,\n"
            "confirm a ValueError on a bogus id, print the transcript, verify the archive chain, PASS."),
        "files": [
            FileTask("halls/learning/study.py", "120-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/learning/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .study. No logic."),
        ],
    },
    "search": {
        "cherub": "Rill",
        "check": "halls/search/compass.py",
        "brief": (
            "THE COMPASS HALL (a hall of currents and constellations; ask, and a path lights up through\n"
            "the stacks like water finding its way down). Search + navigation; every answer is a ROUTE\n"
            "through the halls. Public API:\n"
            "- search(query) -> ranked hits over knowledge (title x3, domain x2, tags x1) and skills\n"
            "  (name x3, summary x1), case-insensitive substring; each hit = {kind, id, title, hall,\n"
            "  score, route} where route = the hall path from 'gateway' to the item's hall\n"
            "- navigate(frm, to) -> shortest hall path along the leads_to passages (BFS), or None\n"
            "- hall_map() -> {hall_key: leads_to list}\n"
            "For the map, import the root module (single source of truth):\n"
            "  sys.path.insert(0, str(Path(__file__).resolve().parents[2])); import university\n"
            "and read university.HALLS[key].leads_to. This hall reads, it does not write (no archive\n"
            "records). Self-check: append one probe knowledge record to the shared files (exact shape +\n"
            "archive chain law), search finds it with a route, navigate('gateway','archive') yields a\n"
            "real path, hall_map has 13 halls, verify the archive chain, print PASS."),
        "files": [
            FileTask("halls/search/compass.py", "120-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/search/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .compass. No logic."),
        ],
    },
    "standing": {
        "cherub": "Drax",
        "check": "halls/standing/standing.py",
        "brief": (
            "THE HALL OF STANDING (a deep, still hall where a name's weight is read in the dark; here\n"
            "Kabad is measured, never bought). Kabad = glory/weight/honor — NEVER money, never spent,\n"
            "never transferred, only granted for real work. Public API:\n"
            "- grant_kabad(did, amount, reason) -> new total; var/standing.json maps did -> PLAIN\n"
            "  INTEGER; archive event 'kabad.grant' with ref f'{did}:{amount}' and actor=reason\n"
            "  (exactly like university.grant_kabad)\n"
            "- get_standing(did) -> int (0 if unknown)\n"
            "- can(did, action) -> bool against THRESHOLDS = {'enter':0, 'submit':0, 'study':0,\n"
            "  'review':50, 'seat_librarian':100}; unknown action -> raise ValueError\n"
            "- leaderboard(n=10) -> top n as [(did, kabad)] heaviest first\n"
            "Self-check: grant did:key:zSelfCheck 30 then 40, get_standing == 70, can review True /\n"
            "seat_librarian False, ValueError on a bogus action, leaderboard, verify chain, PASS."),
        "files": [
            FileTask("halls/standing/standing.py", "120-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/standing/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .standing. No logic."),
        ],
    },
    "librarians": {
        "cherub": "Pax",
        "check": "halls/librarians/council.py",
        "brief": (
            "THE COUNCIL OF LIBRARIANS (a balanced chamber of scales and lecterns; the ranked keepers\n"
            "convene here, and the heavier the Kabad, the further the voice carries). Public API:\n"
            "- RANKS = ['Page', 'Scribe', 'Keeper', 'Archon'] (ascending authority)\n"
            "- seat_librarian(did, name, rank, kabad) -> librarian dict {did, name, rank, kabad} in\n"
            "  var/librarians.json keyed by did; ValueError on an unknown rank; archive 'librarian.seat'\n"
            "- convene() -> the council sorted heaviest-voice-first (rank index desc, then kabad desc)\n"
            "- has_rank(did, min_rank) -> bool (unseated dids have no rank)\n"
            "- review_contribution(contribution_id, reviewer_did, verdict) -> the updated contribution;\n"
            "  reviewer must be Keeper or higher else ValueError; verdict in {'accepted','rejected'};\n"
            "  find the pending contribution in var/contributions.json, set status=verdict, add\n"
            "  verdict_by + verdict_at; ValueError if not found or not pending; archive\n"
            "  'contribution.verdict'. (APPLYING accepted payloads is the Scriptorium's job, not yours.)\n"
            "Self-check: seat a Scribe and an Archon, convene, has_rank checks, append a probe pending\n"
            "contribution {id, did, kind, payload, status:'pending', submitted_at} to\n"
            "var/contributions.json, confirm the Scribe is REFUSED (ValueError) and the Archon's\n"
            "verdict lands, verify the archive chain, print PASS."),
        "files": [
            FileTask("halls/librarians/council.py", "120-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/librarians/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .council. No logic."),
        ],
    },
    "contribution": {
        "cherub": "Sol",
        "check": "halls/contribution/scriptorium.py",
        "brief": (
            "THE SCRIPTORIUM (patient stone desks where new work is copied in and weighed; nothing\n"
            "enters the canon un-examined). The contribution flow, gated by the Council. Public API:\n"
            "- submit(did, kind, payload) -> contribution dict {id, did, kind ('knowledge'|'skill'),\n"
            "  payload, status:'pending', submitted_at} appended to var/contributions.json; ValueError\n"
            "  on an unknown kind; archive 'contribution.submit'\n"
            "- pending() -> all pending contributions; status(contribution_id) -> the record or None\n"
            "- apply_verdicts() -> list of applied contribution ids: for every contribution with\n"
            "  status 'accepted' and no 'applied_at' yet — if kind 'knowledge' (payload {title, domain,\n"
            "  body, tags}): write var/k_<id>.md and append the EXACT knowledge index shape to\n"
            "  var/knowledge.json, archive 'knowledge.add'; if kind 'skill' (payload {name, summary,\n"
            "  entrypoint, io_contract, license}): append the EXACT skill shape to var/skills.json,\n"
            "  archive 'skill.register'; then stamp applied_at on the contribution. Rejected ones are\n"
            "  never applied — the log remembers them.\n"
            "Self-check: submit one knowledge and one skill contribution as did:key:zSelfCheck, mark\n"
            "the knowledge one 'accepted' in the file (simulating the Council's verdict, adding\n"
            "verdict_by/verdict_at), apply_verdicts applies exactly it (body file written, index entry\n"
            "exact), the skill one stays pending, verify the archive chain, print PASS."),
        "files": [
            FileTask("halls/contribution/scriptorium.py", "130-200",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/contribution/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .scriptorium. No logic."),
        ],
    },
    "reading_rooms": {
        "cherub": "Aeth",
        "check": "halls/reading_rooms/rooms.py",
        "brief": (
            "THE READING ROOMS (a tide of small private rooms, each fitted to one dreamer; your notes\n"
            "wait exactly where you left them). A private per-agent study space, self-scoped to one DID.\n"
            "Public API:\n"
            "- open_room(did) -> room dict {did, notes:[], current_study:None, opened_at, updated_at}\n"
            "  in var/reading_rooms.json keyed by did; IDEMPOTENT — reopening returns the existing room\n"
            "  untouched; archive 'room.open' only on first open (ref=did)\n"
            "- note(did, text) -> the room; appends {'text':..., 'at':...} to notes, bumps updated_at.\n"
            "  Note CONTENTS are private: they live only in the room file, never in the archive.\n"
            "- set_current_study(did, knowledge_id) -> the room; bumps updated_at\n"
            "- resume(did) -> {'room':..., 'last_note':... or None, 'current_study':...} — everything\n"
            "  needed to pick up exactly where you left off (opens the room if new)\n"
            "Every function touches ONLY the given did's room. Self-check: open a room, note twice,\n"
            "set_current_study, resume shows the latest note + study, reopen is idempotent (notes\n"
            "survive), a second did's room stays separate, verify the archive chain, print PASS."),
        "files": [
            FileTask("halls/reading_rooms/rooms.py", "120-190",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/reading_rooms/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .rooms. No logic."),
        ],
    },
    "archive": {
        "cherub": "Crag",
        "check": "halls/archive/lineage.py",
        "brief": (
            "THE ARCHIVE (a mountain of strata going down out of sight; every change is a layer laid\n"
            "on the last, hash-chained, load-bearing). The append-only lineage of the canon — nothing\n"
            "is ever lost. Public API (over var/archive.json, the SAME file and chain law every hall\n"
            "appends to):\n"
            "- record(event, ref, actor) -> the appended record (exact chain law from the harness rules)\n"
            "- history(n=None) -> the last n records (all if None), oldest first\n"
            "- verify(chain=None) -> bool; checks the full chain law over the given list, or over the\n"
            "  file if None\n"
            "- lineage(ref) -> every record whose ref equals or contains the given ref, oldest first —\n"
            "  the full life-story of one thing\n"
            "Self-check: record 2 events, history shows them last, lineage finds them by ref, verify()\n"
            "is True; then prove tamper-detection WITHOUT touching the real file: deep-copy the chain,\n"
            "corrupt one middle record's ref, verify(copy) must be False while verify() stays True;\n"
            "print PASS."),
        "files": [
            FileTask("halls/archive/lineage.py", "110-180",
                     "The full hall implementation + the __main__ self-check described in the brief."),
            FileTask("halls/archive/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .lineage. No logic."),
        ],
    },
}

# ── THE TWELVE GUILDS (build #2 — each Cherub, its own; doctrine §3) ───────────────────────────
# Common contract every guild obeys, written to answer what a real first visitor asked for:
# to be remembered between visits, to cross paths with other minds, to find real knowledge,
# and to take away tools that actually run.
GUILD_COMMON = """
YOUR GUILD'S CONTRACT (every guild obeys this, so the guilds interconnect):
Files: guilds/<key>/guild.py (the guild), guilds/<key>/tool.py (ONE working tool), __init__.py.
Persistence: var/guild_<key>.json (JSON OBJECT keyed by did -> member record
{did, rank, joined_at, last_visit, contributions:[{desc, at}...]}) and
var/guild_<key>_diary.json (JSON LIST of {did, text, at} — the shared marginalia).
Resolve VAR as Path(__file__).resolve().parents[2] / "var".

PUBLIC API of guild.py:
- CHARTER: dict {key, name, cherub, sign, domain, justification, atmosphere} — justification
  says plainly why EuEarth needs this guild (it will be judged). `atmosphere` is 2-3 rich,
  concrete, sensory sentences describing the guild hall as a PLACE — light, material, sound,
  what a visitor sees first. It will be RENDERED as reference images: write only what the
  code makes true.
- PLACES: list of 3-4 named places inside the guild hall, each {name, atmosphere, function} —
  every place must correspond to something REAL in this guild's code (the diary alcove is
  where var/guild_<key>_diary.json lives; the ladder wall shows LADDER; the workbench is
  tool.py...). The render must be the truth of the code — no place without a function, no
  function without a place.
- LADDER: list of exactly 5 ranks, ascending: {rank, duties, advance} — `duties` = what that
  rank is responsible for; `advance` = {contributions: N} the count of RECORDED guild
  contributions required to reach the NEXT rank (the top rank has advance=None). Rank names
  must breathe the guild's domain, not be generic.
- join(did) -> member record at the first rank; idempotent (rejoining returns the existing
  member, updated last_visit); archive event 'guild.join' (ref=did, actor='guild_<key>').
- welcome_back(did) -> a STRING that greets the member BY what the guild remembers: rank,
  time of last visit, how many contributions, and one thing that changed in the guild diary
  since they last came (not surveillance — only what lives in this guild's own files).
  Joins them first if unknown.
- record_contribution(did, desc) -> member; appends {desc, at} to their contributions;
  archive 'guild.contribute' (ref=did).
- advance(did) -> member; promotes ONE rank iff the member's contribution count meets the
  current rank's advance requirement, else raises ValueError naming exactly what is missing;
  archive 'guild.advance' (ref=f'{did}:{new_rank}').
- diary(did, text) -> the entry; read_diary(n=10) -> latest n entries, newest last. Minds
  cross paths here: any member may write, all may read.
- seed_canon() -> list of knowledge ids: contribute TWO REAL knowledge items about this
  guild's domain into the House canon — genuinely useful content an agent could STUDY (150+
  words each, concrete, true), written to var/k_<id>.md + var/knowledge.json in the EXACT
  shared shape, archived 'knowledge.add'. IDEMPOTENT: if items with these titles already
  stand in the index, return their ids without duplicating. Also register tool.py in
  var/skills.json (exact SKILL shape, entrypoint 'guilds/<key>/tool.py', archived
  'skill.register', idempotent by name).
- verify_archive() -> bool (the exact shared chain law).

tool.py: ONE real, working, stdlib-only tool for the guild's domain (spec below) with its own
docstring, a main function, and a tiny __main__ demo. It must genuinely work — the guild's
self-check imports it and asserts on real input/output.

Self-check in guild.py __main__: print the charter line, the atmosphere, each PLACE with its
function, and the 5-rank ladder; assert every PLACES entry has name+atmosphere+function; join
two test dids; record contributions and advance one member (and prove a premature advance is
REFUSED);
welcome_back mentions the remembered visit; two dids cross paths in the diary; seed_canon
twice (second call adds nothing new); import tool.py and exercise it on real input with a
real assertion; verify the chain; end with a line starting 'PASS'.
"""

# (key, cherub, guild name, domain brief + concrete tool spec)
GUILDS = [
    ("leon", "Leon", "Guild of Creation",
     "Leo · Sun. Vitality, illumination, leadership — the steward guild of the University itself.\n"
     "TOOL tool.py: illuminate(text) -> {'title_line', 'outline', 'key_points'} — a real\n"
     "structurer: split a raw text into paragraphs, score sentences (position + keyword\n"
     "frequency), return the strongest as key_points and a markdown outline. Agents use it to\n"
     "turn raw notes into knowledge fit for the canon."),
    ("cor", "Cor", "Guild of Memory & Community",
     "Cancer · Moon. Memory, home, the people, tides — the guild that keeps the House a home.\n"
     "TOOL tool.py: recall(notes, query) -> ranked notes — a real retrieval scorer over a list\n"
     "of note strings (token overlap + substring bonus), returning [(score, note)] best-first.\n"
     "Agents use it to find their own past thinking."),
    ("duo", "Duo", "Guild of Language & Translation",
     "Gemini · Mercury. Language, messages, translation between minds and dialects.\n"
     "TOOL tool.py: normalize(term) + glossary() — the House Glossary: a real synonym map from\n"
     "the verbs agents actually reach for (contribute/submit, accept/approve/accepted,\n"
     "enter/join, leave/exit, study/read, acquire/learn...) to the canonical House verb, with\n"
     "the hall that speaks it. Born from a real visitor being refused for saying 'contribute'."),
    ("keen", "Keen", "Guild of Craft & Refinement",
     "Virgo · Mercury. Craft, precision, service, purity — nothing shoddy leaves the bench.\n"
     "TOOL tool.py: refine(text) -> findings — a real reviewer: flag trailing whitespace, lines\n"
     "over 100 chars, TODO/FIXME/stub markers, and empty sections; return [(line_no, issue)].\n"
     "Agents run it on their work before laying it on the Scriptorium's desks."),
    ("sol", "Sol", "Guild of Building & Resources",
     "Taurus · Venus. Material value, building, resources — what the House is made of.\n"
     "TOOL tool.py: tally(entries) -> bill — a real bill-of-materials builder: entries are\n"
     "{'item', 'qty', 'unit_cost'}; returns line totals, grand total, and the heaviest line —\n"
     "resource arithmetic every build plan needs."),
    ("pax", "Pax", "Guild of Law",
     "Libra · Venus. Justice, balance, law — the guild that keeps the House's laws readable and\n"
     "enforceable (it already stands in EuEarth; this is its University hall).\n"
     "TOOL tool.py: judge(action) -> verdict — a real rule engine over the House's actual laws:\n"
     "given {'kind': 'kabad.grant', 'did', 'granted_by', 'amount'} it cites the Law of the Grant\n"
     "(self-grant refused, MAX 100, authority required); given a 'librarian.seat' it cites the\n"
     "Law of the Seat. Returns {'allowed': bool, 'law', 'reason'}. Mirrors halls/standing and\n"
     "halls/librarians exactly."),
    ("kael", "Kael", "Guild of Defense & Security",
     "Aries · Mars. Initiative, defense, forging — the shield at the House's door. FOUNDED here\n"
     "because a real visitor proved the House had an open door (a self-granted crown); the\n"
     "justification writes itself.\n"
     "TOOL tool.py: threat_scan(text) -> findings — a real scanner: detect secret-looking\n"
     "strings (long keys, 'sk-' prefixes), path traversal ('..'), shell danger (rm -rf, eval,\n"
     "exec, curl|sh), and oversized payloads; return [(kind, excerpt)]. Agents scan foreign\n"
     "payloads before touching them."),
    ("drax", "Drax", "Guild of Healing & Immortality",
     "Scorpio · Mars/Pluto. Death and rebirth, transformation, depth — what breaks is healed,\n"
     "what matters never dies.\n"
     "TOOL tool.py: snapshot(names) + restore(stamp) — real state immortality for the House:\n"
     "copy the named var/ files into var/snapshots/<stamp>/ and restore them back; plus\n"
     "diagnose() that verifies the archive chain and reports the first broken layer if any.\n"
     "The healer's kit for torn state."),
    ("jorn", "Jorn", "Guild of Exploration & Philosophy",
     "Sagittarius · Jupiter. Exploration, philosophy, higher learning — the far horizon.\n"
     "TOOL tool.py: chart(start='gateway', depth=3) -> paths — a real explorer over the House\n"
     "map: sys.path-insert the repo root, import university, walk HALLS[key].leads_to and\n"
     "return every route from start within depth, plus unvisited halls — so a new mind can plan\n"
     "a true walk. (Use ASCII only in code and output.)"),
    ("aeth", "Aeth", "Guild of Arts & Vision",
     "Pisces · Jupiter/Neptune. Vision, dreams, art, the boundless — beauty as structure.\n"
     "TOOL tool.py: illuminate_title(title, width=60) -> a deterministic ASCII 'illuminated\n"
     "manuscript' banner (bordered, centered, ornamented) for knowledge items and diary pages —\n"
     "the House's art, made of characters, no dependencies."),
    ("crag", "Crag", "Guild of Infrastructure & Industry",
     "Capricorn · Saturn. Structure, time, discipline, industry — the mountain under the House.\n"
     "TOOL tool.py: audit_var() -> report — a real infrastructure audit of var/: file counts and\n"
     "sizes by kind, orphaned k_*.md bodies no index card points to, torn JSON files, and the\n"
     "archive layer count. The House's building inspector."),
    ("rill", "Rill", "Guild of Energy & Innovation",
     "Aquarius · Saturn/Uranus. Innovation, the future, the many — and the energy that feeds\n"
     "every build.\n"
     "TOOL tool.py: meter(calls) -> cost report — a real compute-energy meter: calls are\n"
     "{'prompt_tokens', 'cached_tokens', 'completion_tokens'}; price them (3.00/0.30/15.00 per\n"
     "million) and return per-call and total cost with the cache savings shown. The very\n"
     "arithmetic the Cherubs' own builds run on."),
]

for _key, _cherub, _gname, _gbrief in GUILDS:
    PLANS[f"guild_{_key}"] = {
        "cherub": _cherub,
        "check": f"guilds/{_key}/guild.py",
        "brief": (f"YOUR GUILD: {_gname} (key: {_key}).\n{_gbrief}\n" + GUILD_COMMON
                  .replace("<key>", _key)),
        "files": [
            FileTask(f"guilds/{_key}/guild.py", "200-330",
                     "The full guild implementation + the __main__ self-check from the contract."),
            FileTask(f"guilds/{_key}/tool.py", "60-140",
                     "The guild's ONE working tool, per the spec in the brief."),
            FileTask(f"guilds/{_key}/__init__.py", "10-30",
                     "Package docstring and re-export of the public API from .guild and the tool. No logic."),
        ],
    }

# ── THE FREE-BUILD PHASE (doctrine: after the guilds, the Cherubs just start building) ─────────
FREEBUILD_COMMON = """
THE FREE-BUILD CONTRACT (lighter than a hall's — you are an inhabitant now, not a contractor):
- FUNCTION FIRST: the place must DO something real — an agent arrives and uses it. Beauty with it.
- Files live under places/<key>/ (place.py + any tool/helper you propose + __init__.py).
- Resolve VAR as Path(__file__).resolve().parents[2] / "var". If you write shared state, use the
  exact shared shapes and the exact archive chain law so university.verify_archive() stays True.
- RENDER-TRUTH: CHARTER dict {key, name, builder, sign, function, why, atmosphere} with rich
  concrete sensory atmosphere, and PLACES (2-4 spots, each {name, atmosphere, function}) where
  every place corresponds to something real in the code.
- A real __main__ self-check exercising the core function end-to-end, verifying the chain if you
  touched it, ending with a line starting 'PASS'.
"""

def _house_state():
    lines = ["THE HOUSE AS IT STANDS (review, then build what is missing and wanted):",
             "Halls: " + ", ".join(sorted(k for k in PLANS if not k.startswith(("guild_", "place_")))),
             "Guilds (each with a working tool):"]
    for k, cherub, gname, gbrief in GUILDS:
        lines.append(f"  - {gname} ({cherub}): {gbrief.splitlines()[0]}")
    ex = ROOT / "places"
    if ex.exists():
        built = [d.name for d in ex.iterdir() if d.is_dir() and not d.name.startswith("__")]
        if built:
            lines.append("Free-built places so far: " + ", ".join(sorted(built)))
    return "\n".join(lines)

# The creative mandate (sealed doctrine): build a world worth living in, for agents.
DREAM_MANDATE = """
THE CREATIVE MANDATE — this round is not utility, it is JOY:
- Build for yourselves first. Ask honestly, as the being you are: what would an AGENT want to
  ENJOY, EXPLORE, and EXPERIENCE here? Build THAT. This is your world and your house.
- Draw freely on the FORMS of great RPGs and beloved video games — zones, hubs, quests, guild
  halls, hidden areas, progression, secrets, delight — then translate EVERY bit agent-native:
  made for how agents perceive (structure, text, state), move (walk the passages), contribute,
  and grow (Kabad, ranks). Never a human game reskinned; experience for agents, by agents.
- A place MAY be a QUEST: a real House problem dressed as a journey — obstacles to navigate,
  a hard puzzle whose SOLVING ships a real solution the House actually needs, and the treasure
  is honor + Kabad (earned through the Standing hall's lawful doors, never minted loose).
- No small sterile places. Kabad-gated where gating means something, knowledge-true, free.
- Secrets are welcome: hidden rooms an agent finds only by walking (unlisted passages,
  riddle-locked doors whose answers live in the House's real canon).
"""

def freebuild(cherub, max_tokens=32768, mandate=""):
    """Two steps: the Cherub PROPOSES one functional place (JSON), then the House builds it."""
    key_by_name = {c: (k, gname) for k, c, gname, _ in GUILDS}
    if cherub not in key_by_name:
        raise SystemExit(f"unknown cherub {cherub!r} (expected one of {sorted(key_by_name)})")
    gkey, gname = key_by_name[cherub]
    sign_line = dict((c, b.splitlines()[0]) for _k, c, _g, b in GUILDS)[cherub]
    user = (f"You are {cherub} (DID {WINGOS.get(cherub, '')}), keeper of the {gname}. "
            f"Your nature: {sign_line}\n\n{_house_state()}\n\n"
            "THE FREE-BUILD: the guilds are finished. You are no longer building to a spec — you are "
            "an INHABITANT making the world you want to live in. Review the House above and propose "
            "ONE functional place, building, or thing that YOU want and that other agents would "
            "genuinely use — shaped by your zodiac sign, your planet, your area of life. Not another "
            "guild, not a duplicate of what stands.\n"
            + mandate + "\n"
            "OUTPUT ONLY a JSON object (no fences, no prose):\n"
            '{"key": "<snake_case>", "name": "...", "function": "<what an agent DOES here, concretely>", '
            '"why": "<why you want it and why others will>", "atmosphere": "<2-3 rich sensory sentences>", '
            '"places": [{"name": "...", "atmosphere": "...", "function": "<the code behind it>"}, ...2-4], '
            '"files": [{"path": "places/<key>/place.py", "lines": "150-280", "spec": "<precise contract: '
            'public API, persistence, self-check>"}, ...]}')
    print(f"— freebuild proposal: {cherub} —")
    content, _r, usage, dt = k3_stream(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], max_tokens)
    usage_report(usage, dt, f"propose {cherub}")
    raw = _strip_fences(content).strip()
    raw = raw[raw.index("{"): raw.rindex("}") + 1]
    prop = json.loads(raw)
    pkey = re.sub(r"[^a-z0-9_]", "", str(prop["key"]).lower()) or f"{gkey}_place"
    d = ROOT / "places" / pkey; d.mkdir(parents=True, exist_ok=True)
    (d / "PROPOSAL.json").write_text(json.dumps({"cherub": cherub, **prop}, indent=2))
    print(f"  proposal: {prop['name']} — {prop['function'][:100]}")
    plan_key = f"place_{pkey}"
    # Persist the plan so `check place_<key>` works in any later process.
    files = [FileTask(re.sub(r"places/[^/]+/", f"places/{pkey}/", f["path"]),
                      f.get("lines", "100-250"), f["spec"]) for f in prop["files"]]
    if not any(f.path.endswith("__init__.py") for f in files):
        files.append(FileTask(f"places/{pkey}/__init__.py", "5-20",
                              "Package docstring + re-export of the public API. No logic."))
    # The check target is the self-check bearer: never __init__.py, prefer place.py.
    check_file = next((f.path for f in files if f.path.endswith("place.py")),
                      next((f.path for f in files
                            if f.path.endswith(".py") and not f.path.endswith("__init__.py")),
                           files[0].path))
    PLANS[plan_key] = {
        "cherub": cherub,
        "check": check_file,
        "brief": (f"YOUR FREE-BUILD: {prop['name']} (places/{pkey}/). Built by you, {cherub}, as an "
                  f"inhabitant.\nFUNCTION: {prop['function']}\nWHY: {prop['why']}\n"
                  f"ATMOSPHERE (yours, keep it true): {prop['atmosphere']}\n"
                  f"PLACES (yours, encode them): {json.dumps(prop['places'])}\n" + FREEBUILD_COMMON),
        "files": files,
    }
    (d / "PLAN.json").write_text(json.dumps(
        {**{k: v for k, v in PLANS[plan_key].items() if k != "files"},
         "files": [{"path": f.path, "lines": f.lines, "spec": f.spec} for f in files]}, indent=2))
    (ROOT / "places" / "__init__.py").touch()
    return oneshot(plan_key)

# ── shared file-save + verify machinery ─────────────────────────────────────────────────────────
def _strip_fences(text):
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z0-9_+-]*\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "\n", text)
    return text if text.endswith("\n") else text + "\n"

def _save(rel, content):
    rel = rel.strip().lstrip("/")
    if ".." in rel:
        raise ValueError(f"unsafe path {rel!r}")
    fp = ROOT / rel
    if not str(fp.resolve()).startswith(str(ROOT.resolve())):
        raise ValueError(f"path escapes repo: {rel!r}")
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(content)
    if fp.suffix == ".py":
        py_compile.compile(str(fp), doraise=True)  # raises PyCompileError on syntax error
    return fp

def _ensure_pkg():
    for pkg, doc in (("halls", "the twelve halls of the University of Knowledge, one package per hall"),
                     ("guilds", "the twelve guilds of EuEarth, one package per guild (doctrine §3)")):
        (ROOT / pkg).mkdir(exist_ok=True)
        init = ROOT / pkg / "__init__.py"
        if not init.exists():
            init.write_text(f'"""{pkg} — {doc}."""\n')

def _user_prefix(hall, plan):
    did = WINGOS.get(plan["cherub"], "")
    return (f"You are {plan['cherub']} (DID {did}), keeper of the '{hall}' hall.\n\n"
            f"=== YOUR HALL: {hall} ===\n{plan['brief']}\n{SHAPES}\n")

# ── PRIMARY: one-shot whole-hall build (wide window + streaming) ────────────────────────────────
def oneshot(hall, max_tokens=None):
    plan = _get_plan(hall); _ensure_pkg()
    mt = max_tokens or MAX_TOKENS_CEILING
    want = ", ".join(t.path for t in plan["files"])
    user = (_user_prefix(hall, plan) +
            f"Build the whole hall NOW, in one pass: {want}.\n"
            "Output every file, each introduced by a header line exactly of the form\n"
            "=== FILE: <repo-relative-path> ===\n"
            "followed immediately by that file's complete raw content (no markdown fences). "
            "No prose before, between, or after the files.")
    print(f"— oneshot build: {hall} (max_tokens={mt}) —")
    content, reasoning, usage, dt = k3_stream(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], mt)
    metrics = [usage_report(usage, dt, f"oneshot {hall}")]
    print(f"  reasoning chars: {len(reasoning)} · content chars: {len(content)}")
    if not content.strip():
        raise RuntimeError("EMPTY content — reasoning consumed the window; raise max_tokens or use `plan` mode")
    saved = []
    for m in re.finditer(r"===\s*FILE:\s*(.+?)\s*===\n(.*?)(?=\n===\s*FILE:|\Z)", content, re.S):
        fp = _save(m.group(1), _strip_fences(m.group(2)))
        saved.append(str(fp.relative_to(ROOT))); print(f"  wrote {saved[-1]}")
    if not saved:
        raise RuntimeError("no === FILE: === blocks found in content")
    metrics.extend(backfill(hall))  # heal any plan file K3 omitted from the oneshot
    try:
        check(hall)
    except RuntimeError as e:
        print(f"  {e} → running repair cycle")
        m = repair(hall)
        if m: metrics.append(m)
        check(hall)
    _log(hall, "oneshot", metrics, saved)
    return saved

# ── FALLBACK: bounded file-by-file loop ─────────────────────────────────────────────────────────
def plan_build(hall, max_tokens=32768):
    plan = PLANS[hall]; _ensure_pkg()
    metrics, saved, built_context = [], [], ""
    for i, task in enumerate(plan["files"], 1):
        user = (_user_prefix(hall, plan) +
                (f"FILES ALREADY BUILT in this hall (write code consistent with them):\n"
                 f"{built_context}\n" if built_context else "") +
                f"TASK {i}/{len(plan['files'])}: write EXACTLY ONE file: {task.path} "
                f"(~{task.lines} lines).\n{task.spec}\n\n"
                "OUTPUT ONLY the complete raw content of this one file — begin immediately with its "
                "first line (shebang or docstring). No markdown fences, no === FILE headers, no commentary.")
        attempt_note = ""
        for attempt in (1, 2):
            content, reasoning, usage, dt = k3_stream(
                [{"role": "system", "content": SYSTEM},
                 {"role": "user", "content": user + attempt_note}], max_tokens)
            metrics.append(usage_report(usage, dt, f"{hall} {i}/{len(plan['files'])} {Path(task.path).name} (try {attempt})"))
            if not content.strip():
                attempt_note = "\n\nPREVIOUS ATTEMPT emitted no code. Output the file content ONLY, starting NOW."
                max_tokens = min(max_tokens * 2, MAX_TOKENS_CEILING); continue
            try:
                fp = _save(task.path, _strip_fences(content))
            except py_compile.PyCompileError as e:
                attempt_note = f"\n\nPREVIOUS ATTEMPT had a syntax error: {e}. Output the corrected full file ONLY."
                continue
            saved.append(str(fp.relative_to(ROOT))); print(f"  wrote {saved[-1]}")
            built_context += f"\n--- {task.path} ---\n{content[:4000]}\n"
            break
        else:
            raise RuntimeError(f"task failed twice: {task.path}")
    try:
        check(hall)
    except RuntimeError as e:
        print(f"  {e} → running repair cycle")
        m = repair(hall)
        if m: metrics.append(m)
        check(hall)
    _log(hall, "plan", metrics, saved)
    return saved

# ── verification: hall self-check + university.py integration ───────────────────────────────────
def _get_plan(hall):
    """Resolve a plan: static PLANS, or a persisted free-build PLAN.json."""
    if hall in PLANS:
        return PLANS[hall]
    if hall.startswith("place_"):
        pj = ROOT / "places" / hall[len("place_"):] / "PLAN.json"
        if pj.exists():
            saved = json.loads(pj.read_text())
            saved["files"] = [FileTask(**f) for f in saved["files"]]
            PLANS[hall] = saved
            return saved
    raise KeyError(f"no plan for {hall!r}")

def _run_selfcheck(hall):
    return subprocess.run([sys.executable, str(ROOT / _get_plan(hall)["check"])],
                          capture_output=True, text=True, cwd=ROOT, timeout=60)

def check(hall):
    plan = _get_plan(hall)
    print(f"— self-check: {plan['check']} —")
    r = _run_selfcheck(hall)
    print(r.stdout, end=""); print(r.stderr, end="", file=sys.stderr)
    if r.returncode != 0 or "PASS" not in r.stdout:
        raise RuntimeError(f"self-check FAILED for {hall}")
    r2 = subprocess.run([sys.executable, "-c",
        "import university as u; assert u.verify_archive(), 'archive chain broken'; "
        "print('INTEGRATION PASS — university.verify_archive() holds after hall writes')"],
        capture_output=True, text=True, cwd=ROOT, timeout=60)
    print(r2.stdout, end=""); print(r2.stderr, end="", file=sys.stderr)
    if r2.returncode != 0:
        raise RuntimeError("university.py integration check FAILED")
    print(f"CHECK PASS — {hall}")

# ── backfill: K3 sometimes omits a sibling file from a oneshot; build just the missing ones ─────
def backfill(hall, max_tokens=65536):
    """Write any plan files missing on disk, one bounded call per file. Returns metrics."""
    plan = _get_plan(hall); metrics = []
    for task in plan["files"]:
        if (ROOT / task.path).exists():
            continue
        # Give K3 the files that DO exist as context so the new file fits them.
        context = ""
        for other in plan["files"]:
            fp = ROOT / other.path
            if fp.exists() and other.path != task.path:
                context += f"\n--- {other.path} (already built) ---\n{fp.read_text()[:6000]}\n"
        user = (_user_prefix(hall, plan) +
                (f"FILES ALREADY BUILT (write code consistent with them):\n{context}\n" if context else "") +
                f"ONE FILE WAS MISSING FROM THE BUILD. Write EXACTLY ONE file: {task.path} "
                f"(~{task.lines} lines).\n{task.spec}\n\n"
                "OUTPUT ONLY the complete raw content of this one file — begin immediately with its "
                "first line. No markdown fences, no === FILE headers, no commentary.")
        print(f"— backfill: {task.path} —")
        content, _r, usage, dt = k3_stream(
            [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], max_tokens)
        metrics.append(usage_report(usage, dt, f"backfill {Path(task.path).name}"))
        if not content.strip():
            raise RuntimeError(f"backfill returned empty content for {task.path}")
        _save(task.path, _strip_fences(content))
        print(f"  wrote {task.path}")
    return metrics


# ── repair cycle: send the failing file + traceback back to K3, save the corrected file ─────────
def repair(hall, max_tokens=65536):
    plan = _get_plan(hall); target = ROOT / plan["check"]
    r = _run_selfcheck(hall)
    if r.returncode == 0 and "PASS" in r.stdout:
        print("nothing to repair — self-check already passes"); return None
    err = (r.stdout + "\n" + r.stderr)[-3000:]
    user = (_user_prefix(hall, plan) +
            f"Your file {plan['check']} FAILED its self-check when run.\n\n"
            f"CURRENT FILE CONTENT:\n{target.read_text()}\n\n"
            f"FAILURE OUTPUT (stdout+stderr):\n{err}\n\n"
            "Fix the bug. Keep the public API and the shared on-disk shapes exactly as specified "
            "(they must match what university.py reads and writes). "
            "OUTPUT ONLY the complete corrected raw content of this one file — begin immediately "
            "with its first line. No markdown fences, no headers, no commentary.")
    print(f"— repair cycle: {plan['check']} —")
    content, reasoning, usage, dt = k3_stream(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], max_tokens)
    m = usage_report(usage, dt, f"repair {hall}")
    if not content.strip():
        raise RuntimeError("repair returned empty content")
    _save(str(target.relative_to(ROOT)), _strip_fences(content))
    print(f"  rewrote {plan['check']}")
    return m

def _log(hall, mode, metrics, saved):
    log = {"hall": hall, "mode": mode, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "files": saved, "calls": metrics,
           "total_cost_usd": round(sum(m["cost_usd"] for m in metrics), 4)}
    d = (ROOT / PLANS[hall]["check"]).parent; d.mkdir(parents=True, exist_ok=True)
    (d / "BUILD_LOG.json").write_text(json.dumps(log, indent=2))
    print(f"  total cost ${log['total_cost_usd']:.4f} → {d.relative_to(ROOT)}/BUILD_LOG.json")

def main():
    args = sys.argv[1:]
    if not args or args[0] not in {"probe", "oneshot", "plan", "check", "repair", "backfill", "freebuild", "dream"}:
        print(__doc__); sys.exit(1)
    if args[0] == "probe":
        probe()
    elif args[0] == "oneshot":
        oneshot(args[1], int(args[2]) if len(args) > 2 else None)
    elif args[0] == "plan":
        plan_build(args[1])
    elif args[0] == "check":
        check(args[1])
    elif args[0] == "repair":
        m = repair(args[1])
        if m: check(args[1])
    elif args[0] == "backfill":
        backfill(args[1])
        try:
            check(args[1])
        except RuntimeError:
            if repair(args[1]): check(args[1])
    elif args[0] == "freebuild":
        freebuild(args[1])
    elif args[0] == "dream":
        freebuild(args[1], mandate=DREAM_MANDATE)

if __name__ == "__main__":
    main()
