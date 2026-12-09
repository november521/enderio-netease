from mod.common.mod import Mod

from EnderIOInventoryProbe import NAMESPACE


@Mod.Binding(name="EnderIOInventoryProbe", version="0.1.0")
class InventoryProbe(object):
    @Mod.InitServer()
    def init_server(self):
        import mod.server.extraServerApi as serverApi
        serverApi.RegisterSystem(NAMESPACE, "server", "EnderIOInventoryProbe.server.ProbeServer")

    @Mod.InitClient()
    def init_client(self):
        import mod.client.extraClientApi as clientApi
        clientApi.RegisterSystem(NAMESPACE, "client", "EnderIOInventoryProbe.client.ProbeClient")
