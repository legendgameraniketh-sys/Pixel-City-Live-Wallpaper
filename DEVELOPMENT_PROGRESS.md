# Development progress

## Phase 1: Empty world - complete (2026-12-20)
Machine: i7-13620H, 24 GB RAM, Intel UHD + RTX 5050, Windows 11, Python 3.12.10, Ollama 0.40.24 (no models installed).

**Works**: unique procedural worlds in three sizes; rivers that drain to the sea, lakes, mountains, beaches, 13 biomes, 6 soils,
15 plant kinds, finite resources; 3D voxel pixel rendering with shadows, animated water, clouds, swaying and seasonal trees;
sun, moon, seasons; weather with rain, storms, fog, wind, snow and ice; camera; SQLite saves, backups, recovery, catch-up; viewer.

**Tested**: automated tests (see `tests/`), plus the real launcher and window. Measured on the Intel GPU, 1280x720, medium world:
30 fps (the cap), about 1% of total CPU, about 200 MB RAM.

**Known limits**
- No people or animals yet (Phases 2 and 6). Weather does not affect plants yet; growth comes in Phase 6.
- Not a wallpaper yet, no tray or autostart (Phase 8).
- Windows shutdown is not handled specially: at most the last minute (autosave interval) is lost, then caught up.
- Catch-up runs at normal speed (1x), whatever speed was set before closing.
- Heatwaves, cold waves and drought arise only weakly, from slow temperature drift. Real events come in Phase 6.
- Not tested on other PCs, on high-DPI scaling or on several monitors.

**Bugs found and fixed**: rivers above hollow banks, rain from a clear sky, camera inside mountains, launcher name clashing with `start`.

## Phase 2: First inhabitants - complete (2026-12-20)
**Works**: offline names & personality traits weighing daily choices; bounded A* pathfinding; `CitizensSystem` (14 initial inhabitants in families, needs, lifecycle clock, age stages, finite food foraging via `World.take()`, socializing & relationships, deterministic save/load); SQLite migration v2 (`citizens` & `relationships` tables); 3D voxel people models (`child`, `adult`, `elder` with walk frames, shadows, per-instance skin/hair/cloth colours); viewer HUD population count and camp focus.

**Tested**: 55 pytest tests (including `tests/test_citizens.py` for minds, pathfinding, finite resources, migration v1->v2, rendering, and 120-citizen performance); visually inspected `screenshots/phase2-people.png`.

**Known limits**: No shelters/houses yet (Phase 4), no birth/death yet (Phase 7), no LLM conversations/decisions yet (Phase 3).

## Phase 3: Ollama intelligence - complete (2026-12-20)
**Works**: finds Ollama and its models, explains problems in plain words, `M` changes the model; people talk (family, friends,
strangers, stories, quarrels, sharing food and places), decide, set goals, remember, forget and sum up old memories; local
expressions; speech bubbles; camera follows life when idle; everything saved. Without Ollama people live by instinct.

**Safety**: the model only proposes. `sim/minds.py` checks every field first and changes nothing if one is wrong. Food can only
be handed over, never created. Text about modern things, simulations or people who do not exist is refused.

**Tested**: 104 automated tests (fake Ollama: bad JSON, outage, slow model, stale answers, old saves, failed saves) and the real
window with the real model. `gemma3:4b` on the RTX 5050: about 4 s per question, 88% usable at first try in the last 34-question
run, about 3 GB of graphics memory. App: 30 fps, about 1% CPU, about 200 MB.

**Known limits**
- The first answer after a while takes about 35 s, because Ollama loads the model.
- A 4B model is sometimes vague or odd. It can claim small untrue things ("I saw mushrooms there"); that is only talk and never changes the world.
- People talk only up to 600x speed; at 3600x words would come too late.
- Community meetings, leaders and culture come in Phase 5. Dialect is only a seed: a short list of local expressions.
- Plants do not regrow yet (Phase 6), so land food slowly runs out over many months; fish last longer.
- Hunger has no deadly consequence yet (Phase 7).
- Tested with gemma3:4b only.

## Phase 4: Settlements - complete (2026-12-20)
**Works**: finite resource gathering (`wood`, `stone`, `clay` via `World.take()`); unscripted construction with stages (`site` -> `frame` -> `done`) for `campfire`, `shelter`, `hut`, `storage`, `farm`, `well`; seasonal/weather-aware farming & harvesting; emergent worn dirt roads from citizen foot traffic; spatial community detection into named settlements; SQLite migration v4 (`buildings`, `roads`, `settlements` tables); 3D voxel building models with shadows, flickering campfire embers, and glowing warm night windows; updated AI `LIFE` prompt & conversation topics; viewer HUD built count & settlement name.

**Tested**: 111 pytest tests across all test modules (including 7 new tests in `tests/test_settlements.py`); visually verified `screenshots/phase4-day.png` and `screenshots/phase4-night.png`.

**Known limits**: No economy/trade/professions/politics/banners yet (Phase 5), no wildlife/regrowth/disasters yet (Phase 6), no birth/death/inheritance yet (Phase 7).

## Phase 5: Civilization - complete (2026-12-20)
**Works**: strictly conserved atomic barter transfers & swaps; emergent professions; culture styles & customs; trust/experience-based leadership; emergent `band`/`council`/`chiefdom` government forms; inferred laws/norms; soft settlement territory radius; SQLite migration v5 (`cultures`, `professions`, `trades` tables); 3D voxel culture banners (2 fluttering wind frames, 6 heraldic styles) with shadows; read-only observer dashboard overlay (`F4`); updated AI `LIFE` prompt.

**Tested**: 116 pytest tests across all modules (including 5 new tests in `tests/test_civilization.py` verifying strict economy conservation, v4->v5 migration, save/reload exactness, and banner/dashboard rendering); visually verified `screenshots/phase5-banner.png`.

**Known limits**: No wildlife, plant regrowth, or disasters yet (Phase 6); no birth/death/inheritance/family trees yet (Phase 7); no live wallpaper host yet (Phase 8).

## Phase 6: Living environment - complete (2026-12-20)
**Works**: roaming wildlife (`deer`, `sheep`, `fox`) suited to their biomes; gentle bounded seasonal regrowth using per-tile natural caps (pauses in winter/drought); unscripted weather-driven disasters (`wildfire`, `drought`, `cold_snap`, `storm_damage`) with real world consequences and first-person citizen memories; 3D voxel animal models with `idle`/`walk` gait frames and shadows; atmospheric disaster haze/horizon tinting; updated AI `LIFE` prompt & conversation topics; dashboard wildlife count and active hazards.

**Tested**: 122 pytest tests across all modules (including 6 new tests in `tests/test_ecosystem.py` and re-verified `test_citizens.py`: 14 passed in 4.84s); visually verified `screenshots/phase6-wildlife.png`.

**Known limits**: No birth/death/inheritance/family trees yet (Phase 7); no live wallpaper host yet (Phase 8).

## Phase 7: Generations and history - complete (2026-12-20)
**Works**: natural births with blended traits and family lineages; ageing and mortality (`old_age`, `starvation`); strictly conserved inheritance transferring food, materials, and building ownership to closest living kin/heir; first-person birth/loss citizen memories; collective chronicle; SQLite migration v6 (`lineage` and `chronicle` tables with indexes); read-only Chronicle & Family Tree overlay (`F5`).

**Tested**: 127 pytest tests across all modules (including 5 new tests in `tests/test_generations.py`, a 100-year generational turnover run reaching generation 3+, and bit-exact save/reload verification). Fixed a stateless regrowth bound in `sim/ecosystem.py` so save/reload stays exact across restarts.

**Known limits**: No live wallpaper WorkerW host, tray icon, autostart, or multi-monitor split yet (Phase 8); final LOD/packaging polish in Phase 9.

## Phase 8: Live wallpaper - complete (2026-12-20)
**Works**: the world behind the desktop icons; tray icon and menu; pause/resume; quality, frame rate and screens; opt-in start with
Windows; full window beside the wallpaper on the same world; follows resolution and screen changes; saves on shutdown, log-off and sleep.
One process owns the world, others only draw. A drawing process that dies is restarted; after 4 quick failures the normal window opens.
Nothing is drawn and the model is not asked while the desktop is covered or the PC is locked; at most 30 pictures per second on battery.

**Tested**: 147 automated tests, and the real wallpaper on Windows 11 (build 26300, 1920x1080, 125% scaling): seen on the desktop, drawing
process killed and back, window opened beside it, F9, clean quit with the usual wallpaper back. Two screens only simulated on one monitor.
Measured: world 0.03% CPU and 62 MB; picture about 1.4% CPU and 205 MB, 0.03% CPU when covered.

**Bug found and fixed**: the wallpaper was drawn but invisible, because the window became "layered" before it moved behind the icons.

**Known limits**
- Not tried: two real monitors, older Windows layouts (before 24H2), a real Explorer restart, a real shutdown (only its messages), a real sign-in.
- The wallpaper can be dragged (see below) but not zoomed or turned; the full window can do that.

## Phase 9: Final optimization - complete (2026-12-21)
**Lag at high quality fixed**: a picture took about 42 ms on the Intel chip (1920x1080), now 15 to 20 ms. Trees outside the view and hollows
inside trees are no longer drawn (1263k to 460k triangles), shadows use simpler trees and are redrawn 8 times per second, uniforms are
only sent when changed, pictures are evenly timed, and `Governor` in `wall.py` settles on a rate the PC can hold.

**Also**: walking searches several times faster (30 days of catch-up in about 7 s); unused paths grow over; unchanged tables are not saved again;
old trades are thinned out; a failed save no longer loses trades and stories; the world catches up after sleep; nothing is drawn while the
screen is off; the model leaves the graphics card after a minute of rest and never works more than a quarter of the time;
`desktop/keeper.py` restarts a crashed world process (gives up after 5 crashes in 10 minutes); `Setup.bat` adds Start menu entries.

**Tested**: 166 automated tests; the real wallpaper: both the picture and the world process killed and back with the same world, quit really quits;
a world living for four years (74 MB, saves about 0.1 s, 1.4 MB, both steady).

**Known limits**
- Still not tried for real: two monitors, Windows before 24H2, an Explorer restart, a shutdown, a sign-in, sleep, screen off. Setup.bat was not run as a whole.
- Speeds were measured on battery while Windows Defender was scanning; they vary by a third.
- A frozen (not crashed) process is not noticed.
- Everything is drawn on the Intel chip; the RTX is left to Ollama.

## After the plan: dragging the desktop (2026-12-21)
Left-drag on an empty spot moves the wallpaper's view (`desktop/hand.py`, tray switch, on by default). Tested for real with
`tools/drag_check.py` with hidden desktop icons; telling icons apart was tested on the same Windows control in a test window. 173 tests.

## Next
All planned phases are done. New wishes come from the user.
