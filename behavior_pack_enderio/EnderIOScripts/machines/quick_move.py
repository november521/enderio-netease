"""Player-to-machine half of EIO MachineMenu.quickMoveStack.

The native container already handles movement back to the player's inventory.
"""
import mod.server.extraServerApi as serverApi

from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.inventory import stack_identity


def destinations(machine, data, inventory, stack):
    # EIO merges first. Minecraft's doClick repeats quickMoveStack for the
    # remaining items, so a single click can fill several legal empty slots.
    empty = []
    single = dict(stack, count=1)
    for slot in machine.quick_slots:
        current = inventory.read(slot)
        if not current:
            empty.append(slot)
        elif stack_identity(current) == stack_identity(stack) and machine.can_insert(data, inventory, slot, single):
            yield slot, current
    for slot in empty:
        if machine.can_insert(data, inventory, slot, single) and not inventory.read(slot):
            yield slot, None


def restore_source(player, session, items, area, source, stack, remaining):
    # The native inventory can refuse a restore. Only drop the missing part.
    current = items.GetPlayerItem(area, source, True)
    if stack_count(current) == remaining and (not remaining or stack_identity(current) == stack_identity(stack)):
        items.SetPlayerAllItems({(area, source): stack})
        current = items.GetPlayerItem(area, source, True)
    if stack_count(current) and stack_identity(current) == stack_identity(stack):
        remaining = max(remaining, current["count"])
    if stack["count"] > remaining:
        server = session.machine.server
        pos = server.factory.CreatePos(player).GetFootPos()
        server.CreateEngineItemEntity(dict(stack, count=stack["count"] - remaining), session.dimension, pos)


def quick_move_stack(player, session, data, args):
    machine = session.machine
    source = args.get("slot")
    if type(source) != int or not 0 <= source < 36 or (data[machine.block] or {}).get("delivery"):
        return
    items = machine.server.factory.CreateItem(player)
    area = serverApi.GetMinecraftEnum().ItemPosType.INVENTORY
    stack = items.GetPlayerItem(area, source, True)
    if not stack_count(stack) or item_name(stack) in (None, "minecraft:air"):
        return
    # A delayed click must not move the new contents of a reused slot.
    if (args.get("item") != item_name(stack) or args.get("count") != stack["count"]
            or args.get("aux") != stack.get("newAuxValue", stack.get("auxValue", 0))):
        return
    if (stack.get("userData") or {}).get("minecraft:item_lock"):
        return
    inventory = machine.inventory(session.dimension, session.position)
    for slot, current in destinations(machine, data, inventory, stack):
        amount = inventory.insertion_count(slot, stack, current)
        if amount <= 0:
            continue
        remaining = stack["count"] - amount
        accepted = items.SetInvItemNum(source, remaining)
        rest = items.GetPlayerItem(area, source, True)
        if stack_count(rest) and stack_identity(rest) != stack_identity(stack):
            return
        if not accepted or stack_count(rest) != remaining:
            if stack_count(rest) < stack["count"]:
                restore_source(player, session, items, area, source, stack, stack_count(rest))
            return
        moved = inventory.commit_insert(slot, stack, current, amount)
        if moved < amount:
            restore_source(player, session, items, area, source, dict(stack, count=stack["count"] - moved), remaining)
            return
        if not remaining:
            return
        rest = items.GetPlayerItem(area, source, True)
        if stack_count(rest) != remaining or stack_identity(rest) != stack_identity(stack):
            return
        stack = rest
