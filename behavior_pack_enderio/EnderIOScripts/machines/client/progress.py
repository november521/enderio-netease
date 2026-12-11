# -*- coding: utf-8 -*-
from collections import deque
import time

from EnderIOScripts.machines.client.powered import ProcessingMachinePanel


TICK_SECONDS = 1.0 / 20


class AnimatedProgressPanel(ProcessingMachinePanel):
    """Interpolate between confirmed server samples on each rendered frame."""

    def __init__(self, node, root, request, conduit_at):
        super(AnimatedProgressPanel, self).__init__(node, root, request, conduit_at)
        self.progress_image = self.get("/progress").asImage()
        self.progress_samples = deque()
        self.drawn_progress = None
        self.progress_delay = self.sync_ticks * TICK_SECONDS
        self.bind("/panel/progress_hit", None, "progress")

    def draw_machine(self, state, previous):
        super(AnimatedProgressPanel, self).draw_machine(state, previous)
        self.record_progress(state, previous)

    def tip_content(self, topic):
        if topic == "progress":
            return (u"进度 %d％" % int(self.state["progress"] * 100),)
        return super(AnimatedProgressPanel, self).tip_content(topic)

    def record_progress(self, state, previous):
        now = time.time()
        samples = self.progress_samples
        value = state["progress"]
        if samples:
            last_time, last_value = samples[-1]
            if now < last_time:
                samples.clear()
            elif previous.get("completed") and state["status"] in ("active", "idle"):
                # Show the completed arrow for one tick before the next batch starts at zero.
                reset = min(now, last_time + TICK_SECONDS)
                samples.extend(((reset, 1.0), (reset, 0.0)))
            elif (state["status"] != "active" or value < last_value or
                  (previous.get("progress_input") and state.get("progress_input")
                   and previous["progress_input"] != state["progress_input"])):
                samples.clear()
        if samples and samples[-1][0] < now - self.progress_delay:
            # After a late packet, start moving from the value the player still sees.
            samples.append((now - self.progress_delay, samples[-1][1]))
        samples.append((now, value))
        self.render_progress(now)

    def render_progress(self, now=None):
        # Present one sync interval behind the server. Only paid work can be drawn.
        samples = self.progress_samples
        if not samples:
            return
        if len(samples) > 1:
            cursor = (time.time() if now is None else now) - self.progress_delay
            while len(samples) > 1 and samples[1][0] <= cursor:
                samples.popleft()
        start, value = samples[0]
        if len(samples) > 1 and cursor > start:
            end, target = samples[1]
            value += (target - value) * (cursor - start) / (end - start)
        if value != self.drawn_progress:
            self.progress_image.SetSpriteClipRatio(1.0 - value)
            self.drawn_progress = value
