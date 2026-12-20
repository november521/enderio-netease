from EnderIOScripts.item_stack import item_name
from EnderIOScripts.tools.soul_vial.templates import TEMPLATE_AUX


VIAL = "enderio:soul_vial"
# Persisted data values. 0 is empty, 1 requires an individual snapshot.
# The remaining values are fixed in enderio_soul_binding.json, never inferred from order.
CAPTURED = 1
CAPTURE_EVENT = "SoulVialCapture"
RELEASE_EVENT = "SoulVialRelease"
RESULT_EVENT = "SoulVialResult"
FLUIDS = frozenset(("minecraft:water", "minecraft:flowing_water", "minecraft:lava", "minecraft:flowing_lava"))


def vial_aux(stack):
    """Return the same soul key for native items and older data-value stacks."""
    name = item_name(stack)
    if name != VIAL and name not in TEMPLATE_AUX:
        return None
    aux = stack.get("newAuxValue", stack.get("auxValue", 0))
    if type(aux) is int:
        if name == VIAL:
            return aux
        if aux == 0:
            return TEMPLATE_AUX[name]


def empty_vial():
    return dict(newItemName=VIAL, newAuxValue=0, count=1)
