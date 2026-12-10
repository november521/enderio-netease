# -*- coding: utf-8 -*-
import math
from functools import partial

import mod.client.extraClientApi as clientApi

from EnderIOScripts.block_faces import FACES
from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts import redstone_control
from EnderIOScripts.machines.screen import MachineScreen, MachineView
from EnderIOScripts.machines.io_config import mode_variables
from EnderIOScripts.stirling import CAPACITOR_SLOT, COLLECTION, SCREEN, TITLE
from EnderIOScripts.stirling.inventory import accepts


TEXTURES = "textures/ui/enderio/stirling/"
REDSTONE_OVERLAY = "/redstone_overlay"
REDSTONE_PICKER = REDSTONE_OVERLAY + "/picker"
SOUND = "enderio.stirling_generator.burn"
STATUS = {
    "active": u"工作中", "idle": u"空闲", "empty": u"输入为空", "redstone": u"红石信号阻止工作",
    "capacitor": u"缺少电容", "full": u"能量已满",
}
REDSTONE = {
    "always_active": u"始终工作", "active_with_signal": u"收到信号时工作",
    "active_without_signal": u"未收到信号时工作", "never_active": u"从不工作",
}


def face_texture(face, facing):
    if face in ("up", "down"):
        texture = "top" if face == "up" else "bottom"
    elif face == facing:
        texture = "back"
    elif FACES[FACES.index(face) ^ 1] == facing:
        texture = "front"
    else:
        texture = "side"
    return TEXTURES + "face_" + texture


def preview_appearance(state):
    values = mode_variables(state["faces"])
    # The neutral body has its back to north. Decals stay on the world axes.
    values["variable.eio_body_yaw"] = {"east": 90.0, "south": 180.0, "west": -90.0}.get(state["facing"], 0.0)
    values["variable.eio_active"] = float(state.get("active", False))
    return {"entity_identifier": "enderio:stirling_io_preview", "molang_dict": values}


class StirlingView(MachineView):
    def __init__(self, system, root):
        panel = partial(StirlingPanel, conduit_at=system.display.preview_conduit)
        super(StirlingView, self).__init__(system, root, SCREEN, "/panel/stirling_marker", panel)
        self.clock = 0
        self.sounds = {}
        self.audio = None
        self.particles = None
        self.game = None

    def on_put(self, args):
        if (self.pushed and args.get("collectionType") == COLLECTION
                and args.get("collectionName") == TITLE
                and not accepts(args.get("collectionIndex"), args.get("itemDict"))):
            args["cancel"] = True

    def on_add(self, args):
        self.on_put(args)
        if (self.pushed and self.state and self.state.get("installed")
                and args.get("collectionType") == COLLECTION and args.get("collectionName") == TITLE
                and args.get("collectionIndex") == CAPACITOR_SLOT):
            args["cancel"] = True

    def update(self):
        self.clock += 1
        if self.game and self.clock % 10 == 0:
            dimension = self.game.GetCurrentDimension()
            for key, (sound, seen) in list(self.sounds.items()):
                if key[0] != dimension or self.clock - seen > 42:
                    if sound:
                        self.audio.StopCustomMusicById(sound, 0)
                    del self.sounds[key]
        panel = super(StirlingView, self).update()
        if panel is not None and "installed" in self.state:
            panel.animate(self.state, self.clock)

    def on_effect(self, args):
        if self.game is None:
            factory = clientApi.GetEngineCompFactory()
            level = clientApi.GetLevelId()
            self.game = factory.CreateGame(level)
            self.audio = factory.CreateCustomAudio(level)
            self.particles = factory.CreateParticleSystem(level)
        dimension = args["dimension"]
        if self.game.GetCurrentDimension() != dimension:
            return
        position = tuple(args["pos"])
        key = dimension, position
        sound, _ = self.sounds.get(key, (None, 0))
        if not sound:
            center = position[0] + 0.5, position[1], position[2] + 0.5
            sound = self.audio.PlayCustomMusic(SOUND, center, 1.0, 1.0, True)
        self.sounds[key] = sound, self.clock
        point = tuple(args["particle"])
        self.particles.Create("minecraft:basic_smoke_particle", point)
        self.particles.Create("minecraft:basic_flame_particle", point)

    def destroy(self):
        for sound, _ in self.sounds.values():
            if sound:
                self.audio.StopCustomMusicById(sound, 0)
        self.sounds.clear()


class StirlingPanel(MachineScreen):
    def __init__(self, node, root, request, conduit_at):
        super(StirlingPanel, self).__init__(node, root, request)
        self.redstone_open = False
        self.pending_redstone = None
        self.add_io_config(face_texture, preview_appearance, "enderio_stirling_io_preview", conduit_at)
        self.bind("/panel/redstone", self.open_redstone, "redstone")
        self.bind("/panel/status", None, "status")
        self.bind("/panel/energy_hit", None, "energy")
        self.bind(REDSTONE_OVERLAY + "/dismiss", self.close_redstone)
        for mode in redstone_control.MODES:
            self.bind(REDSTONE_PICKER + "/" + mode, self.choose_redstone(mode), mode)

    def icon(self, path, texture):
        self.get(path).asImage().SetSprite(TEXTURES + texture)

    def clip(self, path, progress):
        self.get(path).asImage().SetSpriteClipRatio(1.0 - min(1.0, max(0.0, progress)))

    def draw_machine(self, state, previous):
        if previous is None or previous["redstone"] != state["redstone"]:
            self.icon("/redstone/icon", "redstone_" + state["redstone"])
        if self.pending_redstone == state["redstone"]:
            self.pending_redstone = None
            if self.tip_topic is None:
                self.show_tip("redstone", self.get("/redstone"))
        self.icon("/status/icon", "status_" + state["status"])
        set_label_text(self.get("/generation").asLabel(), u"正在发电%.2f\u00b5I/t" % state["generation"])
        efficiency = self.get("/efficiency")
        efficiency.SetVisible(state["installed"])
        # Use the full-width glyph to preserve the percent sign in the localized label.
        set_label_text(efficiency.asLabel(), u"效率%d\uff05" % state["efficiency"])
        self.clip("/energy", state["energy"] / float(state["capacity"] or 1))
        self.clip("/flame", state["burn_time"] / float(state["burn_duration"] or 1))
        self.get("/capacitor_hint").SetVisible(not state["installed"])
        self.get("/capacitor_arrow").SetVisible(not state["installed"])
        self.get("/capacitor_ghost").SetVisible(not state["installed"])

    def animate(self, state, clock):
        super(StirlingPanel, self).animate(state, clock)
        if not state["installed"]:
            self.icon("/capacitor_arrow", "capacitor_arrow_%d" % (clock % 90 // 10))
            self.get("/capacitor_hint").SetPosition((12, 27 + round(math.sin(clock * 0.05) * 12)))

    def open_redstone(self, args):
        if self.redstone_open:
            return
        self.redstone_open = True
        self.pending_redstone = None
        self.hide_tip()
        overlay = self.get_control(REDSTONE_OVERLAY)
        overlay.SetVisible(True)
        picker = self.get_control(REDSTONE_PICKER)
        trigger = self.get("/redstone")
        origin_x, origin_y = overlay.GetGlobalPosition()
        view_width, _ = overlay.GetSize()
        x, y = trigger.GetGlobalPosition()
        button_width, button_height = trigger.GetSize()
        width, _ = picker.GetSize()
        # EIO centers the row on an 18-wide choice below its 16-wide trigger.
        left = x - origin_x + (button_width + 2 - width) / 2.0
        top = y - origin_y + button_height + 6
        picker.SetPosition((max(2, min(left, view_width - width - 2)), top))

    def close_redstone(self, args):
        self.redstone_open = False
        self.get_control(REDSTONE_OVERLAY).SetVisible(False)
        self.hide_tip()

    def choose_redstone(self, mode):
        def choose(args):
            if self.redstone_open:
                self.close_redstone(args)
                if self.touch:
                    self.pending_redstone = mode
                self.request("redstone", value=mode)
        return choose

    def hover_in(self, topic, args):
        if self.redstone_open == (topic in REDSTONE):
            super(StirlingPanel, self).hover_in(topic, args)

    def tip_content(self, topic):
        if topic == "energy":
            if self.state["installed"]:
                return (u"{:,}/{:,} \u00b5I".format(self.state["energy"], self.state["capacity"]),)
            return (u"缺少电容", u"插入电容后机器才能工作")
        if topic == "status":
            return tuple(STATUS[reason] for reason in self.state["reasons"])
        if topic == "redstone":
            return (REDSTONE[self.state["redstone"]],)
        if topic in REDSTONE:
            return (REDSTONE[topic],)
        return super(StirlingPanel, self).tip_content(topic)
