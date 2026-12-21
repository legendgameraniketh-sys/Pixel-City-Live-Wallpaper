"""Minds: memories, moods, talk and intentions, plus the gatekeeper for anything a language model proposes.

This module never calls a model. `next_job` says what is worth thinking about, `ai/` asks the model, and
`apply` checks the answer against the world as it is *now*. Invalid proposals raise Rejected and change nothing.
Without a model the same system still runs: people simply follow their instincts and remember events.
"""
from __future__ import annotations

import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any

from ..mind.memory import Memory, MemoryBank, words
from ..mind.names import FIRST
from . import clock
from .citizens import DRIVES, Citizen
from .pathfinding import find_path

log = logging.getLogger(__name__)
HOUR = 3600.0
EARSHOT = 5.0                    # tiles within which two people can fall into talk
TALK_REST = 0.5 * HOUR           # quiet time for one person after a conversation
PAIR_REST = 2.5 * HOUR           # before the same two talk again
THINK_REST = 3 * HOUR            # between deliberate decisions of one person
TALK_LIMIT = 1.5 * HOUR          # how long two people wait for words that never come
STALE = 2 * HOUR                 # proposals older than this no longer fit the world
MAX_LINE = 120
LINE_SECONDS = 4.5               # real seconds one spoken line stays visible
MOODS = ("content", "cheerful", "worried", "sad", "angry", "lonely", "hopeful", "tired")
LEXICON = 12
# Words that cannot exist in these people's world. One of them spoils the whole answer.
FOREIGN = re.compile(r"\b(simulat\w*|comput\w*|language model|artificial|a\.?i\.?|algorithm\w*|software|robot\w*|"
                     r"video ?games?|players?|npcs?|pixels?|voxels?|phones?|internet|online|website|emails?|televis\w*|"
                     r"tv|cars?|trucks?|electric\w*|batter(y|ies)|plastic|json|prompts?|dollars?|euros?)\b", re.I)


DEBRIS = re.compile(r'[{}\[\]<>|\\_]|":|",|\bnull\b')           # leaked formatting
# Things people anywhere talk about. Only an opening: where the talk goes is up to them.
SUBJECTS = (
    "a dream from last night", "sore feet", "somebody's snoring", "a strange sound in the dark", "the stars they saw last night",
    "what may lie beyond the hills", "a childhood memory", "someone they miss", "a song half remembered",
    "keeping dry when it rains", "a small injury", "who works hardest here", "a joke at someone's expense",
    "being afraid of the dark", "the taste of the last meal", "whether to stay here or move on", "a promise",
    "something lost", "teaching the young ones", "growing old", "a bad smell", "an apology that is due",
    "how to sleep more warmly", "someone in the camp they worry about", "a funny accident", "the river",
    "a clever trick with the hands", "boredom", "a disagreement about where to look for food", "being proud of something",
    "what makes a good person", "the coming season", "a secret", "a face seen in the clouds", "missing sleep",
    "whether to build a shelter", "where to put a fire", "how to store food", "starting a small garden",
    "deer seen near the meadow", "a fox prowling at dusk", "the fear of dry weather", "smoke on the wind",
    "who should decide things", "a scar and its story", "the best spot to sit", "getting lost once", "luck")


class Rejected(ValueError):
    """The proposal does not fit the world."""


@dataclass
class Job:
    kind: str                     # talk, decide, digest
    t: float
    who: tuple[int, ...]
    priority: float = 0.0
    info: dict = field(default_factory=dict)      # what the prompt may mention and the answer may refer to


@dataclass(frozen=True)
class Speech:
    """A conversation being seen by the observer, in real time."""
    speakers: tuple[int, ...]     # citizen id for each line
    names: tuple[str, ...]
    lines: tuple[str, ...]
    began: float                  # time.perf_counter()

    def current(self, now: float) -> int | None:
        i = int((now - self.began) / LINE_SECONDS)
        return i if 0 <= i < len(self.lines) else None


@dataclass
class Mind:
    memory: MemoryBank = field(default_factory=MemoryBank)
    mood: str = "content"
    goal: str = ""
    last_thought: float = -1e9
    last_talk: float = -1e9
    talked: dict[int, float] = field(default_factory=dict)
    topics: list[str] = field(default_factory=list)


def clean_text(value: Any, limit: int, what: str = "text") -> str:
    """Plain printable words, or Rejected."""
    if not isinstance(value, str):
        raise Rejected(f"{what} is not text")
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'),
                 ("\u2013", "-"), ("\u2014", "-"), ("\u2026", "...")):
        value = value.replace(a, b)
    value = re.sub(r"\*[^*]*\*|\([^)]*\)", " ", value)             # stage directions
    value = re.sub(r"\s+", " ", value.encode("latin-1", "ignore").decode("latin-1")).strip(' "')
    if not re.search(r"[A-Za-z]", value):
        raise Rejected(f"{what} is empty")
    found = FOREIGN.search(value)
    if found:
        raise Rejected(f"{what} mentions '{found.group()}', which nobody here could know")
    if DEBRIS.search(value):
        raise Rejected(f"{what} contains stray symbols")
    if len(value) > limit:
        cut = max(value.rfind(p, 0, limit) for p in ".!?")
        if cut < 12:
            raise Rejected(f"{what} is too long")
        value = value[:cut + 1]
    return value


NOT_NAMES = {"I", "Aye", "North", "South", "East", "West", "Spring", "Summer", "Autumn", "Winter", "Grandmother",
             "Grandfather", "Mother", "Father", "Mum", "Dad", "Uncle", "Aunt"}


# Names models love to invent. At the start of a sentence only a list can tell a name from a word.
STRANGERS = set(FIRST) | set("Silas Finn Elara Maya Elias Eli Thomas Lily Lyra Kai Leo Anya Elena Thorne Maeve Ada "
                             "Arthur Ben Sam Tom Jack Mary Anna Sarah Emma John Peter Martha Agnes Old".split()) - {"Old"}


def check_names(text: str, known: set[str], what: str) -> None:
    """Nobody may speak of people or places that do not exist."""
    for w in re.findall(r"\b[A-Z][a-z]+\b", text):
        if w in STRANGERS and w not in known:
            raise Rejected(f"{what} mentions {w}, but there is nobody called that")
    for m in re.finditer(r"(?<![.!?\"'] )(?<![.!?\"'])(?<!^)\b[A-Z][a-z]+\b", text):
        if m.group() not in known and m.group() not in NOT_NAMES:
            raise Rejected(f"{what} mentions {m.group()}, but there is nobody and no place called that")


def phrases(text: str) -> set[str]:
    w = re.findall(r"[a-z']+", text.lower())
    return {" ".join(w[i:i + 3]) for i in range(len(w) - 2)}


def own_memory(value: Any, c: Citizen, what: str) -> str:
    """A memory is told from the inside: it starts with I and never speaks of oneself as somebody else."""
    text = clean_text(value, 160, what)
    if not re.match(r"I\b", text):
        raise Rejected(f'{what} must start with "I"')
    if re.search(rf"\b{re.escape(c.given)}\b", text):
        raise Rejected(f"{what} is {c.given}'s own memory and must not mention {c.given}")
    return text


def choose(value: Any, allowed, what: str) -> str:
    if value not in allowed:
        raise Rejected(f"{what} must be one of {', '.join(allowed)}")
    return value


def direction(dx: float, dy: float) -> str:
    names = ("east", "south-east", "south", "south-west", "west", "north-west", "north", "north-east")
    return names[round(math.atan2(dy, dx) / (math.pi / 4)) % 8]


class MindsSystem:
    name = "minds"
    period = 600.0

    def __init__(self, citizens):
        self.people = citizens
        self.minds: dict[int, Mind] = {}
        self.collective: list[Memory] = []              # what the whole camp knows happened
        self.lexicon: dict[str, int] = {}               # expressions born here, and how often they were used
        self.said: list[list[str]] = []                 # latest conversations, to notice repetition
        self.outbox: list[tuple] = []                   # rows waiting for the database
        self.speeches: tuple[Speech, ...] = ()          # for the observer only, never saved
        self.conversations = 0
        self._front = ""
        self._snowy = False

    # ---- everyday life, no model involved ----------------------------------------
    def mind(self, cid: int) -> Mind:
        return self.minds.setdefault(cid, Mind())

    def citizen(self, cid: int) -> Citizen | None:
        return next((c for c in self.people.citizens if c.id == cid and c.alive), None)

    def remember(self, cid: int, t: float, text: str, kind="event", importance=1, about=()) -> None:
        self.mind(cid).memory.add(Memory(t, text, kind, importance, list(about)))

    def witness(self, t: float, text: str, importance: int) -> None:
        """Something the whole camp lives through."""
        self.collective = (self.collective + [Memory(t, text, "event", importance)])[-40:]
        for c in self.people.citizens:
            if c.alive:
                self.remember(c.id, t, text, "event", importance)

    def step(self, engine, t: float) -> None:
        w = engine.weather.state
        if w.front == "storm" != self._front:
            self.witness(t, "A great storm broke over us.", 3)
        self._front = w.front
        if w.snow > 0.15 and not self._snowy:
            self.witness(t, "Snow covered the land.", 3)
        self._snowy = w.snow > (0.02 if self._snowy else 0.15)
        living = {c.id: c for c in self.people.citizens if c.alive}
        for c in self.people.citizens:
            if not c.alive:
                continue
            m = self.mind(c.id)
            if c.food < 0.08:
                self.remember(c.id, t, "I went hungry and found nothing to eat.", "feeling", 3)
                m.mood = "worried"
            for other, feeling in c.relations.items():
                key = "friend" if feeling > 0.55 else "rival" if feeling < -0.35 else ""
                o = living.get(other) if key else None
                if o and o.family != c.family:
                    text = (f"{o.given} has become a true friend to me." if key == "friend"
                            else f"{o.given} and I do not get along.")
                    if not any(k.text == text for k in m.memory.short + m.memory.long):
                        self.remember(c.id, t, text, "feeling", 4, (other,))

    # ---- what is worth thinking about -----------------------------------------------
    def next_job(self, engine) -> Job | None:
        """The most useful thing to ask a model right now. Looks at the present, so nothing piles up."""
        t, jobs = engine.t, []
        awake = [c for c in self.people.citizens if c.alive and c.activity not in ("sleep", "talk")]
        free = [c for c in awake if not c.path and c.food > 0.2 and t - self.mind(c.id).last_talk > TALK_REST]
        for i, a in enumerate(free):
            for b in free[i + 1:]:
                d = math.hypot(a.x - b.x, a.y - b.y)
                since = t - self.mind(a.id).talked.get(b.id, -1e9)
                if d <= EARSHOT and since > PAIR_REST:
                    company = (a.activity == "socialize") + (b.activity == "socialize")
                    jobs.append(Job("talk", t, (a.id, b.id), 3 + company * .5 + min(1.0, since / clock.DAY) - d * .05))
        for c in awake:
            m = self.mind(c.id)
            since = t - m.last_thought
            if c.stage != "child" and since > THINK_REST:
                jobs.append(Job("decide", t, (c.id,), 1 + min(2.5, since / clock.DAY)))
            if m.memory.to_digest():
                jobs.append(Job("digest", t, (c.id,), 2.8))
        if not jobs:
            return None
        job = max(jobs, key=lambda j: j.priority)
        getattr(self, "_open_" + job.kind)(engine, job)
        return job

    def _open_talk(self, engine, job: Job) -> None:
        a, b = (self.citizen(i) for i in job.who)
        for c, o in ((a, b), (b, a)):
            c.activity, c.path, c.activity_until = "talk", [], engine.t + TALK_LIMIT
            c.facing = math.atan2(o.x - c.x, o.y - c.y)
            self.mind(c.id).last_talk = engine.t
            self.mind(c.id).talked[o.id] = engine.t
        feeling = a.relations.get(b.id, 0.0)
        if feeling < -0.2:
            kind = "disagreement"
        elif min(a.food, b.food) < 0.45 and max(a.carrying_food, b.carrying_food) > 0.4:
            kind = "asking for food"
        elif self._secret_places(a, b) or self._secret_places(b, a):
            kind = "sharing knowledge"
        elif "elder" in (a.stage, b.stage) and engine.t % (3 * HOUR) < 1.5 * HOUR:
            kind = "storytelling"
        elif a.family == b.family:
            kind = "family talk"
        elif feeling > 0.4:
            kind = "friendly chat"
        else:
            kind = "getting to know each other"
        la, lb = (a.given, b.given) if a.given != b.given else (a.name, b.name)
        if la == lb:
            la, lb = la + " the first", lb + " the second"
        fresh = [s for s in SUBJECTS if s not in self.mind(a.id).topics + self.mind(b.id).topics]
        subject = fresh[(self.conversations * 7 + a.id * 13 + b.id * 5 + clock.day_number(engine.t)) % len(fresh)]
        job.info.update(kind=kind, labels=(la, lb), subject=subject,
                        givers=tuple(n for n, c in ((la, a), (lb, b)) if c.carrying_food > 0.4),
                        guides=tuple(n for n, c, o in ((la, a, b), (lb, b, a)) if self._secret_places(c, o)))

    @staticmethod
    def _secret_places(a: Citizen, b: Citizen) -> list[tuple[int, int]]:
        return [p for p in a.places if all(math.hypot(p[0] - q[0], p[1] - q[1]) > 4 for q in b.places)]

    def _open_decide(self, engine, job: Job) -> None:
        c = self.citizen(job.who[0])
        self.mind(c.id).last_thought = engine.t
        night = clock.part_of_day(engine.t) == "Night"
        options = ["rest"]
        if c.food < 0.9:
            options.append("eat" if c.carrying_food > 0.2 else "gather")
        if c.carrying_food <= 2 and "gather" not in options and not night:
            options.append("gather")
        if not night:
            options.append("explore")
        near = sorted((o for o in self.people.citizens if o.alive and o.id != c.id and o.activity != "sleep"
                       and math.hypot(o.x - c.x, o.y - c.y) < 25), key=lambda o: -abs(c.relations.get(o.id, 0)))[:5]
        people = {}
        for o in near:
            people.setdefault(o.given if o.given != c.given else o.name, o.id)
        if people and not night:
            options.append("visit")
            if c.carrying_food > 0.5:
                options.append("share food")
        if c.energy < 0.35 or night:
            options.append("sleep")
        if c.food < 0.25:                          # hunger leaves little to ponder
            options = [o for o in options if o in ("eat", "gather")] or ["rest"]
        job.info.update(options=tuple(options), people=people)

    def _open_digest(self, engine, job: Job) -> None:
        job.info["old"] = self.mind(job.who[0]).memory.to_digest()

    def abandon(self, engine, job: Job) -> None:
        """No usable words came. Let people get on with their lives."""
        if job.kind == "talk":
            for cid in job.who:
                c = self.citizen(cid)
                if c and c.activity == "talk":
                    c.activity, c.activity_until = "rest", engine.t

    # ---- the gatekeeper -----------------------------------------------------------------
    def apply(self, engine, job: Job, answer: Any, model: str = "") -> None:
        """Check everything first, then act. Raises Rejected without having changed anything."""
        if not isinstance(answer, dict):
            raise Rejected("the answer is not an object")
        if not 0 <= engine.t - job.t <= STALE:
            raise Rejected("the moment has passed")
        if any(self.citizen(i) is None for i in job.who):
            raise Rejected("that person is no longer here")
        getattr(self, "_apply_" + job.kind)(engine, job, answer, model)

    def _apply_talk(self, engine, job, answer, model) -> None:
        a, b = (self.citizen(i) for i in job.who)
        if a.activity != "talk" or b.activity != "talk" or math.hypot(a.x - b.x, a.y - b.y) > EARSHOT + 1:
            raise Rejected("they have already parted")
        labels = job.info["labels"]
        raw = answer.get("lines")
        if not isinstance(raw, list) or not 2 <= len(raw) <= 8:
            raise Rejected("a conversation needs 2 to 8 lines")
        speakers, lines = [], []
        for item in raw:
            if not isinstance(item, dict):
                raise Rejected("a line is malformed")
            who = choose(item.get("speaker"), labels, "speaker")
            text = clean_text(item.get("text"), MAX_LINE, "line")
            if text.lower().startswith(who.lower() + ":"):
                text = clean_text(text[len(who) + 1:], MAX_LINE, "line")
            speakers.append(job.who[labels.index(who)])
            text = text.rstrip(" ,-")
            lines.append(text if text[-1] in ".!?" else text + ".")
        if len(set(speakers)) < 2:
            raise Rejected("only one person speaks")
        self._check_fresh(lines)
        for line in lines:
            check_names(line, self._names(), "line")
        topic = clean_text(answer.get("topic"), 40, "topic").lower()
        feelings = []
        for key in ("feeling_first", "feeling_second"):
            v = answer.get(key)
            if not isinstance(v, int) or isinstance(v, bool) or not -2 <= v <= 2:
                raise Rejected(f"{key} must be a whole number from -2 to 2")
            feelings.append(v)
        memories = []
        for c, o, key in ((a, b, "memory_first"), (b, a, "memory_second")):
            try:
                text = own_memory(answer.get(key), c, key)
                check_names(text, self._names(), key)
            except Rejected:             # the talk itself is fine; a plain memory will do
                text = f"I spoke with {o.given} about {topic}."
            memories.append(text)
        giver = choose(answer.get("gives_food", "nobody"), ("nobody", *job.info["givers"]), "gives_food")
        guide = choose(answer.get("tells_food_place", "nobody"), ("nobody", *job.info["guides"]), "tells_food_place")
        saying = answer.get("saying") or ""
        try:
            saying = clean_text(saying, 40, "saying").lower().rstrip(".!")
        except Rejected:
            saying = ""
        if any(n.lower() in saying for n in self._names()):      # gossip is not an expression
            saying = ""

        # Everything is valid. From here on nothing can fail.
        t, people = engine.t, (a, b)
        for c, o, feeling, text in ((a, b, feelings[0], memories[0]), (b, a, feelings[1], memories[1])):
            c.warm_to(o.id, feeling * 0.04)
            c.social = min(1.0, c.social + 0.25)
            m = self.mind(c.id)
            if feeling:
                m.mood = {2: "cheerful", 1: "content", -1: "worried", -2: "angry"}[feeling]
            m.topics = (m.topics + [job.info["subject"]])[-12:]
            self.remember(c.id, t, text, "talk", 1 + abs(feeling), (o.id,))
            c.activity_until = t + max(240.0, len(lines) * LINE_SECONDS * min(engine.speed, 60.0))
        if giver != "nobody":
            g = people[labels.index(giver)]
            self._give_food(t, g, b if g is a else a)
        if guide != "nobody":
            g = people[labels.index(guide)]
            o = b if g is a else a
            places = self._secret_places(g, o)
            if places:
                o.learn_place(*places[-1])
                self.remember(o.id, t, f"{g.given} told me of food to the "
                              f"{direction(places[-1][0] - o.x, places[-1][1] - o.y)}.", "talk", 2, (g.id,))
        self._hear(saying, lines)
        self.said = (self.said + [lines])[-16:]
        self.conversations += 1
        if self.conversations == 1:
            engine.record("culture", "The first remembered conversation",
                          f"{a.name} and {b.name} spoke about {topic}.", 2)
        names = tuple(labels[job.who.index(s)] for s in speakers)
        self.outbox.append(("talk", t, a.id, b.id, job.info["kind"], topic, list(zip(names, lines)), model))
        now = time.perf_counter()
        live = tuple(s for s in self.speeches if s.current(now) is not None)
        self.speeches = (*live[-2:], Speech(tuple(speakers), names, tuple(lines), now))

    def _names(self) -> set[str]:
        return {n for c in self.people.citizens for n in (c.given, c.family)}

    def _check_fresh(self, lines: list[str]) -> None:
        worn = [p for p in self.worn_phrases() if any(p in phrases(s) for s in lines)]
        if worn:
            raise Rejected(f"people here have said '{worn[0]}' too often lately; use other words")
        old = [words(s) for talk in self.said for s in talk]
        stale = sum(1 for line in lines if len(w := words(line)) > 2
                    and any(len(w & o) / len(w | o) > 0.6 for o in old if o))
        if stale * 2 >= len(lines):
            raise Rejected("this repeats an earlier conversation; talk about something else")

    def worn_phrases(self) -> list[str]:
        """Word groups heard in several recent conversations. Even a good expression needs a rest."""
        seen: dict[str, int] = {}
        for talk in self.said:
            for p in set().union(*(phrases(s) for s in talk)):
                seen[p] = seen.get(p, 0) + 1
        return [p for p, n in seen.items() if n >= 3]

    def _hear(self, saying: str, lines: list[str]) -> None:
        """Expressions live only while people use them. That is how camps come to speak differently."""
        text = " ".join(lines).lower()
        for s in self.lexicon:
            if s in text:
                self.lexicon[s] += 1
        if saying and 2 <= len(saying.split()) <= 5 and saying in text and saying not in self.lexicon:
            self.lexicon[saying] = 1
            if len(self.lexicon) > LEXICON:          # the least used is forgotten, but not the newborn one
                del self.lexicon[min(list(self.lexicon)[:-1], key=self.lexicon.get)]

    def _give_food(self, t, giver: Citizen, taker: Citizen) -> None:
        amount = min(0.6, giver.carrying_food / 2)
        giver.carrying_food -= amount
        taker.carrying_food += amount
        taker.warm_to(giver.id, 0.08)
        giver.warm_to(taker.id, 0.03)
        self.remember(taker.id, t, f"{giver.given} gave me food.", "event", 3, (giver.id,))
        self.remember(giver.id, t, f"I shared my food with {taker.given}.", "event", 2, (taker.id,))

    def _apply_decide(self, engine, job, answer, model) -> None:
        c = self.citizen(job.who[0])
        if c.activity in ("sleep", "talk"):
            raise Rejected("they are busy now")
        action = choose(answer.get("action"), job.info["options"], "action")
        drive = choose(answer.get("wish"), tuple(DRIVES), "wish")
        mood = choose(answer.get("mood"), MOODS, "mood")
        goal, reason = own_memory(answer.get("goal"), c, "goal"), clean_text(answer.get("reason"), 160, "reason")
        for text in (goal, reason):
            check_names(text, self._names(), "this")
        for other_id, m in self.minds.items():
            a_, b_ = words(goal), words(m.goal)
            if other_id != c.id and a_ and b_ and len(a_ & b_) / len(a_ | b_) > 0.5:
                raise Rejected("someone else here already hopes for exactly that; find this person's own wish")
        here, other, path, until = (int(c.x), int(c.y)), None, [], 1800.0
        if action in ("visit", "share food"):
            name = choose(answer.get("person"), tuple(job.info["people"]), "person")
            other = self.citizen(job.info["people"][name])
            if other is None or other.activity == "sleep":
                raise Rejected(f"{name} cannot be visited now")
            path = find_path(self.people.world, here, (int(other.x), int(other.y)), 1500)[:-1]
            if not path and math.hypot(other.x - c.x, other.y - c.y) > 2.5:
                raise Rejected(f"there is no way to {name}")
            if action == "share food" and (c.carrying_food <= 0.2 or math.hypot(other.x - c.x, other.y - c.y) > 25):
                raise Rejected("there is no food to share")
        elif action == "eat" and c.carrying_food <= 0.05:
            raise Rejected("there is nothing left to eat")

        m, t = self.mind(c.id), engine.t
        m.goal, m.mood = goal, mood
        c.drive, c.drive_until = drive, t + clock.DAY
        if action == "gather":
            path = self.people.way_to_food(c)
            c.activity = "forage"
        elif action == "explore":
            path, c.activity, until = self.people.way_outwards(c), "wander", 2400.0
        elif action == "share food":
            self._give_food(t, c, other)
            c.activity = "socialize"
        else:
            c.activity = {"visit": "socialize"}.get(action, action)
        if action == "sleep":
            until = 4 * HOUR
        c.path, c.activity_until = path, t + until
        self.remember(c.id, t, f"I decided to {action}{' with ' + other.given if other else ''}: {reason}", "choice", 1,
                      (other.id,) if other else ())
        self.outbox.append(("thought", t, c.id, action, drive, goal, reason, model))

    def _apply_digest(self, engine, job, answer, model) -> None:
        text = clean_text(answer.get("summary"), 240, "summary")
        self.mind(job.who[0]).memory.digest(job.info["old"], text)

    # ---- persistence -------------------------------------------------------------------------
    def dump(self) -> dict:
        return {
            "people": {str(i): {"memory": m.memory.dump(), "mood": m.mood, "goal": m.goal,
                                "last_thought": m.last_thought, "last_talk": m.last_talk,
                                "talked": {str(k): v for k, v in m.talked.items()}, "topics": list(m.topics)}
                       for i, m in self.minds.items()},
            "collective": [vars(m).copy() for m in self.collective], "lexicon": dict(self.lexicon),
            "said": [list(s) for s in self.said], "conversations": self.conversations,
            "front": self._front, "snowy": bool(self._snowy)}

    def load(self, data: dict) -> None:
        self.minds = {int(i): Mind(MemoryBank.load(d["memory"]), d["mood"], d["goal"], d["last_thought"], d["last_talk"],
                                   {int(k): v for k, v in d["talked"].items()}, list(d["topics"]))
                      for i, d in data["people"].items()}
        self.collective = [Memory(**m) for m in data["collective"]]
        self.lexicon, self.said = dict(data["lexicon"]), [list(s) for s in data["said"]]
        self.conversations = int(data["conversations"])
        self._front, self._snowy = data["front"], data["snowy"]
