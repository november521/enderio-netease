# -*- coding: utf-8 -*-
"""Bridge native placement and successful player harvest without replacing normal mining."""
import json
import re

import mod.server.extraServerApi as serverApi

from EnderIOScripts.api.soul.soul_bound_utils import soul_fields, string_tag
from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.item_stack import item_name, native_json
from EnderIOScripts.fluids import CAPACITIES, CONTENTS, FLOWING, liquid_name
from EnderIOScripts.machines.io_config import MODES, NONE
from EnderIOScripts.machines.process_state import encode_record, decode_record
from EnderIOScripts.power import BANKS, ENGINE, VAT, PANELS


PORTABLE = frozenset(PANELS).union((ENGINE, VAT), BANKS, CAPACITIES)
PART_PREFIX = CONTENTS + "."
ORIGINAL = "enderio:power_item"
TEXT_TYPES = (bytes, type(u""))
CARRY = ("energy", "input", "input_mb", "output", "output_mb")


def location(event):
    return event["dimensionId"], (event["x"], event["y"], event["z"])


def read_contents(tags):
    payload = native_json(tags.pop(CONTENTS)["__value__"])
    if "parts" not in payload:
        return payload
    parts = {key[len(PART_PREFIX):]: tags.pop(key)["__value__"] for key in list(tags)
             if key.startswith(PART_PREFIX)}
    if not parts or len(parts) != payload["parts"]:
        raise ValueError("Missing portable contents")
    return decode_record(parts)


def write_contents(tags, saved):
    # Keep 0.4.149's single tag for small records. Split large third-party data
    # at the same native string limit used by the machine delivery journal.
    record = encode_record(saved)
    if isinstance(record, dict):
        for key, part in record.items():
            tags[PART_PREFIX + key] = string_tag(part)
        record = json.dumps({"parts": len(record)})
    tags[CONTENTS] = string_tag(record)


def unpack(server, block, stack):
    tags = dict(stack.get("userData") or {})
    state = {}
    if soul_fields(tags):
        if block in CAPACITIES or block in BANKS:
            raise ValueError("Unexpected soul on storage block")
        soul = server.souls.get_bound_soul(stack)
        valid = server.soul_config["soul_data"]["engine"] if block == ENGINE else ("minecraft:phantom",)
        if not soul or soul.entity_type not in valid:
            raise ValueError("Unexpected bound soul")
        state["soul"] = soul.entity_type
    if CONTENTS in tags:
        saved = read_contents(tags)
        if "bank" in saved and block not in BANKS:
            raise ValueError("Unexpected capacitor bank contents")
        limit = PANELS.get(block, 0) * 1000 if block != ENGINE else 900000
        if block in BANKS:
            faces = saved.get("faces", {})
            if (saved.get("bank") != block or set(saved) - {"bank", "energy", "faces", "tips"}
                    or not isinstance(faces, dict) or any(k not in FACES or v not in MODES for k, v in faces.items())):
                raise ValueError("Invalid capacitor bank")
            limit = BANKS[block]
            if faces:
                state["faces"] = faces
            stack = dict(stack, customTips=saved.get("tips", ""))
        elif block in CAPACITIES:
            if saved.get("tank") != block:
                raise ValueError("Storage tier mismatch")
            stack = dict(stack, customTips=saved.get("tips", ""))
            if "components_json" in saved:
                components = decode_record(saved["components_json"])
                if not saved.get("input_mb") or not isinstance(components, dict) or not components:
                    raise ValueError("Invalid components")
                json.dumps(components, allow_nan=False)
                state["components_json"] = saved["components_json"]
        energy = saved.get("energy", 0)
        if type(energy) != int or not 0 <= energy <= limit:
            raise ValueError("Invalid charge")
        if energy:
            state["energy"] = energy
        for name in ("input", "output"):
            amount = saved.get(name + "_mb", 0)
            if not amount:
                continue
            machine = server.machines.get(block)
            fluid = saved[name]
            if block in CAPACITIES and (fluid in FLOWING or not re.match(r"[a-z0-9_.-]+:[a-z0-9_./-]+\Z", fluid)):
                raise ValueError("Invalid storage fluid")
            if (not machine or type(amount) != int or not 0 < amount <= machine.tank_capacity
                    or (name == "input" and not machine.valid_input(state, fluid))
                    or (name == "output" and (block != VAT or fluid not in machine.products))):
                raise ValueError("Invalid tank contents")
            state[name], state[name + "_mb"] = fluid, amount
    if stack.get("customTips") is not None and not isinstance(stack["customTips"], TEXT_TYPES):
        raise ValueError("Invalid portable item tooltip")
    original = {k: stack[k] for k in ("customTips", "customName", "enchantData", "modEnchantData", "extraId")
                if stack.get(k)}
    if tags:
        original["userData"] = tags
    return state, encode_record(original) if original else None


def repack(block, data, charge=None):
    state = data[block] or {}
    original = data[ORIGINAL]
    saved = {k: state[k] for k in CARRY if state.get(k) and
             (k not in ("input", "output") or state.get(k + "_mb"))}
    if block in BANKS:
        if charge is not None:
            saved = {"energy": charge} if charge else {}
        faces = {k: v for k, v in state.get("faces", {}).items() if v != NONE}
        if faces:
            saved["faces"] = faces
    if not saved and not original:
        return None
    result = decode_record(original) if original else {}
    # Already placed blocks may carry a malformed tooltip from an older save.
    if not isinstance(result.get("customTips", ""), TEXT_TYPES):
        del result["customTips"]
    result.update(newItemName=block, newAuxValue=0, count=1)
    if saved and (block in BANKS or block in CAPACITIES):
        if block in BANKS:
            saved["bank"] = block
            label = u"{:,} / {:,} FE".format(saved.get("energy", 0), BANKS[block])
        else:
            saved["tank"] = block
            if state.get("components_json"):
                saved["components_json"] = state["components_json"]
            label = u"%s  %d / %d mB" % (liquid_name(state["input"]), state["input_mb"], CAPACITIES[block])
        if result.get("customTips"):
            saved["tips"] = result["customTips"]
        tip = result.get("customTips") or u"%name%"
        if isinstance(tip, bytes):
            tip = tip.decode("utf-8", "replace")
        result["customTips"] = tip + u"\n§7" + label
    if saved:
        write_contents(result.setdefault("userData", {}), saved)
    return result


class BankItemPort(object):
    """EIO charges every bank in a stack equally. The caller owns the native slot write."""
    def __init__(self, server, stack):
        self.server, self.stack = server, stack
        self.block = item_name(stack)
        limit = BANKS[self.block]
        self.storage = server.iml.create_storage(limit, limit, limit, self, key="energy")
        self.storage.get_energy_stored()  # Reject bad tags before offering a port.

    def __getattr__(self, method):
        return getattr(self.storage, method)

    def __getitem__(self, key):
        state, _ = unpack(self.server, self.block, self.stack)
        return state.get(key, 0)

    def __setitem__(self, key, value):
        state, original = unpack(self.server, self.block, self.stack)
        result = repack(self.block, {self.block: state, ORIGINAL: original}, value) or {}
        for field in ("userData", "customTips"):
            if field in result:
                self.stack[field] = result[field]
            else:
                self.stack.pop(field, None)

    def transfer(self, operation, amount, simulate):
        count = self.stack.get("count", 0)
        if item_name(self.stack) != self.block or type(count) is not int or count <= 0:
            return 0
        return operation(amount // count, simulate) * count

    def receive_energy(self, amount, simulate=False):
        return self.transfer(self.storage.receive_energy, amount, simulate)

    def extract_energy(self, amount, simulate=False):
        return self.transfer(self.storage.extract_energy, amount, simulate)


class Placement(object):
    def __init__(self, server):
        self.server = server
        self.placing = {}
        self.mining = {}
        self.retry = {}

    def before_place(self, args):
        block = args["fullName"]
        if block not in PORTABLE or args.get("cancel"):
            return
        key = location(args)
        self.placing.pop(key, None)
        items = self.server.factory.CreateItem(args["entityId"])
        area = serverApi.GetMinecraftEnum().ItemPosType.INVENTORY
        stack = items.GetPlayerItem(area, items.GetSelectSlotId(), True)
        if item_name(stack) != block:
            args["cancel"] = True
            return
        try:
            state, original = unpack(self.server, block, stack)
        except (KeyError, TypeError, ValueError, AttributeError):
            args["cancel"] = True
            return
        if block in BANKS and any(self.server.block_at(key[0], adjacent(key[1], i)) == block for i in range(6)):
            state["display"] = {}
        if state or original:
            self.placing[key] = (block, state, original)

    def after_place(self, args):
        block = args["blockName"]
        if block not in PORTABLE:
            return
        key = args["dimension"], (args["posX"], args["posY"], args["posZ"])
        self.server.solar.invalidate(*key)
        pending = self.placing.pop(key, None)
        if pending and pending[0] == block:
            self.retry[key] = pending
            if self.restore(key, pending):
                self.retry.pop(key, None)

    def set_states(self, api, dim, pos, block, states):
        # Changing the border or the lit texture can recreate the native entity.
        key = dim, pos
        data = self.server.block_entities.GetBlockEntityData(dim, pos)
        if data is None or key in self.retry:
            return
        pending = block, data[block] or {}, data[ORIGINAL]
        api.SetBlockStates(pos, states, dim)
        if (pending[1] or pending[2]) and self.server.block_at(dim, pos) == block:
            if not self.restore(key, pending):
                self.retry[key] = pending

    def restore(self, key, pending):
        block, state, original = pending
        data = self.server.block_entities.GetBlockEntityData(*key)
        if data is None:
            return False
        if original and data[ORIGINAL] != original:
            data[ORIGINAL] = original
            if data[ORIGINAL] != original:
                return False
        if (data[block] or {}) != state:
            data[block] = state
        return (data[block] or {}) == state

    def before_break(self, args):
        block = args["fullName"]
        if block not in PORTABLE or args.get("cancel"):
            return
        key = location(args)
        data = self.server.block_entities.GetBlockEntityData(*key)
        if (key in self.retry or data is None or (data[block] or {}).get("delivery")
                or (block in CAPACITIES and self.server.tanks[block].pending_returns(data))):
            args["cancel"] = True
            return
        player = args["playerId"]
        if not args.get("spawnResources", True) or self.server.game.GetPlayerGameType(player) == 1:
            return
        charge = None
        if block in BANKS:
            charge = self.server.banks.reserve(key[0], key[1], block, data)
            if charge is None:
                args["cancel"] = True
                return
        stack = repack(block, data, charge)
        if stack:
            args["spawnResources"] = False
            self.mining[key] = (player, stack)

    def destroyed(self, args):
        if args["fullName"] not in PORTABLE:
            return
        dim, pos = location(args)
        record = self.mining.get((dim, pos))
        if record and record[0] == args["playerId"] and item_name(record[1]) == args["fullName"]:
            del self.mining[dim, pos]
            if args["fullName"] in BANKS:
                if (dim, pos) in self.server.banks.shares:
                    self.server.banks.remove(dim, pos)
                self.server.banks.return_bank(dim, pos, record[1])
            else:
                self.server.conduits.drop_items(dim, pos, [record[1]])

    def update(self):
        self.placing.clear()
        self.mining.clear()
        for key, pending in list(self.retry.items()):
            block = self.server.block_at(*key)
            if block is not None and (block != pending[0] or self.restore(key, pending)):
                self.retry.pop(key, None)
