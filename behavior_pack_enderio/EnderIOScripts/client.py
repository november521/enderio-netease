import mod.client.extraClientApi as clientApi
from EnderIOScripts.conduits.port_views import APPEARANCE_EVENT
from EnderIOScripts.conduits.ports import VANILLA_PORT_USE_BLOCKS
from EnderIOScripts.port_display import PortDisplay


ClientSystem = clientApi.GetClientSystemCls()


class EnderIOClient(ClientSystem):
    def __init__(self, namespace, name):
        ClientSystem.__init__(self, namespace, name)
        self.panel = None
        self.ready = False
        self.engine = (clientApi.GetEngineNamespace(), clientApi.GetEngineSystemName())
        self.display = PortDisplay(self, clientApi.GetEngineCompFactory(), clientApi.GetLevelId())
        self.listeners = (
            ("UiInitFinished", self, self.register),
            ("OnLocalPlayerStopLoading", self.display, self.display.on_world_ready),
            ("ModBlockEntityLoadedClientEvent", self.display, self.display.on_model_loaded),
            ("ChunkAcquireDiscardedClientEvent", self.display, self.display.on_chunk_unloaded),
            ("DimensionChangeClientEvent", self.display, self.display.on_dimension_changed),
            ("OnScriptTickClient", self.display, self.display.on_tick),
            ("GameRenderTickEvent", self, self.on_render_tick),
            ("RightClickBeforeClientEvent", self.display, self.display.on_right_click),
        )
        # The SDK looks up the handler by name on its registered receiver.
        for event, receiver, handler in self.listeners:
            self.ListenForEvent(self.engine[0], self.engine[1], event, receiver, handler)
        self.ListenForEvent("enderio", "server", "ConduitPortState", self, self.show_port)
        self.ListenForEvent("enderio", "server", APPEARANCE_EVENT, self.display, self.display.on_appearance)

    def register(self, args):
        self.ready = clientApi.RegisterUI(
            "enderio", "conduit_port", "EnderIOScripts.port_screen.ConduitPortScreen", "enderio_port.main")
        factory = clientApi.GetEngineCompFactory()
        whitelist = factory.CreateBlockUseEventWhiteList(clientApi.GetLevelId())
        for identifier in VANILLA_PORT_USE_BLOCKS:
            whitelist.AddBlockItemListenForUseEvent(identifier + ":*")

    def show_port(self, args):
        if self.panel is not None and (self.panel.session == args["session"] or args.get("open")):
            if args.get("closed"):
                self.panel.close(None)
            else:
                self.panel.session = args["session"]
                self.panel.set_state(args)
        elif self.ready and self.panel is None and args.get("open"):
            clientApi.PushScreen("enderio", "conduit_port", args)

    def on_render_tick(self, args=None):
        if self.panel is not None:
            self.panel.on_render_tick()

    def Destroy(self):
        self.display.actors.shutdown()
        for event, receiver, handler in self.listeners:
            self.UnListenForEvent(self.engine[0], self.engine[1], event, receiver, handler)
        self.UnListenForEvent("enderio", "server", "ConduitPortState", self, self.show_port)
        self.UnListenForEvent("enderio", "server", APPEARANCE_EVENT, self.display, self.display.on_appearance)
