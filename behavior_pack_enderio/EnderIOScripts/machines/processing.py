from EnderIOScripts.machines.native import NativeMachine
from EnderIOScripts.machines.process_state import decode_record, encode_record


def read_returns(data, key):
    value = data[key]
    if not value:
        return []
    # The old queue stored [slot, stack] pairs directly in the block entity.
    return value if isinstance(value, list) else decode_record(value)


def write_returns(data, key, pending):
    # Arbitrary native item metadata can itself contain mixed lists or None.
    encoded = encode_record(pending)
    data[key] = encoded
    return data[key] == encoded


class ProcessingMachine(NativeMachine):
    def pending_returns(self, data):
        return read_returns(data, self.returns_key)

    def return_at(self, inventory, slot, stack):
        # A short native write must not discard or duplicate debited items.
        pos = tuple(n + 0.5 for n in inventory.position)
        entity = self.server.CreateEngineItemEntity(stack, inventory.dimension, pos)
        if not entity or entity in ("-1", -1):
            data = self.data_at(inventory.dimension, inventory.position)
            write_returns(data, self.returns_key, self.pending_returns(data) + [[slot, stack]])

    def retry_returns(self, data, inventory):
        pending = self.pending_returns(data)
        if not pending:
            return
        slot, stack = pending[0]
        expected = inventory.insert(slot, stack, simulate=True)
        if expected == stack:
            return
        # Claim only what fits before touching the native slot.
        tail = pending[1:]
        if write_returns(data, self.returns_key, ([[slot, expected]] if expected else []) + tail):
            actual = inventory.insert(slot, stack)
            if actual != expected:
                write_returns(data, self.returns_key, ([[slot, actual]] if actual else []) + tail)
