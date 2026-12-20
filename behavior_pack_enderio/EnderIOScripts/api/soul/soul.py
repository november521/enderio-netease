"""An entity type, optionally carrying one captured individual's native data."""
from collections import namedtuple
import json

from EnderIOScripts.api.soul.actor_nbt import prepare_actor
from EnderIOScripts.item_stack import native_json


ALIASES = {"minecraft:villager_v2": "minecraft:villager", "minecraft:zombie_villager_v2": "minecraft:zombie_villager",
           "minecraft:zombie_pigman": "minecraft:zombified_piglin", "minecraft:evocation_illager": "minecraft:evoker",
           "minecraft:tropicalfish": "minecraft:tropical_fish"}
NATIVE_TYPES = {java: native for native, java in ALIASES.items()}
# Keep EIO's comparison semantics separate from NetEase's actor storage format.
IGNORED_KEYS = ("Air", "Brain", "DeathTime", "FallDistance", "FallFlying", "HurtByTimestamp",
                "HurtTime", "Motion", "OnGround", "PortalCooldown", "Pos", "Rotation",
                "SleepingX", "SleepingY", "SleepingZ", "UniqueID", "LeasherID")
COMPARISON_IGNORED = ("CannotEnterHiveTicks", "TicksSincePollination", "CropsGrownSincePollination",
                      "HivePos", "Passengers")


def entity_type(identifier):
    return ALIASES.get(identifier, identifier)


def tag_value(record, key):
    value = record.get(key)
    return value.get("__value__", value.get("value")) if isinstance(value, dict) else value


def native_record(nbt):
    if not isinstance(nbt, dict):
        return None
    if "type" in nbt and "value" in nbt and "identifier" not in nbt:
        return nbt["value"]
    return nbt.get("__value__", nbt)


class Soul(namedtuple("Soul", "entity_type category name chunks")):
    """Keep chunks immutable so moving a soul never shares a mutable item tag."""
    __slots__ = ()

    @classmethod
    def of_type(cls, identifier, category="misc", name=None):
        if not isinstance(identifier, (str, type(u""))) or not identifier:
            raise ValueError("Missing entity identifier")
        kind = entity_type(identifier)
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        return cls(kind, category, name or kind, ())

    @classmethod
    def of(cls, nbt, category="misc", name=None):
        record = dict(native_record(nbt))
        identifier = tag_value(record, "identifier")
        prepare_actor(record)
        if "__value__" in nbt:
            data = dict(nbt, __value__=record)
        elif "type" in nbt and "value" in nbt and "identifier" not in nbt:
            data = dict(nbt, value=record)
        else:
            data = record
        # NetEase NBT strings have a 16-bit byte length. JSON is ASCII here.
        raw = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        chunks = tuple(raw[i:i + 16000] for i in range(0, len(raw), 16000))
        return cls.of_type(identifier, category, name)._replace(chunks=chunks)

    @property
    def native_type(self):
        return NATIVE_TYPES.get(self.entity_type, self.entity_type)

    @property
    def has_snapshot(self):
        return bool(self.chunks)

    @property
    def entity_tag(self):
        if not self.chunks:
            return None
        return native_json("".join(self.chunks))

    def spawn_tag(self, position, rotation):
        # entity_tag is a detached JSON decode. Never edit the saved item.
        data = self.entity_tag
        record = native_record(data)
        if not isinstance(record, dict) or entity_type(tag_value(record, "identifier")) != self.entity_type:
            raise ValueError("Invalid captured actor")
        prepare_actor(record, position, rotation)
        return data

    def same_entity(self, other):
        return isinstance(other, Soul) and self.entity_type == other.entity_type

    def same_entity_and_tag(self, other):
        if not self.same_entity(other):
            return False
        if self.chunks == other.chunks:
            return True

        def comparable(soul):
            record = native_record(soul.entity_tag) or {}
            return {k: v for k, v in record.items() if k != "identifier" and k not in IGNORED_KEYS and k not in COMPARISON_IGNORED}

        return comparable(self) == comparable(other)
