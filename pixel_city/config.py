"""User settings, stored in settings.json beside the project."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAVES = ROOT / "saves"
LOGS = ROOT / "logs"
SETTINGS_FILE = ROOT / "settings.json"
log = logging.getLogger(__name__)

WORLD_SIZES = {"small": 128, "medium": 224, "large": 352}
QUALITY = {"low": (5, 1024), "balanced": (3, 2048), "high": (2, 3072)}     # wallpaper: pixel size, shadow map
SCREENS = ("all", "main", "wide")


@dataclass
class Settings:
    fps: int = 30                  # render cap
    pixel_size: int = 3            # screen pixels per art pixel
    shadow_size: int = 2048        # shadow map resolution
    world_size: str = "medium"     # used for new worlds only
    speed: float = 1.0             # 1.0 = one real day per simulated day
    autosave_seconds: int = 60
    catchup_max_days: float = 30.0
    cinematic: bool = True         # slow camera drift when nobody is steering
    width: int = 1280
    height: int = 720
    ai_enabled: bool = True        # let citizens think and talk through Ollama
    ai_model: str = ""             # empty = best installed model
    ai_pause_seconds: float = 12.0 # rest between two questions to the model
    wallpaper_fps: int = 24        # at most 30 on battery; nothing is drawn while covered
    wallpaper_quality: str = "balanced"
    wallpaper_screens: str = "all" # all, main, or wide (one picture across every screen)
    wallpaper_bubbles: bool = True
    wallpaper_drag: bool = True    # move the view by dragging an empty spot of the desktop
    wallpaper_ai_pause_seconds: float = 45.0

    def clean(self) -> "Settings":
        self.fps = int(min(144, max(5, self.fps)))
        self.pixel_size = int(min(8, max(1, self.pixel_size)))
        self.shadow_size = int(min(4096, max(512, self.shadow_size)))
        if self.world_size not in WORLD_SIZES:
            self.world_size = "medium"
        self.speed = float(min(7200.0, max(0.0, self.speed)))
        self.autosave_seconds = int(max(10, self.autosave_seconds))
        self.catchup_max_days = float(min(365.0, max(0.0, self.catchup_max_days)))
        self.width, self.height = max(320, int(self.width)), max(200, int(self.height))
        self.cinematic = bool(self.cinematic)
        self.ai_enabled, self.ai_model = bool(self.ai_enabled), str(self.ai_model or "")
        self.ai_pause_seconds = float(min(600.0, max(2.0, self.ai_pause_seconds)))
        self.wallpaper_fps = int(min(60, max(5, self.wallpaper_fps)))
        if self.wallpaper_quality not in QUALITY:
            self.wallpaper_quality = "balanced"
        if self.wallpaper_screens not in SCREENS:
            self.wallpaper_screens = "all"
        self.wallpaper_bubbles = bool(self.wallpaper_bubbles)
        self.wallpaper_drag = bool(self.wallpaper_drag)
        self.wallpaper_ai_pause_seconds = float(min(3600.0, max(2.0, self.wallpaper_ai_pause_seconds)))
        return self

    @classmethod
    def load(cls, path: Path = SETTINGS_FILE) -> "Settings":
        try:
            raw = json.loads(path.read_text("utf-8"))
            known = {f.name for f in fields(cls)}
            return cls(**{k: v for k, v in raw.items() if k in known}).clean()
        except FileNotFoundError:
            return cls()
        except (ValueError, TypeError, AttributeError) as exc:
            log.error("settings.json is unreadable (%s); using defaults", exc)
            return cls()

    def save(self, path: Path = SETTINGS_FILE) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), "utf-8")
        os.replace(tmp, path)
