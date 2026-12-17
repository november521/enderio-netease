# -*- coding: utf-8 -*-
import json

from EnderIOScripts.item_stack import item_name
from EnderIOScripts.tools.soul_vial import FILLED


SOUL_KEY = "enderio:soul"
NBT_KEY = "enderio:entity_nbt"
ALIASES = {"minecraft:villager_v2": "minecraft:villager", "minecraft:zombie_villager_v2": "minecraft:zombie_villager",
           "minecraft:zombie_pigman": "minecraft:zombified_piglin", "minecraft:evocation_illager": "minecraft:evoker",
           "minecraft:tropicalfish": "minecraft:tropical_fish"}
NATIVE_TYPES = {java: native for native, java in ALIASES.items()}


def string_tag(value):
    return {"__type__": 8, "__value__": value}


def contents(stack, samples):
    name = item_name(stack)
    if name != FILLED:
        return samples.get(name)
    tag = (stack.get("userData") or {}).get(SOUL_KEY)
    if not isinstance(tag, dict) or not (stack.get("userData") or {}).get(NBT_KEY):
        return None
    try:
        info = json.loads(tag["__value__"])
        if all(isinstance(info.get(k), type(u"")) for k in ("entity", "category", "name")):
            return info
    except (KeyError, AttributeError, TypeError, ValueError):
        pass


def entity_snapshot(stack):
    """Read the native entity record only when releasing it, outside binder ticks."""
    tag = (stack.get("userData") or {}).get(NBT_KEY) or {}
    try:
        chunks = tag["__value__"]
        nbt = json.loads("".join(chunks[str(i)]["__value__"] for i in range(len(chunks))))
        if isinstance(nbt, dict) and nbt:
            return nbt
    except (KeyError, TypeError, ValueError, AttributeError):
        pass


def filled_stack(info, nbt, health, maximum, custom_name):
    serialized = json.dumps(nbt, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    # A single NBT string has a 16-bit byte length. Split large inventories and trade lists.
    chunks = {str(i // 16000): string_tag(serialized[i:i + 16000]) for i in range(0, len(serialized), 16000)}
    lines = [u"%name%", u"§7" + info["name"]]
    if custom_name and custom_name != info["name"]:
        lines.append(u"§7" + custom_name)
    if maximum is not None and maximum > 0:
        lines.append(u"§7生命值 %g / %g" % (health, maximum))
    return dict(newItemName=FILLED, newAuxValue=0, count=1, customTips=u"\n".join(lines),
                userData={SOUL_KEY: string_tag(json.dumps(info, ensure_ascii=True, sort_keys=True)),
                          NBT_KEY: {"__type__": 10, "__value__": chunks}})
