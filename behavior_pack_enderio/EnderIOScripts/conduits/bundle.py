from copy import deepcopy


BUNDLE_BLOCK_ID = "enderio:conduit_bundle"
BUNDLE_DATA_KEY = "enderio:conduit_bundle"
ITEM_PART = "enderio:item"
ENERGY_PARTS = ("enderio:energy", "enderio:enhanced_energy", "enderio:ender_energy")
PART_ITEMS = dict((part, part + "_conduit") for part in ENERGY_PARTS)
PART_ITEMS[ITEM_PART] = BUNDLE_BLOCK_ID
ITEM_PARTS = dict((item, part) for part, item in PART_ITEMS.items())
BUNDLE_BLOCKS = frozenset(ITEM_PARTS)
CONTENT_STATE = "enderio:content"


def new_bundle(block=BUNDLE_BLOCK_ID, content=0):
    # Commands and structures can place a non-default state without entity data.
    if content == 1:
        parts = (ITEM_PART,)
    elif content in (2, 3, 4):
        parts = (ENERGY_PARTS[content - 2],)
    elif content in (5, 6, 7):
        parts = (ITEM_PART, ENERGY_PARTS[content - 5])
    else:
        parts = (ITEM_PARTS[block],)
    return {"version": 2, "parts": {part: {"sides": {}} for part in parts}}


def energy_part(bundle):
    parts = bundle["parts"] if bundle else {}
    return next((part for part in ENERGY_PARTS if part in parts), None)


def content_state(bundle, block):
    """Zero is the native host's initial state, including legacy item-only saves."""
    parts = bundle["parts"]
    if len(parts) == 1 and ITEM_PARTS[block] in parts:
        return 0
    energy = energy_part(bundle)
    if energy is None:
        return 1
    return (5 if ITEM_PART in parts else 2) + ENERGY_PARTS.index(energy)


def install_part(bundle, part):
    parts = bundle["parts"]
    if part in parts:
        return None, None
    replaced = energy_part(bundle) if part in ENERGY_PARTS else None
    if replaced and ENERGY_PARTS.index(replaced) >= ENERGY_PARTS.index(part):
        return None, None
    updated = deepcopy(bundle)
    updated["version"] = 2
    parts = updated["parts"]
    parts[part] = parts.pop(replaced) if replaced else {"sides": {}}
    return updated, replaced


def remove_part(bundle, part):
    if len(bundle["parts"]) == 1 or part not in bundle["parts"]:
        return None
    updated = deepcopy(bundle)
    del updated["parts"][part]
    return updated
