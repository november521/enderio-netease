# -*- coding: utf-8 -*-
import mod.client.extraClientApi as clientApi
from EnderIOScripts.conduits.port_views import APPEARANCE_EVENT
from EnderIOScripts.conduits.ports import VANILLA_PORT_USE_BLOCKS
from EnderIOScripts.port_display import PortDisplay
from EnderIOScripts.port_inventory import PORT_SCREEN
from EnderIOScripts.port_screen import ConduitPortScreen


ClientSystem = clientApi.GetClientSystemCls()
NATIVE_SCREEN_NAME = PORT_SCREEN.split(".")[1]
NATIVE_ROOT = "/variables_button_mappings_and_controls/safezone_screen_matrix/inner_matrix/safezone_screen_panel/root_screen_panel"


class EnderIOClient(ClientSystem):
    def __init__(self, namespace, name):
        ClientSystem.__init__(self, namespace, name)
        self.panel = None
        self.ready = False
        self.port_state = None
        self.port_pushed = False
        self.port_closing = False
        self.engine = (clientApi.GetEngineNamespace(), clientApi.GetEngineSystemName())
        self.display = PortDisplay(self, clientApi.GetEngineCompFactory(), clientApi.GetLevelId())
        self.listeners = (
            ("UiInitFinished", self, self.register),
            ("OnLocalPlayerStopLoading", self.display, self.display.on_world_ready),
            ("ModBlockEntityLoadedClientEvent", self.display, self.display.on_model_loaded),
            ("ChunkAcquireDiscardedClientEvent", self.display, self.display.on_chunk_unloaded),
            ("DimensionChangeClientEvent", self.display, self.display.on_dimension_changed),
            ("OnScriptTickClient", self, self.on_tick),
            ("GameRenderTickEvent", self, self.on_render_tick),
            ("PushScreenEvent", self, self.on_screen_pushed),
            ("PopScreenEvent", self, self.on_screen_popped),
            ("RightClickBeforeClientEvent", self.display, self.display.on_right_click),
        )
        # The SDK looks up the handler by name on its registered receiver.
        for event, receiver, handler in self.listeners:
            self.ListenForEvent(self.engine[0], self.engine[1], event, receiver, handler)
        self.ListenForEvent("enderio", "server", "ConduitPortState", self, self.show_port)
        self.ListenForEvent("enderio", "server", APPEARANCE_EVENT, self.display, self.display.on_appearance)

    def register(self, args):
        factory = clientApi.GetEngineCompFactory()
        whitelist = factory.CreateBlockUseEventWhiteList(clientApi.GetLevelId())
        for identifier in VANILLA_PORT_USE_BLOCKS:
            whitelist.AddBlockItemListenForUseEvent(identifier + ":*")
        self.ready = True

    def show_port(self, args):
        if args.get("busy"):
            clientApi.GetEngineCompFactory().CreateGame(clientApi.GetLevelId()).SetTipMessage("此端口正在使用")
            return
        if args.get("open"):
            if self.panel is not None and self.panel.session != args["session"]:
                self.panel = None
            self.port_state = args
            self.port_closing = False
            return
        if self.port_state is None or self.port_state["session"] != args["session"]:
            return
        if args.get("closed"):
            self.port_closing = True
            return
        self.port_state = args
        if self.panel is not None and self.panel.session == args["session"]:
            self.panel.set_state(args)

    @staticmethod
    def is_port_screen(args):
        return args.get("screenDef") == PORT_SCREEN or args.get("screenName") in (PORT_SCREEN, NATIVE_SCREEN_NAME)

    def on_screen_pushed(self, args):
        if self.is_port_screen(args):
            self.port_pushed = True

    def on_screen_popped(self, args):
        if not self.is_port_screen(args):
            return
        state = self.port_state
        self.panel = None
        self.port_state = None
        self.port_pushed = False
        self.port_closing = False
        if state is not None:
            self.NotifyToServer("ConduitPortAction", {"session": state["session"], "option": "close"})

    def on_tick(self):
        self.display.on_tick()
        self.update_port()

    def update_port(self):
        if not self.port_pushed or self.port_state is None:
            return
        if self.panel is None or self.port_closing:
            # The engine creates the native screen, so obtain its controls after it is pushed.
            node = clientApi.GetTopUINode()
            if node is None:
                return
            if not node.GetBaseUIControl(NATIVE_ROOT + "/panel/port_marker"):
                return
            if self.port_closing:
                clientApi.PopTopUI()
                return
            self.panel = ConduitPortScreen(self, node, NATIVE_ROOT, self.port_state)
            self.panel.Create()
            self.panel.request("ready", None)
        self.panel.Update()

    def on_render_tick(self, args=None):
        if self.panel is not None:
            self.panel.on_render_tick()

    def Destroy(self):
        self.display.actors.shutdown()
        for event, receiver, handler in self.listeners:
            self.UnListenForEvent(self.engine[0], self.engine[1], event, receiver, handler)
        self.UnListenForEvent("enderio", "server", "ConduitPortState", self, self.show_port)
        self.UnListenForEvent("enderio", "server", APPEARANCE_EVENT, self.display, self.display.on_appearance)
