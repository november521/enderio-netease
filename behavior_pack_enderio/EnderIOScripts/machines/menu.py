from collections import namedtuple

from EnderIOScripts.machines import CRAFT_SYNC_TICKS, MENU_STATE
from EnderIOScripts.machines.process_state import crafting_progress
from EnderIOScripts.machines.quick_move import quick_move_stack


_Session = namedtuple("_Session", "serial machine dimension position deadline selected")


class MachineMenus(object):
    """Track the native machine container each player is allowed to edit."""

    def __init__(self, server):
        self.server = server
        self.sessions = {}
        self.serial = 0

    def open(self, machine, player, dimension, position):
        if machine.data_at(dimension, position) is None or not self.can_use(player, dimension, position):
            return
        self.serial += 1
        session = _Session(self.serial, machine, dimension, position, self.server.machine_clock + 100, position)
        self.sessions[player] = session
        opening_state = getattr(machine, "opening_state", None)
        self.send_state(player, session, opening_state() if opening_state else {"open": True})

    def can_use(self, player, dimension, position):
        factory = self.server.factory
        if factory.CreateDimension(player).GetPlayerDimensionId() != dimension:
            return False
        feet = factory.CreatePos(player).GetFootPos()
        return (bool(feet) and sum((value - block - 0.5) ** 2 for value, block in zip(feet, position)) <= 64
                and (factory.CreatePlayer(player).GetPlayerAbilities() or {}).get("opencontainers", False))

    def on_action(self, args):
        player = args.get("__id__")
        session = self.sessions.get(player)
        if session is None or args.get("session") != session.serial:
            return
        option = args.get("option")
        if option == "close":
            self.leave(player)
            return
        data = session.machine.data_at(session.dimension, session.position)
        if (data is None or not self.can_use(player, session.dimension, session.position)
                or (session.deadline and self.server.machine_clock >= session.deadline)):
            self.close(player)
            return
        if session.deadline:
            if option == "ready":
                self.sessions[player] = session._replace(deadline=0)
            return
        if hasattr(session.machine, "group_action"):
            session.machine.group_action(player, session, data, args)
        elif option == "quick_move":
            if session.machine.quick_slots:
                quick_move_stack(player, session, data, args)
        elif option == "cycle_io":
            target = args.get("position")
            if isinstance(target, (list, tuple)) and tuple(target) == session.position:
                self.cycle_io(session.machine, session.dimension, session.position, data, args.get("face"))
        elif option == "deposit_xp" and hasattr(session.machine, "deposit_xp"):
            session.machine.deposit_xp(data, player, session.dimension, session.position)
        elif option != "ready":
            session.machine.on_menu_action(data, option, args.get("value"))

    def cycle_io(self, machine, dim, pos, data, face):
        faces = machine.io_config.cycle_mode(data, face)
        if faces is not None:
            if hasattr(machine, "refresh_config"):
                machine.refresh_config(dim, pos, data)
            self.server.machine_models.publish(dim, pos, faces)
            self.server.conduits.queue_port_refresh(dim, pos)

    def send_state(self, player, session, state):
        self.server.NotifyToClient(player, MENU_STATE, dict(
            state, screen=session.machine.screen, session=session.serial, position=session.position,
        ))

    def sync_progress(self, machine, dimension, position, phase, state):
        # Like EIO's read-only FloatSyncSlot, send just the fraction between menus.
        if self.sessions and phase % CRAFT_SYNC_TICKS == CRAFT_SYNC_TICKS // 2:
            self.sync(machine, dimension, position, lambda: {"progress_step": crafting_progress(state)})

    def sync(self, machine, dimension, position, snapshot, per_player=False):
        state = None
        for player, session in list(self.sessions.items()):
            if (session.machine, session.dimension, session.position) != (machine, dimension, position):
                continue
            if not self.can_use(player, dimension, position) or (session.deadline and self.server.machine_clock >= session.deadline):
                self.close(player)
                continue
            if not session.deadline:
                if per_player:
                    state = snapshot(session)
                elif state is None:
                    state = snapshot()
                if state is not None:
                    self.send_state(player, session, state)

    def check_sessions(self):
        for player, session in list(self.sessions.items()):
            if ((session.deadline and self.server.machine_clock >= session.deadline)
                    or session.machine.data_at(session.dimension, session.position) is None):
                self.close(player)

    def close(self, player):
        session = self.sessions.pop(player, None)
        if session is not None:
            self.send_state(player, session, {"closed": True})

    def close_at(self, dimension, position):
        for player, session in list(self.sessions.items()):
            if (session.dimension, session.position) == (dimension, position):
                self.close(player)

    def leave(self, player):
        self.sessions.pop(player, None)
