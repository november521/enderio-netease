"""Match the three native input slots without changing their contents."""

from itertools import permutations

from ..item_stack import item_name, stack_count
from .recipe_data import ALLOYS
from .recipe_tags import TAG_MEMBERS


FURNACE_ENERGY = 1500
_ITEM_TAGS = {}
for _tag, _members in TAG_MEMBERS.items():
    for _member in _members:
        _ITEM_TAGS.setdefault(_member, set()).add("#" + _tag)


# Restrict matching to recipes with a compatible ingredient for every occupied
# slot. Keep recipe order for deterministic selection when tags overlap.
_BY_INGREDIENT = {}
for _index, (_inputs, _output, _yield, _energy) in enumerate(ALLOYS):
    for _ingredient, _required in _inputs:
        _alternatives = _ingredient if isinstance(_ingredient, tuple) else (_ingredient,)
        for _key in _alternatives:
            _BY_INGREDIENT.setdefault(_key, set()).add(_index)


def _keys(name, item_tags):
    keys = set(_ITEM_TAGS.get(name, ()))
    keys.add(name)
    if item_tags is not None:
        keys.update("#" + tag.lstrip("#") for tag in (item_tags(name) or ()))
    return keys


def _alloy(stacks, occupied, item_tags, partial):
    candidates = None
    slot_keys = []
    for slot in occupied:
        keys = _keys(item_name(stacks[slot]), item_tags)
        slot_keys.append(keys)
        possible = set()
        for key in keys:
            possible.update(_BY_INGREDIENT.get(key, ()))
        candidates = possible if candidates is None else candidates.intersection(possible)
        if not candidates:
            return None

    for index in sorted(candidates):
        ingredients, output, count, energy = ALLOYS[index]
        if not partial and len(ingredients) != len(occupied):
            continue
        # Each slot must satisfy a distinct ingredient. Trying assignments also
        # handles an item that belongs to two different ingredient tags.
        for assignment in permutations(ingredients, len(occupied)):
            consume = [0, 0, 0]
            for (ingredient, required), slot, keys in zip(assignment, occupied, slot_keys):
                alternatives = ingredient if isinstance(ingredient, tuple) else (ingredient,)
                if not any(key in keys for key in alternatives):
                    break
                if not partial and stack_count(stacks[slot]) < required:
                    break
                consume[slot] = required
            else:
                return {"consume": consume, "energy": energy, "output": {
                    "newItemName": output, "newAuxValue": 0, "count": count}}
    return None


def _aux(stack):
    return stack.get("newAuxValue", stack.get("auxValue", 0))


def _furnace(stacks, occupied, furnace_recipe, partial):
    if furnace_recipe is None:
        return None
    first = stacks[occupied[0]]
    name = item_name(first)
    # Damageable items can have different damage values but smelt to the same
    # nugget. Look up each distinct auxiliary value before batching them.
    results = {}
    output = None
    for slot in occupied:
        stack = stacks[slot]
        if item_name(stack) != name:
            return None
        aux = _aux(stack)
        if aux not in results:
            results[aux] = furnace_recipe(name, aux)
        result = results[aux]
        if not result or (output is not None and result != output):
            return None
        output = result
    batch = dict(output)
    required = batch.pop("input_count", 1)
    if required < 1:
        return None
    available = sum(stack_count(stacks[slot]) for slot in occupied)
    batches = min(3, available // required)
    if not batches and not partial:
        return None
    remaining = batches * required
    consume = [0, 0, 0]
    for slot in reversed(occupied):
        consume[slot] = min(remaining, stack_count(stacks[slot]))
        remaining -= consume[slot]
    batch["count"] = output.get("count", 1) * batches
    return {"consume": consume, "output": batch, "energy": FURNACE_ENERGY}


def _find(stacks, mode, item_tags, furnace_recipe, partial):
    occupied = [i for i, stack in enumerate(stacks)
                if item_name(stack) not in (None, "minecraft:air") and stack_count(stack) > 0]
    if not occupied:
        return None
    if mode in ("all", "alloys", "alloy"):
        alloy = _alloy(stacks, occupied, item_tags, partial)
        if alloy:
            return alloy
    if mode in ("all", "furnace"):
        return _furnace(stacks, occupied, furnace_recipe, partial)
    return None


def find_recipe(slots, mode, item_tags=None, furnace_recipe=None):
    return _find(slots, mode, item_tags, furnace_recipe, False)


def can_accept(slots, slot, stack, mode, item_tags=None, furnace_recipe=None):
    if slot not in (0, 1, 2) or not item_name(stack) or stack_count(stack) <= 0:
        return False
    prospective = list(slots)
    prospective[slot] = stack
    return bool(_find(prospective, mode, item_tags, furnace_recipe, True))
