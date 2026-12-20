import json

from EnderIOScripts import redstone_control
from EnderIOScripts.item_stack import native_json


def encode_record(record):
    # Trades and other native components may exceed one NBT string.
    value = json.dumps(record, separators=(",", ":"))
    if len(value) <= 32000:
        return value
    return {str(i // 32000): value[i:i + 32000] for i in range(0, len(value), 32000)}


def decode_record(value):
    if isinstance(value, dict):
        value = "".join(value[str(i)] for i in range(len(value)))
    return native_json(value)


class ProcessState(object):
    """Energy and paid progress live in one confirmed block-entity assignment."""
    def __init__(self, key, json_fields=("delivery",)):
        self.key = key
        self.json_fields = json_fields

    def read(self, data):
        state = dict(data[self.key] or {})
        state.setdefault("redstone", redstone_control.ALWAYS_ACTIVE)
        state.setdefault("faces", {})
        state.setdefault("energy", 0)
        for key in self.json_fields:
            if key in state:
                state[key] = decode_record(state[key])
        return state

    def save(self, data, state):
        stored = dict(state)
        for key in self.json_fields:
            if key in stored:
                stored[key] = encode_record(stored[key])
        data[self.key] = stored
        return data[self.key] == stored


class ProcessEnergyPort(object):
    def __init__(self, iml, capacity, data, state_key):
        self.data = data
        self.state_key = state_key
        self.storage = iml.create_storage(capacity, capacity, 0, self, key="energy")

    def __getattr__(self, method):
        return getattr(self.storage, method)

    def receive_energy(self, amount, simulate=False):
        before = self.storage.get_energy_stored()
        accepted = self.storage.receive_energy(amount, simulate)
        if simulate or not accepted:
            return accepted
        return max(0, self.storage.get_energy_stored() - before)

    def __getitem__(self, key):
        return (self.data[self.state_key] or {}).get(key, 0)

    def __setitem__(self, key, value):
        stored = dict(self.data[self.state_key] or {})
        stored[key] = value
        self.data[self.state_key] = stored
