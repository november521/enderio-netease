"""Fields shared by ModSDK inventory events and IML item ports."""


def item_name(stack, default=None):
    if not stack:
        return default
    return stack.get("newItemName") or stack.get("itemName") or default


def stack_count(stack):
    return stack["count"] if stack else 0
