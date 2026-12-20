from copy import deepcopy
from itertools import product

from EnderIOScripts import redstone_control
from EnderIOScripts.block_faces import FACES
from EnderIOScripts.conduits.item_config import EXTRACT_REDSTONE_CONTROL


BUNDLE_BLOCK_ID = "enderio:conduit_bundle"
BUNDLE_DATA_KEY = "enderio:conduit_bundle"
BUNDLE_VERSION = 3
ITEM_PART = "enderio:item"
ENERGY_PARTS = ("enderio:energy", "enderio:enhanced_energy", "enderio:ender_energy")
ITEM_TIERS = (ITEM_PART, "enderio:enhanced_item", "enderio:ender_item")
FLUID_PARTS = ("enderio:fluid", "enderio:pressurized_fluid", "enderio:ender_fluid")
REDSTONE_PART = "enderio:redstone"
FAMILIES = {"item": ITEM_TIERS, "energy": ENERGY_PARTS, "fluid": FLUID_PARTS, "redstone": (REDSTONE_PART,)}
PART_ITEMS = dict((part, part + "_conduit") for family in FAMILIES.values() for part in family)
PART_ITEMS[ITEM_PART] = BUNDLE_BLOCK_ID
ITEM_PARTS = dict((item, part) for part, item in PART_ITEMS.items())
BUNDLE_BLOCKS = frozenset(ITEM_PARTS)
CONTENT_STATE = "enderio:content"


CONTENT_PAGE = "enderio:content_page"
# Preserve the original seven states. The remaining compositions use two small
# native state properties so that structures and native loot work without scripts.
COMPOSITIONS = [(), (ITEM_PART,)] + [(e,) for e in ENERGY_PARTS] + [(ITEM_PART, e) for e in ENERGY_PARTS]
for selection in product((None,) + ITEM_TIERS, (None,) + ENERGY_PARTS,
                         (None,) + FLUID_PARTS, (None, REDSTONE_PART)):
    composition = tuple(p for p in selection if p)
    if composition not in COMPOSITIONS:
        COMPOSITIONS.append(composition)
CONTENT_CODES = dict((frozenset(parts), i) for i, parts in enumerate(COMPOSITIONS))
REDSTONE_HOST = PART_ITEMS[REDSTONE_PART]
# This host always contains redstone. Code 0 is the standalone conduit.
REDSTONE_COMPOSITIONS = [parts for parts in COMPOSITIONS if REDSTONE_PART in parts]
REDSTONE_CODES = dict((frozenset(parts), i) for i, parts in enumerate(REDSTONE_COMPOSITIONS))


def new_bundle(block=BUNDLE_BLOCK_ID, content=0):
    compositions = REDSTONE_COMPOSITIONS if block == REDSTONE_HOST else COMPOSITIONS
    parts = compositions[content] if 0 < content < len(compositions) else (ITEM_PARTS[block],)
    return {"version": BUNDLE_VERSION, "parts": {part: {"sides": {}} for part in parts}}


def family_part(bundle, family):
    return next((p for p in FAMILIES[family] if bundle and p in bundle["parts"]), None)


def energy_part(bundle):
    return family_part(bundle, "energy")


def item_part(bundle):
    return family_part(bundle, "item")


def upgrade_item_defaults(bundle):
    # Old ports implicitly extracted without a redstone signal. Materialize
    # that setting once, without changing any explicitly configured mode.
    if bundle.get("version", 1) >= BUNDLE_VERSION or not item_part(bundle):
        return bundle
    updated = deepcopy(bundle)
    sides = updated["parts"][item_part(updated)]["sides"]
    for face in FACES:
        sides.setdefault(face, {}).setdefault(EXTRACT_REDSTONE_CONTROL, redstone_control.ALWAYS_ACTIVE)
    updated["version"] = BUNDLE_VERSION
    return updated


def fluid_part(bundle):
    return family_part(bundle, "fluid")


def redstone_part(bundle):
    return family_part(bundle, "redstone")


def content_state(bundle, block):
    parts = frozenset(bundle["parts"])
    if block == REDSTONE_HOST:
        return REDSTONE_CODES[parts]
    return 0 if parts == frozenset((ITEM_PARTS[block],)) else CONTENT_CODES[parts]


def install_part(bundle, part):
    parts = bundle["parts"]
    if part in parts:
        return None, None
    group = next(group for group in FAMILIES.values() if part in group)
    replaced = next((p for p in group if p in parts), None)
    if replaced and group.index(replaced) >= group.index(part):
        return None, None
    updated = deepcopy(bundle)
    updated["version"] = BUNDLE_VERSION
    parts = updated["parts"]
    parts[part] = parts.pop(replaced) if replaced else {"sides": {}}
    return updated, replaced


def remove_part(bundle, part):
    if len(bundle["parts"]) == 1 or part not in bundle["parts"]:
        return None
    updated = deepcopy(bundle)
    del updated["parts"][part]
    return updated
