# PIXEL CITY
*A civilization that builds itself.* A living 3D pixel-art world for Windows. All 9 phases are built.

## Start
Double-click **Setup.bat** once to get Start menu entries (`Setup.bat remove` takes them away; worlds stay). Or just
double-click **PixelCity.bat**. (The very first start on a new PC installs packages and needs the internet once;
after that it works offline.) Needs Windows, Python 3.12 and OpenGL 3.3.

From a terminal in this folder:
```
PixelCity.bat --new                  a new random world (old ones are kept)
PixelCity.bat --new --size large     small, medium or large
PixelCity.bat --world thalilia       open a saved world
.venv\Scripts\python -m pixel_city --list
```

## Live wallpaper
Double-click **PixelCityWallpaper.bat** (or press F9 in the window). The world then lives behind your desktop icons.
Everything else is in the menu of the little house next to the clock (right-click; Windows may hide it behind the `^`):
open the full window (or double-click the icon), show or hide the wallpaper, pause or speed up time, picture quality,
pictures per second, screens, conversations, **Start with Windows** (off until you switch it on), save and quit.

**Look around**: hold the left button on an empty spot of the desktop and drag. After a minute without dragging the camera
returns to the people. Icons and clicks work as usual; hold Ctrl while dragging to select icons with a frame.

Nothing is drawn while windows cover the desktop the PC is locked or the screen is off, and the language model rests then too.
On battery it draws at most 30 pictures per second. If the PC cannot hold the chosen rate, it settles on the next lower even one.
If something crashes, it starts again by itself. Starting PixelCity.bat while the wallpaper runs opens a window onto the same world.

## Controls
Drag or WASD: move. Right-drag or Q/E: turn. Wheel: zoom. Space: pause.
1 real time, 2 = 60x, 3 = 600x, 4 = 3600x (one day in 24 seconds).
H: hide text and speech. F3: performance. F4: dashboard. F5: chronicle and families. M: change language model.
F9: live wallpaper on or off. F11: fullscreen. F12: screenshot. Esc: quit.
Leave it alone for 20 seconds and the camera starts to drift.

## Thinking people (Ollama)
Install Ollama, then run `ollama pull gemma3:4b`. PIXEL CITY finds it by itself; `M` switches between installed models.
`.venv\Scripts\python -m pixel_city --models` lists them. Everything stays on this computer. Without Ollama, or with
`PixelCity.bat --no-ai`, people still live, but do not talk. They talk at speeds 1 to 3, not at 4.

## Settings
`settings.json` appears after the first start: `fps`, `pixel_size` (bigger = chunkier and faster), `shadow_size`,
`world_size`, `speed`, `autosave_seconds`, `catchup_max_days`, `cinematic`, `ai_enabled`, `ai_model`,
`ai_pause_seconds` (more = less work for the graphics card). For the wallpaper: `wallpaper_fps`, `wallpaper_quality`
(`low`, `balanced`, `high`), `wallpaper_screens` (`all`, `main`, `wide`), `wallpaper_bubbles`, `wallpaper_drag`, `wallpaper_ai_pause_seconds`.

## Your worlds
Each world is a folder in `saves/`, with its last 5 backups. It saves every minute and on exit, and when Windows shuts down or goes to sleep. If the PC was off or asleep, the missed
time is simulated quickly at the next start (30 days at most).

## Troubleshooting
- **It does not start**: read `logs/pixel_city.log`. To reinstall packages, delete `.venv` and start again.
- **"already open in another window"**: close the other PIXEL CITY window.
- **The wallpaper does not show**: read `logs/wallpaper.log`. Other live wallpaper programs may fight for the same place.
- **Slow**: set `fps` to 20, `pixel_size` to 4, `shadow_size` to 1024.
- **"Ollama is not running"** (top left): start Ollama from the Start menu. The game notices by itself within two minutes.
- **No talk for the first half minute**: the model is loading.
- **Damaged save**: the newest good backup is restored automatically; the damaged file is kept beside it.

## Development
`.venv\Scripts\python -m pytest` runs the tests. `tools/shots.py` renders screenshots, `tools/window_check.py` tests the real window,
`tools/wallpaper_check.py` tests the real wallpaper with a throwaway world, `tools/bench.py` times the drawing,
`tools/soak.py` lets a world live for years, `tools/talk_check.py` prints what people say with the real model.
See `docs/TEAM_PLAN.md`, `docs/ARCHITECTURE.md` and `DEVELOPMENT_PROGRESS.md`.
