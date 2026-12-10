from EnderIOScripts.conduits import PORT_SCREEN
from EnderIOScripts.conduits.bundle import BUNDLE_BLOCKS
from EnderIOScripts.conduits.energy import energy_config, energy_config_change
from EnderIOScripts.conduits.inventory import (
    FILTER_SLOT_FIELDS, FIRST_SAMPLE_SLOT, INVENTORY_ACTIONS, PORT_COLLECTION, PORT_TITLE, PortInventory,
)
from EnderIOScripts.conduits.item_config import item_config_change, read_item_config
from EnderIOScripts.conduits.item_filter import FILTER_FIELDS, SAMPLE_COUNT, filter_settings, is_filter_item
from EnderIOScripts.conduits.ports import FACES, adjacent, choose_port, is_plate_hit, port_mode


class PortMenu(object):
    def __init__(self, server, network):
        self.server = server
        self.network = network
        self.sessions = {}
        self.selected = {}
        self.native_ready = set()
        self.pending_slots = {}
        self.serial = 0
        self.inventory = PortInventory(server, network)

    def on_use(self, args):
        block = args["blockName"]
        if args.get("cancel"):
            return
        face = args.get("face")
        if face not in range(len(FACES)):
            return
        point = tuple(args.get("click" + axis) for axis in "XYZ")
        if None in point:
            return
        item = args.get("itemDict") or {}
        holding_item = item.get("newItemName", item.get("itemName", "minecraft:air")) != "minecraft:air"
        if holding_item and block in BUNDLE_BLOCKS:
            # The nearest-side shortcut is for empty-hand access to hidden ports.
            return
        player = args["playerId"]
        dimension = args["dimensionId"]
        position = (args["x"], args["y"], args["z"])
        if block not in BUNDLE_BLOCKS:
            if not is_plate_hit(face, point):
                return
            position, face = adjacent(position, face), face ^ 1
        else:
            candidates = [side for side in range(len(FACES)) if self.parts_at(dimension, position, side)]
            if not candidates:
                return
            face = choose_port(candidates, face, point)

        if holding_item and self.server.factory.CreatePlayer(player).isSneaking():
            return
        if self.open_face(player, dimension, position, face, visible_only=block not in BUNDLE_BLOCKS):
            args["cancel"] = True

    def parts_at(self, dimension, position, face):
        neighbor = adjacent(position, face)
        parts = []
        if (self.network.read_item_sides(dimension, position) is not None
                and self.server.item_port(dimension, neighbor, face ^ 1) is not None):
            parts.append("item")
        if (self.network.energy_tier(dimension, position)
                and self.server.energy_port(dimension, neighbor, face ^ 1) is not None):
            parts.append("energy")
        return parts

    def sides_for(self, part, dimension, position):
        if part == "energy":
            return self.network.read_energy_sides(dimension, position)
        return self.network.read_item_sides(dimension, position)

    def open_face(self, player, dimension, position, face, requested=None, visible_only=False):
        if not self.in_reach(player, dimension, position):
            return False
        parts = self.parts_at(dimension, position, face)
        for part in parts:
            if requested is not None and part != requested:
                continue
            sides = self.sides_for(part, dimension, position)
            if sides is None:
                continue
            if visible_only:
                if part == "item" and not port_mode(sides, face):
                    continue
                if part == "energy":
                    config = energy_config(sides.get(FACES[face], {}))
                    if not (config["insert"] or config["extract"]):
                        continue
            return self.open(player, dimension, position, face, sides, part)
        return False

    def open(self, player, dimension, position, face, sides, part="item"):
        port = (dimension, position, face)
        previous = self.sessions.get(player)
        if previous is not None and previous[1:] == port:
            return True
        if any(session[1:] == port for session in self.sessions.values()):
            self.server.NotifyToClient(player, "ConduitPortState", {"busy": True})
            return True
        self.clear_session(player)
        if (not self.inventory.has_clear_slots(player)
                or not self.server.factory.CreatePlayer(player).OpenNeteaseContainer(PORT_SCREEN, PORT_TITLE, False)):
            return False
        self.serial += 1
        self.sessions[player] = (self.serial, dimension, position, face)
        self.selected[player] = part
        self.server.game.AddTimer(5, self.expire_open, player, self.serial)
        self.send_state(player, sides, open_screen=True)
        return True

    def expire_open(self, player, serial):
        session = self.sessions.get(player)
        if session is not None and session[0] == serial and player not in self.native_ready:
            self.close(player)

    def in_reach(self, player, dimension, position):
        factory = self.server.factory
        if factory.CreateDimension(player).GetPlayerDimensionId() != dimension:
            return False
        feet = factory.CreatePos(player).GetFootPos()
        if not feet or sum((value - block - 0.5) ** 2 for value, block in zip(feet, position)) > 64:
            return False
        abilities = factory.CreatePlayer(player).GetPlayerAbilities() or {}
        return abilities.get("opencontainers", False)

    def can_edit(self, player, dimension, position, face):
        return (self.in_reach(player, dimension, position)
                and self.selected.get(player, "item") in self.parts_at(dimension, position, face))

    def send_state(self, player, sides, open_screen=False, request_id=None, rejected=False):
        serial, dimension, position, face = self.sessions[player]
        part = self.selected[player]
        saved = sides.get(FACES[face], {})
        state = read_item_config(saved)
        if part == "energy":
            state.update(energy_config(saved))
        state.update(part=part, parts=self.parts_at(dimension, position, face),
                     energy_tier=self.network.energy_tier(dimension, position))
        state["filters"] = {field: filter_settings(saved.get(field)) for field in FILTER_FIELDS}
        editor = self.inventory.editors.get(player)
        if editor is not None and state["filters"].get(editor) is None:
            self.inventory.editors.pop(player)
            editor = None
        state["filter_editor"] = editor
        state.update(session=serial, face=FACES[face], open=open_screen)
        if request_id is not None:
            state["request_id"] = request_id
            if rejected:
                state["rejected"] = True
        self.server.NotifyToClient(player, "ConduitPortState", state)

    def on_action(self, args):
        player = args.get("__id__")
        option = args.get("option")
        if player and option == "open":
            self.open_hit_port(player, args)
            return
        session = self.sessions.get(player)
        if session is None or args.get("session") != session[0]:
            return
        if option == "close":
            self.clear_session(player)
            return
        _, dimension, position, face = session
        part = self.selected[player]
        sides = self.sides_for(part, dimension, position)
        if sides is None or not self.can_edit(player, dimension, position, face):
            self.close(player)
            return
        if option == "ready":
            if player not in self.native_ready:
                if part == "energy" or self.inventory.load_slots(player, sides.get(FACES[face], {})):
                    self.native_ready.add(player)
                else:
                    self.close(player)
            return
        request_id = args.get("request_id")
        if type(request_id) is not int or request_id <= 0:
            request_id = None
        value = args.get("value", args.get("enabled"))
        if args.get("part", part) != part:
            return
        if option == "select_part":
            if player not in self.native_ready or value not in self.parts_at(dimension, position, face) or value == part:
                return
            next_sides = self.sides_for(value, dimension, position)
            if next_sides is None:
                return
            if part == "item":
                pending = self.pending_slots.pop(player, ())
                if pending and self.inventory.save_slots(player, dimension, position, face, sides, pending) is None:
                    self.close(player)
                    return
                self.inventory.editors.pop(player, None)
                if not self.inventory.clear_slots(player):
                    self.close(player)
                    return
            elif not self.inventory.load_slots(player, next_sides.get(FACES[face], {})):
                self.close(player)
                return
            self.selected[player] = value
            self.send_state(player, next_sides, request_id=request_id)
            return
        if part == "energy":
            config = energy_config(sides.get(FACES[face], {}))
            change = energy_config_change(config, option, value)
            if change is not None:
                field, updated = change
                sides = self.network.set_energy_port_field(dimension, position, face, field, updated)
                if sides is None:
                    self.close(player)
                    return
            self.send_state(player, sides, request_id=request_id, rejected=change is None)
            return
        if option in INVENTORY_ACTIONS:
            if player not in self.native_ready:
                self.send_state(player, sides, request_id=request_id, rejected=True)
                return
            pending = self.pending_slots.get(player)
            if pending:
                synced = self.inventory.save_slots(player, dimension, position, face, sides, pending)
                if synced is None:
                    self.close(player)
                    return
                sides = synced
                pending.clear()
            previous_editor = self.inventory.editors.get(player)
            edited = self.inventory.edit(player, dimension, position, face, sides, option, value)
            if edited is None:
                self.send_state(player, sides, request_id=request_id, rejected=True)
                return
            if option == "filter_editor" and previous_editor is not None and previous_editor != value:
                # Publish metadata once when returning to the real slot, after editing the samples.
                fields = edited.get(FACES[face], {})
                if not self.inventory.write_slot(player, previous_editor, fields.get(previous_editor)):
                    self.close(player)
                    return
            self.send_state(player, edited, request_id=request_id)
            return
        config = read_item_config(sides.get(FACES[face], {}))
        change = item_config_change(config, option, value)
        if change is None:
            if request_id is not None:
                self.send_state(player, sides, request_id=request_id, rejected=True)
            return
        field, updated = change
        if config[field] == updated:
            self.send_state(player, sides, request_id=request_id)
            return
        sides = self.network.set_item_port_field(dimension, position, face, field, updated)
        if sides is None:
            self.close(player)
            return
        self.send_state(player, sides, request_id=request_id)

    def native_slot(self, args):
        if args.get("collectionType") != PORT_COLLECTION:
            return None
        name = args.get("collectionName")
        if isinstance(name, type(u"")):
            name = name.encode("utf-8")
        if name not in (None, b"", PORT_COLLECTION.encode("utf-8"), PORT_TITLE):
            return None
        player, slot = args.get("playerId"), args.get("collectionIndex")
        if type(slot) is not int or player is None:
            return None
        if not min(FILTER_SLOT_FIELDS) <= slot < FIRST_SAMPLE_SLOT + SAMPLE_COUNT:
            return None
        if player in self.sessions or name == PORT_TITLE:
            return player, slot

    def on_try_put(self, args):
        self.try_slot_change(args, removing=False)

    def on_try_remove(self, args):
        self.try_slot_change(args, removing=True)

    def try_slot_change(self, args, removing):
        target = self.native_slot(args)
        if target is None or args.get("cancel"):
            return
        player, slot = target
        if player not in self.native_ready or self.selected.get(player) != "item":
            args["cancel"] = True
            return
        session = self.sessions[player]
        _, dimension, position, face = session
        sides = self.network.read_item_sides(dimension, position)
        if sides is None or not self.can_edit(player, dimension, position, face):
            args["cancel"] = True
            self.close(player)
            return
        if slot in FILTER_SLOT_FIELDS:
            args["cancel"] = (player in self.inventory.editors
                              or not (removing or is_filter_item(args.get("itemDict"))))
            if not args["cancel"]:
                # Recheck the affected slots after the transaction if a completion event is missing.
                pending = self.pending_slots.get(player)
                if pending is None:
                    self.pending_slots[player] = {slot}
                    self.server.game.AddTimer(0.05, self.finish_slot_changes, player, session[0])
                else:
                    pending.add(slot)
            return
        # Samples copy the type of the item already checked by the engine. The original stays on the cursor.
        args["cancel"] = True
        if not removing:
            edited = self.inventory.copy_sample(player, dimension, position, face, sides, slot - FIRST_SAMPLE_SLOT,
                                                args.get("itemDict"))
            if edited is not None:
                self.send_state(player, edited)

    def on_slot_changed(self, args):
        target = self.native_slot(args)
        if target is None:
            return
        player, slot = target
        if player in self.native_ready and self.selected.get(player) == "item" and slot in FILTER_SLOT_FIELDS:
            self.sync_slots(player, self.sessions[player], (slot,))

    def finish_slot_changes(self, player, serial):
        session = self.sessions.get(player)
        if session is not None and session[0] == serial:
            pending = self.pending_slots.pop(player, ())
            if pending:
                self.sync_slots(player, session, pending)

    def sync_slots(self, player, session, slots):
        _, dimension, position, face = session
        sides = self.network.read_item_sides(dimension, position)
        if sides is not None:
            updated = self.inventory.save_slots(player, dimension, position, face, sides, slots)
            if updated is not None and updated != sides:
                self.send_state(player, updated)

    def open_hit_port(self, player, args):
        position, face = args.get("position"), args.get("face")
        if (not isinstance(position, list) or len(position) != 3
                or any(type(value) is not int for value in position)
                or type(face) is not int or not 0 <= face < len(FACES)):
            return
        position = tuple(position)
        dimension = self.server.factory.CreateDimension(player).GetPlayerDimensionId()
        self.open_face(player, dimension, position, face, args.get("part"), visible_only=True)

    def close(self, player, dropped_filters=None):
        session = self.clear_session(player, dropped_filters=dropped_filters)
        if session is not None:
            self.server.NotifyToClient(player, "ConduitPortState", {"session": session[0], "closed": True})

    def invalidate(self, dimension, position, dropped_filters=None):
        for player, session in list(self.sessions.items()):
            if session[1:3] == (dimension, position):
                self.close(player, dropped_filters)

    def on_leave(self, args):
        self.clear_session(args["id"], player_available=False)

    def on_intend_leave(self, args):
        self.clear_session(args["playerId"])

    def on_join(self, args):
        self.inventory.clear_slots(args["id"])

    def clear_session(self, player, player_available=True, dropped_filters=None):
        session = self.sessions.pop(player, None)
        had_slots = player in self.native_ready and self.selected.get(player) == "item"
        self.selected.pop(player, None)
        self.native_ready.discard(player)
        pending = self.pending_slots.pop(player, ())
        self.inventory.editors.pop(player, None)
        if had_slots and player_available:
            _, dimension, position, face = session
            if pending:
                if dropped_filters is None:
                    sides = self.network.read_item_sides(dimension, position)
                    if sides is not None:
                        self.inventory.save_slots(player, dimension, position, face, sides, pending)
                else:
                    # Removal can run before the fallback slot read. Only drop what was
                    # still in the affected slots when the bundle broke.
                    for field, stack in self.inventory.read_slots(player, pending):
                        key = FACES[face], field
                        if stack is None:
                            dropped_filters.pop(key, None)
                        else:
                            dropped_filters[key] = stack
            if not self.inventory.clear_slots(player):
                print("[EnderIO] Could not clear reserved filter slots on close for {}".format(player))
        return session
