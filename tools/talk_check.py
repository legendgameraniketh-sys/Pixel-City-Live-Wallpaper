"""Lets the real local model drive a real world for a while and prints what people say and decide.

Usage: python tools/talk_check.py [jobs] [seed] [hour]
"""
import collections
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixel_city.ai.ollama import Ollama
from pixel_city.ai.thinker import Thinker
from pixel_city.sim import clock
from pixel_city.sim.engine import Engine
from pixel_city.world.generator import generate

logging.basicConfig(level=logging.INFO, format="   ~ %(message)s", stream=sys.stdout)
jobs, seed, hour = (int(v) for v in (*sys.argv[1:], *(20, 12, 8)[len(sys.argv) - 1:]))
e = Engine(generate(224, seed), hour * 3600)
e.citizens.ensure_spawned(e)
thinker = Thinker(e, Ollama(), pause=2)
refused = collections.Counter()
keep = thinker._apply


def watched(job, answer):
    problem = keep(job, answer)
    if problem:
        refused[f"{job.kind}: {problem}"] += 1
    return problem


thinker._apply = watched
began, names = time.time(), {c.id: c.given for c in e.citizens.citizens}
while thinker.stats["accepted"] < jobs and time.time() - began < 420:
    thinker.turn()
    if not thinker.model:
        sys.exit(thinker.status)
    for kind, t, *rest in e.minds.outbox:
        if kind == "talk":
            a, b, occasion, topic, lines, _ = rest
            print(f"\n[{clock.label(t)}] {occasion} / {topic}")
            for who, line in lines:
                print(f"   {who}: {line}")
        else:
            who, action, wish, goal, reason, _ = rest
            print(f"\n[{clock.label(t)}] {names[who]} -> {action} ({wish}). {goal} | {reason}")
    e.minds.outbox.clear()
    e.advance(600)
print("\n", thinker.stats, dict(refused))
print("sayings:", e.minds.lexicon)
c = e.citizens.citizens[0]
print(c.name, "remembers:", *(f"\n  {m.importance} {m.text}" for m in e.minds.mind(c.id).memory.recall(e.t, k=8)))
