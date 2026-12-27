# -*- coding: utf-8 -*-
from EnderIOScripts.machines.client.progress import AnimatedProgressPanel


BALL_HEIGHT = 16


class SagMillPanel(AnimatedProgressPanel):
    # Below this height the button would cross the ball and its durability bar.
    close_switch_height = 178
    cropped_close_x = -56
    compact_close_x = -8
    preview_entity = "enderio:sag_mill_io_preview"
    model_name = "enderio_sag_mill_io_preview"

    def __init__(self, node, root, request, conduit_at):
        super(SagMillPanel, self).__init__(node, root, request, conduit_at)
        self.bind("/panel/ball_hit", None, "ball")

    def draw_machine(self, state, previous):
        super(SagMillPanel, self).draw_machine(state, previous)
        # Java shows only whole rows of the bottom of the 4 by 16 gauge.
        rows = int(BALL_HEIGHT * state["ball_remaining"])
        self.clip("/ball_remaining", rows / float(BALL_HEIGHT))

    def tip_content(self, topic):
        if topic == "ball":
            ball = self.state["ball_data"]
            if not ball:
                return (u"当前没有生效的磨珠",)
            return (u"剩余耐久 %d％" % int(self.state["ball_remaining"] * 100),
                    u"半自磨机的磨珠",
                    u"主产物产出 %d％" % round(ball["OutputMultiplier"] * 100),
                    u"副产物产出 %d％" % round(ball["BonusMultiplier"] * 100),
                    u"能量消耗 %d％" % round(ball["PowerUse"] * 100))
        return super(SagMillPanel, self).tip_content(topic)
