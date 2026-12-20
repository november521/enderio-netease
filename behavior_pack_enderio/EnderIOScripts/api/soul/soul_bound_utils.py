# -*- coding: utf-8 -*-
"""Read soul storage and bind copies of supported items without mutating inputs."""
import json

from EnderIOScripts.api.soul.soul import Soul, entity_type, native_record, tag_value
from EnderIOScripts.item_stack import item_name
from EnderIOScripts.tools.soul_vial import CAPTURED, vial_aux


SOUL_KEY = "enderio:soul"
NBT_KEY = "enderio:entity_nbt"
PART_PREFIX = NBT_KEY + "."
LEGACY_KEY = "enderio:bound_soul"
SOUL_KEYS = (SOUL_KEY, NBT_KEY, LEGACY_KEY)
# Include the farming station item already supported by the NetEase port.
BINDABLE = frozenset(("enderio:broken_spawner", "enderio:powered_spawner", "enderio:soul_engine",
                      "enderio:farming_station", "enderio:energetic_photovoltaic_module",
                      "enderio:pulsating_photovoltaic_module", "enderio:vibrant_photovoltaic_module"))
TIP_PREFIX = u"§7绑定灵魂："


def string_tag(value):
    return {"__type__": 8, "__value__": value}


def soul_tags(soul):
    # MC Studio 3.10 rejects explicit type-10 compounds in item userData.
    # Only the outer item tags change. The entity's own typed NBT stays in JSON.
    info = dict(entity=soul.entity_type, category=soul.category, name=soul.name)
    tags = {}
    if soul.chunks:
        info["parts"] = len(soul.chunks)
        for index, part in enumerate(soul.chunks):
            tags[PART_PREFIX + str(index)] = string_tag(part)
    tags[SOUL_KEY] = string_tag(json.dumps(info, ensure_ascii=True, sort_keys=True))
    return tags


def soul_fields(data):
    return {k: v for k, v in data.items() if k in SOUL_KEYS or
            (isinstance(k, (str, type(u""))) and k.startswith(PART_PREFIX))}


def snapshot_parts(data, count):
    parts = {k[len(PART_PREFIX):]: v for k, v in data.items() if k.startswith(PART_PREFIX)}
    if parts or count is not None:
        if type(count) is not int or count != len(parts) or not parts or NBT_KEY in data:
            raise ValueError("Incomplete soul snapshot")
    elif NBT_KEY in data:
        # Previously saved bound items and vials may carry the old compound.
        parts = data[NBT_KEY]["__value__"]
        if not isinstance(parts, dict) or not parts:
            raise ValueError("Invalid legacy soul snapshot")
    else:
        return ()
    return tuple(parts[str(i)]["__value__"] for i in range(len(parts)))


def plain_vial_data(stack):
    data = stack.get("userData")
    return data is None or (isinstance(data, dict) and not soul_fields(data))


class SoulBindings(object):
    def __init__(self, samples):
        self.templates = {int(key): Soul.of_type(v["entity"], v["category"], v["name"])
                          for key, v in samples.items()}
        self.by_entity = {s.entity_type: s for s in self.templates.values()}
        self._last_checked = None

    @staticmethod
    def is_empty_vial(stack):
        return vial_aux(stack) == 0 and plain_vial_data(stack)

    def get_vial_soul(self, stack):
        """Only a registered template or a complete capture can supply a vial slot."""
        if vial_aux(stack) is not None:
            return self.get_bound_soul(stack)
        return None

    def is_filled_vial(self, stack):
        return self.get_vial_soul(stack) is not None

    @staticmethod
    def can_bind_soul(stack):
        return item_name(stack) in BINDABLE

    def get_bound_soul(self, stack):
        aux = vial_aux(stack)
        if aux is not None and aux != CAPTURED:
            # Never reinterpret a damaged snapshot as a fresh mob of another type.
            return self.templates.get(aux) if plain_vial_data(stack) else None
        if aux is None and not self.can_bind_soul(stack):
            return None
        data = stack.get("userData")
        if not isinstance(data, dict):
            return None
        try:
            info = {}
            if SOUL_KEY in data:
                info = json.loads(data[SOUL_KEY]["__value__"])
                if not all(isinstance(info[k], (str, type(u""))) and info[k] for k in ("entity", "category", "name")):
                    return None
                soul = Soul.of_type(info["entity"], info["category"], info["name"])
                # Java looks up MobCategory on EntityType, not in the saved
                # entity data. Only add-on species need the recorded fallback.
                registered = self.by_entity.get(soul.entity_type)
                if registered:
                    soul = soul._replace(category=registered.category)
            elif aux is None and LEGACY_KEY in data:
                kind = data[LEGACY_KEY]["__value__"]
                if not isinstance(kind, (str, type(u""))) or not kind:
                    return None
                soul = self.by_entity.get(entity_type(kind)) or Soul.of_type(kind)
            else:
                return None
            chunks = snapshot_parts(data, info.get("parts"))
            if not chunks:
                return None if aux == CAPTURED else soul
            soul = soul._replace(chunks=chunks)
            # Validate before spending XP or consuming a vial. Do not parse long
            # trade lists again on every processing tick for an unchanged stack.
            if soul != self._last_checked:
                record = native_record(soul.entity_tag)
                if not isinstance(record, dict) or entity_type(tag_value(record, "identifier")) != soul.entity_type:
                    return None
                self._last_checked = soul
            return soul
        except (KeyError, TypeError, ValueError, AttributeError):
            return None

    def has_soul(self, stack):
        return self.get_bound_soul(stack) is not None

    @staticmethod
    def remove_soul(stack):
        if not SoulBindings.can_bind_soul(stack):
            return None
        result = dict(stack)
        data = dict(stack.get("userData") or {})
        for key in soul_fields(data):
            del data[key]
        if data:
            result["userData"] = data
        else:
            result.pop("userData", None)
        tips = result.get("customTips") or u""
        if isinstance(tips, bytes):
            tips = tips.decode("utf-8", "replace")
            result["customTips"] = tips
        if TIP_PREFIX in tips:
            tips = u"\n".join(line for line in tips.split(u"\n") if not line.startswith(TIP_PREFIX))
            if tips and tips != u"%name%":
                result["customTips"] = tips
            else:
                result.pop("customTips", None)
        return result

    @staticmethod
    def bind_soul(stack, soul):
        if not isinstance(soul, Soul) or not soul.entity_type:
            return None
        result = SoulBindings.remove_soul(stack)
        if result is not None:
            result.setdefault("userData", {}).update(soul_tags(soul))
            result["customTips"] = (result.get("customTips") or u"%name%") + u"\n" + TIP_PREFIX + soul.name + u"§r"
        return result
