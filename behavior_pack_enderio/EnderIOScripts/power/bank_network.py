"""Persistent capacitor bank components. Only topology changes write a member list."""
from collections import defaultdict

from EnderIOScripts import redstone_control
from EnderIOScripts.block_faces import adjacent, FACES
from EnderIOScripts.machines.io_config import PUSH, BOTH
from EnderIOScripts.power import BANKS


INDEX = "enderio:capacitor_banks"
CHARGE = INDEX + ":charge:"


def capacity(cells):
    return sum(BANKS[block] for block in cells.values())


def pickup(energy, total, size, limit):
    # Split evenly by block, but never strand a full network's excess.
    return min(limit, max(energy // size, energy - (total - limit)))


def split(cells, energy):
    """Divide FE between the surviving connected components, retaining every remainder."""
    pending = set(cells)
    total = capacity(cells)
    energy = min(energy, total)
    for start in sorted(cells):
        if start not in pending:
            continue
        pending.remove(start)
        stack, part = [start], {}
        while stack:
            point = stack.pop()
            part[point] = cells[point]
            for i in range(6):
                other = adjacent(point, i)
                if other in pending:
                    pending.remove(other)
                    stack.append(other)
        limit = capacity(part)
        amount = energy * limit // total
        yield part, amount
        energy -= amount
        total -= limit


class Group(object):
    """A live network, with an optional world-backed balance after the first join."""
    def __init__(self, dim, cells):
        self.dim = dim
        self.cells = cells
        self.capacity = capacity(cells)
        self.uid = None
        self.loaded = {}
        self.updated = -1
        self.sending = False
        self.layout = None
        self.faces = {}
        self.outputs = {}
        self.flow = defaultdict(int)
        self.rates = (0, 0)
        self.ticks = 0

    def attach(self, pos, state):
        faces = state.get("faces", {})
        self.faces[pos] = dict(faces)
        self.loaded[pos] = state.get("display")
        self.outputs.pop(pos, None)
        sides = [i for i, face in enumerate(FACES) if face != "up" and faces.get(face) in (PUSH, BOTH)
                 and adjacent(pos, i) not in self.cells]
        if sides:
            self.outputs[pos] = sides
        self.layout = None

    def detach(self, pos):
        self.loaded.pop(pos, None)
        self.faces.pop(pos, None)
        self.outputs.pop(pos, None)
        self.layout = None

    def sample(self):
        self.ticks += 1
        if self.ticks == 10:
            supplied = sum(v for v in self.flow.values() if v > 0) // 10
            sent = -sum(v for v in self.flow.values() if v < 0) // 10
            self.rates = tuple(int(v) if v <= 2147483647 else str(v) for v in (supplied, sent))
            self.flow.clear()
            self.ticks = 0


class BankNetworks(object):
    def __init__(self, server):
        self.server = server
        self.world = server.factory.CreateExtraData(server.level_id)
        self.index = self.world.GetExtraData(INDEX) or {"serial": 0, "groups": {}}
        self.balances = {}
        self.at = {}
        self.chunks = defaultdict(set)
        self.check_chunks = set()
        self.shares = {}
        self.clicks = {}
        self.removing = {}
        self.waiting_drops = {}
        self.joining = set()
        self.visuals = {}
        for uid, record in self.index["groups"].items():
            dim = record["dim"]
            cells = {tuple(row[:3]): row[3] for row in record["cells"]}
            group = Group(dim, cells)
            group.uid = uid
            state = self.world.GetExtraData(CHARGE + uid) or record
            self.balances[uid] = dict(energy=int(state["energy"]), redstone=state["redstone"])
            for pos in cells:
                self.at[dim, pos] = group
                self.chunks[dim, pos[0] // 16, pos[2] // 16].add(pos)

    # The same mapping protocol as GetBlockEntityData, used by both IML and GeneratorPort.
    def __getitem__(self, uid):
        return self.balances.get(uid)

    def __setitem__(self, uid, state):
        if uid not in self.balances:
            return
        value = dict(energy=str(state["energy"]), redstone=state["redstone"])
        key = CHARGE + uid
        if self.world.SetExtraData(key, value) and self.world.GetExtraData(key) == value:
            self.balances[uid] = state

    def storage(self, group, pos, data):
        return (self, group.uid) if group.uid else (data, group.cells[pos])

    def data_at(self, dim, pos):
        if (dim, pos) not in self.server.power_placement.retry:
            return self.server.block_entities.GetBlockEntityData(dim, pos)

    def replace(self, old, parts, mode):
        """Publish the split or join and its starting balances in one world write."""
        serial, records = self.index["serial"], dict(self.index["groups"])
        dim = old[0].dim
        loaded = {}
        for group in old:
            records.pop(group.uid, None)
            for pos in group.loaded:
                loaded[pos] = group
        fresh = []
        for cells, energy in parts:
            serial += 1
            group = Group(dim, cells)
            group.updated = max(g.updated for g in old)
            group.uid = str(serial)
            records[group.uid] = dict(dim=dim, cells=[list(p) + [block] for p, block in cells.items()],
                                      energy=str(energy), redstone=mode)
            fresh.append((group, energy))
        update = {"serial": serial, "groups": records}
        if not self.world.SetExtraData(INDEX, update) or self.world.GetExtraData(INDEX) != update:
            return False
        self.index = update
        for group in old:
            for pos in group.cells:
                self.at.pop((dim, pos), None)
            if group.uid:
                self.balances.pop(group.uid)
                self.world.CleanExtraData(CHARGE + group.uid)
        for group, energy in fresh:
            self.balances[group.uid] = dict(energy=energy, redstone=mode)
            for pos, block in group.cells.items():
                self.at[dim, pos] = group
                source = loaded.get(pos)
                if source is not None:
                    if source.uid:
                        # Existing members keep their local config. Only singletons need migration.
                        group.attach(pos, dict(faces=source.faces[pos], display=source.loaded[pos]))
                    else:
                        data = self.data_at(dim, pos)
                        if data is not None:
                            self.attach(group, pos, data)
        return True

    def attach(self, group, pos, data):
        block = group.cells[pos]
        state = dict(data[block] or {})
        # The index is authoritative before retiring any 0.4.163 singleton fields.
        if group.uid and ("energy" in state or "redstone" in state):
            state.pop("energy", None)
            state.pop("redstone", None)
            data[block] = state
        group.attach(pos, state)
        self.chunks[group.dim, pos[0] // 16, pos[2] // 16].add(pos)

    def get(self, dim, pos, block, data):
        key = dim, pos
        group = self.at.get(key)
        if group is not None and group.cells[pos] != block:
            self.remove(dim, pos)
            group = self.at.get(key)
        if group is None:
            group = self.at[key] = Group(dim, {pos: block})
        if group in self.removing or key in self.joining:
            return None
        if pos not in group.loaded:
            self.attach(group, pos, data)
            if not self.join(dim, pos):
                self.joining.add(key)
                return None
        else:
            state = data[block] or {}
            if group.faces[pos] != state.get("faces", {}) or group.loaded[pos] != state.get("display"):
                group.attach(pos, state)
        return self.at[key]

    def join(self, dim, pos):
        current = self.at[dim, pos]
        groups = []
        for i in range(6):
            neighbor = self.at.get((dim, adjacent(pos, i)))
            if neighbor and neighbor is not current and neighbor not in groups:
                groups.append(neighbor)
        if not groups:
            return True
        groups.append(current)
        # Keep the established network's control mode when a new block bridges two grids.
        groups.sort(key=lambda g: -len(g.cells))
        cells, energy, mode = {}, 0, None
        for group in groups:
            if self.busy(group):
                return False
            if group.uid:
                state = self[group.uid]
            else:
                point, = group.cells
                data = self.data_at(dim, point)
                if data is None:
                    return False
                state = data[group.cells[point]] or {}
            if mode is None:
                mode = state.get("redstone", redstone_control.ALWAYS_ACTIVE)
            energy += state.get("energy", 0)
            cells.update(group.cells)
        return self.replace(groups, [(cells, energy)], mode)

    def busy(self, group):
        # A pending drop must still match the balance when the removal is confirmed.
        return (group.sending or group in self.removing or
                (bool(self.shares) and any(self.at.get(k) is group for k in self.shares)))

    def reserve(self, dim, pos, block, data):
        group = self.get(dim, pos, block, data)
        if group is None or self.busy(group):
            return None
        store, key = self.storage(group, pos, data)
        energy = (store[key] or {}).get("energy", 0)
        amount = pickup(energy, group.capacity, len(group.cells), BANKS[block])
        self.shares[dim, pos] = amount
        return amount

    def remove(self, dim, pos):
        key = dim, pos
        group = self.at.get(key)
        amount = self.shares.pop(key, 0)
        self.joining.discard(key)
        self.visuals.pop(key, None)
        if group is None:
            return
        chunk = dim, pos[0] // 16, pos[2] // 16
        self.chunks[chunk].discard(pos)
        if not self.chunks[chunk]:
            del self.chunks[chunk]
        group.detach(pos)
        if not group.uid:
            self.at.pop(key, None)
            return
        self.removing.setdefault(group, {}).setdefault(pos, amount)
        self.finish_removal(group)

    def finish_removal(self, group):
        costs = self.removing[group]
        state = self[group.uid]
        cells = {p: block for p, block in group.cells.items() if p not in costs}
        if self.replace([group], split(cells, state["energy"] - sum(costs.values())), state["redstone"]):
            del self.removing[group]
            for pos in costs:
                pending = self.waiting_drops.pop((group.dim, pos), None)
                if pending:
                    self.return_bank(group.dim, pos, *pending)

    def return_bank(self, dim, pos, stack, player=None):
        # A refused split leaves the old balance in the save. Release its item only after commit.
        if self.at.get((dim, pos)) in self.removing:
            self.waiting_drops[dim, pos] = (stack, player)
            return
        if player and self.server.machines[stack["newItemName"]].items.SpawnItemToPlayerInv(stack, player):
            return
        self.server.conduits.drop_items(dim, pos, [stack])

    def update(self):
        self.shares.clear()
        self.clicks.clear()
        for group in list(self.removing):
            self.finish_removal(group)
        # A saved member can have been replaced while the pack was disabled.
        for chunk in self.check_chunks:
            dim = chunk[0]
            for pos in list(self.chunks.get(chunk, ())):
                block = self.server.block_at(dim, pos)
                if block is not None and block != self.at[dim, pos].cells[pos]:
                    self.remove(dim, pos)
        self.check_chunks.clear()
        for key in list(self.joining):
            if key not in self.at or self.join(*key):
                self.joining.discard(key)

    def unload(self, args):
        dim = args["dimension"]
        chunk = dim, args["chunkPosX"], args["chunkPosZ"]
        self.check_chunks.discard(chunk)
        for pos in list(self.chunks.get(chunk, ())):
            key = dim, pos
            self.visuals.pop(key, None)
            self.joining.discard(key)
            group = self.at.get(key)
            if group is not None:
                group.detach(pos)
                if not group.uid:
                    self.at.pop(key)
                    self.chunks[chunk].discard(pos)
        if not self.chunks.get(chunk):
            self.chunks.pop(chunk, None)
