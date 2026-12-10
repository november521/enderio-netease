from EnderIOScripts.alloy import INPUT_SLOTS, OUTPUT_SLOT
from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.item_stack import stack_count
from EnderIOScripts.machines.io_config import BOTH, PUSH, can_pull, mode_at


def move_stack(source, slots, target, targets, return_stack):
    for slot in slots:
        offered = source.extract(slot, 64, simulate=True)
        if not offered:
            continue
        for dest in targets:
            room = offered["count"] - stack_count(target.insert(dest, offered, simulate=True))
            if room <= 0:
                continue
            extracted = source.extract(slot, room)
            if extracted:
                remainder = target.insert(dest, extracted)
                if remainder:
                    return_stack(slot, remainder)
            return


def transfer(machine, dimension, position, state, inventory):
    recovery = machine.server.recovery
    if recovery is None:
        return
    for face, name in enumerate(FACES):
        mode = mode_at(state["faces"], name)
        if not can_pull(mode) and mode != PUSH:
            continue
        neighbor = adjacent(position, face)
        external = machine.server.item_port(dimension, neighbor, face ^ 1)
        if external is None:
            continue
        local = machine.port(inventory, state["mode"], mode)
        if mode in (BOTH, PUSH) and recovery.can_transfer((dimension, position)):
            def return_output(slot, stack):
                remainder = inventory.insert(slot, stack)
                if remainder:
                    machine.return_at(inventory, slot, remainder)
            move_stack(local, (OUTPUT_SLOT,), external, external.get_slots(), return_output)
        if can_pull(mode) and recovery.can_transfer((dimension, neighbor)):
            def return_input(slot, stack):
                remainder = external.insert(slot, stack)
                if remainder:
                    recovery.stash((dimension, neighbor), external, face ^ 1, slot, remainder)
            move_stack(external, external.get_slots(), local, INPUT_SLOTS, return_input)
