from copy import deepcopy
import importlib
import json
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from pack_paths import BEHAVIOR


BLOCK_ID = "enderio:conduit_bundle"


class BlockEntityData(dict):
    def __missing__(self, key):
        return None


class Storage:
    def __init__(self, capacity, max_receive, max_extract, data, key):
        self.capacity, self.max_receive, self.max_extract = capacity, max_receive, max_extract
        self.data, self.key = data, key

    def get_energy_stored(self):
        return min(self.capacity, self.data[self.key] or 0)

    def get_max_energy_stored(self):
        return self.capacity

    def can_receive(self):
        return self.max_receive > 0

    def receive_energy(self, amount, simulate=False):
        stored = self.get_energy_stored()
        accepted = min(self.capacity - stored, self.max_receive, amount)
        if not simulate and accepted:
            self.data[self.key] = stored + accepted
        return accepted

    def extract_energy(self, amount, simulate=False):
        remaining = self.get_energy_stored()
        accepted = min(remaining, self.max_extract, amount)
        if not simulate and accepted:
            self.data[self.key] = remaining - accepted
        return accepted


class ServerSystem:
    def __init__(self, namespace, system_name):
        self.events = {}
        self.messages = []

    def ListenForEvent(self, namespace, system, event, listener, callback):
        self.events[event] = lambda args: getattr(listener, callback.__name__)(args)

    def UnListenForEvent(self, namespace, system, event, listener, callback):
        self.events.pop(event)

    def NotifyToClient(self, player, event, args):
        self.messages.append((player, event, args))


class Engine:
    api_version = 1

    def __init__(self):
        self.bundles = set()
        self.block_entities = {}
        self.unloaded = set()
        self.containers = {}
        self.sided_item_ports = {}
        self.use_whitelist = set()
        self.world_data = {}
        self.player_data = {}
        self.AddTimer = Mock()
        self.timer = None
        self.player_dimension = 0
        self.player_feet = (8, 64, 8)
        self.player_sneaking = False
        self.port_queries = []
        self.redstone_strength = {}
        self.powered_blocks = {}

    def GetBlockNew(self, position, dimension):
        if self.CheckChunkState(dimension, position):
            if (dimension, position) in self.bundles:
                return {"name": BLOCK_ID}
            container = self.containers.get((dimension, position))
            if container is not None:
                return {"name": container.identifier}
        return {"name": "minecraft:air"}

    def CheckChunkState(self, dimension, position):
        x, _, z = position
        return (dimension, x // 16, z // 16) not in self.unloaded

    def GetBlockStates(self, position, dimension):
        return {}

    def GetStrength(self, position, dimension):
        return self.redstone_strength.get((dimension, position), 0)

    def GetBlockPoweredState(self, position, dimension):
        return self.powered_blocks.get((dimension, position), 0)

    def GetBlockEntityData(self, dimension, position):
        return self.block_entities.get((dimension, position))

    def AddBlockItemListenForUseEvent(self, name):
        self.use_whitelist.add(name)
        return True

    def AddRepeatedTimer(self, delay, callback):
        self.timer = callback
        return 1

    def CancelTimer(self, timer):
        self.timer = None

    def GetPlayerDimensionId(self):
        return self.player_dimension

    def GetFootPos(self):
        return self.player_feet

    def GetPlayerAbilities(self):
        return {"opencontainers": True}

    def isSneaking(self):
        return self.player_sneaking

    def GetExtraData(self, key):
        return self.world_data.get(key)

    def GetWholeExtraData(self):
        return self.world_data

    def SetExtraData(self, key, value):
        self.world_data[key] = value
        return True

    def CleanExtraData(self, key):
        return self.world_data.pop(key, None) is not None

    def get_block_capability(self, dimension, position, face, capability):
        self.port_queries.append((dimension, position, face, capability))
        sided_ports = self.sided_item_ports.get((dimension, position))
        if sided_ports is not None:
            return sided_ports.get(face)
        return self.containers.get((dimension, position))

    def get_block_energy(self, dimension, position, face):
        return None

    def get_block_fluid_handler(self, dimension, position, face):
        return None

    def load_server(self, iml_path=None):
        api = ModuleType("mod.server.extraServerApi")
        api.GetServerSystemCls = lambda: ServerSystem
        api.GetEngineNamespace = lambda: "engine"
        api.GetEngineSystemName = lambda: "server"
        api.GetEngineCompFactory = lambda: api
        api.GetLevelId = lambda: "test"
        api.GetModConfigJson = lambda path: json.loads((BEHAVIOR / path).read_bytes())
        api.GetPlayerList = lambda: []
        api.GetSystem = lambda *_: self
        api.CreateBlockState = lambda _: self
        api.CreateBlockEntityData = lambda _: self
        api.CreateBlockInfo = lambda _: self
        api.CreateRedStone = lambda _: self
        api.CreateChunkSource = lambda _: self
        api.CreateBlockUseEventWhiteList = lambda _: self
        api.CreateGame = lambda _: self
        def extra_data(entity):
            if entity == "test":
                return self
            data = self.player_data.setdefault(entity, {})

            def write(key, value):
                data[key] = value
                return True

            return SimpleNamespace(GetExtraData=data.get, SetExtraData=write)

        api.CreateExtraData = extra_data
        self.item_data_events = set()
        api.CreateItem = lambda _: SimpleNamespace(
            GetUserDataInEvent=lambda event: self.item_data_events.add(event) or True,
            GetPlayerUIItem=lambda *args: None,
            GetItemTags=lambda name, aux=0: ["c:ender_pearls"] if name == "minecraft:ender_pearl" else [],
            LookupItemsByItemTag=lambda tag: [])
        api.CreateDimension = lambda _: self
        api.CreatePos = lambda _: self
        api.CreatePlayer = lambda _: self
        self.OpenNeteaseContainer = Mock(return_value=True)
        self.register_block = Mock()
        self.register_block_capability = Mock()
        modules = {
            "mod": ModuleType("mod"),
            "mod.server": ModuleType("mod.server"),
            "mod.server.extraServerApi": api,
        }
        modules["mod"].server = modules["mod.server"]
        modules["mod.server"].extraServerApi = api
        paths = [str(BEHAVIOR)] + ([str(iml_path)] if iml_path else [])
        with patch.dict(sys.modules, modules), patch.object(sys, "path", paths + sys.path):
            if iml_path:
                from IndustrialModLibScripts.server import EnergySystem
                library = EnergySystem("fe", "energy")
                api.GetSystem = lambda *_: library
            server = importlib.import_module("EnderIOScripts.server")
            self.port_probe_budget = importlib.import_module("EnderIOScripts.conduits.network").PORT_PROBES_PER_CYCLE
            self.connected_bundles = importlib.import_module("EnderIOScripts.conduits.item_routing").connected_bundles
            self.pick_port = importlib.import_module("EnderIOScripts.conduits.picking").pick_port
            self.port_boxes = importlib.import_module("EnderIOScripts.conduits.port_boxes").PORT_BOXES
            return server.EnderIOServer("enderio", "server")


def chunk_entry(position):
    x, y, z = position
    return dict(blockName=BLOCK_ID, posX=x, posY=y, posZ=z)


def chunk_event(dimension, position, entries):
    return dict(dimension=dimension, chunkPosX=position[0] // 16, chunkPosZ=position[2] // 16,
                blockEntities=[chunk_entry(pos) for pos in entries])


class Container:
    def __init__(self, position, count, identifier="minecraft:chest"):
        self.position = position
        self.identifier = identifier
        self.inventory = {0: dict(newItemName="minecraft:apple", count=count)}
        self.write_limit = 64
        self.reject_returns = False

    def get_slots(self):
        return tuple(range(27))

    def get_slot_key(self, slot):
        return self.position, slot

    def extract(self, slot, amount, simulate=False):
        stored = self.inventory.get(slot)
        if not stored or not stored["count"]:
            return None
        stack = deepcopy(stored)
        stack["count"] = min(amount, stored["count"])
        if not simulate:
            stored["count"] -= stack["count"]
        return stack

    def insert(self, slot, stack, simulate=False):
        if not simulate and self.reject_returns:
            return deepcopy(stack)
        stored = self.inventory.get(slot, {"count": 0})
        capacity = 64 if simulate else self.write_limit
        count = min(max(0, capacity - stored["count"]), stack["count"])
        if count and not simulate:
            self.inventory[slot] = dict(deepcopy(stack), count=stored["count"] + count)
        return dict(deepcopy(stack), count=stack["count"] - count) if count < stack["count"] else None

    def total(self):
        return sum(stack["count"] for stack in self.inventory.values())
