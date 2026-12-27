"""Horizontal photovoltaic arrays. All charge belongs to individual blocks."""
import math

from EnderIOScripts.block_faces import adjacent
from EnderIOScripts.power import PANELS
from EnderIOScripts.power.energy import GeneratorPort


HORIZONTAL = (2, 3, 4, 5)
SUN = "enderio:fluid_liquid_sunshine_still"
DARK = "enderio:fluid_liquid_darkness_still"
EDGES = {"n": 2, "s": 3, "w": 4, "e": 5}


def generation(rate, time, night, exposed, rain, thunder, boosted=False):
    if boosted:
        return rate
    if not exposed:
        return 0
    time %= 24000
    if night:
        # Match SolarPanelBlockEntity's night ramp, including the 12000 boundary.
        if time < 12000:
            return 0
        if 12000 < time < 13800:
            scale = time / 13800.0
        elif time > 22200:
            scale = (24000 - time) / 13800.0
        else:
            scale = 1.0
    else:
        scale = min(1.0, time / 1800.0, (12000 - time) / 1800.0)
        scale -= 0.7 if thunder else 0.3 if rain else 0.0
    return int(math.ceil(rate * max(0.0, scale)))


def borders(pos, kind, blocks):
    hidden = {name: blocks.get(adjacent(pos, face)) == kind for name, face in EDGES.items()}
    for a in ("n", "s"):
        for b in ("e", "w"):
            diagonal = adjacent(adjacent(pos, EDGES[a]), EDGES[b])
            hidden[a + b] = hidden[a] and hidden[b] and blocks.get(diagonal) == kind
    return {"enderio:join_" + k: v for k, v in hidden.items()}


def add_power(cells, outputs):
    # Local first. Pass only the *remaining* overflow to the next cell.
    balances = []
    overflow = 0
    for (data, key, limit), output in zip(cells, outputs):
        value = (data[key] or {}).get("energy", 0) + output
        balances.append(min(limit, value))
        overflow += max(0, value - limit)
    for (data, key, limit), value in zip(cells, balances):
        extra = min(overflow, limit - value)
        overflow -= extra
        state = data[key] or {}
        if state.get("energy", 0) != value + extra:
            data[key] = dict(state, energy=value + extra)


class Array(object):
    def __init__(self, blocks):
        self.blocks = blocks
        self.exposure = {}
        self.outlets = [(pos, (0,) + tuple(f for f in HORIZONTAL if adjacent(pos, f) not in blocks))
                        for pos in sorted(blocks)]


class SolarPanels(object):
    def __init__(self, server):
        self.server = server
        self.arrays = {}
        self.updated = set()
        self.time = None
        self.sample = None

    def register(self):
        for block in PANELS:
            self.server.iml.register_block(block, self.port)

    def invalidate(self, dim, pos):
        for point in [pos] + [adjacent(pos, side) for side in HORIZONTAL]:
            array = self.arrays.get((dim, point))
            if array:
                for p in array.blocks:
                    self.arrays.pop((dim, p), None)

    def unload(self, args):
        dim = args["dimension"]
        chunk = args["chunkPosX"], args["chunkPosZ"]
        for d, pos in list(self.arrays):
            if d == dim and (pos[0] // 16, pos[2] // 16) == chunk and (d, pos) in self.arrays:
                self.invalidate(d, pos)

    def find(self, dim, pos):
        known = self.arrays.get((dim, pos))
        if known:
            return known
        blocks = {}
        pending = [pos]
        visited = set()
        while pending:
            point = pending.pop()
            if point in visited:
                continue
            visited.add(point)
            name = self.server.block_at(dim, point)
            if name in PANELS:
                blocks[point] = name
                pending.extend(adjacent(point, f) for f in HORIZONTAL)
        if not blocks:
            return None
        array = Array(blocks)
        states = self.server.factory.CreateBlockState(self.server.level_id)
        for point, name in blocks.items():
            self.arrays[dim, point] = array
            old = states.GetBlockStates(point, dim) or {}
            wanted = borders(point, name, blocks)
            if any(k in old and old[k] != v for k, v in wanted.items()):
                old.update(wanted)
                self.server.power_placement.set_states(states, dim, point, name, old)
        return array

    def cells(self, dim, array):
        result = []
        for point, _ in array.outlets:
            if (dim, point) in self.server.power_placement.retry:
                return []
            kind = array.blocks[point]
            data = self.server.block_entities.GetBlockEntityData(dim, point)
            if data is None:
                self.invalidate(dim, point)
                return []
            result.append((data, kind, PANELS[kind] * 1000))
        return result

    def port(self, dim, pos, face):
        if face != "up":
            array = self.find(dim, tuple(pos))
            if array:
                return GeneratorPort(self.cells(dim, array))

    def conditions(self):
        if self.time is None:
            self.time = self.server.factory.CreateTime(self.server.level_id)
            self.weather = self.server.factory.CreateWeather(self.server.level_id)
        if self.sample is None or self.sample[0] != self.server.machine_clock:
            self.sample = (self.server.machine_clock, self.time.GetTime() or 0,
                           self.weather.IsRaining(), self.weather.IsThunder())
        return self.sample

    def exposure(self, dim, pos, night):
        source = DARK if night else SUN
        for face in range(6):
            if self.server.block_at(dim, adjacent(pos, face)) == source:
                return False, True
        if dim != 0:
            return False, False
        x, y, z = pos
        height = self.server.blocks.GetTopBlockHeight((x, z), dim)
        if height is None:
            return False, False
        for h in range(height, y, -1):
            block = self.server.block_at(dim, (x, h, z))
            if not block or (block not in ("minecraft:air", "minecraft:glass", "minecraft:glass_pane")
                             and not block.startswith(("enderio:clear_glass", "enderio:fused_quartz"))
                             and not block.endswith(("_stained_glass", "_stained_glass_pane"))):
                return False, False
        return True, False

    def tick(self, dim, pos):
        if (dim, pos) in self.updated:
            return
        array = self.find(dim, pos)
        if not array:
            return
        cells = self.cells(dim, array)
        if not cells:
            return
        clock, time, rain, thunder = self.conditions()
        outputs = []
        for (point, _), (data, key, limit) in zip(array.outlets, cells):
            value = 0
            if (dim, point) not in self.updated:
                self.updated.add((dim, point))
                night = (data[key] or {}).get("soul") == "minecraft:phantom"
                if point not in array.exposure or (clock + sum(point)) % 20 == 0:
                    array.exposure[point] = self.exposure(dim, point, night)
                visible, boost = array.exposure[point]
                value = generation(PANELS[key], time, night, visible, rain, thunder, boost)
            outputs.append(value)
        add_power(cells, outputs)
        GeneratorPort(cells).push(self.server, dim, array.outlets)
