# -*- coding: utf-8 -*-
from collections import deque
import time

from EnderIOScripts.machines import CRAFT_SYNC_TICKS
from EnderIOScripts.machines.client.powered import ProcessingMachinePanel


TICK_SECONDS = 1.0 / 20
DISPLAY_DELAY = CRAFT_SYNC_TICKS * TICK_SECONDS


class ProgressWidget(object):
    """All images of a recipe share one confirmed progress value per frame."""
    progress_paths = ("/progress",)
    progress_hits = ("/progress_hit",)

    def __init__(self, node, root, request, conduit_at):
        super(ProgressWidget, self).__init__(node, root, request, conduit_at)
        self.progress_images = tuple(self.get(path).asImage() for path in self.progress_paths)
        self.progress_samples = deque()
        self.drawn_progress = None
        for path in self.progress_hits:
            self.bind("/panel" + path, None, "progress")

    def draw_machine(self, state, previous):
        super(ProgressWidget, self).draw_machine(state, previous)
        self.record_progress(state, previous)

    def advance_progress(self, value):
        # Only a full state can start, stop or replace a recipe.
        state = self.state
        if state and state["status"] == "active" and state["progress"] < value <= 1.0:
            state["progress"] = value
            self.record_progress(state, state)
            if self.tip_topic == "progress":
                self.refresh_tip()

    def record_progress(self, state, previous):
        now = time.time()
        samples = self.progress_samples
        value = min(1.0, max(0.0, state["progress"]))
        if samples:
            last_time, last_value = samples[-1]
            if now < last_time:
                samples.clear()
            elif previous.get("completed") and (not value or state["status"] == "active"):
                # Show the completed arrow for one tick before the next batch starts at zero.
                reset = min(now, last_time + TICK_SECONDS)
                samples.extend(((reset, 1.0), (reset, 0.0)))
            elif (state["status"] != "active" or previous["status"] != "active" or value < last_value or
                  (previous.get("progress_input") and state.get("progress_input")
                   and previous["progress_input"] != state["progress_input"])):
                samples.clear()
        if samples and samples[-1][0] < now - DISPLAY_DELAY:
            samples.append((now - DISPLAY_DELAY, samples[-1][1]))
        samples.append((now, value))
        self.render_progress(now)

    def render_progress(self, now=None):
        samples = self.progress_samples
        if not samples or (len(samples) == 1 and self.drawn_progress == samples[0][1]):
            return
        cursor = (time.time() if now is None else now) - DISPLAY_DELAY
        while len(samples) > 1 and samples[1][0] <= cursor:
            samples.popleft()
        start, value = samples[0]
        if len(samples) > 1 and cursor > start:
            end, target = samples[1]
            value += (target - value) * (cursor - start) / (end - start)
        if value != self.drawn_progress:
            for image in self.progress_images:
                image.SetSpriteClipRatio(1.0 - value)
            self.drawn_progress = value


class AnimatedProgressPanel(ProgressWidget, ProcessingMachinePanel):
    def tip_content(self, topic):
        if topic == "progress":
            return (u"进度 %d％" % int(self.state["progress"] * 100),)
        return super(AnimatedProgressPanel, self).tip_content(topic)
