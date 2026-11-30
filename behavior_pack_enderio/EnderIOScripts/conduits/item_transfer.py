from EnderIOScripts.conduits.item_routing import ordered_destinations


ITEMS_PER_CYCLE = 32
TRANSFER_INTERVAL_SECONDS = 1.0


def stack_count(stack):
    return stack["count"] if stack else 0


def move_to_target(source, source_slot, source_key, offered, destination, stash, fed_slots):
    target, slots = destination
    moved = 0
    returning = target.container == source.container
    for target_slot, target_key in slots:
        if target_key == source_key:
            continue
        accepted = offered["count"] - stack_count(target.port.insert(target_slot, offered, simulate=True))
        if not accepted:
            continue
        extracted = source.port.extract(source_slot, accepted)
        if not extracted:
            return moved, True
        rejected = target.port.insert(target_slot, extracted)
        count = extracted["count"] - stack_count(rejected)
        moved += count
        if count and returning:
            fed_slots.add(target_key)
        if rejected:
            rejected = source.port.insert(source_slot, rejected)
            if rejected:
                stash(source_slot, rejected)
            # Re-evaluate the ports on the next cycle after a short write.
            return moved, True
        offered["count"] -= count
        if not offered["count"]:
            break
    return moved, False


def send_items(source, destinations, stash, limit, source_slots, cursor, fed_slots):
    remaining = limit
    round_robin = cursor is not None
    for source_slot, source_key in source_slots:
        if source_key in fed_slots:
            continue
        offered = source.port.extract(source_slot, remaining, simulate=True)
        if not offered:
            continue
        offered = dict(offered)
        index = cursor if round_robin and cursor < len(destinations) else 0
        for offset in range(len(destinations)):
            target_index = (index + offset) % len(destinations)
            moved, abort = move_to_target(source, source_slot, source_key, offered,
                                          destinations[target_index], stash, fed_slots)
            remaining -= moved
            if round_robin and moved:
                cursor = (target_index + 1) % len(destinations)
            if abort or not remaining:
                return limit - remaining, cursor
            if not offered["count"] or (round_robin and moved):
                break
    return limit - remaining, cursor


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


def transfer_component(recovery, rotation, dimension, bundles, sources, targets_by_channel):
    remaining_by_inventory = {}
    fed_slots = set()
    for source in sources:
        key = recovery.key(dimension, source.container)
        if not recovery.ready(key, source.port, source.container_face):
            continue
        if source.config["extract_channel"] not in targets_by_channel:
            continue
        source_slots = [(slot, source.port.get_slot_key(slot)) for slot in source.port.get_slots()]
        source_keys = frozenset(key for _, key in source_slots)
        remaining = remaining_by_inventory.get(source_keys, ITEMS_PER_CYCLE)
        if not remaining:
            continue
        targets = ordered_destinations(source, targets_by_channel, bundles)
        if targets:
            destinations = []
            for target in targets:
                slots = [(slot, target.port.get_slot_key(slot)) for slot in target.port.get_slots()]
                if target.container != source.container:
                    slots = [(slot, key) for slot, key in slots if key not in source_keys]
                destinations.append((target, slots))
            location = (dimension, source.conduit)
            cursor = rotation.get(location, {}).get(source.container_face, 0) if source.config["round_robin"] else None
            sent, next_cursor = send_items(
                source, destinations, lambda slot, stack: recovery.stash(key, source.port, source.container_face, slot, stack),
                remaining, source_slots, cursor, fed_slots)
            if sent and next_cursor is not None:
                rotation.setdefault(location, {})[source.container_face] = next_cursor
            remaining_by_inventory[source_keys] = remaining - sent
