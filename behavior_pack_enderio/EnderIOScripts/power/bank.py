"""The three Ender IO banks share the same IML ports, menu and world displays."""
import mod.server.extraServerApi as serverApi

from EnderIOScripts import redstone_control
from EnderIOScripts.block_faces import FACES, adjacent
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.machines import CRAFT_SYNC_TICKS
from EnderIOScripts.machines.energy import output_port
from EnderIOScripts.machines.io_config import IOConfig, can_connect, mode_at
from EnderIOScripts.machines.native import NativeMachine
from EnderIOScripts.machines.process_state import ProcessEnergyPort, ProcessState
from EnderIOScripts.power import BANKS, BANK_SCREEN
from EnderIOScripts.power.bank_faces import MODES, build_layout, front, render
from EnderIOScripts.power.energy import GeneratorPort
from EnderIOScripts.power.placement import repack


WRENCH = "enderio:yeta_wrench"


class BankPort(ProcessEnergyPort):
    """Measure committed FE per physical side, including passive IML extractions."""
    def __init__(self, machine, group, pos, face, data, mode):
        store, key = machine.networks.storage(group, pos, data)
        super(BankPort, self).__init__(machine.server.iml, group.capacity, store, key, mode)
        self.group, self.side = group, (pos, face)
        self.networks, self.mode = machine.networks, mode

    def live(self):
        pos, face = self.side
        return (self.networks.at.get((self.group.dim, pos)) is self.group
                and pos in self.group.loaded and not self.networks.busy(self.group)
                and mode_at(self.group.faces[pos], face) == self.mode)

    def receive_energy(self, amount, simulate=False):
        if not self.live():
            return 0
        accepted = super(BankPort, self).receive_energy(amount, simulate)
        if accepted and not simulate:
            self.group.flow[self.side] += accepted
        return accepted

    def extract_energy(self, amount, simulate=False):
        if not self.live():
            return 0
        taken = super(BankPort, self).extract_energy(amount, simulate)
        if taken and not simulate:
            self.group.flow[self.side] -= taken
        return taken


class CapacitorBank(NativeMachine):
    screen = BANK_SCREEN

    def __init__(self, server, block):
        super(CapacitorBank, self).__init__(server)
        self.block = block
        self.state_store = ProcessState(block)
        self.io_config = IOConfig(block)
        self.networks = server.banks

    def energy_port(self, dim, pos, face):
        data = self.data_at(dim, pos)
        if data is None:
            return None
        mode = self.io_config.get_mode(data, face)
        if can_connect(mode):
            group = self.networks.get(dim, tuple(pos), self.block, data)
            # A conduit can return to a different block of the very same group.
            if group and not self.networks.busy(group):
                return BankPort(self, group, tuple(pos), face, data, mode)

    def push(self, group, store, key, energy):
        targets = []
        group.sending = True
        try:
            for pos in sorted(group.outputs):
                for side in group.outputs[pos]:
                    port = output_port(self.server, group.dim, adjacent(pos, side), side ^ 1)
                    if port and port.can_receive() and port.receive_energy(energy, True):
                        targets.append((port, (pos, FACES[side])))
            if not targets:
                return
            targets.sort(key=lambda pair: pair[0].get_max_energy_stored() - pair[0].get_energy_stored())

            def record(index, sent):
                group.flow[targets[index][1]] -= sent

            GeneratorPort([(store, key, group.capacity)]).distribute([p for p, _ in targets], energy, record)
        finally:
            group.sending = False

    def facing(self, dim, pos):
        return (self.block_states.GetBlockStates(pos, dim) or {}).get("minecraft:cardinal_direction", "north")

    def visual(self, dim, pos, data, group=None):
        group = group or self.networks.get(dim, pos, self.block, data)
        if not group:
            return {}
        store, key = self.networks.storage(group, pos, data)
        if group.layout is None:
            group.layout = build_layout(group, self.facing)
        return render(group.layout[pos], (store[key] or {}).get("energy", 0), group.capacity, group.rates)

    def on_tick(self, args):
        if self.items is None:
            return
        dim, pos = args["dimension"], (args["posX"], args["posY"], args["posZ"])
        data = self.data_at(dim, pos)
        if data is None:
            return
        group = self.networks.get(dim, pos, self.block, data)
        if not group:
            return
        clock = self.server.machine_clock
        if group.updated != clock:
            group.updated = clock
            store, key = self.networks.storage(group, pos, data)
            state = store[key] or {}
            if group.outputs and state.get("energy") and not self.networks.busy(group):
                mode = state.get("redstone", redstone_control.ALWAYS_ACTIVE)
                signal = redstone_control.is_signal_sensitive(mode) and any(
                    self.server.has_redstone_signal(dim, p) for p in group.loaded)
                if redstone_control.is_active(mode, signal):
                    self.push(group, store, key, state["energy"])
            group.sample()
        visual = self.visual(dim, pos, data, group)
        if self.networks.visuals.get((dim, pos)) != visual:
            self.networks.visuals[dim, pos] = visual
            self.server.machine_models.publish(dim, pos, self.io_config.get_modes(data), bank=visual)
        menus = self.server.machine_menus
        if menus.sessions and (clock + sum(pos)) % CRAFT_SYNC_TICKS == 0:
            menus.sync(self, dim, pos, lambda session: self.snapshot(group, session, data), per_player=True)

    def snapshot(self, group, session, data):
        pos = session.selected if session.selected in group.loaded else session.position
        machine = self.server.machines[group.cells[pos]]
        selected = data if pos == session.position else machine.data_at(group.dim, pos)
        if selected is None:
            return None
        store, key = self.networks.storage(group, session.position, data)
        state = store[key] or {}
        # Native event payloads can narrow large integers. Preserve exact totals above 2^31.
        number = str if group.capacity > 2147483647 else int
        return dict(energy=number(state.get("energy", 0)), capacity=number(group.capacity),
                    redstone=state.get("redstone", redstone_control.ALWAYS_ACTIVE),
                    selected=pos, block=machine.block, members=len(group.loaded), total=len(group.cells),
                    index=sorted(group.loaded).index(pos) + 1, rates=list(group.rates),
                    faces=machine.io_config.get_modes(selected), facing=machine.facing(group.dim, pos),
                    bank=machine.visual(group.dim, pos, selected, group))

    def group_action(self, player, session, data, args):
        menus, dim = self.server.machine_menus, session.dimension
        group = self.networks.get(dim, session.position, self.block, data)
        if not group:
            return
        option, value = args.get("option"), args.get("value")
        pos = session.selected if session.selected in group.loaded else session.position
        if option == "bank_step" and type(value) is int and value in (-1, 1):
            positions = sorted(group.loaded)
            new = positions[(positions.index(pos) + value) % len(positions)]
            session = menus.sessions[player] = session._replace(selected=new)
        elif option == "cycle_io":
            target = args.get("position")
            if not isinstance(target, (list, tuple)) or tuple(target) != pos:
                return
            machine = self.server.machines[group.cells[pos]]
            selected = machine.data_at(dim, pos)
            if selected is None or self.networks.at.get((dim, pos)) is not group:
                return
            menus.cycle_io(machine, dim, pos, selected, args.get("face"))
        elif option == "redstone" and value in redstone_control.MODES:
            if group.uid:
                self.networks[group.uid] = dict(self.networks[group.uid], redstone=value)
            else:
                self.on_menu_action(data, option, value)
        else:
            return
        state = self.snapshot(group, session, data)
        if state:
            menus.send_state(player, session, state)

    def refresh_config(self, dim, pos, data):
        self.networks.get(dim, pos, self.block, data)

    def on_use(self, args):
        if args.get("cancel") or self.items is None:
            return
        player = args["playerId"]
        if self.interact(player, args, "block"):
            args["cancel"] = True
        else:
            super(CapacitorBank, self).on_use(args)

    def interact(self, player, args, source):
        sneaking = self.server.factory.CreatePlayer(player).isSneaking()
        if source == "item" and not sneaking:
            return False
        if item_name(args.get("itemDict")) == WRENCH:
            self.wrench(player, args)
            return True
        return sneaking and self.cycle_display(player, args, source)

    def holds_block(self, stack):
        name = item_name(stack)
        if not name or name == "minecraft:air":
            return False
        if name in BANKS:
            return True
        info = self.items.GetItemBasicInfo(name, stack.get("newAuxValue", 0)) or {}
        return info.get("itemType") == "block"

    def cycle_display(self, player, args, source):
        side = args.get("face")
        if self.items is None or side not in (2, 3, 4, 5) or self.holds_block(args.get("itemDict")):
            return False
        offhand = getattr(serverApi.GetMinecraftEnum().ItemPosType, "OFFHAND", None)
        if offhand is not None:
            items = self.server.factory.CreateItem(player)
            if self.holds_block(items.GetPlayerItem(offhand, 0, False)):
                return False
        dim, pos = args["dimensionId"], (args["x"], args["y"], args["z"])
        key = player, dim, pos, side
        if self.networks.clicks.get(key, source) != source:
            return True
        data = self.data_at(dim, pos)
        if data is not None and self.server.machine_menus.can_use(player, dim, pos):
            self.networks.clicks[key] = source
            face = FACES[side]
            state = dict(data[self.block] or {})
            modes = dict(state["display"]) if "display" in state else {front(self.facing(dim, pos)): "bar"}
            modes[face] = MODES[(MODES.index(modes.get(face, "none")) + 1) % len(MODES)]
            data[self.block] = dict(state, display=modes)
            self.refresh_config(dim, pos, data)
        return True

    def wrench(self, player, args):
        if self.items is None:
            return
        dim, pos = args["dimensionId"], (args["x"], args["y"], args["z"])
        data = self.data_at(dim, pos)
        if data is None or not self.server.machine_menus.can_use(player, dim, pos):
            return
        info = self.server.factory.CreatePlayer(player)
        if not info.isSneaking():
            side = args.get("face")
            if side in range(6):
                self.server.machine_menus.cycle_io(self, dim, pos, data, FACES[side])
            return
        if not (info.GetPlayerAbilities() or {}).get("mine") or self.server.game.GetPlayerGameType(player) not in (0, 1):
            return
        charge = self.networks.reserve(dim, pos, self.block, data)
        if charge is None:
            return
        stack = repack(self.block, data, charge) or dict(newItemName=self.block, newAuxValue=0, count=1)
        # BlockRemoveServerEvent can run synchronously inside SetBlockNew.
        if not self.server.blocks.SetBlockNew(pos, {"name": "minecraft:air", "aux": 0}, 0, dim):
            self.networks.shares.pop((dim, pos), None)
            return
        if (dim, pos) in self.networks.shares:
            self.networks.remove(dim, pos)
        self.networks.return_bank(dim, pos, stack, player)
