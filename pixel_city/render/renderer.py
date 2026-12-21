"""Draws a world. Read-only: takes the World's arrays and an immutable Snapshot, never changes either.

Works on any ModernGL 3.3 context, so the window, the wallpaper host and headless tests share it.
"""
from __future__ import annotations

import math
import time

import moderngl
import numpy as np

from ..sim import clock
from ..world.generator import distance_to
from ..world.world import CHUNK, World
from . import shaders as S
from .camera import Camera, look_at, ortho
from .lighting import light_at
from .models.animal import ANIMAL_COLOURS, animal_library
from .models.banner import BANNER_STYLES, banner_model
from .models.building import (FIRE_LIT, PART_COLOURS, WINDOW_LIT,
                              building_library)
from .models.person import (BOOTS_COLOUR, CLOTH_COLOURS, HAIR_COLOURS,
                            HAIR_ELDER_COLOURS, SKIN_COLOURS, people_library)
from .palette import M, blended
from .terrain import (INSTANCE, LEVEL, SMALL, chunk_mesh, chunk_plants,
                      open_sea, surface_height)
from .voxels import halve, library, model_mesh

CLOUDS = 44
CLOUD_SPAN = 300.0
PLANT_MARGIN = 1.5          # tiles the view may move before plants are sorted again
SHADOW_BACK = 0.3           # tiles
SHADOW_EVERY = 0.12         # seconds
MESH_PER_FRAME = 6          # changed chunks rebuilt per frame, so edits never cause a hitch
PERSON_INSTANCE = np.dtype([
    ("pos", "<f4", 3),
    ("turn", "<f4"),
    ("skin", "<f4", 3),
    ("hair", "<f4", 3),
    ("cloth", "<f4", 3),
])
BUILDING_INSTANCE = np.dtype([("pos", "<f4", 3), ("lit", "<f4")])


def _packed(values: dict) -> dict:
    """Arrays as the graphics card wants them: (bytes, bytes per row or 0). Done once for all programs of a frame."""
    out = {}
    for name, v in values.items():
        if isinstance(v, np.ndarray):
            v = v.astype("f4")
            square = v.shape == (4, 4)
            v = ((v.T if square else v).tobytes(), 0 if square or v.ndim < 2 else v.shape[1] * 4)
        out[name] = v
    return out


def _set(program, values: dict) -> None:
    """Uniforms by name; those a program does not have, or that did not change, are skipped."""
    if program.extra is None:
        program.extra = {name: [program[name], None] for name in program}
    known = program.extra
    for name, value in _packed(values).items():
        slot = known.get(name)
        if slot is None or slot[1] == value:
            continue
        slot[1], u = value, slot[0]
        if isinstance(value, tuple) and isinstance(value[0], bytes):
            data, row = value
            u.write(data[:u.array_length * row] if row else data)     # the GLSL compiler may shorten an array
        else:
            u.value = value


class Renderer:
    def __init__(self, ctx: moderngl.Context, world: World, pixel_size=3, shadow_size=2048):
        self.ctx, self.world, self.pixel_size = ctx, world, pixel_size
        self.camera = Camera(world)
        self.clock = 0.0                       # animation time, real seconds
        self.drift = np.zeros(2)
        self.flash = 0.0
        self._rng = np.random.default_rng()
        self.stats = {}

        prog = ctx.program
        self.p_land = prog(vertex_shader=S.TERRAIN_VS, fragment_shader=S.TERRAIN_FS)
        self.p_water = prog(vertex_shader=S.TERRAIN_VS, fragment_shader=S.WATER_FS)
        self.p_land_depth = prog(vertex_shader=S.TERRAIN_VS, fragment_shader=S.DEPTH_FS)
        self.p_plant = prog(vertex_shader=S.PLANT_VS, fragment_shader=S.PLANT_FS)
        self.p_plant_depth = prog(vertex_shader=S.PLANT_VS, fragment_shader=S.DEPTH_FS)
        self.p_people = prog(vertex_shader=S.PEOPLE_VS, fragment_shader=S.PEOPLE_FS)
        self.p_people_depth = prog(vertex_shader=S.PEOPLE_VS, fragment_shader=S.DEPTH_FS)
        self.p_building = prog(vertex_shader=S.BUILDING_VS, fragment_shader=S.BUILDING_FS)
        self.p_building_depth = prog(vertex_shader=S.BUILDING_VS, fragment_shader=S.DEPTH_FS)
        self.p_particle = prog(vertex_shader=S.PARTICLE_VS, fragment_shader=S.PARTICLE_FS)
        self.p_sky = prog(vertex_shader=S.SCREEN_VS, fragment_shader=S.SKY_FS)
        self.p_post = prog(vertex_shader=S.SCREEN_VS, fragment_shader=S.POST_FS)
        self.p_blit = prog(vertex_shader=S.SCREEN_VS, fragment_shader=S.BLIT_FS)
        self.programs = (self.p_land, self.p_water, self.p_land_depth, self.p_plant,
                         self.p_plant_depth, self.p_people, self.p_people_depth,
                         self.p_building, self.p_building_depth, self.p_particle)
        self.v_particle = ctx.vertex_array(self.p_particle, [])
        self.v_sky, self.v_post, self.v_blit = (ctx.vertex_array(p, []) for p in (self.p_sky, self.p_post, self.p_blit))
        for p in self.programs:
            _set(p, {"deciduous": (M["oak_light"], M["blossom_dark"]), "foliage": (M["pine_light"], M["bush"]),
                     "PETAL": M["petal"], "DIRT": M["dirt"], "DIRT2": M["dirt_dark"], "CLIFF": M["cliff"],
                     "CLIFF2": M["cliff_dark"], "SAND": M["sand_side"], "world_size": float(world.size),
                     "shadow_map": 0, "tiles": 1, "shore": 2})
        _set(self.p_people, {"boots_col": BOOTS_COLOUR, "wood_col": (0.22, 0.12, 0.06)})
        _set(self.p_building, {
            "b_cols": np.array([PART_COLOURS[i] for i in range(1, 9)], np.float32),
            "win_lit": WINDOW_LIT,
            "fire_lit": FIRE_LIT,
        })
        _set(self.p_post, {"scene": 0, "depth_map": 1})

        self.shadow = ctx.depth_texture((shadow_size, shadow_size))
        self.shadow.compare_func = "<="
        self.shadow.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.shadow_fbo = ctx.framebuffer(depth_attachment=self.shadow)
        self._shadow_key, self._shadow_at = None, 0.0
        self._cloud_seeds = np.random.default_rng(world.seed).random((CLOUDS, 5))
        self.light_proj = np.eye(4)

        self._quads = 0
        self.index = None
        self._grow_index(8192)
        self._build_models()
        self._build_world()
        self.low = None

    # ---- geometry ----------------------------------------------------------
    def _grow_index(self, quads: int) -> None:
        if quads <= self._quads:
            return
        self._quads = quads
        base = np.arange(quads, dtype=np.uint32)[:, None] * 4
        data = (base + np.array([0, 1, 2, 0, 2, 3], np.uint32)).tobytes()
        # Older vertex arrays keep their own reference to the smaller buffer they were made with.
        self.index = self.ctx.buffer(data)

    def _build_models(self) -> None:
        self.models, self.kinds = library()
        self.meshes = []
        small = {i for k in SMALL for i in self.kinds[int(k)]}
        self.small = small
        for m in self.models:
            lods = []
            for version in (m, halve(m)):
                v = model_mesh(version)
                self._grow_index(len(v) // 4)
                lods.append((self.ctx.buffer(v.tobytes()), len(v) // 4 * 6))
            self.meshes.append(lods)
        self.instances = [None] * len(self.models)
        self.plant_vaos = [None] * len(self.models)
        self.live, self.near = [0] * len(self.models), [0] * len(self.models)     # all, and those in view
        self.reach = [float(np.linalg.norm(m.grid.shape)) * m.voxel for m in self.models]

        self.people_models = people_library()
        self.people_meshes = {}
        self.people_bufs = {}
        self.people_vaos = {}
        self.people_live = {}
        for key, m in self.people_models.items():
            v = model_mesh(m)
            self._grow_index(len(v) // 4)
            self.people_meshes[key] = (self.ctx.buffer(v.tobytes()), len(v) // 4 * 6)
            self.people_bufs[key] = None
            self.people_vaos[key] = None
            self.people_live[key] = 0

        self.building_models = building_library()
        self.building_meshes = {}
        self.building_bufs = {}
        self.building_vaos = {}
        self.building_live = {}
        for key, m in self.building_models.items():
            v = model_mesh(m)
            self._grow_index(len(v) // 4)
            self.building_meshes[key] = (self.ctx.buffer(v.tobytes()), len(v) // 4 * 6)
            self.building_bufs[key] = None
            self.building_vaos[key] = None
            self.building_live[key] = 0

        self.banner_meshes = {}
        self.banner_bufs = {}
        self.banner_vaos = {}
        self.banner_live = {}
        for frame in (0, 1):
            v = model_mesh(banner_model(frame))
            self._grow_index(len(v) // 4)
            self.banner_meshes[frame] = (self.ctx.buffer(v.tobytes()), len(v) // 4 * 6)
            self.banner_bufs[frame] = None
            self.banner_vaos[frame] = None
            self.banner_live[frame] = 0

        self.animal_models = animal_library()
        self.animal_meshes = {}
        self.animal_bufs = {}
        self.animal_vaos = {}
        self.animal_live = {}
        for key, m in self.animal_models.items():
            v = model_mesh(m)
            self._grow_index(len(v) // 4)
            self.animal_meshes[key] = (self.ctx.buffer(v.tobytes()), len(v) // 4 * 6)
            self.animal_bufs[key] = None
            self.animal_vaos[key] = None
            self.animal_live[key] = 0

    def _upload(self, model: int, data: np.ndarray) -> None:
        self.live[model] = len(data)
        if not len(data):
            return
        buf = self.instances[model]
        if buf is None or buf.size < data.nbytes:
            for vaos in self.plant_vaos[model] or ():
                for vao in vaos:
                    vao.release()
            if buf:
                buf.release()
            buf = self.instances[model] = self.ctx.buffer(reserve=max(4096, data.nbytes * 3 // 2), dynamic=True)
            layout = (buf, "3f 1f 1f 1f/i", "at", "scale", "turn", "hue")
            self.plant_vaos[model] = [
                tuple(self.ctx.vertex_array(p, [(mesh, "3f 4u1", "in_pos", "in_data"), layout],
                                            index_buffer=self.index, skip_errors=True)
                      for p in (self.p_plant, self.p_plant_depth))
                for mesh, _ in self.meshes[model]]
        buf.orphan()
        buf.write(data.tobytes())

    def _build_world(self) -> None:
        n = self.world.chunk_version.shape[0]
        self.chunks = {}
        self.boxes = np.zeros((n * n, 2, 3))
        self._seen = np.full((n, n), -1)
        self.tiles = self.ctx.texture((self.world.size,) * 2, 4, dtype="u1")
        self.tiles.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self.shore = self.ctx.texture((self.world.size,) * 2, 1, dtype="f1")
        self.shore.repeat_x = self.shore.repeat_y = False
        sea = open_sea(self.world.size)
        self.sea_vao = self._land_vao(self.p_water, self.ctx.buffer(sea.tobytes()))
        self._visible_key = None
        self.refresh(limit=None)

    def _land_vao(self, program, vbo):
        return self.ctx.vertex_array(program, [(vbo, "3f 1f 4u1", "in_pos", "in_top", "in_data")],
                                     index_buffer=self.index, skip_errors=True)

    def refresh(self, limit: int | None = MESH_PER_FRAME) -> int:
        """Re-mesh chunks whose version changed since they were last drawn."""
        stale = np.argwhere(self._seen != self.world.chunk_version)
        if not len(stale):
            return 0
        n = self.world.chunk_version.shape[0]
        w = self.world
        for cy, cx in stale[:limit]:
            self._seen[cy, cx] = w.chunk_version[cy, cx]
            land, water = chunk_mesh(w, cx, cy)
            plants = chunk_plants(w, cx, cy, self.kinds)
            self._grow_index(max(len(land), len(water)) // 4)
            for obj in self.chunks.get((cy, cx), {}).get("gpu", ()):
                obj.release()
            lb = self.ctx.buffer(land.tobytes())
            entry = {"land": self._land_vao(self.p_land, lb), "depth": self._land_vao(self.p_land_depth, lb),
                     "n": len(land) // 4 * 6, "water": None, "plants": plants}
            entry["gpu"] = [entry["land"], entry["depth"], lb]
            if len(water):
                wb = self.ctx.buffer(water.tobytes())
                entry["water"], entry["wn"] = self._land_vao(self.p_water, wb), len(water) // 4 * 6
                entry["gpu"] += [entry["water"], wb]
            self.chunks[cy, cx] = entry
            g = w.ground[cy * CHUNK:(cy + 1) * CHUNK, cx * CHUNK:(cx + 1) * CHUNK]
            self.boxes[cy * n + cx] = ((cx * CHUNK - 1, g.min() * LEVEL - 1, cy * CHUNK - 1),
                                       ((cx + 1) * CHUNK + 1, max(g.max(), 0) * LEVEL + 4, (cy + 1) * CHUNK + 1))
        info = np.zeros((w.size, w.size, 4), np.uint8)
        info[..., 0], info[..., 1] = w.biome, w.moisture * 255
        info[..., 2] = np.clip(np.maximum(w.ground, w.water) + 64, 0, 255)
        self.tiles.write(info.tobytes())
        self.shore.write((np.clip(distance_to(~w.is_water, 8) / 8, 0, 1) * 255).astype(np.uint8).tobytes())
        self._visible_key = self._shadow_key = None
        return len(stale[:limit])

    # ---- visibility ------------------------------------------------------------
    def _in_view(self, matrix) -> np.ndarray:
        """Chunk ids whose bounding box touches the view volume."""
        planes = np.concatenate([matrix[3] + matrix[:3], matrix[3] - matrix[:3]])
        lo, hi = self.boxes[:, 0], self.boxes[:, 1]
        far = np.where(planes[:, None, :3] > 0, hi[None], lo[None])        # corner deepest inside each plane
        return np.flatnonzero(((far * planes[:, None, :3]).sum(-1) + planes[:, 3:4] > 0).all(0))

    def _gather_plants(self, ids, view) -> None:
        """Plants in view come first in each list; the rest only throws shadows into the picture."""
        n = self.world.chunk_version.shape[0]
        found = [[] for _ in self.models]
        far = self.camera.dist > 80
        for i in ids:
            for model, data in self.chunks[i // n, i % n]["plants"].items():
                if not (far and model in self.small):
                    found[model].append(data)
        planes = np.concatenate([view[3] + view[:3], view[3] - view[:3]])
        planes /= np.linalg.norm(planes[:, :3], axis=1, keepdims=True)
        for model in range(len(self.models) - len(self.kinds[-1])):
            if not found[model]:
                self.live[model] = self.near[model] = 0
                continue
            data = np.concatenate(found[model])
            reach = self.reach[model] * data["scale"]
            centre = data["pos"] + reach[:, None] * (0, 0.5, 0)
            seen = (centre @ planes[:, :3].T + planes[:, 3] > -(reach + PLANT_MARGIN)[:, None]).all(1)
            self.near[model] = int(seen.sum())
            self._upload(model, np.concatenate([data[seen], data[~seen]]))

    def _gather_people(self, citizens, t: float) -> None:
        buckets: dict[tuple[str, str], list] = {k: [] for k in self.people_models}
        for c in citizens:
            x, z, facing, moving, phase = c.at(t)
            frame = "idle" if not moving else "left" if math.sin(phase) >= 0 else "right"
            key = (c.stage if c.stage in ("child", "adult", "elder") else "adult", frame)
            y = surface_height(self.world, x, z)
            skin = SKIN_COLOURS[c.skin % len(SKIN_COLOURS)]
            hair_pool = HAIR_ELDER_COLOURS if c.stage == "elder" else HAIR_COLOURS
            hair = hair_pool[c.hair % len(hair_pool)]
            cloth = CLOTH_COLOURS[c.cloth % len(CLOTH_COLOURS)]
            buckets[key].append(((x, y, z), facing, skin, hair, cloth))
        for key, items in buckets.items():
            self.people_live[key] = len(items)
            if not items:
                continue
            data = np.array(items, PERSON_INSTANCE)
            buf = self.people_bufs[key]
            if buf is None or buf.size < data.nbytes:
                for vao in self.people_vaos[key] or ():
                    vao.release()
                if buf:
                    buf.release()
                buf = self.people_bufs[key] = self.ctx.buffer(
                    reserve=max(1024, data.nbytes * 2), dynamic=True)
                layout = (buf, "3f 1f 3f 3f 3f/i", "at", "turn", "skin_col", "hair_col", "cloth_col")
                mesh = self.people_meshes[key][0]
                self.people_vaos[key] = tuple(
                    self.ctx.vertex_array(p, [(mesh, "3f 4u1", "in_pos", "in_data"), layout],
                                          index_buffer=self.index, skip_errors=True)
                    for p in (self.p_people, self.p_people_depth)
                )
            buf.orphan()
            buf.write(data.tobytes())

    def _gather_banners(self, banners, wind_dir: float) -> None:
        frame = 1 if math.sin(self.clock * 2.2) >= 0 else 0
        other = 1 - frame
        self.banner_live[other] = 0
        self.banner_live[frame] = len(banners)
        if not banners:
            return
        items = []
        for b in banners:
            y = surface_height(self.world, b.x, b.y)
            cloth, trim, finial = BANNER_STYLES[b.style % len(BANNER_STYLES)]
            items.append(((b.x, y, b.y), wind_dir, trim, finial, cloth))
        data = np.array(items, PERSON_INSTANCE)
        buf = self.banner_bufs[frame]
        if buf is None or buf.size < data.nbytes:
            for vao in self.banner_vaos[frame] or ():
                vao.release()
            if buf:
                buf.release()
            buf = self.banner_bufs[frame] = self.ctx.buffer(
                reserve=max(1024, data.nbytes * 2), dynamic=True)
            layout = (buf, "3f 1f 3f 3f 3f/i", "at", "turn", "skin_col", "hair_col", "cloth_col")
            mesh = self.banner_meshes[frame][0]
            self.banner_vaos[frame] = tuple(
                self.ctx.vertex_array(p, [(mesh, "3f 4u1", "in_pos", "in_data"), layout],
                                      index_buffer=self.index, skip_errors=True)
                for p in (self.p_people, self.p_people_depth)
            )
        buf.orphan()
        buf.write(data.tobytes())

    def _draw_banners(self, which: int) -> int:
        total = 0
        for frame, n in self.banner_live.items():
            if n:
                count = self.banner_meshes[frame][1]
                self.banner_vaos[frame][which].render(vertices=count, instances=n)
                total += count // 3 * n
        return total

    def _gather_animals(self, animals) -> None:
        buckets: dict[tuple[str, str], list] = {k: [] for k in self.animal_models}
        for a in animals:
            frame = "walk" if (a.moving and math.sin(a.walk_phase + self.clock * 4.0) >= 0) else "idle"
            key = (a.species, frame)
            if key not in buckets:
                continue
            y = surface_height(self.world, a.x, a.y)
            body, accent, face = ANIMAL_COLOURS[a.species]
            buckets[key].append(((a.x, y, a.y), a.facing, accent, face, body))
        for key, items in buckets.items():
            self.animal_live[key] = len(items)
            if not items:
                continue
            data = np.array(items, PERSON_INSTANCE)
            buf = self.animal_bufs[key]
            if buf is None or buf.size < data.nbytes:
                for vao in self.animal_vaos[key] or ():
                    vao.release()
                if buf:
                    buf.release()
                buf = self.animal_bufs[key] = self.ctx.buffer(
                    reserve=max(1024, data.nbytes * 2), dynamic=True)
                layout = (buf, "3f 1f 3f 3f 3f/i", "at", "turn", "skin_col", "hair_col", "cloth_col")
                mesh = self.animal_meshes[key][0]
                self.animal_vaos[key] = tuple(
                    self.ctx.vertex_array(p, [(mesh, "3f 4u1", "in_pos", "in_data"), layout],
                                          index_buffer=self.index, skip_errors=True)
                    for p in (self.p_people, self.p_people_depth)
                )
            buf.orphan()
            buf.write(data.tobytes())

    def _draw_animals(self, which: int) -> int:
        total = 0
        for key, n in self.animal_live.items():
            if n:
                count = self.animal_meshes[key][1]
                self.animal_vaos[key][which].render(vertices=count, instances=n)
                total += count // 3 * n
        return total

    def _draw_people(self, which: int) -> int:
        total = 0
        for key, n in self.people_live.items():
            if n:
                count = self.people_meshes[key][1]
                self.people_vaos[key][which].render(vertices=count, instances=n)
                total += count // 3 * n
        return total

    def _gather_buildings(self, buildings, roads) -> None:
        buckets: dict[tuple[str, str], list] = {k: [] for k in self.building_models}
        for b in buildings:
            key = (b.kind, b.stage)
            if key not in buckets:
                continue
            x, z = b.x + 0.5, b.y + 0.5
            y = surface_height(self.world, x, z)
            buckets[key].append(((x, y, z), 1.0 if b.lit else 0.0))
        road_key = ("road", "done")
        for rx, ry in roads:
            x, z = rx + 0.5, ry + 0.5
            y = surface_height(self.world, x, z) - 0.105   # thin packed-earth tread just above ground
            buckets[road_key].append(((x, y, z), 0.0))
        for key, items in buckets.items():
            self.building_live[key] = len(items)
            if not items:
                continue
            data = np.array(items, BUILDING_INSTANCE)
            buf = self.building_bufs[key]
            if buf is None or buf.size < data.nbytes:
                for vao in self.building_vaos[key] or ():
                    vao.release()
                if buf:
                    buf.release()
                buf = self.building_bufs[key] = self.ctx.buffer(
                    reserve=max(1024, data.nbytes * 2), dynamic=True)
                layout = (buf, "3f 1f/i", "at", "lit")
                mesh = self.building_meshes[key][0]
                self.building_vaos[key] = tuple(
                    self.ctx.vertex_array(p, [(mesh, "3f 4u1", "in_pos", "in_data"), layout],
                                          index_buffer=self.index, skip_errors=True)
                    for p in (self.p_building, self.p_building_depth)
                )
            buf.orphan()
            buf.write(data.tobytes())

    def _draw_buildings(self, which: int) -> int:
        total = 0
        for key, n in self.building_live.items():
            if n:
                if which == 1 and key == ("road", "done"):
                    continue     # flat road treads cast no shadow
                count = self.building_meshes[key][1]
                self.building_vaos[key][which].render(vertices=count, instances=n)
                total += count // 3 * n
        return total

    def _gather_clouds(self, cover: float) -> None:
        r = self._cloud_seeds
        a = np.zeros(CLOUDS, INSTANCE)
        centre = self.camera.target[[0, 2]]
        lo = centre - CLOUD_SPAN / 2
        xz = lo + np.mod(r[:, :2] * CLOUD_SPAN + self.drift - lo, CLOUD_SPAN)
        edge = np.clip((CLOUD_SPAN / 2 - np.abs(xz - centre).max(1)) / 20, 0, 1)      # shrink before wrapping
        amount = np.clip((0.08 + 0.92 * cover) * CLOUDS - np.arange(CLOUDS), 0, 1) * edge
        a["pos"] = np.stack([xz[:, 0], 25 + r[:, 2] * 7, xz[:, 1]], 1)
        a["scale"], a["turn"] = amount * (0.7 + 0.7 * r[:, 3]), np.floor(r[:, 4] * 4) * np.pi / 2
        a = a[amount > 0.02]
        ids = self.kinds[-1]
        for k, model in enumerate(ids):
            self._upload(model, a[k::len(ids)])

    # ---- frame --------------------------------------------------------------------
    def _targets(self, size) -> None:
        low = (max(1, math.ceil(size[0] / self.pixel_size)), max(1, math.ceil(size[1] / self.pixel_size)))
        if self.low == low:
            return
        if self.low:
            for o in (self.scene_fbo, self.final_fbo, self.scene, self.depth, self.final):
                o.release()
        self.low = low
        self.scene, self.depth = self.ctx.texture(low, 4, dtype="f2"), self.ctx.depth_texture(low)
        self.depth.compare_func = ""
        self.final = self.ctx.texture(low, 4)
        self.scene_fbo = self.ctx.framebuffer([self.scene], self.depth)
        self.final_fbo = self.ctx.framebuffer([self.final])

    def advance(self, dt: float, weather, cinematic=True, focus=None) -> None:
        """Animation only; has no influence on the simulation."""
        self.clock = (self.clock + dt) % 4096
        self.camera.update(dt, cinematic, focus)
        d = weather.wind_dir
        self.drift += np.array((math.cos(d), math.sin(d))) * (0.25 + 2.2 * weather.wind) * dt
        self.flash *= math.exp(-dt * 7)
        if weather.description == "Thunderstorm" and self._rng.random() < dt * 0.10:
            self.flash = 1.6

    def render(self, target: moderngl.Framebuffer, size, snapshot) -> None:
        began = time.perf_counter()
        self.refresh()
        self._targets(size)
        ctx, cam, weather, t = self.ctx, self.camera, snapshot.weather, snapshot.now()
        light = light_at(t, weather)
        view = cam.matrix(self.low[0] / self.low[1])
        seasons = clock.season_weights(t)
        quarter = clock.year_phase(t) * 4
        if quarter < 0.25:
            leaves = 0.6 + quarter * 1.6                   # budding
        elif quarter < 2.45:
            leaves = 1.0
        else:
            leaves = max(0.04, 1 - (quarter - 2.45) / 0.6)
        if quarter > 3.6:
            leaves = 0.04 + (quarter - 3.6) * 1.4

        fog = weather.fog + 0.35 * weather.precipitation
        # Subtle atmospheric disaster tint (drought = warm dry haze; cold snap = crisp blue chill)
        horizon = light.horizon.copy()
        haze = (0.0007 + 0.0007 * weather.humidity) + fog * 0.55 / (cam.dist + 12)
        for d in snapshot.disasters:
            if d.kind == "drought":
                horizon = horizon * 0.8 + np.array((0.85, 0.72, 0.48), np.float32) * 0.2
                haze += 0.0018
            elif d.kind == "cold_snap":
                horizon = horizon * 0.8 + np.array((0.62, 0.74, 0.90), np.float32) * 0.2
                haze += 0.0015
            elif d.kind == "wildfire":
                horizon = horizon * 0.82 + np.array((0.85, 0.48, 0.25), np.float32) * 0.18
                haze += 0.0020

        common = {
            "view_proj": view, "eye": cam.eye, "time": self.clock, "pal": blended(seasons),
            "wind": np.array((math.cos(weather.wind_dir), math.sin(weather.wind_dir))) * weather.wind,
            "light_dir": light.direction, "light_colour": light.colour, "sky_light": light.sky,
            "bounce_light": light.bounce, "horizon": horizon, "zenith": light.zenith,
            "haze": haze, "snow": weather.snow,
            "wetness": weather.wetness, "flash": self.flash, "ice": weather.ice, "leaves": leaves,
            "view_dist": cam.dist, "cloud_alpha": 0.45 + 0.5 * weather.cloud, "focus": cam.target,
            "reach": max(16.0, cam.dist * 0.7), "cloud": False, "drift": self.drift, "cover": weather.cloud}
        lod = 1 if cam.dist > 62 else 0
        self.view = view

        visible = self._in_view(view)
        key = (visible.tobytes(), cam.dist > 80, *np.round(np.array((*cam.eye, *cam.target)) / (PLANT_MARGIN / 2)))
        if key != self._visible_key:
            self._visible_key = key
            self._gather_plants(visible, view)
        self._gather_clouds(weather.cloud)
        self._gather_people(snapshot.citizens, t)
        self._gather_buildings(snapshot.buildings, snapshot.roads)
        self._gather_banners(snapshot.banners, weather.wind_dir)
        self._gather_animals(snapshot.animals)
        ctx.enable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        self._shadows(light, common, visible, lod)
        common["light_proj"] = self.light_proj
        common["reveal"] = self._reveal(snapshot, t)
        common = _packed(common)
        for p in (self.p_land, self.p_water, self.p_plant, self.p_people, self.p_building, self.p_particle):
            _set(p, common)

        self.scene_fbo.use()
        self.scene_fbo.clear(depth=1.0)
        self.shadow.use(0), self.tiles.use(1), self.shore.use(2)
        ctx.disable(moderngl.DEPTH_TEST)
        _set(self.p_sky, {"horizon": light.horizon, "zenith": light.zenith, "eye": cam.eye,
                          "inverse_vp": np.linalg.inv(view), "stars": light.night * (1 - weather.cloud)})
        self.v_sky.render(moderngl.TRIANGLES, 3)
        ctx.enable(moderngl.DEPTH_TEST)
        n = self.world.chunk_version.shape[0]
        shown = [self.chunks[i // n, i % n] for i in visible]
        plants = self._draw_plants(0, lod)                       # first: the ground they hide is then never shaded
        for c in shown:
            c["land"].render(vertices=c["n"])
        triangles = (sum(c["n"] for c in shown) // 3
                     + plants
                     + self._draw_buildings(0)
                     + self._draw_banners(0)
                     + self._draw_animals(0)
                     + self._draw_people(0))
        _set(self.p_plant, {"cloud": True})
        self._draw_clouds()
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        for c in shown:
            if c["water"]:
                c["water"].render(vertices=c["wn"])
        self.sea_vao.render(vertices=24)
        self._particles(weather, light, seasons, t)
        ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)

        self.final_fbo.use()
        self.scene.use(0), self.depth.use(1)
        _set(self.p_post, {"planes": cam.planes, "focus_dist": cam.dist})
        self.v_post.render(moderngl.TRIANGLES, 3)
        target.use()
        ctx.viewport = (0, 0, *size)
        self.final.use(0)
        _set(self.p_blit, {"image": 0, "pixel": self.pixel_size})
        self.v_blit.render(moderngl.TRIANGLES, 3)
        self.stats = {"triangles": triangles, "chunks": len(shown),
                      "citizens": len(snapshot.citizens),
                      "buildings": len(snapshot.buildings),
                      "roads": len(snapshot.roads),
                      "banners": len(snapshot.banners),
                      "animals": len(snapshot.animals),
                      "cpu_ms": (time.perf_counter() - began) * 1000}

    def _reveal(self, snapshot, t) -> list[tuple[float, float, float, float]]:
        """Leaves in front of people who are talking turn see-through."""
        out, now, seen = [], time.perf_counter(), {c.id: c for c in snapshot.citizens}
        for s in snapshot.speeches:
            for cid in dict.fromkeys(s.speakers) if s.current(now) is not None else ():
                if cid in seen and len(out) < 4 and self.camera.dist < 75:
                    x, z, *_ = seen[cid].at(t)
                    y = surface_height(self.world, x, z) + 0.6
                    p = self.project(x, y, z, self.low)
                    if p:
                        out.append((p[0], self.low[1] - p[1], float(np.linalg.norm(self.camera.eye - (x, y, z))),
                                    self.low[1] * 2.6 / self.camera.dist))
        return out + [(0.0, 0.0, 0.0, 0.0)] * (4 - len(out))

    def project(self, x: float, y: float, z: float, size) -> tuple[float, float] | None:
        """Where a point of the world appears in the window (from the top left), if in front of the viewer."""
        p = self.view @ np.array((x, y, z, 1.0))
        if p[3] <= 0:
            return None
        return float((p[0] / p[3] * .5 + .5) * size[0]), float((.5 - p[1] / p[3] * .5) * size[1])

    def _draw_plants(self, which: int, lod: int) -> int:
        total = 0
        for model in range(len(self.models) - len(self.kinds[-1])):
            shown = self.live[model] if which else self.near[model]
            if shown:
                count = self.meshes[model][lod][1]
                self.plant_vaos[model][lod][which].render(vertices=count, instances=shown)
                total += count // 3 * shown
        return total

    def _draw_clouds(self) -> None:
        for model in self.kinds[-1]:
            if self.live[model]:
                self.plant_vaos[model][0][0].render(vertices=self.meshes[model][0][1], instances=self.live[model])

    def _shadows(self, light, common, visible, lod) -> None:
        """The map is fixed to the ground, so a gliding view can use an older one. It is redrawn when the view or sun
        moved noticeably, otherwise a few times per second for swaying leaves and walking people."""
        cam = self.camera
        key = np.array([*(cam.target / cam.dist * 25), math.log(cam.dist) * 25, cam.yaw * 20, *(light.direction * 40)])
        moved = self._shadow_key is None or np.abs(key - self._shadow_key).max() > 1
        if not moved and 0 <= self.clock - self._shadow_at < SHADOW_EVERY:
            return
        self._shadow_key, self._shadow_at = key, self.clock
        r = min(150.0, cam.dist * 0.75 + 4)
        centre = cam.target - np.array((math.sin(cam.yaw), 0, math.cos(cam.yaw))) * r * 0.22
        rotate = look_at(light.direction, (0, 0, 0))
        texel = 2 * r / self.shadow.width
        seen = rotate[:3, :3] @ centre
        seen[:2] = np.round(seen[:2] / texel) * texel            # stops edges crawling as the view glides
        rotate[:3, 3] = -seen
        self.light_proj = ortho(r, -220, 220) @ rotate
        self.shadow_fbo.use()
        self.shadow_fbo.clear(depth=1.0)
        lit = _packed({**common, "view_proj": self.light_proj})
        for p in (self.p_land_depth, self.p_plant_depth, self.p_people_depth, self.p_building_depth):
            _set(p, lit)
        n = self.world.chunk_version.shape[0]
        for i in self._in_view(self.light_proj):
            c = self.chunks[i // n, i % n]
            c["depth"].render(vertices=c["n"])
        # Simpler trees throw nearly the same shadow. They are pushed away from the light by about one of their voxels,
        # which changes nothing on the ground but keeps their coarse shape from spotting the leaves of the real tree.
        back = np.eye(4)
        back[:3, 3] = -np.asarray(light.direction) * SHADOW_BACK
        _set(self.p_plant_depth, {"view_proj": self.light_proj @ back})
        self._draw_plants(1, 1)
        self._draw_buildings(1)
        self._draw_banners(1)
        self._draw_animals(1)
        self._draw_people(1)

    def _particles(self, weather, light, seasons, t) -> None:
        self.ctx.enable(moderngl.PROGRAM_POINT_SIZE)
        base = light.sky * 1.1 + light.colour * 0.12
        if weather.precipitation > 0.04:
            if weather.snowing:
                _set(self.p_particle, {"mode": 1, "tint": (*(base * 1.4).tolist(), 0.95)})
                self.v_particle.render(moderngl.POINTS, int(5000 * weather.precipitation))
            else:
                _set(self.p_particle, {"mode": 0, "tint": (*base.tolist(), 0.42)})
                self.v_particle.render(moderngl.LINES, int(5000 * weather.precipitation) * 2)
        elif light.night > 0.85 and weather.temperature > 12 and seasons[3] < 0.1 and self.camera.dist < 90:
            _set(self.p_particle, {"mode": 2, "tint": (1.5, 1.35, 0.35, 1.0)})
            self.v_particle.render(moderngl.POINTS, 260)
