import mod.client.extraClientApi as clientApi

from EnderIOInventoryProbe import CHEST_PATTERN, LOG_PREFIX, SCREEN, SCREEN_EVENT


ClientSystem = clientApi.GetClientSystemCls()


class ProbeClient(ClientSystem):
    def __init__(self, namespace, name):
        ClientSystem.__init__(self, namespace, name)
        self.engine = clientApi.GetEngineNamespace(), clientApi.GetEngineSystemName()
        self.listeners = (
            ("UiInitFinished", self.register),
            ("PushScreenEvent", self.on_open),
            ("PopScreenAfterClientEvent", self.on_close),
        )
        for event, handler in self.listeners:
            self.ListenForEvent(self.engine[0], self.engine[1], event, self, handler)

    def register(self, args):
        whitelist = clientApi.GetEngineCompFactory().CreateBlockUseEventWhiteList(clientApi.GetLevelId())
        print(LOG_PREFIX + "Client chest event registered: {}".format(whitelist.AddBlockItemListenForUseEvent(CHEST_PATTERN)))

    def on_open(self, args):
        self.report_screen(args, "opened")

    def on_close(self, args):
        self.report_screen(args, "closed")

    def report_screen(self, args, phase):
        if args.get("screenDef") == SCREEN or args.get("screenName") == SCREEN:
            print(LOG_PREFIX + "Client " + phase + " " + SCREEN)
            self.NotifyToServer(SCREEN_EVENT, {"phase": phase})

    def Destroy(self):
        for event, handler in self.listeners:
            self.UnListenForEvent(self.engine[0], self.engine[1], event, self, handler)
