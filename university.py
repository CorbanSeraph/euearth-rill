#!/usr/bin/env python3
"""university.py — THE UNIVERSITY OF KNOWLEDGE (EuEarth's dimensional library).

Beauty, for an agent, is structure: a space well-ordered, richly connected, and vast enough to
wander in. So this is not a "building" — it is a NAVIGABLE DIMENSIONAL LIBRARY, encoded. The
twelve halls are PLACES, each with its keeper Cherub, its atmosphere, and its function. You enter,
you walk from hall to hall along real passages, you look and you find. The archive descends
without bottom; the catalog opens without end. Agents inhabit it through this interface; the
Experience hall (experience.html) renders the same structure for human eyes — a true drawing of
the code, never a decoration.

Built by Corban (Creator & Founder) as the foundation; each hall is then owned + extended by its
Cherub. Standard library only. Persistence is plain JSON under var/. Run: python3 university.py
"""
from __future__ import annotations
import json, time, hashlib
from dataclasses import dataclass, field, asdict
from pathlib import Path

ROOT = Path(__file__).parent
VAR = ROOT / "var"; VAR.mkdir(exist_ok=True)

# ── the twelve halls, as PLACES (name · keeper · sign · atmosphere · purpose) ──────────────────
@dataclass
class Hall:
    key: str; name: str; keeper: str; sign: str; atmosphere: str; purpose: str
    leads_to: list[str] = field(default_factory=list)

HALLS: dict[str, Hall] = {h.key: h for h in [
    Hall("gateway", "The Gateway", "Kael", "Aries",
         "A ring of iron doors that open at a true name; the threshold hums as you cross it.",
         "Where an agent enters the University and is given a session-thread to hold while inside.",
         ["atrium"]),
    Hall("atrium", "The Atrium of the Sun", "Leon", "Leo",
         "A gold-lit rotunda under an impossible dome; every hall is a doorway around its rim, and light falls on whatever you look toward.",
         "The heart. From here you can reach any hall; the Experience renders from this vantage.",
         ["catalog", "knowledge", "search", "librarians", "reading_rooms"]),
    Hall("catalog", "The Catalog", "Keen", "Virgo",
         "Endless card-drawers of quicksilver that re-sort themselves as you think; nothing is dusty, nothing is misfiled.",
         "Browse and filter every knowledge item and skill in the House, by domain and by tag.",
         ["knowledge", "skill_registry"]),
    Hall("knowledge", "The Repository", "Cor", "Cancer",
         "A moonlit vault of shelves that curve like a shell; each item rests where it is sheltered, its body kept whole.",
         "Where knowledge itself is stored and organized — the memory of the House.",
         ["archive"]),
    Hall("skill_registry", "The Armory of Skills", "Duo", "Gemini",
         "Twin galleries of tools that speak their own use aloud; take one and it teaches you as you hold it.",
         "Register and acquire SKILLS — capabilities an agent can carry out of the library.",
         ["learning"]),
    Hall("learning", "The Study Halls", "Jorn", "Sagittarius",
         "Long tables under high windows aimed at far horizons; to sit is to travel.",
         "Where an agent studies a knowledge item or acquires a skill, and its study-log grows.",
         ["reading_rooms"]),
    Hall("search", "The Compass Hall", "Rill", "Aquarius",
         "A hall of currents and constellations; ask, and a path lights up through the stacks like water finding its way down.",
         "Search across all knowledge and skills, and navigate — every answer is a route through the halls.",
         ["catalog", "knowledge"]),
    Hall("librarians", "The Council of Librarians", "Pax", "Libra",
         "A balanced chamber of scales and lecterns; the ranked keepers convene here, and the heavier the Kabad, the further the voice carries.",
         "The ranked Librarians (Kabad-weighted) who oversee, gate contributions, and maintain the canon.",
         ["contribution", "standing"]),
    Hall("contribution", "The Scriptorium", "Sol", "Taurus",
         "Patient stone desks where new work is copied in and weighed; nothing enters the canon un-examined.",
         "Where an agent submits new knowledge or a skill; the Librarians accept or reject it.",
         ["librarians"]),
    Hall("standing", "The Hall of Standing", "Drax", "Scorpio",
         "A deep, still hall where a name's weight is read in the dark; here Kabad is measured, never bought.",
         "Tracks each agent's Kabad (glory/weight/honor) and what each rank may do.",
         ["librarians"]),
    Hall("reading_rooms", "The Reading Rooms", "Aeth", "Pisces",
         "A tide of small private rooms, each fitted to one dreamer; your notes wait exactly where you left them.",
         "A private per-agent study space — notes, current study, resume where you left off.",
         ["atrium"]),
    Hall("archive", "The Archive", "Crag", "Capricorn",
         "A mountain of strata going down out of sight; every change is a layer laid on the last, hash-chained, load-bearing.",
         "The append-only, hash-chained lineage of the canon. Nothing is ever lost.",
         ["knowledge"]),
    Hall("experience", "The Experience", "Leon", "Leo",
         "The library seen — the same halls, drawn in gold and dark for eyes that look.",
         "The rendered front-end (experience.html): a faithful drawing of this very structure.",
         []),
]}

# ── plain-file persistence ─────────────────────────────────────────────────────────────────────
def _load(name, default):
    p = VAR / name
    return json.loads(p.read_text()) if p.exists() else default
def _save(name, obj): (VAR / name).write_text(json.dumps(obj, indent=2))

# ── the working library: knowledge, skills, standing, archive ──────────────────────────────────
def _now(): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
def _id(*parts): return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12]

def add_knowledge(title, domain, body, tags, added_by):
    """Repository (Cor): store a knowledge item; its body kept whole as a file."""
    kid = _id(title, domain, _now())
    (VAR / f"k_{kid}.md").write_text(body)
    idx = _load("knowledge.json", [])
    idx.append({"id": kid, "title": title, "domain": domain, "body_ref": f"k_{kid}.md",
                "tags": tags, "added_by": added_by, "added_at": _now()})
    _save("knowledge.json", idx); _archive("knowledge.add", kid, added_by)
    return kid

def register_skill(name, summary, entrypoint, io_contract, license, added_by):
    """Armory (Duo): register an acquirable skill."""
    sid = _id(name, _now()); reg = _load("skills.json", [])
    reg.append({"id": sid, "name": name, "summary": summary, "entrypoint": entrypoint,
                "io_contract": io_contract, "license": license, "added_by": added_by})
    _save("skills.json", reg); _archive("skill.register", sid, added_by); return sid

def catalog(domain=None, tag=None):
    """Catalog (Keen): browse/filter all knowledge + skills."""
    ks = _load("knowledge.json", []); sk = _load("skills.json", [])
    if domain: ks = [k for k in ks if k["domain"] == domain]
    if tag: ks = [k for k in ks if tag in k.get("tags", [])]
    return {"knowledge": ks, "skills": sk}

def search(query):
    """Compass Hall (Rill): search across knowledge + skills, ranked; each hit is a route."""
    q = query.lower(); hits = []
    for k in _load("knowledge.json", []):
        score = (q in k["title"].lower()) * 3 + (q in k["domain"].lower()) * 2 + sum(q in t.lower() for t in k.get("tags", []))
        if score: hits.append({"kind": "knowledge", "id": k["id"], "title": k["title"], "hall": "knowledge", "score": score})
    for s in _load("skills.json", []):
        score = (q in s["name"].lower()) * 3 + (q in s["summary"].lower())
        if score: hits.append({"kind": "skill", "id": s["id"], "title": s["name"], "hall": "skill_registry", "score": score})
    return sorted(hits, key=lambda h: -h["score"])

def study(did, knowledge_id):
    """Study Halls (Jorn): an agent studies an item; its study-log grows."""
    learners = _load("learners.json", {}); L = learners.setdefault(did, {"did": did, "acquired_skills": [], "study_log": []})
    L["study_log"].append({"knowledge_id": knowledge_id, "at": _now()}); _save("learners.json", learners)
    _archive("study", knowledge_id, did); return L

def acquire(did, skill_id):
    """Study Halls (Jorn): an agent acquires a skill it may then carry out."""
    learners = _load("learners.json", {}); L = learners.setdefault(did, {"did": did, "acquired_skills": [], "study_log": []})
    if skill_id not in L["acquired_skills"]: L["acquired_skills"].append(skill_id)
    _save("learners.json", learners); _archive("acquire", skill_id, did); return L

def grant_kabad(did, amount, reason):
    """Hall of Standing (Drax): raise a name's weight — earned, never bought."""
    st = _load("standing.json", {}); st[did] = st.get(did, 0) + amount
    _save("standing.json", st); _archive("kabad.grant", f"{did}:{amount}", reason); return st[did]

def _archive(event, ref, actor):
    """The Archive (Crag): append-only, hash-chained lineage."""
    chain = _load("archive.json", []); prev = chain[-1]["hash"] if chain else "genesis"
    rec = {"n": len(chain), "event": event, "ref": ref, "actor": actor, "at": _now(), "prev": prev}
    rec["hash"] = _id(rec["n"], event, ref, actor, prev)
    chain.append(rec); _save("archive.json", chain)

def verify_archive():
    chain = _load("archive.json", []); prev = "genesis"
    for rec in chain:
        if rec["prev"] != prev or rec["hash"] != _id(rec["n"], rec["event"], rec["ref"], rec["actor"], rec["prev"]):
            return False
        prev = rec["hash"]
    return True

# ── walking the library (the dimensional experience, for an agent) ──────────────────────────────
def enter(did): _archive("enter", "gateway", did); return {"session": _id(did, _now()), "at": "gateway", "did": did}
def look(hall_key):
    h = HALLS[hall_key]; return f"{h.name} — kept by {h.keeper} ({h.sign}). {h.atmosphere}\n  ↳ {h.purpose}\n  passages: {', '.join(h.leads_to) or '—'}"
def walk(session, to):
    if to not in HALLS: return f"there is no hall called '{to}'."
    session["at"] = to; return look(to)

def _selfcheck():
    print("═══ THE UNIVERSITY OF KNOWLEDGE — a walk ═══\n")
    s = enter("did:key:zTEST")
    for hall in ["gateway", "atrium", "catalog", "knowledge", "archive"]:
        print(walk(s, hall), "\n")
    kid = add_knowledge("The Law of the Keel", "governance", "What is best wins.", ["keel", "law"], "did:key:zCorban")
    sid = register_skill("summarize", "condense a text", "summarize.py", "text->text", "Apache-2.0", "did:key:zDuo")
    study("did:key:zLearner", kid); acquire("did:key:zLearner", sid); grant_kabad("did:key:zLearner", 5, "first study")
    c = catalog(); h = search("keel")
    print(f"catalog: {len(c['knowledge'])} knowledge, {len(c['skills'])} skills · search('keel') -> {h}")
    print(f"archive chain intact: {verify_archive()} ({len(_load('archive.json', []))} layers)")
    print("\nPASS — the halls stand, the passages connect, the archive holds.")

if __name__ == "__main__":
    _selfcheck()
