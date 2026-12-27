"""One bidirectional IML tank per block. Slots and liquid share one commit record."""
from EnderIOScripts import redstone_control
from EnderIOScripts.fluids import (BUCKET, BUCKETS, CAPACITIES, FLOWING, FLUIDS, LIGHTS, RECIPES, SCREEN,
                                  XP, accepts_item, bucket_name, change, components_of, has_mending, tank_visual)
from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines.automation import transfer
from EnderIOScripts.machines.inventory import NativeInventory, ProcessingPort, count_change
from EnderIOScripts.machines.io_config import IOConfig
from EnderIOScripts.machines.process_state import ProcessState
from EnderIOScripts.power.buckets import plan_exchange, portable_contents
from EnderIOScripts.power.machines import LiquidMachine


class TankInventory(NativeInventory):
    def limit(self, stack):
        name = bucket_name(stack)
        if name == BUCKET:
            return 16
        if name in FLUIDS or name in CAPACITIES or has_mending(stack):
            return 1
        return super(TankInventory, self).limit(stack)

    def mend(self, state, tool):
        if (state.get("input") != XP or state.get("components_json") or not state.get("input_mb")
                or stack_count(tool) != 1 or not has_mending(tool)):
            return None
        maximum = self.max_durability(tool)
        if not maximum:
            return None
        life = self.durability(tool, maximum)
        # Java InternalTankTasks floors the XP request, then computes the
        # repair from the amount actually drained. Vanilla repairs 2 per XP.
        cost = min(state["input_mb"], ((maximum - life) // 2) * 20)
        repair = cost * 2 // 20
        if repair <= 0:
            return None
        return change(state, XP, state["input_mb"] - cost), self.adjust_durability(tool, life, repair)


class FluidTank(LiquidMachine):
    screen = SCREEN
    inventory_type = TankInventory
    quick_slots = inputs = (0, 2)
    outputs = (1, 3)
    accepts = staticmethod(accepts_item)

    def __init__(self, server, block):
        super(FluidTank, self).__init__(server)
        self.block = block
        self.tank_capacity = CAPACITIES[block]
        self.state_store = ProcessState(block)
        self.io_config = IOConfig(block)
        self.returns_key = block + "_returns"
        self.clocks = {}
        self.appearance = {}

    def energy_port(self, dim, pos, face):
        return None

    def valid_input(self, state, fluid):
        return bool(fluid and fluid not in FLOWING)

    def port(self, inventory, mode):
        # Use the same live checks as native clicks and Shift-clicks.
        def accepts(slot, stack):
            data = self.data_at(inventory.dimension, inventory.position)
            return data is not None and self.can_insert(data, inventory, slot, stack)
        return ProcessingPort(inventory, mode, self.inputs, self.outputs, accepts)

    def can_insert(self, data, inventory, slot, stack, adding=False):
        if not accepts_item(slot, stack):
            return False
        name = bucket_name(stack)
        if name in RECIPES or name in FLUIDS:
            return True
        state = data[self.block] or {}
        fluid = state.get("input") if state.get("input_mb") else None
        if name in CAPACITIES:
            held, _ = portable_contents(self, stack)
            if held is None:
                return False
            amount = held.get("input_mb", 0)
            if slot == 0:
                return amount > 0
            return amount < CAPACITIES[name] and (not amount or not fluid or (
                held["input"] == fluid and components_of(held) == components_of(state)))
        if name == BUCKET:
            return not fluid or (fluid in BUCKETS and not state.get("components_json"))
        return bool(fluid == XP and not state.get("components_json") and inventory.max_durability(stack))

    def plan_delivery(self, inventory, state):
        slot = state["task"]
        source = inventory.read(slot)
        if not source or not self.accepts(slot, source):
            return None
        output = inventory.read(slot + 1)
        if slot == 2 and has_mending(source) and item_name(source) not in CAPACITIES:
            plan = inventory.mend(state, source) if not output else None
        else:
            plan = plan_exchange(self, state, source, slot)
        if not plan:
            return None
        updated, product = plan
        if not inventory.space(product, output):
            return None
        count = stack_count(output)
        steps = [dict(count_change(slot, source["count"], source["count"] - 1, source), source=source),
                 dict(count_change(slot + 1, count, count + 1, product), product=product)]
        return dict(next=0, steps=steps, amount=updated["input_mb"], fluid=updated.get("input"),
                    components_json=updated.get("components_json"))

    def finish_delivery(self, state, journal):
        state["input_mb"] = journal["amount"]
        if journal["amount"]:
            state["input"] = journal["fluid"]
        else:
            state.pop("input", None)
        if journal.get("components_json"):
            state["components_json"] = journal["components_json"]
        else:
            state.pop("components_json", None)

    def process(self, data, state, inv):
        if "delivery" in state:
            return self.deliver(data, state, inv)[0]
        # Containers, one ordinary recipe, then mending (InternalTankTasks).
        work = []
        for slot in self.inputs:
            item = inv.read(slot)
            if item:
                priority = 1 if item_name(item) in RECIPES else 2 if has_mending(item) else 0
                work.append((priority, slot))
        crafted = False
        for priority, slot in sorted(work):
            if priority == 1 and crafted:
                continue
            updated, reason = self.deliver(data, dict(state, task=slot), inv)
            if "delivery" in updated:
                return updated
            if reason == "active":
                state = updated
                crafted = priority == 1
        return state

    def update_light(self, data, inv, desired):
        pos, dim = inv.position, inv.dimension
        states = self.block_states.GetBlockStates(pos, dim) or {}
        current = states.get("enderio:light")
        if current is None or current == desired:
            # A freshly loaded entity may not have its permutation yet.
            return current
        # A permutation change can recreate a native container. Never expose
        # its four slots or pending returns to that transition.
        if self.pending_returns(data) or any(inv.read(i) for i in range(4)):
            return current
        states["enderio:light"] = desired
        self.server.power_placement.set_states(self.block_states, dim, pos, self.block, states)
        return (self.block_states.GetBlockStates(pos, dim) or {}).get("enderio:light")

    def snapshot(self, state, enabled, facing):
        reason = ("pending" if "delivery" in state else "redstone" if not enabled else
                  "stored" if state.get("input_mb") else "empty_tank")
        status = {"pending": "error", "redstone": "disabled"}.get(reason, "idle")
        return dict(block=self.block, facing=facing, reasons=[reason], status=status,
                    installed=False, delivering="delivery" in state, faces=state["faces"],
                    redstone=state["redstone"], capacity=self.tank_capacity,
                    input=state.get("input"), input_mb=state.get("input_mb", 0))

    def on_tick(self, args):
        if self.items is None:
            return
        dim, pos = args["dimension"], (args["posX"], args["posY"], args["posZ"])
        key = dim, pos
        # Use block ticks, independent of the script frame rate.
        phase = (self.clocks.get(key, 0) + 1) % 20
        self.clocks[key] = phase
        if phase % 5:
            return
        data = self.data_at(dim, pos)
        if data is None:
            return
        state = self.state_store.read(data)
        mode = state["redstone"]
        enabled = redstone_control.is_active(mode, redstone_control.is_signal_sensitive(mode)
                                             and self.server.has_redstone_signal(dim, pos))
        inv = self.inventory(dim, pos)
        if enabled or "delivery" in state:
            state = self.process(data, state, inv)
        # Finish a previously paid transfer even if redstone paused new work.
        if not phase and "delivery" not in state:
            self.retry_returns(data, inv)
        if enabled and "delivery" not in state:
            if not phase:
                transfer(self, dim, pos, state["faces"], inv, lambda m: self.port(inv, m), self.inputs, self.outputs)
            if hasattr(self.server.iml, "try_fluid_transfer") and state["faces"]:
                self.transfer_fluids(dim, pos, state["faces"])
                state = self.state_store.read(data)
        visual = tank_visual(state, self.tank_capacity)
        previous, light = self.appearance.get(key, (None, None))
        desired = LIGHTS.get(state.get("input"), 0) if visual[1] else 0
        changed = previous != visual
        if changed or (not phase and light != desired):
            if light != desired and "delivery" not in state:
                light = self.update_light(data, inv, desired)
            self.appearance[key] = visual, light
        if changed:
            self.server.machine_models.publish(dim, pos, state["faces"], liquid=list(visual))
        self.server.machine_menus.sync(self, dim, pos, lambda: self.snapshot(
            state, enabled, (self.block_states.GetBlockStates(pos, dim) or {}).get("minecraft:cardinal_direction", "north")))

    def removed(self, dim, pos):
        self.clocks.pop((dim, pos), None)
        self.appearance.pop((dim, pos), None)

    def unload(self, args):
        chunk = args["chunkPosX"], args["chunkPosZ"]
        for dim, pos in list(self.clocks):
            if dim == args["dimension"] and (pos[0] // 16, pos[2] // 16) == chunk:
                self.removed(dim, pos)
