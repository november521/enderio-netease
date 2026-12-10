from mod.common.mod import Mod
import mod.server.extraServerApi as serverApi


@Mod.Binding(name="EnderIO", version="0.4.100")
class EnderIO(object):
    @Mod.InitClient()
    def init_client(self):
        import mod.client.extraClientApi as clientApi
        clientApi.RegisterSystem("enderio", "client", "EnderIOScripts.client.EnderIOClient")

    @Mod.InitServer()
    def init_server(self):
        serverApi.RegisterSystem(
            "enderio", "server", "EnderIOScripts.server.EnderIOServer"
        )
