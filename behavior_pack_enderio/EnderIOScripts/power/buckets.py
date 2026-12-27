"""Server-side transfer plans for buckets and single portable tanks."""
import mod.server.extraServerApi as serverApi

from EnderIOScripts.fluids import (BUCKET, BUCKETS, CAPACITIES, FLUIDS, VOLUME, bucket_name, change,
                                  components_of, exchange_one)
from EnderIOScripts.item_exchange import HeldExchange
from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.power import VAT
from EnderIOScripts.power.placement import ORIGINAL, repack, unpack


def portable_contents(machine, stack):
    tier = item_name(stack)
    if tier not in CAPACITIES or stack_count(stack) != 1:
        return None, None
    try:
        return unpack(machine.server, tier, stack)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None, None


def portable_transfer(machine, state, stack, slot=None):
    """Plan both sides without editing the live stack or the block entity."""
    tier = item_name(stack)
    held, original = portable_contents(machine, stack)
    if held is None:
        return None
    # Held tanks pour if they have contents. The two GUI columns select an
    # explicit direction, so the right one can also top up a partial tank.
    pouring = bool(held.get("input_mb")) if slot is None else slot == 0
    source, target = (held, state) if pouring else (state, held)
    capacity = machine.tank_capacity if pouring else CAPACITIES[tier]
    key = "output" if not pouring and machine.block == VAT and state.get("output_mb") else "input"
    available = source.get(key + "_mb", 0)
    stored = target.get("input_mb", 0)
    amount = min(available, capacity - stored)
    if amount <= 0:
        return None
    fluid = source[key]
    components = components_of(source)
    if pouring and (not machine.valid_input(state, fluid) or (components and machine.block not in CAPACITIES)):
        return None
    if stored and (target["input"] != fluid or components_of(target) != components):
        return None
    if key == "output":
        source = dict(source, output_mb=available - amount)
    else:
        source = change(source, fluid, available - amount, components)
    target = change(target, fluid, stored + amount, components)
    held, state = (source, target) if pouring else (target, source)
    result = repack(tier, {tier: held, ORIGINAL: original})
    return state, result or dict(newItemName=tier, newAuxValue=0, count=1)


def plan_exchange(machine, state, stack, slot=None):
    """Held items and machine slots receive the same complete result stack."""
    name = bucket_name(stack)
    if name in CAPACITIES:
        return portable_transfer(machine, state, stack, slot)
    if name == BUCKET and machine.block == VAT and state.get("output_mb"):
        result = BUCKETS.get(state["output"])
        if not result or state["output_mb"] < VOLUME:
            return None
        updated = dict(state, output_mb=state["output_mb"] - VOLUME)
    else:
        if name in FLUIDS and not machine.valid_input(state, FLUIDS[name]):
            return None
        plan = exchange_one(state, name, machine.tank_capacity)
        if not plan:
            return None
        updated, result = plan
    return updated, dict(newItemName=result, newAuxValue=0, count=1)


def exchange(machine, args):
    requested = bucket_name(args.get("itemDict"))
    portable = requested in CAPACITIES
    if not portable and requested not in FLUIDS and requested != BUCKET:
        return False
    server = machine.server
    player = args["playerId"]
    if portable and server.factory.CreatePlayer(player).isSneaking():
        return False
    dim, pos = args["dimensionId"], (args["x"], args["y"], args["z"])
    if not server.machine_menus.can_use(player, dim, pos):
        return True
    data = machine.data_at(dim, pos)
    if data is None or (data[machine.block] or {}).get("delivery"):
        return True
    slot = server.factory.CreateItem(player).GetSelectSlotId()
    swap = HeldExchange(server, player, serverApi.GetMinecraftEnum().ItemPosType.INVENTORY, slot)
    if not stack_count(swap.original) or bucket_name(swap.original) != requested:
        return True
    state = machine.state_store.read(data)
    plan = plan_exchange(machine, state, swap.original)
    if not plan:
        return True
    updated, result = plan
    if item_name(result) == BUCKET:
        swap.stack_limit = 16
    creative = server.game.GetPlayerGameType(player) == 1
    pouring = updated.get("input_mb", 0) > state.get("input_mb", 0)
    replace = not (creative and pouring)
    if replace and not swap.reserve(result, dim):
        return True
    if not machine.state_store.save(data, updated) and replace:
        swap.rollback()
    return True
