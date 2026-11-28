import importlib
import itertools
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BEHAVIOR = ROOT / "behavior_pack_enderio"
RESOURCES = ROOT / "resource_pack_enderio"
BLOCK_ID = "enderio:conduit_bundle"
DEFINITION = json.loads((BEHAVIOR / "netease_blocks/conduit_bundle.json").read_text())["minecraft:block"]
DEFAULT_STATES = {key: values[0] for key, values in DEFINITION["description"]["states"].items()}
FACES = {
    "down": (0, -1, 0), "up": (0, 1, 0), "north": (0, 0, -1),
    "south": (0, 0, 1), "west": (-1, 0, 0), "east": (1, 0, 0),
}


class BlockEntityData(dict):
    def __missing__(self, key):
        return None


class ServerSystem:
    def __init__(self, namespace, system_name):
        self.events = {}

    def ListenForEvent(self, namespace, system, event, listener, callback):
        self.events[event] = callback

    def UnListenForEvent(self, namespace, system, event, listener, callback):
        self.events.pop(event)


class Engine:
    def __init__(self):
        self.states = {}
        self.block_entities = {}
        self.unloaded = set()
        self.writes = []

    def GetBlockNew(self, position, dimension):
        if self.CheckChunkState(dimension, position) and (dimension, position) in self.states:
            return {"name": BLOCK_ID}
        return {"name": "minecraft:air"}

    def GetBlockStates(self, position, dimension):
        return self.states[dimension, position].copy()

    def SetBlockStates(self, position, states, dimension):
        self.states[dimension, position] = states.copy()
        self.writes.append((dimension, position))
        return True

    def CheckChunkState(self, dimension, position):
        x, _, z = position
        return (dimension, x // 16, z // 16) not in self.unloaded

    def GetBlockEntityData(self, dimension, position):
        return self.block_entities.get((dimension, position))

    def load_server(self):
        api = ModuleType("mod.server.extraServerApi")
        api.GetServerSystemCls = lambda: ServerSystem
        api.GetEngineNamespace = lambda: "engine"
        api.GetEngineSystemName = lambda: "server"
        api.GetEngineCompFactory = lambda: api
        api.GetLevelId = lambda: "test"
        api.CreateBlockEntityData = lambda _: self
        api.CreateBlockInfo = lambda _: self
        api.CreateBlockState = lambda _: self
        api.CreateChunkSource = lambda _: self
        modules = {
            "mod": ModuleType("mod"),
            "mod.server": ModuleType("mod.server"),
            "mod.server.extraServerApi": api,
        }
        modules["mod"].server = modules["mod.server"]
        modules["mod.server"].extraServerApi = api
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            server = importlib.import_module("EnderIOScripts.server")
            return server.EnderIOServer("enderio", "server")


def chunk_entry(position):
    x, y, z = position
    return dict(blockName=BLOCK_ID, posX=x, posY=y, posZ=z)


class ConduitConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()

    def tearDown(self):
        self.server.Destroy()

    def place(self, dimension, position):
        self.engine.states[dimension, position] = DEFAULT_STATES.copy()
        self.engine.block_entities[dimension, position] = BlockEntityData()
        self.server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(position), dimension=dimension))

    def remove(self, dimension, position):
        x, y, z = position
        self.server.events["BlockRemoveServerEvent"](dict(fullName=BLOCK_ID, dimension=dimension, x=x, y=y, z=z))
        del self.engine.states[dimension, position]
        del self.engine.block_entities[dimension, position]

    def connections(self, dimension, position):
        return {face for face in FACES if self.engine.states[dimension, position]["enderio:connected_" + face]}

    def test_all_neighbor_combinations_and_both_ends(self):
        center = (7, 64, 7)
        self.place(0, center)
        self.place(1, center)
        for layout in itertools.product((False, True), repeat=6):
            with self.subTest(layout=layout):
                for face, present in zip(FACES, layout):
                    neighbor = tuple(a + b for a, b in zip(center, FACES[face]))
                    if present and (0, neighbor) not in self.engine.states:
                        self.place(0, neighbor)
                    elif not present and (0, neighbor) in self.engine.states:
                        self.remove(0, neighbor)
                self.server.Update()
                self.assertEqual(self.connections(0, center), {face for face, present in zip(FACES, layout) if present})
                self.assertEqual(self.connections(1, center), set())
                for face, present in zip(FACES, layout):
                    if present:
                        step = FACES[face]
                        opposite = next(name for name, offset in FACES.items() if offset == tuple(-n for n in step))
                        neighbor = tuple(a + b for a, b in zip(center, step))
                        self.assertEqual(self.connections(0, neighbor), {opposite})

    def test_chunk_reload_updates_existing_neighbors_and_preserves_data(self):
        west, east = (-1, 64, 0), (0, 64, 0)
        self.place(0, west)
        self.place(0, east)
        self.engine.unloaded.add((0, 0, 0))
        self.server.Update()
        self.assertEqual(self.connections(0, west), set())
        self.engine.unloaded.clear()
        saved = self.engine.block_entities[0, east][BLOCK_ID]
        saved["parts"]["enderio:item"]["sides"]["west"] = {"mode": "disabled"}
        self.server.events["ChunkLoadedServerEvent"]({"dimension": 0, "blockEntities": [chunk_entry(east)]})
        self.server.Update()
        self.assertEqual(self.connections(0, west), {"east"})
        self.assertEqual(self.connections(0, east), {"west"})
        self.assertEqual(self.engine.block_entities[0, east][BLOCK_ID]["parts"]["enderio:item"]["sides"],
                         {"west": {"mode": "disabled"}})
        self.engine.unloaded.add((0, 0, 0))
        self.server.events["ChunkLoadedServerEvent"]({"dimension": 0, "blockEntities": [chunk_entry(west)]})
        writes = len(self.engine.writes)
        self.server.Update()
        self.assertEqual(len(self.engine.writes), writes)
        self.assertEqual(self.connections(0, west), {"east"})

    def test_neighbor_notification_updates_arm_and_ignores_state_only_changes(self):
        center = (8, 64, 8)
        above = (8, 65, 8)
        self.place(0, center)
        self.server.Update()
        notify = self.server.events["BlockNeighborChangedServerEvent"]
        self.engine.states[0, above] = DEFAULT_STATES.copy()
        notify(dict(chunk_entry(center), dimensionId=0, fromBlockName="minecraft:air", toBlockName=BLOCK_ID))
        self.server.Update()
        self.assertEqual(self.connections(0, center), {"up"})
        notify(dict(chunk_entry(center), dimensionId=0, fromBlockName=BLOCK_ID, toBlockName=BLOCK_ID))
        self.assertEqual(self.server.pending_connections, set())

    def test_world_geometry_declares_every_direction_and_matches_collision(self):
        document = json.loads((RESOURCES / "models/blocks/conduit_bundle.geo.json").read_text())
        components = DEFINITION["components"]
        geometries = {geometry["description"]["identifier"]: geometry for geometry in document["minecraft:geometry"]}
        component = components["minecraft:geometry"]
        world = geometries[component["identifier"]]
        self.assertEqual(set(component["bone_visibility"]), {"arm_" + face for face in FACES})
        bounds = components["netease:aabb"]
        self.assertEqual(bounds["collision"], bounds["clip"])
        self.assertEqual(len(world["bones"]), 7)
        for index, (bone, box) in enumerate(zip(world["bones"], bounds["collision"])):
            if index:
                face = list(FACES)[index - 1]
                self.assertEqual(bone["name"], "arm_" + face)
                self.assertEqual(component["bone_visibility"][bone["name"]],
                                 "query.block_state('enderio:connected_{}') == 1".format(face))
                self.assertEqual(box["enable"], "query.is_connect({})".format(index - 1))
            cube = bone["cubes"][0]
            x, y, z = cube["origin"]
            width, height, depth = cube["size"]
            self.assertEqual([8 - x - width, y, z + 8], [value * 16 for value in box["min"]])
            self.assertEqual([8 - x, y + height, z + 8 + depth], [value * 16 for value in box["max"]])
        item = geometries[components["minecraft:item_visual"]["geometry"]]
        self.assertEqual(item["bones"][0]["cubes"][0]["size"], [12, 12, 12])
        self.assertEqual(item["item_display_transforms"]["gui"]["scale"], [0.625, 0.625, 0.625])
