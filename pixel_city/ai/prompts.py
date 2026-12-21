"""Turns a Job into words for the model, and describes the JSON it must answer with.

The people never learn what they are: prompts speak only about their world (see docs/TEAM_PLAN.md, rule 3).
"""
from __future__ import annotations

from ..mind.personality import describe
from ..sim import clock
from ..sim.citizens import DRIVES, Citizen
from ..sim.minds import MOODS, Job, MindsSystem, direction

LIFE = ("They live in small settlements in wild country, where they gather wood, stone, clay, berries, mushrooms, "
        "acorns and fish. They build campfires, shelters, huts, storehouses, wells and small farm plots together, "
        "barter goods they have gathered, take on everyday roles such as foraging, farming or building, and follow "
        "shared customs, norms and respected elders or leaders. Wild deer, sheep and foxes roam the land, plants "
        "regrow with the seasons, and sometimes droughts, cold snaps, harsh storms or wildfires trouble them. "
        "They have no metal, coins, writing or machines. They know only their own lives and what others have told them.")
TALK = ("You write what people really say to each other. " + LIFE + " Write warm, natural speech in full sentences, as "
        "between real people who know each other: they answer what the other just said, ask back, tease, complain, confide, "
        "change their mind or disagree. Character decides how someone talks: a bold person is direct, a reserved one holds "
        "back, a restless one jumps about. No narration, no stage directions, no mottos. They speak only of people named here.")
THINK = ("You are the inner voice of one person. " + LIFE + " Choose what they do next, as this person would, from "
         "their needs, character, memories and the people around them. Be concrete and brief.")
DIGEST = "You help one person look back on their life. " + LIFE


# What tends to occupy someone of this character. (trait, high side or low side)
CONCERNS = {
    ("warmth", 1): ("caring for someone who struggles", "bringing two people closer", "making someone laugh"),
    ("warmth", 0): ("being left in peace", "not depending on anyone", "keeping a distance from someone"),
    ("boldness", 1): ("proving themselves", "going where nobody here has gone", "saying out loud what others avoid"),
    ("boldness", 0): ("staying safe", "a worry they cannot shake", "finding someone to rely on"),
    ("diligence", 1): ("having food put by for bad days", "doing a job properly", "being useful to the others"),
    ("diligence", 0): ("an easy day", "getting out of hard work", "a comfortable place to lie down"),
    ("curiosity", 1): ("seeing new country", "learning a skill from somebody", "a question that nags them"),
    ("curiosity", 0): ("keeping things as they are", "their favourite spot", "a habit they enjoy"),
    ("calm", 1): ("settling a quarrel", "enjoying a quiet hour", "patience with somebody"),
    ("calm", 0): ("getting away for a while", "an old grudge", "something they regret saying")}


def concern(c: Citizen, t: float) -> str:
    """From the two traits that mark this person most; changes from one occasion to the next."""
    marked = sorted(c.traits, key=lambda k: -abs(c.traits[k] - 0.5))[:2]
    n = int(t // 7200) + c.id * 5
    k = marked[n % len(marked)]
    return CONCERNS[k, int(c.traits[k] >= 0.5)][n // 2 % 3]


def _level(v: float, words: tuple[str, str, str]) -> str:
    return words[0] if v < 0.3 else words[1] if v < 0.65 else words[2]


def feeling_word(v: float) -> str:
    return ("strongly dislikes" if v < -.5 else "dislikes" if v < -.15 else "hardly knows" if v < .15
            else "likes" if v < .45 else "is close to")


def person(minds: MindsSystem, c: Citizen) -> str:
    m = minds.mind(c.id)
    years = int(c.age_days / clock.DAYS_PER_YEAR)
    food = "carries some food" if c.carrying_food > 0.4 else "carries no food"
    out = (f"{c.given}, {years}, {', '.join(describe(c.traits))}. Feels {m.mood}; "
           f"{_level(c.food, ('very hungry', 'a little hungry', 'well fed'))}, "
           f"{_level(c.energy, ('exhausted', 'a bit tired', 'rested'))}, {food}.")
    return out + (f" Hopes: {m.goal}" if m.goal else "")


def scene(engine) -> str:
    w, t = engine.weather.state, engine.t
    feel = "freezing" if w.temperature < 1 else "cold" if w.temperature < 9 else "mild" if w.temperature < 20 else "warm"
    return f"{clock.season(t)}, {clock.part_of_day(t).lower()}, {w.description.lower()}, {feel}."


def ago(now: float, t: float) -> str:
    days = (now - t) / clock.DAY
    return "just now" if days < .05 else "today" if days < .7 else "yesterday" if days < 1.7 else f"{days:.0f} days ago"


def memories(minds: MindsSystem, c: Citizen, now: float, about=(), topic="", k=4) -> str:
    found = minds.mind(c.id).memory.recall(now, about, topic, k)
    return "\n".join(f"- {m.text} ({ago(now, m.t)})" for m in found) or "- nothing in particular"


def _object(**properties) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties)}


def _enum(*values) -> dict:
    return {"type": "string", "enum": list(values)}


def _text(limit: int, start: str = "[A-Z]", least: int = 1) -> dict:
    """Plain characters only. Without this the model sometimes closes a line with a curly quote and never stops."""
    return {"type": "string", "pattern": f"^{start}[A-Za-z0-9 ,.!?'-]{{{least},{limit}}}$"}


MINE = _text(140, "I ", 8)          # told from the inside


def build(engine, job: Job) -> tuple[str, str, dict]:
    """(system, user, schema) for this job."""
    return {"talk": _talk, "decide": _decide, "digest": _digest}[job.kind](engine, engine.minds, job)


def _talk(engine, minds, job):
    a, b = (minds.citizen(i) for i in job.who)
    la, lb = job.info["labels"]
    kin = "They are family." if a.family == b.family else "They are not related."
    worn_out = minds.worn_phrases()
    # Local expressions surface now and then; offering them every time would turn them into a tic.
    sayings = [s for s in minds.lexicon if minds.lexicon[s] > 1 and not any(p in s for p in worn_out)]
    sayings = sayings[minds.conversations % len(sayings):][:1] if sayings and minds.conversations % 4 == 0 else []
    parts = [
        scene(engine), f"First person: {la}. {person(minds, a)}", f"Second person: {lb}. {person(minds, b)}",
        f"{kin} {la} {feeling_word(a.relations.get(b.id, 0))} {lb}; "
        f"{lb} {feeling_word(b.relations.get(a.id, 0))} {la}.",
        f"{la} remembers:\n{memories(minds, a, engine.t, (b.id,))}",
        f"{lb} remembers:\n{memories(minds, b, engine.t, (a.id,))}",
        f"Occasion: {job.info['kind']}. What is on their mind: {job.info['subject']}."]
    for label, me, other in ((la, a, b), (lb, b, a)):
        if label in job.info["guides"]:
            p = minds._secret_places(me, other)[-1]
            parts.append(f"{label} knows a spot with food to the {direction(p[0] - me.x, p[1] - me.y)} "
                         "and may or may not tell.")
    if worn_out:
        parts.append("Do not use these worn-out words: " + "; ".join(worn_out[:8]) + ".")
    if sayings:
        parts.append("Expressions people here sometimes use: " + ", ".join(f'"{s}"' for s in sayings) + ".")
    parts.append(
        "Write what they say now, then note the outcome.\n"
        "lines: 4 to 6, each one or two sentences, under 110 characters.\n"
        "topic: 1 to 3 words.\n"
        "feeling_first, feeling_second: how this changed each one's feeling for the other, -2 to 2, usually 0 or 1.\n"
        f"memory_first: what stays with {la} afterwards, not spoken aloud, like \"I learned that {lb} ...\".\n"
        f"memory_second: what stays with {lb} afterwards, not spoken aloud, like \"I noticed that {la} ...\".\n"
        "gives_food, tells_food_place: a name only if it really happens in the lines, otherwise nobody.\n"
        "saying: a striking expression of 2 to 5 words taken from the lines, or empty.")
    feeling = {"type": "integer", "minimum": -2, "maximum": 2}
    return TALK, "\n".join(parts), _object(
        lines={"type": "array", "minItems": 3, "maxItems": 6, "items": _object(speaker=_enum(la, lb), text=_text(112))},
        topic=_text(30, "[a-z]"), feeling_first=feeling, feeling_second=feeling, memory_first=MINE, memory_second=MINE,
        gives_food=_enum("nobody", *job.info["givers"]), tells_food_place=_enum("nobody", *job.info["guides"]),
        saying=_text(36, "[a-z]?", 0))


def _decide(engine, minds, job):
    c = minds.citizen(job.who[0])
    people = job.info["people"]
    around = "; ".join(f"{n} ({c.given} {feeling_word(c.relations.get(i, 0))} them)" for n, i in people.items())
    parts = [scene(engine), person(minds, c), f"Lately occupied with: {concern(c, engine.t)}.", f"Company: {_level(c.social, ('lonely', 'could use company', 'enough'))}.",
             f"Nearby: {around or 'nobody'}.", f"Memories:\n{memories(minds, c, engine.t, tuple(people.values()), k=5)}",
             "Possible actions: " + ", ".join(job.info["options"]) + ".",
             "Give: action; person (who it concerns, or nobody); wish (befriend people, explore, gather food, rest, help others or learn); mood; "
             "goal (one short sentence starting with \"I\": a plain, concrete hope that follows from "
             "what occupies them; not about understanding, observing, patterns or stillness); reason (one short "
             "sentence starting with \"I\": why this action now)."]
    return THINK, "\n".join(parts), _object(
        action=_enum(*job.info["options"]), person=_enum("nobody", *people), wish=_enum(*DRIVES),
        mood=_enum(*MOODS), goal=MINE, reason=MINE)


def _digest(engine, minds, job):
    c = minds.citizen(job.who[0])
    old = "\n".join(f"- {m.text}" for m in job.info["old"])
    return DIGEST, (f"{person(minds, c)}\nOlder memories:\n{old}\nSum these up as {c.given} would remember them years "
                    "later: one or two short sentences starting with \"I\", under 200 characters. Keep names. "
                    "Add nothing new."), _object(summary=_text(220, "I ", 8))
