"""Adapt one stored Soul to a Bedrock actor, independently of its species."""
import math


# Bedrock actor records use lists of TAG_Float, not Java's TAG_Double for Pos.
def _float(value):
    if type(value) not in (int, float) or math.isnan(value) or abs(value) > 3.4028234663852886e38:
        raise ValueError("Invalid actor vector component")
    return float(value)


def _value(tag, expected):
    if not isinstance(tag, dict):
        return tag
    if tag.get("__type__") == expected:
        return tag["__value__"]
    if tag.get("type") == expected:
        return tag["value"]
    raise ValueError("Invalid actor vector tag")


def _replace(tag, value):
    if not isinstance(tag, dict):
        return value
    if "__type__" in tag:
        return dict(tag, __value__=value)
    if "type" in tag and "value" in tag:
        return dict(tag, value=value)
    raise ValueError("Invalid actor field")


def _vector(template, values):
    # Keep exactly the list and element representation returned by this SDK.
    parts = _value(template, 9)
    if not isinstance(parts, (list, tuple)) or len(parts) != len(values):
        raise ValueError("Invalid actor vector length")
    result = []
    for part, value in zip(parts, values):
        if isinstance(part, dict) != isinstance(parts[0], dict):
            raise ValueError("Mixed actor vector formats")
        _float(_value(part, 5))
        result.append(_replace(part, _float(value)))
    return _replace(template, result)


def _legacy_vector(record, values):
    # Up to 0.4.139, both Pos and Rotation were stripped from every snapshot.
    # A native list of string definitions tells us how this SDK wraps lists.
    for key in ("Pos", "Rotation", "Motion", "definitions"):
        if key not in record:
            continue
        sample = record[key]
        entries = _value(sample, 9)
        if not isinstance(entries, (tuple, list)):
            raise ValueError("Invalid actor list")
        if not entries:
            continue
        entry = entries[0]
        if isinstance(entry, dict):
            _value(entry, 8 if key == "definitions" else 5)
            if "__type__" in entry:
                parts = [{"__type__": 5, "__value__": _float(v)} for v in values]
            else:
                parts = [{"type": 5, "value": _float(v)} for v in values]
        else:
            parts = [_float(v) for v in values]
        return _replace(sample, parts)
    return {"__type__": 9, "__value__": [{"__type__": 5, "__value__": _float(v)} for v in values]}


def _detach_storage(record):
    # Bedrock stores an opaque LevelDB key as TAG_String. It can contain
    # non-UTF-8 bytes and belongs to the old actor, even when it decodes.
    # GetEntityNBTTags also returns compounds as plain (unwrapped) dicts.
    tag = record.get("internalComponents")
    if not isinstance(tag, dict):
        return
    wrapped = tag.get("__type__") == 10 or tag.get("type") == 10
    components = _value(tag, 10) if wrapped else tag
    if "EntityStorageKeyComponent" not in components:
        return
    remaining = dict(components)
    del remaining["EntityStorageKeyComponent"]
    if remaining:
        record["internalComponents"] = _replace(tag, remaining) if wrapped else remaining
    else:
        del record["internalComponents"]


def prepare_actor(record, position=None, rotation=None):
    """Neutralize a detached capture or prepare a fresh copy for release."""
    if not isinstance(_value(record.get("identifier"), 8), (str, type(u""))):
        raise ValueError("Missing actor identifier")
    record.pop("UniqueID", None)
    record.pop("LeasherID", None)
    _detach_storage(record)
    # The API uses (pitch, yaw). The serialized Bedrock list uses (yaw, pitch).
    vectors = (("Pos", position or (0., 0., 0.)),
               ("Rotation", (rotation[1], rotation[0]) if rotation else (0., 0.)),
               ("Motion", (0., 0., 0.)))
    for key, values in vectors:
        if key in record:
            record[key] = _vector(record[key], values)
        elif position is not None and key != "Motion":
            # Stationary actors need no Motion. Missing is different from malformed.
            record[key] = _legacy_vector(record, values)
    for key, value in (("FallDistance", 0.0), ("OnGround", False), ("HurtTime", 0), ("DeathTime", 0),
                       ("PortalCooldown", 0)):
        if key in record:
            record[key] = _replace(record[key], value)
