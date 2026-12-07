# -*- coding: utf-8 -*-
from EnderIOScripts.conduits.item_filter import (
    FILTER_FIELDS, SAMPLE_COUNT, configure_filter, filter_settings, is_filter_item, sample_item,
    with_filter_tips,
)
from EnderIOScripts.conduits.ports import FACES


PORT_SCREEN = "enderio_port.conduit_port_screen"
PORT_TITLE = u"物品导管".encode("utf-8")
PORT_COLLECTION = "netease_ui_container"
# The engine shares these indices across UI containers for each player.
FILTER_SLOT_FIELDS = {43: "extract_filter", 44: "insert_filter"}
FIRST_SAMPLE_SLOT = 45
NATIVE_SLOT_RESERVATION = "enderio:port_filter_slots"
INVENTORY_ACTIONS = ("filter_editor", "filter_clear", "filter_mode")


class PortInventory(object):
    def __init__(self, server):
        self.server = server
        self.editors = {}

    def edit(self, player, dimension, position, face, sides, action, value):
        fields = sides.get(FACES[face], {})
        if action == "filter_editor":
            if value is not None and (value not in FILTER_FIELDS or not fields.get(value)):
                return None
            if value is None:
                self.editors.pop(player, None)
            else:
                self.editors[player] = value
            return sides

        if not isinstance(value, dict):
            return None
        field = value.get("field")
        if field not in FILTER_FIELDS or not fields.get(field):
            return None
        installed = fields[field]
        if self.editors.get(player) != field:
            return None
        settings = filter_settings(installed)
        if settings is None:
            return None
        if action == "filter_mode":
            if type(value.get("deny")) is not bool:
                return None
            settings["deny"] = value["deny"]
        elif action == "filter_clear":
            index = value.get("sample")
            if type(index) is not int or not 0 <= index < SAMPLE_COUNT:
                return None
            settings["samples"][index] = None
        else:
            return None
        return self.save(dimension, position, face, field, configure_filter(installed, settings))

    def has_clear_slots(self, player):
        if not self.clear_slots(player):
            return False
        items = self.server.factory.CreateItem(player)
        return all(sample_item(items.GetPlayerUIItem(player, slot, True, True)) is None
                   for slot in FILTER_SLOT_FIELDS)

    def load_slots(self, player, fields):
        if not self.has_clear_slots(player):
            return False
        reservation = self.server.factory.CreateExtraData(player)
        # Record ownership before writing any of the shared slots. The next login can clean up
        # if the player object stops being available before the close handler can finish.
        if not reservation.SetExtraData(NATIVE_SLOT_RESERVATION, True):
            return False
        items = self.server.factory.CreateItem(player)
        for slot, field in FILTER_SLOT_FIELDS.items():
            stack = fields.get(field)
            if is_filter_item(stack) and not items.SetPlayerUIItem(
                    player, slot, with_filter_tips(stack, filter_settings(stack)), False, True):
                self.clear_slots(player)
                return False
        return True

    def clear_slots(self, player):
        reservation = self.server.factory.CreateExtraData(player)
        if not reservation.GetExtraData(NATIVE_SLOT_RESERVATION):
            return True
        items = self.server.factory.CreateItem(player)
        cleared = True
        # The port already owns installed filters. Closing only removes the UI copies.
        for slot in FILTER_SLOT_FIELDS:
            if is_filter_item(items.GetPlayerUIItem(player, slot, True, True)):
                if not items.SetPlayerUIItem(player, slot, None, False, True):
                    cleared = False
        return cleared and reservation.SetExtraData(NATIVE_SLOT_RESERVATION, False)

    def read_slots(self, player, slots):
        items = self.server.factory.CreateItem(player)
        for slot in slots:
            field = FILTER_SLOT_FIELDS[slot]
            stack = items.GetPlayerUIItem(player, slot, True, True)
            if is_filter_item(stack):
                yield field, with_filter_tips(stack, filter_settings(stack))
            elif sample_item(stack) is None:
                yield field, None

    def save_slots(self, player, dimension, position, face, sides, slots):
        for field, stack in self.read_slots(player, slots):
            if stack != sides.get(FACES[face], {}).get(field):
                sides = self.save(dimension, position, face, field, stack)
                if sides is None:
                    break
        return sides

    def write_slot(self, player, field, stack):
        slot = next(index for index, name in FILTER_SLOT_FIELDS.items() if name == field)
        items = self.server.factory.CreateItem(player)
        return items.SetPlayerUIItem(player, slot, stack, False, True)

    def copy_sample(self, player, dimension, position, face, sides, index, stack):
        field = self.editors.get(player)
        installed = sides.get(FACES[face], {}).get(field)
        sample = sample_item(stack)
        settings = filter_settings(installed)
        if settings is None or sample is None:
            return None
        settings["samples"][index] = sample
        return self.save(dimension, position, face, field, configure_filter(installed, settings))

    def save(self, dimension, position, face, field, stack):
        return self.server.set_item_port_field(dimension, position, face, field, stack)
