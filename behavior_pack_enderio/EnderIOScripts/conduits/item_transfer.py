from collections import OrderedDict

from EnderIOScripts.conduits.item_filter import accepts
from EnderIOScripts.conduits.item_routing import ordered_destinations
from EnderIOScripts.conduits.ports import FACES


ITEMS_PER_CYCLE = 32
TRANSFER_INTERVAL_SECONDS = 1.0
RECOVERY_PREFIX = "enderio:item_recovery:"
RECOVERY_UPDATES_PER_CYCLE = 4
MAX_RETURNS_PER_SOURCE = 64


def stack_count(stack):
    return stack["count"] if stack else 0


def move_to_target(source, source_slot, source_key, offered, destination, stash, fed_slots, source_keys):
    target, slots = destination
    moved = 0
    returning = target.container == source.container
    for target_slot, target_key in slots:
        if target_key == source_key or (not returning and target_key in source_keys):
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


def endpoint_slots(endpoint, slot_cache):
    key = endpoint.container, endpoint.container_face
    if key not in slot_cache:
        port = endpoint.port
        slot_cache[key] = [(slot, port.get_slot_key(slot)) for slot in port.get_slots()]
    return slot_cache[key]


def send_items(source, targets, stash, limit, source_slots, cursor, fed_slots, source_keys, slot_cache):
    remaining = limit
    round_robin = cursor is not None
    extract_filter = source.config.get("extract_filter")
    for source_slot, source_key in source_slots:
        if source_key in fed_slots:
            continue
        offered = source.port.extract(source_slot, remaining, simulate=True)
        if not offered or (extract_filter is not None and not accepts(extract_filter, offered)):
            continue
        offered = dict(offered)
        index = cursor if round_robin and cursor < len(targets) else 0
        for offset in range(len(targets)):
            target_index = (index + offset) % len(targets)
            target = targets[target_index]
            insert_filter = target.config.get("insert_filter")
            if insert_filter is not None and not accepts(insert_filter, offered):
                continue
            moved, abort = move_to_target(source, source_slot, source_key, offered,
                                          (target, endpoint_slots(target, slot_cache)), stash, fed_slots, source_keys)
            remaining -= moved
            if round_robin and moved:
                cursor = (target_index + 1) % len(targets)
            if abort or not remaining:
                return limit - remaining, cursor
            if not offered["count"] or (round_robin and moved):
                break
    return limit - remaining, cursor


class ItemRecovery(object):
    def __init__(self, world_data):
        self.world_data = world_data
        self.records = {}
        self.unsaved = set()
        self.work = OrderedDict()
        self.returned = set()
        for key, saved in (world_data.GetWholeExtraData() or {}).items():
            if not key.startswith(RECOVERY_PREFIX) or not saved:
                continue
            dimension, x, y, z = map(int, key[len(RECOVERY_PREFIX):].split(":"))
            location = (dimension, (x, y, z))
            records = saved.get("returns", [saved])
            self.records[location] = records
            if any(self.retriable(record) for record in records):
                self.work[location] = 0
            if any(not self.retriable(record) for record in records):
                print("[EnderIO] Item return requires reconciliation: " + key)

    def key(self, dimension, position):
        return RECOVERY_PREFIX + ("%d:%d:%d:%d" % ((dimension,) + position))

    def can_transfer(self, location):
        return (location not in self.returned and location not in self.unsaved
                and len(self.records.get(location, ())) < MAX_RETURNS_PER_SOURCE)

    def stash(self, location, port, face, slot, stack):
        record = {"slot": slot, "stack": stack, "face": face, "slot_key": repr(port.get_slot_key(slot))}
        records = self.records.get(location, []) + [record]
        self.save(location, records)
        self.work.setdefault(location, 0)
        if len(records) in (1, MAX_RETURNS_PER_SOURCE):
            print("[EnderIO] Pending item returns ({}): {}".format(len(records), self.key(*location)))

    @staticmethod
    def retriable(record):
        return not record.get("in_flight") and "slot_key" in record and "face" in record

    def persist(self, location, records):
        return self.world_data.SetExtraData(self.key(*location), {"returns": records} if records else {})

    def mark_unsaved(self, location):
        if location not in self.unsaved:
            self.unsaved.add(location)
            print("[EnderIO] Could not save pending item return for " + self.key(*location))

    def save(self, location, records):
        if records:
            self.records[location] = records
        else:
            self.records.pop(location, None)
        if self.persist(location, records):
            self.unsaved.discard(location)
        else:
            self.mark_unsaved(location)

    def update(self, resolve_port):
        self.returned.clear()
        for _ in range(min(RECOVERY_UPDATES_PER_CYCLE, len(self.work))):
            location, cursor = self.work.popitem(last=False)
            records = self.records.get(location, [])
            if location in self.unsaved:
                self.save(location, records)
            elif records:
                for offset in range(len(records)):
                    index = (cursor + offset) % len(records)
                    if self.retriable(records[index]):
                        cursor = self.try_return(location, records, index, resolve_port)
                        break
            if location in self.unsaved or any(self.retriable(record) for record in self.records.get(location, ())):
                self.work[location] = cursor

    def try_return(self, location, records, index, resolve_port):
        record = records[index]
        face = record["face"]
        stack = record["stack"]
        # The extraction face can reject insertion. A different face may expose the same physical slot.
        for side in (face,) + tuple(side for side in range(len(FACES)) if side != face):
            port = resolve_port(location[0], location[1], side)
            if port is None:
                continue
            slot = next((slot for slot in port.get_slots() if repr(port.get_slot_key(slot)) == record["slot_key"]), None)
            if slot is None or stack_count(port.insert(slot, stack, simulate=True)) >= stack["count"]:
                continue
            # Persist the ambiguous state before touching the inventory. A restart must not replay it.
            in_flight = records[:index] + [dict(record, in_flight=True)] + records[index + 1:]
            if not self.persist(location, in_flight):
                self.mark_unsaved(location)
                return index
            self.records[location] = in_flight
            try:
                rejected = port.insert(slot, stack)
            except Exception as error:
                print("[EnderIO] Item return outcome unknown: {} ({})".format(self.key(*location), error))
                return index + 1
            if stack_count(rejected) < stack["count"]:
                self.returned.add(location)
            pending = ([dict(record, stack=rejected)] if rejected else [])
            self.save(location, records[:index] + pending + records[index + 1:])
            return index + len(pending)
        return index + 1


def transfer_component(recovery, rotation, dimension, bundles, sources, targets_by_channel):
    remaining_by_inventory = {}
    fed_slots = set()
    # IML port views and physical slot keys live only for this synchronous transfer operation.
    slot_cache = {}
    for source in sources:
        source_location = (dimension, source.container)
        if source.config["extract_channel"] not in targets_by_channel or not recovery.can_transfer(source_location):
            continue
        source_slots = endpoint_slots(source, slot_cache)
        source_keys = frozenset(key for _, key in source_slots)
        remaining = remaining_by_inventory.get(source_keys, ITEMS_PER_CYCLE)
        if not remaining:
            continue
        targets = ordered_destinations(source, targets_by_channel, bundles)
        if targets:
            location = (dimension, source.conduit)
            cursor = rotation.get(location, {}).get(source.container_face, 0) if source.config["round_robin"] else None
            sent, next_cursor = send_items(
                source, targets,
                lambda slot, stack: recovery.stash(source_location, source.port, source.container_face, slot, stack),
                remaining, source_slots, cursor, fed_slots, source_keys, slot_cache)
            if sent and next_cursor is not None:
                rotation.setdefault(location, {})[source.container_face] = next_cursor
            remaining_by_inventory[source_keys] = remaining - sent
