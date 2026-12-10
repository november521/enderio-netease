from collections import defaultdict
from contextlib import contextmanager
import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from pack_paths import BEHAVIOR


class ClientSystem:
    def __init__(self, namespace, name):
        self.events = {}
        self.sent = []

    def ListenForEvent(self, namespace, name, event, listener, handler):
        self.events[event] = lambda *args: getattr(listener, handler.__name__)(*args)

    def NotifyToServer(self, event, args):
        self.sent.append((event, args))


@contextmanager
def client_modules(api):
    mod, client_package = ModuleType("mod"), ModuleType("mod.client")
    mod.client = client_package
    client_package.extraClientApi = api
    modules = {"mod": mod, "mod.client": client_package, "mod.client.extraClientApi": api}
    with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
        yield


def load_client_module(name, api):
    with client_modules(api):
        return importlib.import_module(name)


def make_client_screen(platform=0, simulate_touch=False):
    class ScreenNode:
        def __init__(self):
            self.controls = defaultdict(Mock)

        def GetBaseUIControl(self, path):
            return self.controls[path]

    client = ClientSystem("enderio", "client")
    api = ModuleType("mod.client.extraClientApi")
    api.GetSystem = lambda *_: client
    factory = SimpleNamespace(
        CreateItem=lambda _: SimpleNamespace(GetPlayerAllItems=Mock(return_value=[None] * 36)))
    api.GetEngineCompFactory = lambda: factory
    api.GetLevelId = lambda: "test_level"
    api.GetLocalPlayerId = lambda: "test_player"
    api.GetMinecraftEnum = lambda: SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0))
    api.GetPlatform = lambda: platform
    api.IsTouchWithMouse = lambda: simulate_touch
    api.PopTopUI = Mock()
    node = ScreenNode()
    node.controls["/tooltip_layer"].GetGlobalPosition.return_value = (0, 0)
    node.controls["/tooltip_layer"].GetSize.return_value = (420, 260)
    node.controls["/tooltip_layer/notice/text"].GetSize.return_value = (78, 9)
    return node, client, api
