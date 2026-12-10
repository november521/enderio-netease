from collections import OrderedDict

from EnderIOScripts.block_faces import FACES
from EnderIOScripts.item_stack import stack_count


RECOVERY_PREFIX = "enderio:item_recovery:"
RECOVERY_UPDATES_PER_CYCLE = 4
MAX_RETURNS_PER_SOURCE = 64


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
