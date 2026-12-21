"""What one person remembers. Bounded on purpose: people forget, and prompts stay short."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

SHORT = 12            # recent impressions
LONG = 40             # lasting memories
KEEP = 3              # importance from which an impression becomes a lasting memory
DIGEST_AT = 30        # with this many lasting memories the oldest are worth summing up
DIGEST_SIZE = 10
_COMMON = set("the a an and or but of to in on at is was were are i me my we us our you he she they it that this "
              "with for from by about had have has not no so as be been when told said".split())


@dataclass
class Memory:
    t: float
    text: str
    kind: str = "event"            # event, talk, choice, feeling, digest
    importance: int = 1            # 1 passing .. 5 life-changing
    about: list[int] = field(default_factory=list)


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z']+", text.lower()) if w not in _COMMON and len(w) > 2}


class MemoryBank:
    def __init__(self):
        self.short: list[Memory] = []
        self.long: list[Memory] = []

    def add(self, m: Memory) -> None:
        m.importance = min(5, max(1, int(m.importance)))
        if any(o.text == m.text and m.t - o.t < 86400 for o in self.short):
            return
        self.short.append(m)
        while len(self.short) > SHORT:
            old = self.short.pop(0)
            if old.importance >= KEEP:
                self.long.append(old)
        while len(self.long) > LONG:
            # The least important fades first, and among equals the oldest.
            self.long.remove(min(self.long, key=lambda o: (o.importance, o.t)))

    def recall(self, now: float, about: tuple[int, ...] = (), topic: str = "", k: int = 5) -> list[Memory]:
        """The few memories that matter here: recent, important, or about these people and this topic."""
        topic_words = words(topic)

        def score(m: Memory) -> float:
            days = max(0.0, now - m.t) / 86400
            return (1 / (1 + days) + m.importance * 0.35 + (1.2 if set(m.about) & set(about) else 0)
                    + 0.4 * len(words(m.text) & topic_words))
        return sorted(sorted(self.short + self.long, key=score, reverse=True)[:k], key=lambda m: m.t)

    def to_digest(self) -> list[Memory]:
        """Old lasting memories that could be condensed into one; empty if there is no need."""
        plain = [m for m in self.long if m.kind != "digest" and m.importance < 5]
        return plain[:DIGEST_SIZE] if len(self.long) >= DIGEST_AT and len(plain) >= DIGEST_SIZE else []

    def digest(self, old: list[Memory], text: str) -> None:
        about = sorted({i for m in old for i in m.about})[:8]
        self.long = [m for m in self.long if m not in old]
        self.long.append(Memory(old[-1].t, text, "digest", 4, about))
        self.long.sort(key=lambda m: m.t)

    def newest(self) -> float:
        return self.short[-1].t if self.short else 0.0

    def dump(self) -> dict:
        return {"short": [asdict(m) for m in self.short], "long": [asdict(m) for m in self.long]}

    @classmethod
    def load(cls, data: dict) -> "MemoryBank":
        bank = cls()
        bank.short = [Memory(**m) for m in data.get("short", ())]
        bank.long = [Memory(**m) for m in data.get("long", ())]
        return bank
