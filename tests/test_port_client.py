from collections import defaultdict
import importlib
import json
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_conduit_connections import BEHAVIOR, BLOCK_ID, RESOURCES


class ClientSystem:
    def __init__(self, namespace, name):
        self.events = {}
        self.sent = []

    def ListenForEvent(self, namespace, name, event, listener, handler):
        self.events[event] = lambda *args: getattr(listener, handler.__name__)(*args)

    def NotifyToServer(self, event, args):
        self.sent.append((event, args))


class PortClientTest(unittest.TestCase):
    def test_port_buttons_supply_the_common_button_press_event(self):
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        definitions = {key.split("@", 1)[0]: (key, value) for key, value in layout.items()}
        for name in ("touch_area", "icon_button", "priority_button", "swatch"):
            with self.subTest(template=name):
                press_event = None
                template = name
                while True:
                    key, definition = definitions[template]
                    press_event = press_event or definition.get("$pressed_button_name|default")
                    parent = key.split("@", 1)[1]
                    if parent == "common.button":
                        break
                    template = parent.removeprefix("enderio_port.")
                self.assertEqual(press_event, "button.enderio_port_action")

    def test_port_screen_selects_channels_independently_and_sends_relative_priority(self):
        class ScreenNode:
            def __init__(self, namespace, name, params):
                self.controls = defaultdict(Mock)

            def GetBaseUIControl(self, path):
                return self.controls[path]

        client = ClientSystem("enderio", "client")
        api = ModuleType("mod.client.extraClientApi")
        api.GetSystem = lambda *_: client
        api.GetScreenNodeCls = lambda: ScreenNode
        api.GetViewBinderCls = lambda: SimpleNamespace(BF_ButtonClickUp=0, binding=lambda *_: lambda fn: fn)
        mod, client_package = ModuleType("mod"), ModuleType("mod.client")
        mod.client = client_package
        client_package.extraClientApi = api
        modules = {"mod": mod, "mod.client": client_package, "mod.client.extraClientApi": api}
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            screen_module = importlib.import_module("EnderIOScripts.port_screen")
            config = importlib.import_module("EnderIOScripts.conduits.item_config")
            state = dict(config.DEFAULT_ITEM_CONFIG, session=2, face="west")
            screen = screen_module.ConduitPortScreen("enderio", "conduit_port", state)

        screen.Create()
        layout = json.loads((RESOURCES / "ui/enderio_port.json").read_text(encoding="utf-8"))
        panel = layout["main"]["controls"][0]["panel"]
        self.assertEqual(panel["size"], [206, 195])
        palette = next(control["palette"] for control in panel["controls"] if "palette" in control)
        self.assertEqual([next(iter(swatch)).split("@")[0] for swatch in palette["controls"][2:]],
                         list(screen_module.CHANNELS))

        def touch(path):
            control = screen.controls["/panel" + path]
            callback = control.asButton.return_value.SetButtonTouchUpCallback.call_args.args[0]
            callback({"ButtonPath": "/screen/panel" + path})

        touch("/options/insert_channel")
        screen.controls["/panel/palette"].SetVisible.assert_called_with(True)
        touch("/palette/blue")
        screen.controls["/panel/palette"].SetVisible.assert_called_with(False)
        touch("/options/extract_channel")
        touch("/palette/red")
        touch("/options/step")
        touch("/options/priority_down")
        touch("/options/round_robin")
        touch("/options/self_feed")
        self.assertEqual([event for _, event in client.sent], [
            {"session": 2, "option": "insert_channel", "value": "blue"},
            {"session": 2, "option": "extract_channel", "value": "red"},
            {"session": 2, "option": "priority_step", "value": -10},
            {"session": 2, "option": "round_robin", "value": True},
            {"session": 2, "option": "self_feed", "value": True},
        ])
        screen.set_state(dict(state, insert_channel="blue", extract_channel="red", priority=-10, round_robin=True))
        screen.controls["/panel/options/insert_channel/icon"].asImage.return_value.SetSprite.assert_called_with(
            "textures/ui/enderio/dye_color/blue")
        screen.controls["/panel/options/step/label"].asLabel.return_value.SetText.assert_called_with("-10 ×10")
        screen.controls["/panel/options/round_robin/icon"].asImage.return_value.SetSprite.assert_called_with(
            "textures/ui/enderio/round_robin_enabled")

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
            CreateQueryVariable=lambda _: SimpleNamespace(Register=lambda *_: False),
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
            {"chunk": [0, 0, 0], "snapshot": True, "ports": [[7, 64, 8, 512, 0, 983040]]})
        self.assertEqual(writes, [((7, 64, 8), "variable.enderio_insert_colors", 0.0)])
        payload = {"cancel": False}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])

        for _ in range(5):
            client.events["OnScriptTickClient"]()
        self.assertEqual(writes[-2:], [((7, 64, 8), "variable.enderio_extract_colors", 983040.0),
                                       ((7, 64, 8), "variable.enderio_ports", 512.0)])
        self.assertEqual(len(writes), 4)
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertTrue(payload["cancel"])
        self.assertEqual(client.sent[-1], ("ConduitPortAction", {"option": "open", "position": [7, 64, 8], "face": 4}))
        reply = {"session": 1, "face": "west", "open": True, "insert": False, "extract": True}
        client.events["ConduitPortState"](reply)
        self.assertEqual(opened, [("enderio", "conduit_port", reply)])

        client.events["ModBlockEntityLoadedClientEvent"](model_event)
        self.assertEqual(len(writes), 7)
        client.events["ConduitPortAppearance"]({"chunk": [0, 0, 0], "snapshot": True, "ports": []})
        self.assertEqual(writes[-2:], [((7, 64, 8), "variable.enderio_extract_colors", 0.0),
                                       ((7, 64, 8), "variable.enderio_ports", 0.0)])
        client.events["ConduitPortAppearance"]({"chunk": [0, 0, 0], "ports": [[7, 64, 8, 512]]})
        client.events["ChunkAcquireDiscardedClientEvent"]({"dimension": 0, "chunkPosX": 0, "chunkPosZ": 0})
        payload = {"cancel": False}
        client.events["RightClickBeforeClientEvent"](payload)
        self.assertFalse(payload["cancel"])

    def test_local_port_actor_retains_appearance_and_is_released_with_its_chunk(self):
        api = ModuleType("mod.client.extraClientApi")
        api.GetLocalPlayerId = lambda: "player"
        mod, client_package = ModuleType("mod"), ModuleType("mod.client")
        mod.client = client_package
        client_package.extraClientApi = api
        modules = {"mod": mod, "mod.client": client_package, "mod.client.extraClientApi": api}
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            display_type = importlib.import_module("EnderIOScripts.port_display").PortDisplay

        client = Mock()
        level_queries = Mock()
        queries = Mock()
        queries.Set.side_effect = [False] + [True] * 15
        factory = Mock()
        factory.CreateGame.return_value.GetCurrentDimension.return_value = 0
        factory.CreateQueryVariable.side_effect = lambda entity: level_queries if entity == "level" else queries
        display = display_type(client, factory, "level")
        display.on_world_ready({})
        chunk = (0, 0, 0)
        position = (7, 64, 8)
        entry = chunk, position
        model_event = dict(blockName=BLOCK_ID, dimensionId=0, posX=7, posY=64, posZ=8)
        display.on_model_loaded(model_event)
        display.on_tick()
        appearance = {"chunk": list(chunk), "ports": [list(position) + [768, 2, 15]]}
        display.on_appearance(appearance)
        self.assertIn(entry, display.pending)
        for _ in range(5):
            display.on_tick()
        self.assertIn(entry, display.rendered)
        client.CreateClientEntityByTypeStr.assert_called_once_with(
            "enderio:conduit_port_visual", (7.5, 64, 8.5), (0, 180))
        queries.Set.assert_called_with("query.mod.enderio_ports", 768.0)
        queries.Set.assert_any_call("query.mod.enderio_insert_colors", 2.0)
        queries.Set.assert_any_call("query.mod.enderio_extract_colors", 15.0)
        factory.CreateBlockInfo.return_value.SetBlockEntityMolangValue.assert_not_called()
        display.on_model_loaded(model_event)
        self.assertEqual(client.CreateClientEntityByTypeStr.call_count, 1)

        display.on_appearance({"chunk": list(chunk), "ports": [list(position) + [0]]})
        self.assertNotIn(entry, display.rendered)
        client.DestroyClientEntity.assert_called_once()
        display.on_appearance(appearance)
        display.on_chunk_unloaded(dict(dimension=0, chunkPosX=0, chunkPosZ=0))
        self.assertEqual(client.DestroyClientEntity.call_count, 2)
        self.assertNotIn(chunk, display.chunks)
        self.assertEqual(display.actors.ids, {})
        display.on_model_loaded(model_event)
        display.on_appearance(appearance)
        display.on_dimension_changed(dict(playerId="player", fromDimensionId=0, toDimensionId=1))
        self.assertEqual(client.DestroyClientEntity.call_count, 3)
        display.actors.shutdown()
        self.assertEqual(level_queries.UnRegister.call_count, 3)
