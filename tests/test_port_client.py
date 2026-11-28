import importlib
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from test_conduit_connections import BEHAVIOR, BLOCK_ID


class ClientSystem:
    def __init__(self, namespace, name):
        self.events = {}
        self.sent = []

    def ListenForEvent(self, namespace, name, event, listener, handler):
        self.events[event] = lambda *args: getattr(listener, handler.__name__)(*args)

    def NotifyToServer(self, event, args):
        self.sent.append((event, args))


class PortClientTest(unittest.TestCase):
    def test_camera_hit_sends_port_open_and_reply_pushes_correct_screen(self):
        game = SimpleNamespace(GetCurrentDimension=lambda: 0)
        camera = SimpleNamespace(
            GetPosition=lambda: (6.5, 64.75, 5.5),
            GetForward=lambda: (0.2, 0, 1),
            PickFacing=lambda: {"type": "None"},
        )
        writes, opened = [], []
        def set_molang(*args):
            writes.append(args)
            return len(writes) > 1

        blocks = SimpleNamespace(SetBlockEntityMolangValue=set_molang)
        factory = SimpleNamespace(
            CreateCamera=lambda _: camera, CreateGame=lambda _: game, CreateBlockInfo=lambda _: blocks,
            CreateItem=lambda _: SimpleNamespace(GetCarriedItem=lambda: None),
            CreateBlockUseEventWhiteList=lambda _: SimpleNamespace(AddBlockItemListenForUseEvent=lambda _: True),
        )
        api = ModuleType("mod.client.extraClientApi")
        api.GetEngineCompFactory = lambda: factory
        api.GetEngineNamespace = lambda: "engine"
        api.GetEngineSystemName = lambda: "client"
        api.GetLevelId = lambda: "test"
        api.GetLocalPlayerId = lambda: "player"
        api.GetClientSystemCls = lambda: ClientSystem
        api.RegisterUI = lambda *args: True
        api.PushScreen = lambda *args: opened.append(args)
        mod, client = ModuleType("mod"), ModuleType("mod.client")
        mod.client = client
        client.extraClientApi = api
        modules = {"mod": mod, "mod.client": client, "mod.client.extraClientApi": api}
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            client = importlib.import_module("EnderIOScripts.client").EnderIOClient("enderio", "client")

        client.events["UiInitFinished"]({})
        model_event = {"blockName": BLOCK_ID, "dimensionId": 0, "posX": 7, "posY": 64, "posZ": 8}
        client.events["ModBlockEntityLoadedClientEvent"](model_event)
        client.events["OnScriptTickClient"]()
        self.assertEqual(client.sent, [])
        client.events["OnLocalPlayerStopLoading"]({})
        client.events["OnScriptTickClient"]()
        self.assertEqual(client.sent, [("ConduitPortInterest", {"chunk": [0, 0, 0]})])
        # The renderer can still be unavailable when the server snapshot arrives.
        client.events["ConduitPortAppearance"](
            {"chunk": [0, 0, 0], "snapshot": True, "ports": [[7, 64, 8, 512]]})
        self.assertEqual(writes, [((7, 64, 8), "variable.enderio_ports", 512.0)])
        payload = {"cancel": False}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])
        for _ in range(5):
            client.events["OnScriptTickClient"]()
        self.assertEqual(writes[-1], ((7, 64, 8), "variable.enderio_ports", 512.0))
        self.assertEqual(len(writes), 2)
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertTrue(payload["cancel"])
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {"option": "open", "position": [7, 64, 8], "face": 4}))
        reply = {"session": 1, "face": "west", "open": True, "insert": False, "extract": True}
        client.events["ConduitPortState"](reply)
        self.assertEqual(opened, [("enderio", "conduit_port", reply)])

        client.events["ModBlockEntityLoadedClientEvent"](model_event)
        self.assertEqual(len(writes), 3)
        client.events["ConduitPortAppearance"]({"chunk": [0, 0, 0], "snapshot": True, "ports": []})
        self.assertEqual(writes[-1], ((7, 64, 8), "variable.enderio_ports", 0.0))
        client.events["ConduitPortAppearance"]({"chunk": [0, 0, 0], "ports": [[7, 64, 8, 512]]})
        client.events["ChunkAcquireDiscardedClientEvent"]({"dimension": 0, "chunkPosX": 0, "chunkPosZ": 0})
        payload = {"cancel": False}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])
