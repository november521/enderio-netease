from EnderIOScripts.item_stack import stack_count
from EnderIOScripts import redstone_control
from EnderIOScripts.machines import CRAFT_SYNC_TICKS
from EnderIOScripts.machines.automation import transfer
from EnderIOScripts.machines.inventory import ProcessingPort
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.io_config import DISABLED, can_connect
from EnderIOScripts.machines.process_state import ProcessEnergyPort
from EnderIOScripts.machines.processing import ProcessingMachine


class BatchProcessor(ProcessingMachine):
    """Native ports and replayable slot writes shared by powered and unpowered recipes."""

    def port(self, inventory, mode):
        return ProcessingPort(inventory, mode, self.inputs, self.outputs, self.accepts)

    def item_port(self, dimension, position, face):
        # External handlers can outlive a delivery, configuration change or chunk.
        def live_mode():
            data = self.data_at(dimension, position)
            if data is None or (data[self.state_store.key] or {}).get("delivery"):
                return DISABLED
            return self.io_config.get_mode(data, face)

        if can_connect(live_mode()):
            return self.port(self.inventory(dimension, position), live_mode)

    def deliver(self, data, state, inventory):
        journal = state.get("delivery")
        if journal is None:
            journal = self.plan_delivery(inventory, state)
            if journal is None:
                return state, "full"
            prepared = dict(state, delivery=journal)
            if not self.state_store.save(data, prepared):
                return state, "full"
            state = prepared
        while journal["next"] < len(journal["steps"]):
            if not inventory.apply_step(journal["steps"][journal["next"]]):
                return state, "full"
            journal = dict(journal, next=journal["next"] + 1)
            updated = dict(state, delivery=journal)
            if journal["next"] == len(journal["steps"]):
                del updated["delivery"]
                del updated["task"]
                self.finish_delivery(updated, journal)
            if not self.state_store.save(data, updated):
                return state, "full"
            state = updated
        return state, "active"

    def finish_delivery(self, state, journal):
        """Machines with extra consumables may commit their state here."""
        pass


class PoweredProcessor(BatchProcessor):
    def energy_port(self, dimension, position, face):
        data = self.data_at(dimension, position)
        if data is None or not can_connect(self.io_config.get_mode(data, face)):
            return None
        level = capacitor_level(self.inventory(dimension, position).read(self.capacitor_slot))
        capacity = self.capacity * level * level
        return ProcessEnergyPort(self.server.iml, capacity, data, self.state_store.key)

    def on_tick(self, args):
        if self.items is None or args["blockName"] != self.block:
            return
        dim = args["dimension"]
        pos = args["posX"], args["posY"], args["posZ"]
        data = self.data_at(dim, pos)
        if data is None:
            return
        state = self.state_store.read(data)
        inv = self.inventory(dim, pos)
        phase = (self.server.machine_clock + sum(pos)) % 20
        level = capacitor_level(inv.read(self.capacitor_slot))
        if "delivery" in state:
            state, reason = self.deliver(data, state, inv)
        else:
            self.retry_returns(data, inv)
            signal = redstone_control.is_signal_sensitive(state["redstone"]) and self.server.has_redstone_signal(dim, pos)
            enabled = redstone_control.is_active(state["redstone"], signal)
            if enabled and not phase:
                transfer(self, dim, pos, state["faces"], inv, lambda mode: self.port(inv, mode), self.inputs, self.outputs)
            updated, reason = self.advance(state, level, enabled, inv)
            if updated != state:
                if not self.state_store.save(data, updated):
                    return
                state = updated
            if reason == "ready":
                state, reason = self.deliver(data, state, inv)
        # A short batch can finish and start again between two regular UI samples.
        completed = reason == "active" and "task" not in state
        regular_update = phase % CRAFT_SYNC_TICKS == 0
        if regular_update or completed:
            active = reason == "active"
            block = self.block_states.GetBlockStates(pos, dim) or {}
            if regular_update and "enderio:active" in block and block["enderio:active"] != active:
                block["enderio:active"] = active
                self.block_states.SetBlockStates(pos, block, dim)
            self.server.machine_menus.sync(self, dim, pos, lambda: self.snapshot(
                state, level, reason, block.get("minecraft:cardinal_direction", "north"), completed))
            if active and not phase:
                self.emit(dim, pos, block)
        elif reason == "active":
            self.server.machine_menus.sync_progress(self, dim, pos, phase, state)


class SingleInputProcessor(PoweredProcessor):
    def can_insert(self, data, inventory, slot, stack, adding=False):
        # TryPut allows a one-for-one swap. TryAdd must never merge two tools or inputs.
        return (stack_count(stack) == 1 and self.accepts(slot, stack)
                and not (adding and inventory.read(slot)))
