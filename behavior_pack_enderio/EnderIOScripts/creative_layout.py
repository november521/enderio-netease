"""Wrap the Java-ordered native creative slots to the scroll area's measured width."""


class CreativeLayout(object):
    def __init__(self):
        self.open = False
        self.path = None
        self.geometry = None
        self.retry = 0
        self.reported_grid = False

    def screen_changed(self, event, pushed):
        names = [(event.get(key) or "").split(".")[-1] for key in ("screenName", "screenDef")]
        if any(name in ("inventory_screen", "crafting_screen", "creative_inventory_screen",
                        "inventory_screen_pocket", "crafting_screen_pocket") for name in names):
            self.open = pushed
            self.path = self.geometry = None
            self.retry = 0
            self.reported_grid = False

    def find(self, node, root):
        paths = [root if node.GetBaseUIControl(root) else ""]
        recipe_grid = None
        while paths:
            path = paths.pop()
            children = node.GetChildrenName(path or "/") or []
            if "enderio_ordered_slots" in children:
                return path + "/enderio_ordered_slots"
            if "grid" in children and path.endswith("/scrolling_content") and "recipe_book" in path.split("/"):
                recipe_grid = path
            # Native grids contain many nested item renderers and never contain the scroll content.
            paths.extend(path + "/" + child for child in children if child not in ("grid", "native"))
        if recipe_grid and not self.reported_grid:
            print("[EnderIO][CreativeTab] native recipe grid present; ordered panel missing: " + recipe_grid)
            self.reported_grid = True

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
        width = panel.GetSize()[0]
        first = node.GetBaseUIControl(self.path + "/cell_0")
        if not first or width <= 0:
            return
        cell, height = first.GetSize()
        if cell <= 0 or height <= 0:
            return
        columns = max(1, int(width // cell))
        key = columns, cell, height
        if key == self.geometry:
            return
        count = len(node.GetChildrenName(self.path))
        if not count:
            return
        for index in range(count):
            slot = node.GetBaseUIControl(self.path + "/cell_" + str(index))
            if not slot:
                return
            row, column = divmod(index, columns)
            slot.SetPosition((column * cell, row * height))
        panel.SetFullSize("y", {"absoluteValue": ((count + columns - 1) // columns) * height})
        if self.geometry is None:
            print("[EnderIO][CreativeTab] ordered panel found: slots={} columns={}".format(count, columns))
        self.geometry = key
