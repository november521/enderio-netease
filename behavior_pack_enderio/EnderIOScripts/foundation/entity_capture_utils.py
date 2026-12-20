"""Capture policy shared by soul storage interactions."""


def can_capture(entity, families, rules):
    if entity in ("minecraft:player", "minecraft:ender_dragon"):
        return False
    if entity in rules["whitelist"]:
        return True
    return entity not in rules["blacklist"] and "boss" not in families and "capturing_not_supported" not in families


def mob_category(families):
    if "monster" in families:
        return "monster"
    if "animal" in families:
        return "creature"
    return "misc"
