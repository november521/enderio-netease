"""Wrap the Java-ordered native creative slots to the scroll area's measured width."""

from EnderIOScripts.creative_order import GROUP_SIZE, ORDER, SORTED_HEAD
from EnderIOScripts.tools.soul_vial.templates import TEMPLATE_AUX


def slot_order(count, head):
    # Sort only the ungrouped items. Keep the group button and its members
    # consecutive, with their native collection indices and input handlers.
    indices = list(range(count))
    group = indices[head:head + count - len(ORDER)]
    del indices[head:head + len(group)]
    return [indices[i] for i in ORDER] + group


class CreativeLayout(object):
    def __init__(self):
        self.open = False
        self.path = None
        self.geometry = None
        self.retry = 0

    def screen_changed(self, event, pushed):
        names = [(event.get(key) or "").split(".")[-1] for key in ("screenName", "screenDef")]
        if any(name in ("inventory_screen", "crafting_screen", "creative_inventory_screen",
                        "inventory_screen_pocket", "crafting_screen_pocket") for name in names):
            self.open = pushed
            self.path = self.geometry = None
            self.retry = 0

    def find(self, node, root):
        paths = [root if node.GetBaseUIControl(root) else ""]
        while paths:
            path = paths.pop()
            children = node.GetChildrenName(path or "/") or []
            if "enderio_ordered_slots" in children:
                return path + "/enderio_ordered_slots"
            # Native grids contain many nested item renderers and never contain the scroll content.
            paths.extend(path + "/" + child for child in children if child not in ("grid", "native"))

    def group_start(self, node):
        # NetEase can insert a group at its sorted icon or append it.
        # Inspect native renderers only when the layout changes.
        for index in (0, SORTED_HEAD):
            path = self.path + "/cell_%d/item_cell/item/common.item_renderer" % index
            renderer = node.GetBaseUIControl(path)
            if not renderer:
                continue
            control = renderer.asItemRenderer()
            if control and (control.GetUiItem() or {}).get("itemName") in TEMPLATE_AUX:
                return index
        return len(ORDER)

    def update(self, node, root):
        if node is None:
            return
        if self.path is None:
            if self.retry:
                self.retry -= 1
                return
            self.path = self.find(node, root)
            if self.path is None:
                self.retry = 14
                return
        panel = node.GetBaseUIControl(self.path)
        if not panel:
            self.path = self.geometry = None
            return
        if not panel.GetVisible():
            self.geometry = None
            return
        width = panel.GetSize()[0]
        first = node.GetBaseUIControl(self.path + "/cell_0")
        if not first or width <= 0:
            return
        cell, height = first.GetSize()
        if cell <= 0 or height <= 0:
            return
        columns = max(1, int(width // cell))
        last = node.GetBaseUIControl(self.path + "/cell_%d" % (len(ORDER) + 1))
        if not last:
            return
        count = len(ORDER) + 1 + (GROUP_SIZE if last.GetVisible() else 0)
        key = columns, cell, height, count
        if key == self.geometry:
            return
        for index, native in enumerate(slot_order(count, self.group_start(node))):
            slot = node.GetBaseUIControl(self.path + "/cell_" + str(native))
            if not slot:
                return
            row, column = divmod(index, columns)
            slot.SetPosition((column * cell, row * height))
        panel.SetFullSize("y", {"absoluteValue": ((count + columns - 1) // columns) * height})
        self.geometry = key
