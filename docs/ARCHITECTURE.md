# Architecture

```
Runner thread                      main thread (window, later wallpaper)
Engine.advance() --Snapshot------> Renderer.render()
   |  World arrays --chunk_version-> re-meshes only changed chunks
   +--> Store.save() (SQLite, one transaction)
```

| Module | Job |
|---|---|
| `config.py` | `settings.json`, limits |
| `world/generator.py` | land, rivers and lakes (priority-flood drainage), climate, biomes, soil, plants, ores |
| `world/world.py` | `World`: arrays indexed `[y, x]`; change it only via `set_veg`, `take` or new methods that call `touch()` |
| `world/defs.py` | ids stored in saves: append only |
| `sim/clock.py` | calendar, seasons, sun; time is one float: simulated seconds |
| `sim/weather.py` | fronts plus temperature, humidity, wetness, snow, ice |
| `sim/engine.py` | fixed-step scheduler, events, snapshots, catch-up, `Runner` |
| `persistence/store.py` | schema migrations, atomic save, backups, recovery, one-process lock |
| `session.py` | create / open / save / close a world; has no window |
| `render/terrain.py`, `voxels.py` | numpy meshing of land and voxel models |
| `render/renderer.py`, `shaders.py` | shadow map, low-resolution scene, outline and dither, pixel-perfect upscale |
| `render/lighting.py`, `palette.py`, `camera.py` | sun/moon/sky, seasonal colours, orbit camera |
| `app.py` | viewer window, controls, HUD, performance line |
| `desktop/host.py` | wallpaper process: owns the Session, tray wishes, starts and restarts drawing processes |
| `desktop/hand.py` | small process that watches the mouse over the desktop; drags reach `wall.py` through shared memory |
| `desktop/keeper.py` | tiny parent of the host; restarts it after a crash. Exit codes 0, 2 and 4 mean "do not restart" |
| `desktop/shortcuts.py` | Start menu entries for `Setup.bat` |
| `desktop/link.py` | named pipe: `LinkServer` (host) and `RemoteSession` (looks like a Session to a viewer) |
| `desktop/wall.py` | drawing process for one area of the desktop |
| `desktop/wallpaper.py` | place behind the icons, "is it covered?", screen areas |
| `desktop/tray.py`, `autostart.py`, `winapi.py` | tray and shutdown messages, Run key, ctypes declarations |

## Live wallpaper
```
host (Session, Runner, Thinker, tray) --pipe: Snapshot + changed chunks--> wall (one per screen), window
                                      <--pace of time, pause, "seen"------
```
`saves/host.json` holds the pipe's address and key while a host runs. Windows 11 24H2 only shows a wallpaper window that gets
`WS_EX_LAYERED` **after** `SetParent`; `tools/wallpaper_check.py` checks that it is really visible.

## How a thought becomes real
`Thinker` (own thread) -> `minds.next_job()` picks what matters most now -> `prompts.build()` -> Ollama -> `minds.apply()`
validates everything, then acts, or raises `Rejected` (one retry, then `abandon()`). The engine lock is never held while the model
writes. To add a kind of thought `x`: yield a Job in `next_job`, write `_open_x`, `_apply_x`, a prompt, and tests for bad answers.

## Adding a simulation engine
Write a class with `name`, `period` (simulated seconds), `step(engine, t)`, `dump()`, `load(data)` and call `Engine.add()`
before `Engine.load()`. It is then scheduled, saved and restored. Use your own saved random generator, so results stay
reproducible. Log noteworthy things with `engine.record()`. An exception in one engine is logged; the world keeps going.

## Adding a plant or prop
Append to `Veg`, write a voxel function in `render/voxels.py`, register it in `library()`. Colours go in `palette.py`.

## Adding a database table
Append one SQL script to `MIGRATIONS` in `store.py`; never edit old entries. A backup is made before migrating.

## Decisions
- **Real 3D with ModernGL, not pygame sprites**: the user asked for 3D pixel art. The scene is drawn at 1/3 resolution and
  surfaces are coloured on a world-space texel grid, so it reads as pixel art from every angle.
- **Coordinates**: tile x = east, tile y = south = 3D z. Height is up, 0.5 tile per level. Sea level is 0.
- **Fixed steps**: results do not depend on frame rate or speed.
- **28-day seasons**, so a year is 112 days. New worlds start at the PC's local time of day.
