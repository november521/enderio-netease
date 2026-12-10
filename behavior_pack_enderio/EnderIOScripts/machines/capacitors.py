from EnderIOScripts.item_stack import item_name, stack_count


LEVELS = {
    "enderio:basic_capacitor": 1,
    "enderio:double_layer_capacitor": 2,
    "enderio:octadic_capacitor": 3,
}


def capacitor_level(stack):
    if stack_count(stack) != 1:
        return 0
    return LEVELS.get(item_name(stack), 0)
