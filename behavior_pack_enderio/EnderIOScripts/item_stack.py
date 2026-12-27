"""Fields shared by ModSDK inventory events and IML item ports."""
import json


WOODS = ("oak", "spruce", "birch", "jungle", "acacia", "dark_oak", "mangrove", "cherry")
COLORS = ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
          "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black")


def _encode_nbt_strings(value):
    # The Python 2 native NBT reader requires UTF-8 byte strings, including
    # the __type__ and __value__ keys nested inside entity and item lists.
    if isinstance(value, dict):
        return {_encode_nbt_strings(k): _encode_nbt_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_encode_nbt_strings(v) for v in value]
    if isinstance(value, type(u"")):
        return value.encode("utf-8")
    return value


def native_json(text):
    value = json.loads(text)
    return _encode_nbt_strings(value) if isinstance("", bytes) else value


def item_name(stack, default=None):
    if not stack:
        return default
    return stack.get("newItemName") or stack.get("itemName") or default


def stack_count(stack):
    return stack["count"] if stack else 0


def include_item_data(items, events):
    # The native item event summaries omit NBT unless enabled per event.
    for event in events:
        if not items.GetUserDataInEvent(event):
            print("[EnderIO] Could not enable userData for " + event)
