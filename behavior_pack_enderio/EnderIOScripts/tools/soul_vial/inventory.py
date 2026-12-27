# -*- coding: utf-8 -*-
from copy import deepcopy

from EnderIOScripts.api.soul.soul_bound_utils import soul_fields, soul_tags
from EnderIOScripts.item_exchange import HeldExchange
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.tools.soul_vial import CAPTURED, VIAL, vial_aux
from EnderIOScripts.machines.inventory import NativeInventory, stack_identity


FILLED_LAYER = "enderio_soul_vial_filled"
FILL_SLOT = -1


def has_glint(stack):
    return ("ench" in (stack.get("userData") or {}) or bool(stack.get("enchantData"))
            or bool(stack.get("modEnchantData")))


def filled_stack(soul, health, maximum, custom_name, original=None):
    # SoulVialItem.catchEntity uses copyWithCount(1). Keep anvil names,
    # enchantments and other add-ons' data on the captured bottle.
    stack = dict(original or {}, newItemName=VIAL, newAuxValue=CAPTURED, count=1)
    if "auxValue" in stack:
        stack["auxValue"] = CAPTURED
    tips = stack.get("customTips") or u"%name%"
    if isinstance(tips, bytes):
        tips = tips.decode("utf-8", "replace")
    lines = [tips, u"§7" + soul.name]
    if custom_name and custom_name != soul.name:
        lines.append(u"§7" + custom_name)
    if maximum is not None and maximum > 0:
        lines.append(u"§7生命值 %g / %g" % (health, maximum))
    stack["customTips"] = u"\n".join(lines)
    stack["userData"] = dict(stack.get("userData") or {})
    stack["userData"].update(soul_tags(soul))
    return stack


def matches(stack, expected):
    if (not stack or not expected or item_name(stack) != item_name(expected)
            or vial_aux(stack) != vial_aux(expected) or stack.get("count") != expected.get("count")):
        return False
    data = stack.get("userData") or {}
    wanted = expected.get("userData") or {}
    return isinstance(data, dict) and isinstance(wanted, dict) and soul_fields(data) == soul_fields(wanted)


def verify_write(actual, expected, slot):
    if matches(actual, expected):
        return True
    # Record only the difference, never the mob's NBT or the player's inventory.
    stored = (actual or {}).get("userData")
    fields = soul_fields(stored) if isinstance(stored, dict) else {}
    wanted = soul_fields(expected.get("userData") or {})
    different = sum(fields.get(k) != v for k, v in wanted.items())
    print("[EnderIO][SoulVial] readback failed slot={} aux={}/{} count={}/{} fields={}/{} changed={}".format(
        slot, vial_aux(actual), vial_aux(expected), (actual or {}).get("count", 0), expected["count"],
        len(fields), len(wanted), different))
    return False


def with_filled_layer(items, stack):
    # Keep the native bottle above the fill so its glint remains visible.
    # 0.4.136 put an opaque image on top of it. Remove only our own image.
    layered = deepcopy(stack)
    if items.GetItemLayer(layered, 1) == FILLED_LAYER and not items.RemoveItemLayer(layered, 1):
        return stack
    if not items.SetItemLayer(layered, FILL_SLOT, FILLED_LAYER) or not matches(layered, stack):
        print("[EnderIO][SoulVial] SetItemLayer failed aux={}".format(vial_aux(stack)))
        return stack
    # Bedrock's empty enchantment list requests foil without granting an
    # enchantment. Setting minecraft:foil on the item would affect empties too.
    if not has_glint(layered):
        layered.setdefault("userData", {})["ench"] = []
    return layered


def update_vial_icon(items, area, slot, souls):
    # Reload after InventoryItemChangedServerEvent. The event itself fires
    # before a move commits, so its newItemDict is unsafe to write back.
    original = items.GetPlayerItem(area, slot, True)
    if item_name(original) != VIAL or not vial_aux(original):
        return
    if items.GetItemLayer(original, FILL_SLOT) == FILLED_LAYER and has_glint(original):
        return
    soul = souls.get_vial_soul(original)
    if not soul:
        return
    stack = with_filled_layer(items, original)
    if stack is original:
        return
    if not soul.has_snapshot and not stack.get("customTips"):
        stack["customTips"] = u"%name%\n§7" + soul.name
    items.SetPlayerAllItems({(area, slot): stack})
    actual = items.GetPlayerItem(area, slot, True)
    if not verify_write(actual, original, slot):
        items.SetPlayerAllItems({(area, slot): original})


class BottleExchange(HeldExchange):
    stack_limit = 64
    matches = staticmethod(matches)
    verify = staticmethod(verify_write)

    def can_merge(self, result):
        return vial_aux(result) == 0


class DispenserExchange(BottleExchange):
    """Reclaim one verified vanilla ejection before using the same exchange as a player."""
    size = 9

    def __init__(self, server, dimension, pos, slot, mouth):
        self.server = server
        self.items = server.factory.CreateItem(server.level_id)
        self.inventory = NativeInventory(self.items, dimension, pos)
        self.slot = slot
        self.mouth = mouth
        self.reset()

    def read(self, slot):
        return self.inventory.read(slot)

    def write(self, slot, stack):
        self.inventory.write(slot, stack)
        actual = self.read(slot)
        return verify_write(actual, stack, slot) if stack else actual is None

    def drop_position(self):
        return self.mouth

    def debit(self, remainder):
        return self.write(self.slot, remainder)

    def reclaim(self, actor, old, after):
        current = self.read(self.slot)
        dropped = self.items.GetDroppedItem(actor, True)
        if not dropped or dropped.get("count") != 1 or stack_identity(dropped) != stack_identity(old):
            return False
        if after:
            if not current or current["count"] != after or stack_identity(current) != stack_identity(dropped):
                return False
        elif current:
            return False
        self.original = dict(dropped, count=after + 1)
        if not self.write(self.slot, self.original):
            self.write(self.slot, current)
            return False
        try:
            if self.server.DestroyEntity(actor):
                return True
        except Exception:
            self.write(self.slot, current)
            raise
        self.write(self.slot, current)
        return False
