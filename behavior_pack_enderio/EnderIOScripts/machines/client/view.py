import mod.client.extraClientApi as clientApi

from EnderIOScripts.item_stack import item_name, stack_count
from EnderIOScripts.machines import MENU_ACTION


class MachineView(object):
    """Attach a controller after NetEase opens the native block container."""

    def __init__(self, system, root, screen, marker, create_panel):
        self.system = system
        self.root = root
        self.screen = screen
        self.screen_name = screen.split(".")[-1]
        self.marker = marker
        self.create_panel = create_panel
        self.state = None
        self.last_session = 0
        self.pushed = False
        self.closing = False
        self.panel = None

    def is_screen(self, args):
        return args.get("screenDef") == self.screen or args.get("screenName") in (self.screen, self.screen_name)

    def active_preview(self):
        if not self.pushed or self.closing or (self.state and self.state.get("closed")):
            return None
        if self.panel and self.panel.io and self.panel.io.visible:
            return self.panel.io.preview
        return None

    def detach_panel(self):
        if self.panel and self.panel.io:
            self.panel.io.preview.close()
        self.panel = None

    def destroy(self):
        self.detach_panel()
        self.state = None
        self.pushed = False

    def on_push(self, args):
        if self.is_screen(args):
            self.pushed = True
            self.closing = False
        else:
            preview = self.active_preview()
            if preview is not None:
                preview.drag.leave()

    def on_pop(self, args):
        if self.is_screen(args):
            overlay = self.panel.io if self.panel else None
            print("[EnderIO][IOPreview] screen.pop io_open={}".format(bool(overlay and overlay.visible)))
            self.detach_panel()
            self.request("close")
            self.pushed = False
            self.state = None

    def on_state(self, args):
        if args.get("open"):
            # Opening is a handshake. A repeated or delayed handshake must never
            # overwrite a newer snapshot or revive a session waiting to close.
            if args["session"] <= self.last_session:
                return
            self.last_session = args["session"]
            self.detach_panel()
            self.state = args
        elif (self.state is not None and self.state["session"] == args["session"]
              and not self.state.get("closed")):
            self.state = args
            if self.panel and not args.get("closed"):
                self.panel.draw(args)

    def request(self, option, **fields):
        if self.state is not None:
            self.system.NotifyToServer(MENU_ACTION, dict(fields, session=self.state["session"], option=option))

    def quick_move(self, slot):
        if (not self.pushed or self.closing or not self.panel or not self.state
                or self.state.get("closed") or self.state.get("delivering")
                or (self.panel.io and self.panel.io.visible)):
            return
        items = clientApi.GetEngineCompFactory().CreateItem(clientApi.GetLocalPlayerId())
        stack = items.GetPlayerItem(clientApi.GetMinecraftEnum().ItemPosType.INVENTORY, slot)
        if stack_count(stack) and item_name(stack) != "minecraft:air":
            self.request("quick_move", slot=slot, item=item_name(stack), count=stack["count"],
                         aux=stack.get("newAuxValue", stack.get("auxValue", 0)))

    def update(self):
        if not self.pushed or self.closing or self.state is None:
            return
        node = clientApi.GetTopUINode()
        if node is None or not node.GetBaseUIControl(self.root + self.marker):
            return
        if self.state.get("closed"):
            self.closing = True
            print("[EnderIO][IOPreview] server requested screen.pop")
            clientApi.PopTopUI()
            return
        if self.panel is None:
            self.panel = self.create_panel(node, self.root, self.request)
            self.request("ready")
        return self.panel


class LoopingMachineView(MachineView):
    """Keep one audible loop per working machine while effect messages arrive."""

    def __init__(self, system, root, screen, marker, create_panel):
        super(LoopingMachineView, self).__init__(system, root, screen, marker, create_panel)
        self.clock = 0
        self.sounds = {}
        self.audio = None
        self.particles = None
        self.game = None

    def update(self):
        self.clock += 1
        if self.game and self.clock % 10 == 0:
            dimension = self.game.GetCurrentDimension()
            for key, (sound, seen) in list(self.sounds.items()):
                if key[0] != dimension or self.clock - seen > 42:
                    if sound:
                        self.audio.StopCustomMusicById(sound, 0)
                    del self.sounds[key]
        panel = super(LoopingMachineView, self).update()
        if panel is not None and "installed" in self.state:
            panel.animate(self.state, self.clock)
        return panel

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
            sound = self.audio.PlayCustomMusic(self.sound, center, 1.0, 1.0, True)
        self.sounds[key] = sound, self.clock
        point = tuple(args["particle"])
        for particle in self.effect_particles:
            self.particles.Create(particle, point)

    def destroy(self):
        super(LoopingMachineView, self).destroy()
        for sound, _ in self.sounds.values():
            if sound:
                self.audio.StopCustomMusicById(sound, 0)
        self.sounds.clear()

class ProcessingMachineView(LoopingMachineView):
    """Common native container events for machines that lock slots during delivery."""

    def is_machine_container(self, args):
        return (self.pushed and args.get("collectionType") == self.collection
                and args.get("collectionName") == self.title)

    def on_remove(self, args):
        if self.is_machine_container(args) and (self.state or {}).get("delivering"):
            args["cancel"] = True

    def on_put(self, args, adding=False):
        if not self.is_machine_container(args):
            return
        if (self.state or {}).get("delivering"):
            args["cancel"] = True
            return
        stack = args.get("itemDict")
        if not stack_count(stack) or item_name(stack) == "minecraft:air":
            return
        if not self.accepts(args.get("collectionIndex"), stack, adding):
            args["cancel"] = True

    def on_add(self, args):
        self.on_put(args, adding=True)

    def update(self):
        panel = super(ProcessingMachineView, self).update()
        if panel is not None:
            panel.layout_close_button()
