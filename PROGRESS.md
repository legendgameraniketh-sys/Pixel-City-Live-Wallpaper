# big world (PIXEL CITY): progress

Shared notes for every AI agent working on this project (Claude, ChatGPT, Gemini, Copilot).
Read this first. When you finish a task, update it.

## Done
- **Phase 1, empty world (Claude, 2026-12-20)**: 3D voxel pixel world, day/night, seasons, weather, saves, viewer, tests.
- **Phase 2, first inhabitants (Gemini, 2026-12-20)**:
  - `pixel_city/mind/`: procedural names (`names.py`), personality traits, descriptions, affinity, and offline activity weighting (`personality.py`).
  - `pixel_city/sim/pathfinding.py`: bounded A* over walkable land (respects water and climb limits, avoids corner-cutting).
  - `pixel_city/sim/citizens.py`: `Citizen`, `CitizenView`, `CitizensSystem` (needs, lifecycle clock & age stages, daily activities, finite food foraging via `World.take()`, relationships, deterministic RNG state saved/loaded). `STEP = 120.0` s.
  - `pixel_city/sim/engine.py`, `pixel_city/session.py`: citizens integrated into `Engine` and immutable `Snapshot`; `Session.create()` spawns first inhabitants and records them after the world-creation event.
  - `pixel_city/persistence/store.py`: migration v2 adding `citizens` and `relationships` tables with indexes; atomic sync on save and `citizen_rows()` query helper.
  - `pixel_city/render/models/person.py`, `shaders.py`, `renderer.py`: 3D voxel people (`child`, `adult`, `elder`) with walk frames (`idle`, `left`, `right`), per-instance skin/hair/cloth colours, shadows, and matching pixel shading.
  - `pixel_city/app.py`: HUD shows population count; camera initially focuses on the first inhabitants' camp.
  - `tests/test_citizens.py`: 8 tests covering minds, age stages, pathfinding, finite food foraging, save/reload exactness, v1->v2 DB migration, voxel people rendering, and 120-citizen performance smoke test.
  - Visual check: `screenshots/phase2-people.png` verified (clean 3D voxel silhouettes, shadows, outlines).

- **Phase 3, Ollama intelligence (Claude, 2026-12-20; the user said to continue, so also ChatGPT's and Gemini's share)**:
  - `ai/ollama.py` (local client, model detection), `ai/prompts.py` (prompts + JSON schemas), `ai/thinker.py` (one background worker: rate limit, retry, cache, back-off).
  - `mind/memory.py` (short/long memory, recall, digests), `sim/minds.py` (moods, goals, who talks, **validator**), `render/bubbles.py`.
  - Migration v3: `conversations`, `thoughts`. Old saves open fine.
  - Repaired from earlier phases: most people starved within 5 days; people jumped instead of walking; friendships maxed out in hours; `World.walkable` was very slow; fish now swim (`sim/waters.py`) and can be caught from the bank.

- **Phase 4, settlements (Gemini, 2026-12-20)**:
  - `pixel_city/sim/settlements.py`: finite gathering (`wood`/`stone`/`clay` via `World.take()`), construction rules & stages (`site` -> `frame` -> `done`) for `campfire`, `shelter`, `hut`, `storage`, `farm`, `well`, seasonal/weather-aware farming & harvesting, emergent desire-path roads from citizen foot traffic, and spatial community detection into named settlements. `STEP = 300.0` s.
  - `pixel_city/sim/engine.py`: integrated `SettlementsSystem` and immutable `BuildingView`, `SettlementView`, `roads` on `Snapshot`.
  - `pixel_city/persistence/store.py`: appended migration v4 adding `buildings`, `roads`, and `settlements` tables with indexes; atomic sync on save and `building_rows()` helper.
  - `pixel_city/render/models/building.py`, `shaders.py`, `renderer.py`: 3D voxel building models by kind & stage (`site`/`frame`/`done`), thin packed-earth road slabs, shadows, flickering campfire embers, and glowing warm night windows.
  - `pixel_city/ai/prompts.py`, `pixel_city/sim/minds.py`: updated `LIFE` prompt context so Ollama knows about buildings, campfires, storage, wells, and farms; added settlement conversation subjects.
  - `pixel_city/app.py`: HUD shows built count and first settlement name when formed.
  - `tests/test_settlements.py`: 7 tests covering finite gathering/construction, emergent settlements & roads, community clustering, farming, save/reload exactness, v3->v4 DB migration, and day/night voxel rendering.
  - Small fix in `tests/test_minds.py`: updated `test_phase2_save_opens_and_gains_minds` to drop the new v4 tables when simulating a v2 save.
  - Visual check: `screenshots/phase4-day.png` and `screenshots/phase4-night.png` verified.

- **Phase 5, civilization (Gemini, 2026-12-20)**:
  - `pixel_city/sim/civilization.py`: strictly conserved atomic `transfer_good()` and `swap_goods()` barter trades, emergent `professions`, `Polity` (culture values/customs, `style` index, leadership from trust/experience/traits, emergent `band`/`council`/`chiefdom` government, inferred laws/norms, soft territory radius). `STEP = 600.0` s.
  - `pixel_city/sim/engine.py`: integrated `CivilizationSystem` and immutable `banners` + `civ` (`CivSummary`) on `Snapshot`.
  - `pixel_city/persistence/store.py`: appended migration v5 adding `cultures`, `professions`, and `trades` tables; atomic sync on save and `trade_rows()` helper.
  - `pixel_city/render/models/banner.py`, `pixel_city/render/renderer.py`: 3D voxel culture banners (2 flutter frames, 6 distinct heraldic colour styles) reusing `PEOPLE_VS`/`PEOPLE_FS` with shadows.
  - `pixel_city/dashboard.py`, `pixel_city/app.py`: read-only observer dashboard overlay toggled with `F4`.
  - `pixel_city/ai/prompts.py`: updated `LIFE` prompt context for barter, roles, customs, norms, and respected elders/leaders.
  - `tests/test_civilization.py`: 5 tests covering strict economy conservation, culture/leadership/government/laws/territory, save/reload & v5 tables, v4->v5 DB migration, and banner/dashboard rendering.
  - Small fix in `tests/test_minds.py`: updated `test_phase2_save_opens_and_gains_minds` to drop v5 tables when simulating a v2 save.
  - Visual check: `screenshots/phase5-banner.png` verified.

- **Phase 6, living environment (Gemini, 2026-12-20)**:
  - `pixel_city/sim/ecosystem.py`: autonomous wildlife (`deer`, `sheep`, `fox` roaming walkable biome tiles), bounded seasonal regrowth (per-tile caps so food/wood never exceed natural biome capacity; pauses in winter/drought), weather-driven disasters (`wildfire`, `drought`, `cold_snap`, `storm_damage`) with real consequences and first-person citizen `Memory` entries + mood shifts. `STEP = 600.0` s.
  - `pixel_city/sim/engine.py`: integrated `EcosystemSystem` and immutable `animals` + `disasters` on `Snapshot`.
  - `pixel_city/render/models/animal.py`, `pixel_city/render/renderer.py`: 3D voxel models (`deer`, `sheep`, `fox`) with `idle`/`walk` gait frames reusing `PEOPLE_VS`/`PEOPLE_FS` with shadows; atmospheric haze/horizon tints during active `drought`, `cold_snap`, and `wildfire` events.
  - `pixel_city/ai/prompts.py`, `pixel_city/sim/minds.py`, `pixel_city/dashboard.py`: updated `LIFE` context for wildlife, regrowth, and disasters; added wildlife/hazard conversation subjects; dashboard displays wildlife count and active hazards.
  - `tests/test_ecosystem.py`: 6 tests covering wildlife movement, bounded seasonal regrowth, disaster consequences & citizen memories, 14-day balance smoke test, save/reload exactness, and voxel animal rendering.
  - Visual check: `screenshots/phase6-wildlife.png` verified.

- **Phase 7, generations and history (Gemini, 2026-12-20)**:
  - `pixel_city/sim/generations.py`: births (blended traits, parent lineage links, population carrying cap), ageing/natural death (`old_age`, `starvation`), **strictly conserved inheritance** (food, materials, and building ownership pass to closest kin/heir), family tree `LineageNode` records, collective memory `chronicle`, and immutable `HistoryView`. `STEP = clock.DAY` (keeps 100-year runs fast).
  - `pixel_city/sim/engine.py`: integrated `GenerationsSystem` and `history` on `Snapshot`.
  - `pixel_city/persistence/store.py`: appended migration v6 adding `lineage` and `chronicle` tables with indexes; atomic sync on save and `lineage_rows()` / `chronicle_rows()` helpers.
  - `pixel_city/dashboard.py`, `pixel_city/app.py`: read-only **Chronicle & Family Tree** view toggled with `F5`.
  - Small fix in `pixel_city/sim/ecosystem.py`: replaced per-instance `_food_cap`/`_wood_cap` arrays with stateless regrowth bounds (`food[mask]` / `wood[tree_mask]` only raised below cap) so save/reload stays bit-for-bit identical across restarts.
  - `tests/test_generations.py`: 5 tests covering births & lineages, death & strict conserved inheritance, **100-year simulation run**, save/reload & v6 tables, and v5->v6 DB migration.
  - Small fix in `tests/test_minds.py`: updated `test_phase2_save_opens_and_gains_minds` to drop v6 tables when simulating a v2 save.

- **Phase 8, live wallpaper (Claude, 2026-12-20; also Copilot's and Gemini's share)**:
  - New package `pixel_city/desktop/` (host, link, wall, wallpaper, tray, autostart, winapi), `PixelCityWallpaper.bat`, `PixelCity.pyw`.
  - `app.py`: shared `open_gl`, `company`, `make_renderer`; F9; the viewer also works on a `RemoteSession`. `thinker.hushed` makes the model rest.
  - `tests/test_desktop.py` (20 tests), `tools/wallpaper_check.py` (real desktop), `tools/icon.py`. All 147 tests pass.

- **Phase 9, final optimization (Claude, 2026-12-21)**: lag at high quality fixed, faster simulation, lighter saves, crash recovery
  (`desktop/keeper.py`), installer (`Setup.bat`), catch-up after sleep, model frees the graphics card. `tests/test_endurance.py`. 166 tests pass.
  Details in `DEVELOPMENT_PROGRESS.md`.

- **Drag the desktop (Claude, 2026-12-21, user's wish)**: `desktop/hand.py`, `tests/test_hand.py`, `tools/drag_check.py`. 173 tests pass.
  The helper answers every mouse event over the desktop: keep it small and never do slow work in it.

## Next
- All 9 phases are done. Wait for the user's wishes. Untested situations are listed under Phase 9 in `DEVELOPMENT_PROGRESS.md`.

## Important files
- `docs/TEAM_PLAN.md`: who does what, and the rules from the user's spec. Read it.
- `docs/ARCHITECTURE.md`: modules and how to add engines, models, tables.
- `DEVELOPMENT_PROGRESS.md`: status, known limits. `README.md`: how to run.

## Notes for the next agent
- After changing drawing code run `tools/bench.py` and compare `tools/shots.py` pictures; after changing `sim/` run `tools/soak.py`.
- The host must end with code 0 on a proper quit, or the keeper starts it again.
- Simulation state a viewer needs must be in `Snapshot` or `World.layers`; a remote viewer has nothing else (no `engine.x`).
- After touching `desktop/`, run `tools/wallpaper_check.py`: unit tests cannot see whether the wallpaper is visible.
- Autostart is the user's own choice: never switch it on for them. Tests use another name in the registry.
- The user wants a **3D pixel** look, not 2D.
- Use `.venv\Scripts\python`. Run `-m pytest` before and after your work.
- Judge visuals by looking: `tools/shots.py [seed] [scene]` writes to `screenshots/`.
- Ollama runs with `gemma3:4b`. `tools/talk_check.py [jobs] [seed] [hour]` lets the real model drive a world and prints the talk. **Read the talk after changing a prompt**: tests cannot judge it.
- Text fields in JSON schemas need a `pattern` (see `_text` in prompts.py). Without it the model closes lines with curly quotes and rambles on.
- Tests use a fake Ollama server; they never need the real one. Use `ai_enabled=False` or `--no-ai` elsewhere.
- When you add buildings, farms or animals, update `LIFE` in prompts.py, or people will deny they exist.
- `projects/` is git-ignored by the parent repo, so this folder has no version history: back up before big changes.
- `Citizen.dump()` must NOT round floats, otherwise save/reload diverges on future simulation steps.
- `test_sim.py` uses separate world copies in `test_result_does_not_depend_on_how_time_is_sliced` because citizens consume finite food; `test_weather_obeys_physics_through_three_years` keeps only the weather system for speed.
