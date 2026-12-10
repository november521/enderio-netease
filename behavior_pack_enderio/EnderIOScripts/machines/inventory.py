from EnderIOScripts.item_stack import item_name


class NativeInventory(object):
    def __init__(self, items, dimension, position):
        self.items = items
        self.dimension = dimension
        self.position = position

    def read(self, slot):
        stack = self.items.GetContainerItem(self.position, slot, self.dimension, True)
        return stack if stack and stack.get("count", 0) > 0 and item_name(stack) != "minecraft:air" else None

    def write(self, slot, stack):
        return self.items.SpawnItemToContainer(stack or {}, slot, self.position, self.dimension)

    def limit(self, stack):
        info = self.items.GetItemBasicInfo(item_name(stack), stack.get("newAuxValue", stack.get("auxValue", 0))) or {}
        return info.get("maxStackSize", 64)


def stack_identity(stack):
    return (item_name(stack), stack.get("newAuxValue", stack.get("auxValue", 0)),
            stack.get("userData") or {}, stack.get("extraId") or "",
            stack.get("customTips") or "", stack.get("enchantData") or [])
