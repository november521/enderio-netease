# -*- coding: utf-8 -*-
from EnderIOScripts.machines.client.powered import ProcessingMachinePanel


MODES = {"furnace": u"仅烧炼", "all": u"合金和烧炼配方", "alloys": u"仅合金配方"}


class AlloyPanel(ProcessingMachinePanel):
    preview_entity = "enderio:alloy_io_preview"
    model_name = "enderio_alloy_io_preview"
    front_texture = "textures/blocks/alloy_smelter_front"

    def __init__(self, node, root, request, conduit_at):
        super(AlloyPanel, self).__init__(node, root, request, conduit_at)
        self.add_choice("mode", MODES)
        self.bind("/mode_overlay/cycle", self.cycle_mode, "mode")
        for side in ("left", "right"):
            self.bind("/panel/progress_hit_" + side, None, "progress")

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

    def tip_content(self, topic):
        if topic == "progress":
            return (u"进度 %d\uff05" % int(self.state["progress"] * 100),)
        return super(AlloyPanel, self).tip_content(topic)
