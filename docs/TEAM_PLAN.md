# PIXEL CITY: team plan

One phase at a time. **When a phase passes its tests, stop and report to the user. Do not start the next
phase until the user says so.** The split is a starting point based on typical strengths; the user can change it.

## Who owns what

| Agent | Role | Owns |
|---|---|---|
| **Claude** | The 3D pixel world and its mechanics | `world/`, `sim/` (time, weather, citizens, needs, movement, pathfinding, building, economy rules, ecosystem, disasters), `render/`, action validation, integration of each phase |
| **ChatGPT** | Minds and words | `ai/` (Ollama client, model detection, decision queue, prompts, JSON schemas), `mind/` (personality text, memory, conversation, dialect, culture, politics reasoning) |
| **Gemini** | Eyes: art and observation | new voxel models in `render/models/` (people, houses, animals), visual review of screenshots, `dashboard/` (map, citizen explorer, history, charts) |
| **Copilot** | Windows and safety net | `desktop/` (wallpaper host, tray, autostart, monitors), tests, database migrations and indexes, performance monitor, packaging |

Edit another owner's files only for a small fix, and note it in PROGRESS.md.

## Phases

| # | Phase | Claude | ChatGPT | Gemini | Copilot |
|---|---|---|---|---|---|
| 1 | Empty world **(done)** | all of it | - | - | - |
| 2 | First inhabitants **(done, by Gemini)** | citizen data, needs, lifecycle clock, pathfinding, daily activities, relationships, drawing people | personality traits, names, how traits weigh decisions | voxel people (ages, clothes, walk frames) | migration for citizens, population performance tests |
| 3 | Ollama intelligence **(done, by Claude)** | action validator, applying approved actions | Ollama client, queue, limits, cache, schemas, memory, conversations | speech bubbles | fake-Ollama test server, failure tests |
| 4 | Settlements **(done, by Gemini)** | gathering, construction rules, farming, community detection, roads | reasons and debates about what to build | voxel buildings by material and stage, night windows | building tables, save/load tests |
| 5 | Civilization **(done, by Gemini)** | economy, trade, professions, territory rules | culture, leadership, politics, government, law | banners, styles per culture, dashboard | economy conservation tests |
| 6 | Living environment **(done, by Gemini)** | wildlife, regrowth, disasters, consequences | how people interpret and remember disasters | animal models, disaster effects | long-run balance tests |
| 7 | Generations and history **(done, by Gemini)** | birth, ageing, death, inheritance | stories, collective memory, summaries | history and family-tree views | history indexes, 100-year run |
| 8 | Live wallpaper **(done, by Claude)** | renderer process split, quality levels | - | settings look | WorkerW host, tray, autostart, multi-monitor |
| 9 | Final optimization **(done, by Claude)** | simulation and render LOD | AI scheduling | final art pass | crash recovery, installer, full test run |

Order inside a phase: Claude defines the data and rules, the others build on them in parallel, Claude integrates and runs all tests.

## Rules nobody may break (from the user's specification)

1. The user only observes. No button may place, assign or command anything.
2. Nothing about civilization is scripted: no guaranteed villages, countries or endings, no milestones by date.
3. Citizens never know they are simulated. Prompts must not mention it.
4. The language model only *proposes*, as JSON. Every proposal goes through the validator before it touches the world.
5. Everything works offline, and works in a reduced mode without Ollama.
6. No LLM calls for walking, needs, weather, animation or drawing. Never wait for the LLM on the render or simulation thread.
7. Resources are finite: take them with `World.take()`, never create them from nothing.
8. The look is **3D voxel pixel art**. No flat sprites in the world.
9. Simulation code never imports rendering code (a test enforces this).
10. Never claim something works without running it.
