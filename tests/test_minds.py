import copy
import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pixel_city.ai import prompts
from pixel_city.ai.ollama import BadAnswer, Ollama, OllamaError
from pixel_city.ai.thinker import Thinker
from pixel_city.mind.memory import DIGEST_AT, LONG, SHORT, Memory, MemoryBank
from pixel_city.persistence.store import MIGRATIONS, Store
from pixel_city.session import Session
from pixel_city.sim.engine import Engine
from pixel_city.sim.minds import FOREIGN, Job, Rejected, clean_text
from pixel_city.world.generator import generate


# ---- a stand-in for Ollama ---------------------------------------------------------
class FakeOllama:
    """Real HTTP on a free local port; `reply` decides what the "model" says."""

    def __init__(self):
        self.reply, self.asked, self.delay = lambda body: {}, [], 0.0
        self.tags = [{"name": "nomic-embed-text:latest", "capabilities": ["embedding"]},
                     {"name": "other:1b"}, {"name": "gemma3:4b", "capabilities": ["completion"]}]
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass

            def send(self, code, data):
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self): self.send(200, {"models": outer.tags})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.asked.append(body)
                time.sleep(outer.delay)
                out = outer.reply(body)
                if isinstance(out, tuple):
                    return self.send(out[0], {"error": out[1]})
                self.send(200, {"message": {"content": out if isinstance(out, str) else json.dumps(out)}})

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def fake():
    f = FakeOllama()
    yield f
    f.server.shutdown()
    f.server.server_close()


@pytest.fixture(scope="module")
def land():
    return generate(96, 12)


@pytest.fixture
def engine(land):
    e = Engine(copy.deepcopy(land), 9 * 3600)
    e.citizens.ensure_spawned(e)
    return e


def talk_job(e):
    """Two well-fed people side by side, deep in the same world state every time."""
    a, b = e.citizens.citizens[:2]
    for c in e.citizens.citizens:
        c.activity, c.path = ("rest", []) if c in (a, b) else ("sleep", [])
    b.x, b.y, a.carrying_food, b.carrying_food, a.food, b.food = a.x, a.y, 1.0, 0.0, 0.9, 0.9
    job = e.minds.next_job(e)
    assert job.kind == "talk" and set(job.who) == {a.id, b.id}
    return job, a, b


def talk(job, **changes):
    la, lb = job.info["labels"]
    return {"lines": [{"speaker": la, "text": "My feet still hurt from that long walk."},
                      {"speaker": lb, "text": "Then sit down for once, you stubborn thing."},
                      {"speaker": la, "text": "Fine, but only until the sun moves."}],
            "topic": "sore feet", "feeling_first": 1, "feeling_second": 2, "memory_first": f"I was scolded kindly by {lb}.",
            "memory_second": f"I made {la} rest at last.", "gives_food": "nobody", "tells_food_place": "nobody",
            "saying": "stubborn thing", **changes}


def decide_job(e):
    c = next(c for c in e.citizens.citizens if c.stage != "child")
    for o in e.citizens.citizens:
        o.activity = "rest" if o is c else "sleep"
    job = e.minds.next_job(e)
    assert job.kind == "decide" and job.who == (c.id,)
    return job, c


def choice(**changes):
    return {"action": "explore", "person": "nobody", "wish": "explore", "mood": "hopeful",
            "goal": "I want to stand on the highest rock.", "reason": "I slept well and the sky is clear.", **changes}


# ---- memory -------------------------------------------------------------------------------
def test_memory_is_bounded_and_keeps_what_matters():
    bank = MemoryBank()
    bank.add(Memory(0, "My daughter was born.", importance=5))
    for i in range(400):
        bank.add(Memory(i * 1000.0, f"Small thing number {i}.", importance=1 + i % 4))
    assert len(bank.short) == SHORT and len(bank.long) <= LONG
    assert any("daughter" in m.text for m in bank.long)


def test_recall_prefers_the_person_and_topic_at_hand():
    bank = MemoryBank()
    for i in range(10):
        bank.add(Memory(i, f"Nothing special happened on walk {i}."))
    bank.long.append(Memory(0, "Bram pulled me out of the river.", importance=4, about=[7]))
    found = bank.recall(86400 * 9, (7,), k=3)
    assert len(found) == 3 and any("river" in m.text for m in found)


def test_digest_condenses_old_memories():
    bank = MemoryBank()
    bank.long = [Memory(i, f"Event {i}", importance=3, about=[i]) for i in range(DIGEST_AT)]
    old = bank.to_digest()
    bank.digest(old, "I had many small adventures in my youth.")
    assert len(bank.long) == DIGEST_AT - len(old) + 1 and not bank.to_digest()


# ---- the gatekeeper ---------------------------------------------------------------------------
def test_a_good_conversation_changes_hearts_and_is_kept(engine):
    job, a, b = talk_job(engine)
    first, second = (engine.minds.citizen(i) for i in job.who)
    before = first.relations.get(second.id, 0), second.relations.get(first.id, 0)
    engine.minds.apply(engine, job, talk(job), "m")
    assert first.relations[second.id] > before[0] and second.relations[first.id] > before[1]
    assert "I made" in engine.minds.mind(second.id).memory.short[-1].text
    assert engine.minds.outbox[0][0] == "talk" and engine.minds.conversations == 1
    engine.refresh()
    assert engine.snapshot.speeches[0].lines[0].startswith("My feet")


BAD_TALKS = {
    "not an object": lambda j: ["hello"],
    "no lines": lambda j: talk(j, lines=[]),
    "unknown speaker": lambda j: talk(j, lines=[{"speaker": "Zed", "text": "Hello."}] * 3),
    "monologue": lambda j: talk(j, lines=[{"speaker": j.info["labels"][0], "text": f"Word {w} here."} for w in "abc"]),
    "knows it is simulated": lambda j: talk(j, lines=[{"speaker": n, "text": "We live in a simulation, friend."} for n in j.info["labels"]]),
    "modern thing": lambda j: talk(j, lines=[{"speaker": n, "text": "Where did I leave my phone today?"} for n in j.info["labels"]]),
    "invented person": lambda j: talk(j, lines=[{"speaker": n, "text": "Silas was here again."} for n in j.info["labels"]]),
    "leaked formatting": lambda j: talk(j, lines=[{"speaker": n, "text": 'Good day"}, {"x": 1'} for n in j.info["labels"]]),
    "wild feeling": lambda j: talk(j, feeling_first=99),
    "feeling as text": lambda j: talk(j, feeling_second="2"),
    "food from empty hands": lambda j: talk(j, gives_food=next(n for n in j.info["labels"] if n not in j.info["givers"])),
    "unknown guide": lambda j: talk(j, tells_food_place="Zed"),
}


@pytest.mark.parametrize("name", BAD_TALKS)
def test_bad_talk_is_refused_and_changes_nothing(engine, name):
    job, *_ = talk_job(engine)
    before = copy.deepcopy(engine.dump())
    with pytest.raises(Rejected):
        engine.minds.apply(engine, job, BAD_TALKS[name](job))
    assert engine.dump() == before and not engine.minds.outbox


def test_food_is_given_never_created(engine):
    job, a, b = talk_job(engine)
    total = a.carrying_food + b.carrying_food
    engine.minds.apply(engine, job, talk(job, gives_food=job.info["givers"][0]))
    assert a.carrying_food + b.carrying_food == pytest.approx(total)
    assert a.carrying_food < 1.0 < 1.0 + b.carrying_food


def test_telling_a_place_spreads_real_knowledge(engine):
    a, b = engine.citizens.citizens[:2]
    a.places, b.places = [(40, 41)], []
    job, a, b = talk_job(engine)
    guide = job.info["guides"][0]
    engine.minds.apply(engine, job, talk(job, tells_food_place=guide))
    assert (40, 41) in b.places


def test_clumsy_memory_does_not_spoil_the_talk(engine):
    job, *_ = talk_job(engine)
    engine.minds.apply(engine, job, talk(job, memory_first="He is nice."))
    assert "about sore feet" in engine.minds.mind(job.who[0]).memory.short[-1].text


def test_people_do_not_repeat_themselves(engine):
    job, *_ = talk_job(engine)
    engine.minds.apply(engine, job, talk(job))
    engine.advance(3 * 3600)
    for c in engine.citizens.citizens:
        engine.minds.mind(c.id).last_thought = engine.t
    job, *_ = talk_job(engine)
    with pytest.raises(Rejected, match="repeats|too often"):
        engine.minds.apply(engine, job, talk(job))


def test_late_or_parted_answers_are_dropped(engine):
    job, a, b = talk_job(engine)
    a.activity = "forage"
    with pytest.raises(Rejected, match="parted"):
        engine.minds.apply(engine, job, talk(job))
    job.t -= 5 * 3600
    with pytest.raises(Rejected, match="passed"):
        engine.minds.apply(engine, job, talk(job))


def test_decision_becomes_action(engine):
    job, c = decide_job(engine)
    engine.minds.apply(engine, job, choice())
    assert c.activity == "wander" and c.drive == "explore" and engine.minds.mind(c.id).mood == "hopeful"
    assert all(engine.world.walkable(*p) for p in c.path)


@pytest.mark.parametrize("bad", [dict(action="build a castle"), dict(action="visit", person="Zed"), dict(wish="conquer"),
                                 dict(mood="electric"), dict(goal=""), dict(goal="I want a new computer."), dict(reason=None)])
def test_impossible_decisions_are_refused(engine, bad):
    job, c = decide_job(engine)
    before = copy.deepcopy(engine.dump())
    with pytest.raises(Rejected):
        engine.minds.apply(engine, job, choice(**bad))
    assert engine.dump() == before


def test_starving_people_are_only_offered_food(engine):
    c = next(c for c in engine.citizens.citizens if c.stage != "child")
    c.food = 0.1
    job, c = decide_job(engine)
    assert set(job.info["options"]) <= {"eat", "gather"}


def test_text_cleaning():
    assert clean_text("*smiles* It\u2019s  late\u2026", 50) == "It's late..."
    with pytest.raises(Rejected):
        clean_text("x" * 300, 100)
    with pytest.raises(Rejected):
        clean_text("...", 100)


def test_prompts_never_hint_at_what_they_are(engine):
    engine.advance(6 * 3600)
    seen = set()
    for _ in range(40):
        job = engine.minds.next_job(engine)
        if job:
            system, user, schema = prompts.build(engine, job)
            seen.add(job.kind)
            assert not FOREIGN.search((system + user).replace("JSON", "")), FOREIGN.search(system + user)
            assert len(system) + len(user) < 5000            # fits the model's window with room for the answer
            json.dumps(schema)
            engine.minds.abandon(engine, job)
        engine.advance(1200)
    assert {"talk", "decide"} <= seen


# ---- service and worker ----------------------------------------------------------------------------
def test_client_finds_models_and_explains_problems(fake, monkeypatch):
    o = Ollama(fake.url)
    assert o.models() == ["other:1b", "gemma3:4b"]
    assert o.ready_model() == "gemma3:4b" and o.ready_model("other:1b") == "other:1b"
    with pytest.raises(OllamaError, match="not installed"):
        o.ready_model("huge:70b")
    fake.tags = []
    with pytest.raises(OllamaError, match="ollama pull"):
        o.ready_model()
    gone = Ollama("http://127.0.0.1:9")
    monkeypatch.setattr(Ollama, "installed", staticmethod(lambda: True))
    with pytest.raises(OllamaError, match="not running"):
        gone.ready_model()
    monkeypatch.setattr(Ollama, "installed", staticmethod(lambda: False))
    with pytest.raises(OllamaError, match="not installed"):
        gone.ready_model()


def test_client_refuses_to_leave_this_computer():
    with pytest.raises(ValueError):
        Ollama("http://example.com:11434")


def test_unusable_answers_are_not_outages(fake):
    o = Ollama(fake.url)
    fake.reply = lambda b: '{"lines": [tru'
    with pytest.raises(BadAnswer):
        o.ask("m", "s", "u", {"properties": {"x": {}}})
    fake.reply = lambda b: (500, "prediction aborted, token repeat limit reached")
    with pytest.raises(BadAnswer):
        o.ask("m", "s", "u", {"properties": {"x": {}}})
    fake.reply = lambda b: (500, "model requires more system memory")
    with pytest.raises(OllamaError, match="memory"):
        o.ask("m", "s", "u", {"properties": {"x": {}}})


def test_thinker_retries_once_then_lets_people_go(engine, fake):
    job, a, b = talk_job(engine)
    engine.minds.next_job = lambda e: job
    fake.reply = lambda body: {"lines": "nonsense"}
    t = Thinker(engine, Ollama(fake.url))
    t.turn()
    assert len(fake.asked) == 2 and "not usable" in fake.asked[1]["messages"][1]["content"]
    assert t.stats["rejected"] == 2 and a.activity == b.activity == "rest"


def test_thinker_applies_good_answers(engine, fake):
    job, a, b = talk_job(engine)
    engine.minds.next_job = lambda e: job
    fake.reply = lambda body: talk(job)
    t = Thinker(engine, Ollama(fake.url))
    t.turn()
    assert t.stats["accepted"] == 1 and engine.snapshot.speeches


def test_same_situation_is_not_asked_twice(engine, fake):
    job, c = decide_job(engine)
    engine.minds.next_job = lambda e: Job("decide", e.t, job.who, info=job.info)
    fake.reply = lambda body: choice(action="rest")
    t = Thinker(engine, Ollama(fake.url))
    t.turn(), t.turn()
    assert len(fake.asked) == 1 and t.stats["cached"] == 1


def test_outage_backs_off_and_recovers(engine, fake):
    class Gone:
        def ready_model(self, wanted): raise OllamaError("Ollama is not running")
    t = Thinker(engine, Gone())
    waits = [t.turn() for _ in range(8)]
    assert waits == sorted(waits) and waits[0] < waits[-1] == 120
    assert "Ollama is not" in t.line()
    t.client = Ollama(fake.url)
    t.turn()
    assert t.model == "gemma3:4b"


def test_slow_model_never_blocks_the_world(engine, fake):
    fake.delay, fake.reply = 1.5, lambda body: {}
    t = Thinker(engine, Ollama(fake.url), pause=2)
    t.start()
    while not fake.asked:
        time.sleep(0.01)
    began = time.perf_counter()
    for _ in range(20):
        engine.advance(60)
    assert time.perf_counter() - began < 0.7          # the model is still "writing" all this time
    began = time.perf_counter()
    t.stop()
    assert time.perf_counter() - began < 2.0


def test_nobody_is_asked_at_high_speed_or_in_pause(engine, fake):
    t = Thinker(engine, Ollama(fake.url))
    engine.set_speed(3600)
    t.turn()
    engine.set_speed(1), engine.set_paused(True)
    t.turn()
    assert not fake.asked


# ---- saving and bodies ----------------------------------------------------------------------------------
def test_minds_and_conversations_survive_restart(session, settings):
    e = session.engine
    job, a, b = talk_job(e)
    e.minds.apply(e, job, talk(job), "gemma3:4b")
    e.advance(3600)
    before = e.dump()
    session.close()
    settings.catchup_max_days = 0
    again = Session.open(settings, session.store.folder)
    try:
        assert again.engine.dump() == before
        saved = again.store.conversations()
        assert len(saved) == 1 and saved[0][5][0][1].startswith("My feet")
        assert "The first remembered conversation" in [h[2] for h in again.store.history()]
    finally:
        again.store.close()


def test_failed_save_keeps_the_words(session):
    e = session.engine
    job, *_ = talk_job(e)
    e.minds.apply(e, job, talk(job))
    session.world.dirty.add("no_such_layer")
    with pytest.raises(KeyError):
        session.save()
    session.world.dirty.clear()
    session.save()
    assert len(session.store.conversations()) == 1


def test_phase2_save_opens_and_gains_minds(session, settings):
    """A world from before this phase: no minds in its state and an older schema."""
    session.save()
    db = session.store.db
    state = json.loads(db.execute("SELECT value FROM state WHERE key='engine'").fetchone()[0])
    del state["systems"]["minds"], state["due"]["minds"]
    for c in state["systems"]["citizens"]["citizens"]:
        del c["places"], c["drive"], c["drive_until"]
    db.execute("UPDATE state SET value=? WHERE key='engine'", (json.dumps(state),))
    db.executescript("DROP TABLE conversations; DROP TABLE thoughts; DROP TABLE buildings; "
                     "DROP TABLE roads; DROP TABLE settlements; DROP TABLE cultures; "
                     "DROP TABLE professions; DROP TABLE trades; DROP TABLE lineage; "
                     "DROP TABLE chronicle; PRAGMA user_version=2;")
    session.store.close()
    again = Session.open(settings, session.store.folder)
    try:
        assert again.store.db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
        again.engine.advance(3600)
        assert again.engine.minds.next_job(again.engine)
        again.save()
    finally:
        again.store.close()


@pytest.mark.parametrize("seed", [3, 12])
def test_people_can_feed_themselves_for_weeks(seed):
    e = Engine(generate(160, seed))
    e.citizens.ensure_spawned(e)
    hungry = 0
    for _ in range(14 * 8):
        e.advance(3 * 3600)
        hungry += sum(c.food < 0.05 for c in e.citizens.citizens)
    assert hungry < 0.03 * 14 * 8 * len(e.citizens.citizens)
    feelings = [v for c in e.citizens.citizens for v in c.relations.values()]
    assert sum(abs(v) > 0.95 for v in feelings) < len(feelings) * 0.1       # friendship takes longer than a fortnight


def test_fish_spread_but_are_never_created():
    w = generate(96, 12)
    e = Engine(w)
    e.systems = [s for s in e.systems if s.name == "waters"]
    fish = w.resources["fish"]
    fish[:, :48] = 0
    total = float(fish.sum(dtype=float))
    e.advance(20 * 86400)
    assert float(fish.sum(dtype=float)) == pytest.approx(total, rel=1e-4)
    assert fish[:, :48].sum() > 0 and (fish[~w.is_water] == 0).all() and (fish >= 0).all()


def test_bubbles_never_cover_each_other(engine):
    import moderngl
    from dataclasses import replace
    from pixel_city.render.bubbles import Bubbles
    from pixel_city.render.renderer import Renderer
    from pixel_city.sim.minds import Speech
    ctx = moderngl.create_standalone_context()
    r, size = Renderer(ctx, engine.world), (640, 360)
    fbo = ctx.simple_framebuffer(size)
    a = engine.citizens.citizens[0]
    r.camera.goal[:2] = a.x, a.y
    r.camera.settle()
    engine.refresh()
    talk_ = tuple(Speech((a.id,), (a.given,), ("A fairly long line that needs to be wrapped somewhere.",), time.perf_counter())
                  for _ in range(3))
    snap = replace(engine.snapshot, speeches=talk_)
    r.render(fbo, size, snap)
    before = fbo.read()
    assert 1 <= Bubbles(ctx).draw(r, snap, size) <= 3 and fbo.read() != before
    ctx.release()


def test_walking_is_seen_as_walking(engine):
    for _ in range(40):
        engine.advance(120)
        c = next((c for c in engine.snapshot.citizens if len(c.trail) > 4 and c.trail_t == engine.snapshot.citizens[0].trail_t
                  or len(c.trail) > 4 and engine.t - c.trail_t < 1), None)
        if c:
            break
    assert c
    last = c.at(c.trail_t)
    assert last[:2] == c.trail[0]
    for i in range(1, 400):
        now = c.at(c.trail_t + i * 0.5)
        assert abs(now[0] - last[0]) + abs(now[1] - last[1]) < 0.6        # no jumps
        last = now
    assert last[:2] == (c.x, c.y) and not last[3]
    assert len({c.given for c in engine.citizens.citizens}) == len(engine.citizens.citizens)
