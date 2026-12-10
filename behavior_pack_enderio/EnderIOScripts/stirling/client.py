from functools import partial

import mod.client.extraClientApi as clientApi

from EnderIOScripts.machines.client.view import MachineView
from EnderIOScripts.stirling import CAPACITOR_SLOT, COLLECTION, SCREEN, TITLE
from EnderIOScripts.stirling.inventory import accepts
from EnderIOScripts.stirling.screen import StirlingPanel


SOUND = "enderio.stirling_generator.burn"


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
        super(StirlingView, self).destroy()
        for sound, _ in self.sounds.values():
            if sound:
                self.audio.StopCustomMusicById(sound, 0)
        self.sounds.clear()
