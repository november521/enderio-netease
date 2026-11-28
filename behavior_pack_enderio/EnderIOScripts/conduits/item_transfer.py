from collections import deque

from EnderIOScripts.conduits.ports import EXTRACT, FACES, INSERT, adjacent, port_mode


ITEMS_PER_CYCLE = 32
TRANSFER_INTERVAL_SECONDS = 1.0


def connected_bundles(start, find_sides, visited):
    queue = deque([start])
    visited.add(start)
    while queue:
        position = queue.popleft()
        sides = find_sides(position)
        if sides is None:
            continue
        yield position, sides
        for face in range(len(FACES)):
            neighbor = adjacent(position, face)
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)


def collect_endpoints(bundles, open_port):
    endpoints = {}
    for position, sides in bundles:
        for face in range(len(FACES)):
            mode = port_mode(sides, face)
            if not mode:
                continue
            target, target_face = adjacent(position, face), face ^ 1
            port = open_port(target, target_face)
            if port is not None:
                endpoints[target, target_face] = (port, mode)
    return endpoints


def stack_count(stack):
    return stack["count"] if stack else 0


def send_items(source, targets, stash, limit, source_keys):
    destinations = [(target, [slot for slot in target.get_slots() if target.get_slot_key(slot) not in source_keys])
                    for target in targets]
    remaining = limit
    for source_slot in source.get_slots():
        offered = source.extract(source_slot, remaining, simulate=True)
        if not offered:
            continue
        for target, target_slots in destinations:
            if not stack_count(offered):
                break
            for target_slot in target_slots:
                accepted = offered["count"] - stack_count(target.insert(target_slot, offered, simulate=True))
                if not accepted:
                    continue
                extracted = source.extract(source_slot, accepted)
                if not extracted:
                    return limit - remaining
                rejected = target.insert(target_slot, extracted)
                remaining -= extracted["count"] - stack_count(rejected)
                if rejected:
                    rejected = source.insert(source_slot, rejected)
                    if rejected:
                        stash(source_slot, rejected)
                    # Re-evaluate the ports on the next cycle after a short write.
                    return limit - remaining
                if not remaining:
                    return limit
                offered["count"] -= extracted["count"]
                if not offered["count"]:
                    break
    return limit - remaining


class ItemRecovery(object):
    def __init__(self, world_data):
        self.world_data = world_data
        self.unsaved = {}

    def key(self, dimension, position):
        return "enderio:item_recovery:%d:%d:%d:%d" % ((dimension,) + position)

    def stash(self, key, port, face, slot, stack):
        self.write(key, {"slot": slot, "stack": stack, "face": face, "slot_key": repr(port.get_slot_key(slot))})

    def write(self, key, record):
        if self.world_data.SetExtraData(key, record):
            self.unsaved.pop(key, None)
        else:
            self.unsaved[key] = record
            print("[EnderIO] Could not save pending item return for " + key)

    def ready(self, key, port, face):
        if key in self.unsaved:
            self.write(key, self.unsaved[key])
            if key in self.unsaved:
                return False
        record = self.world_data.GetExtraData(key)
        if not record:
            return True
        slot = record["slot"]
        if record.get("face", face) != face or slot not in port.get_slots():
            return False
        if "slot_key" in record and record["slot_key"] != repr(port.get_slot_key(slot)):
            return False
        rejected = port.insert(slot, record["stack"])
        self.write(key, dict(record, stack=rejected) if rejected else {})
        return False

    def run_component(self, dimension, endpoints):
        ordered = sorted(endpoints.items())
        targets = [(position, port) for (position, _), (port, mode) in ordered if mode & INSERT]
        remaining_by_inventory = {}
        for (position, face), (source, mode) in ordered:
            if not mode & EXTRACT:
                continue
            key = self.key(dimension, position)
            other_targets = [port for target, port in targets if target != position]
            if not self.ready(key, source, face) or not other_targets:
                continue
            source_keys = frozenset(source.get_slot_key(slot) for slot in source.get_slots())
            remaining = remaining_by_inventory.get(source_keys, ITEMS_PER_CYCLE)
            if remaining:
                sent = send_items(source, other_targets,
                                  lambda slot, stack: self.stash(key, source, face, slot, stack),
                                  remaining, source_keys)
                remaining_by_inventory[source_keys] = remaining - sent
