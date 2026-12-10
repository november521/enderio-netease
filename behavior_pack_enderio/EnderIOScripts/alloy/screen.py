# -*- coding: utf-8 -*-
from EnderIOScripts.machines.client.powered import PoweredMachinePanel


MODES = {"furnace": u"仅烧炼", "all": u"合金和烧炼配方", "alloys": u"仅合金配方"}
# The centered 208px panel needs 19px above it for the machine toolbar tab.
TAB_VIEW_HEIGHT = 208 + 2 * 19


class AlloyPanel(PoweredMachinePanel):
    textures = "textures/ui/enderio/alloy/"
    preview_entity = "enderio:alloy_io_preview"
    model_name = "enderio_alloy_io_preview"
    face_textures = "textures/blocks/machine_"
    status_labels = {
        "active": u"机器正在运行", "idle": u"机器已就绪", "empty": u"未输入物品",
        "redstone": u"机器已被红石信号关闭", "capacitor": u"安装电容才能使用机器",
        "energy": u"能量不足，机器无法工作", "full": u"输出槽空间不足",
    }

    def __init__(self, node, root, request, conduit_at):
        super(AlloyPanel, self).__init__(node, root, request, conduit_at)
        self.external_close = False
        self.close_beside_controls = False
        self.viewport = self.get_control("/tooltip_layer")
        self.add_choice("mode", MODES)
        self.bind("/mode_overlay/cycle", self.cycle_mode, "mode")
        for side in ("left", "right"):
            self.bind("/panel/progress_hit_" + side, None, "progress")

    def layout_close_button(self):
        width, height = self.viewport.GetSize()
        external = width >= 176 and height >= TAB_VIEW_HEIGHT
        # When the centered panel itself is cropped, leave the I/O button clickable.
        beside = height < 202
        if beside != self.close_beside_controls:
            self.get_control("/compact_close_area/close").SetFullPosition(
                "x", {"absoluteValue": -25 if beside else -5})
            self.close_beside_controls = beside
        if external != self.external_close:
            self.get("/close_tab_join").SetVisible(external)
            self.get("/close_tab").SetVisible(external)
            self.get_control("/compact_close_area").SetVisible(not external)
            self.external_close = external

    def cycle_mode(self, args):
        self.request("cycle_mode")

    def open_picker(self, name, args):
        if name == "mode":
            if self.open_choice is not None or self.state is None:
                return
            x, y = self.get("/mode").GetGlobalPosition()
            left, top = self.viewport.GetGlobalPosition()
            self.get_control("/mode_overlay/cycle").SetPosition((x - left, y - top))
            self.cycle_mode(args)
        super(AlloyPanel, self).open_picker(name, args)

    def face_texture(self, face, facing):
        material = self.face_material(face, facing)
        if material == "front":
            return "textures/blocks/alloy_smelter_front"
        return self.face_textures + material

    def icon(self, path, texture):
        if texture.startswith("redstone_"):
            self.get(path).asImage().SetSprite("textures/ui/enderio/" + texture)
        else:
            super(AlloyPanel, self).icon(path, texture)

    def draw_machine(self, state, previous):
        super(AlloyPanel, self).draw_machine(state, previous)
        old_mode = previous["mode"] if previous else "all"
        mode = state["mode"]
        if old_mode != mode:
            if old_mode != "all":
                self.get("/background/" + old_mode).SetVisible(False)
            if mode != "all":
                self.get("/background/" + mode).SetVisible(True)
        for side in ("left", "right"):
            self.clip("/progress_" + side, state["progress"])
        self.get("/energy_error").SetVisible(not state["installed"])

    def tip_content(self, topic):
        if topic == "progress":
            return (u"进度 %d\uff05" % int(self.state["progress"] * 100),)
        return super(AlloyPanel, self).tip_content(topic)
