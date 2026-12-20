"""Opt-in retargeting of a simple Bedrock mob spawner. Preserve its timers."""
from copy import deepcopy

from EnderIOScripts.api.soul.soul import native_record, tag_value


def retarget(blocks, dimension, pos, identifier):
    before = blocks.GetBlockEntityData(dimension, pos)
    record = native_record(before)
    if not isinstance(record, dict) or "EntityIdentifier" not in record:
        return False
    # Do not change scripted spawners or pools with separate entity data.
    for key in ("SpawnData", "SpawnPotentials"):
        value = record.get(key)
        if isinstance(value, dict) and ("__type__" in value or "type" in value):
            value = tag_value(record, key)
        if value:
            return False
    updated = deepcopy(before)
    data = native_record(updated)
    field = data["EntityIdentifier"]
    if isinstance(field, dict):
        if "__value__" in field:
            field["__value__"] = identifier
        elif "value" in field:
            field["value"] = identifier
        else:
            return False
    elif isinstance(field, (str, type(u""))):
        data["EntityIdentifier"] = identifier
    else:
        return False
    confirmed = False
    try:
        if blocks.SetBlockEntityData(dimension, pos, updated):
            actual = native_record(blocks.GetBlockEntityData(dimension, pos))
            confirmed = isinstance(actual, dict) and tag_value(actual, "EntityIdentifier") == identifier
        return confirmed
    finally:
        if not confirmed:
            blocks.SetBlockEntityData(dimension, pos, before)
