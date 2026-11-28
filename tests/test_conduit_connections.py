from copy import deepcopy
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
        self.states = {}
        self.block_entities = {}
        self.unloaded = set()
        self.writes = []
        self.containers = {}
        self.sided_item_ports = {}
        self.use_whitelist = set()
        self.world_data = {}
        self.timer = None
        self.player_dimension = 0
        self.player_feet = (8, 64, 8)
        self.port_queries = []

    def GetBlockNew(self, position, dimension):
        if self.CheckChunkState(dimension, position):
            if (dimension, position) in self.states:
                return {"name": BLOCK_ID}
            container = self.containers.get((dimension, position))
            if container is not None:
                return {"name": container.identifier}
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

    def GetExtraData(self, key):
        return self.world_data.get(key)

    def SetExtraData(self, key, value):
        self.world_data[key] = value
        return True

    def get_block_capability(self, dimension, position, face, capability):
        self.port_queries.append((dimension, position, face, capability))
        sided_ports = self.sided_item_ports.get((dimension, position))
        if sided_ports is not None:
            return sided_ports.get(face)
        return self.containers.get((dimension, position))

    def load_server(self):
        api = ModuleType("mod.server.extraServerApi")
        api.GetServerSystemCls = lambda: ServerSystem
        api.GetEngineNamespace = lambda: "engine"
        api.GetEngineSystemName = lambda: "server"
        api.GetEngineCompFactory = lambda: api
        api.GetLevelId = lambda: "test"
        api.GetSystem = lambda *_: self
        api.CreateBlockEntityData = lambda _: self
        api.CreateBlockInfo = lambda _: self
        api.CreateBlockState = lambda _: self
        api.CreateChunkSource = lambda _: self
        api.CreateBlockUseEventWhiteList = lambda _: self
        api.CreateGame = lambda _: self
        api.CreateExtraData = lambda _: self
        api.CreateDimension = lambda _: self
        api.CreatePos = lambda _: self
        api.CreatePlayer = lambda _: self
        modules = {
            "mod": ModuleType("mod"),
            "mod.server": ModuleType("mod.server"),
            "mod.server.extraServerApi": api,
        }
        modules["mod"].server = modules["mod.server"]
        modules["mod.server"].extraServerApi = api
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            server = importlib.import_module("EnderIOScripts.server")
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


class ConduitConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()

    def tearDown(self):
        self.server.Destroy()
        self.assertIsNone(self.engine.timer)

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
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, east, [east]))
        self.server.Update()
        self.assertEqual(self.connections(0, west), {"east"})
        self.assertEqual(self.connections(0, east), {"west"})
        self.assertEqual(self.engine.block_entities[0, east][BLOCK_ID]["parts"]["enderio:item"]["sides"],
                         {"west": {"mode": "disabled"}})
        self.engine.unloaded.add((0, 0, 0))
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, west, [west]))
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
        bounds = components["netease:aabb"]
        self.assertEqual(bounds["collision"], bounds["clip"])
        expected = {"arm_" + face for face in FACES}
        self.assertEqual(len(DEFAULT_STATES), 6)
        self.assertTrue(all(values == [0, 1] for values in DEFINITION["description"]["states"].values()))
        self.assertEqual(set(component["bone_visibility"]), expected)
        self.assertEqual({bone["name"] for bone in world["bones"]}, expected | {"core"})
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

    def test_port_overlays_are_not_block_permutations(self):
        blocks = json.loads((RESOURCES / "blocks.json").read_text())
        entity = json.loads((RESOURCES / "entity/conduit_ports.entity.json").read_text())
        self.assertEqual(blocks[BLOCK_ID]["client_entity"]["identifier"],
                         entity["minecraft:client_entity"]["description"]["identifier"])
        model = json.loads((RESOURCES / "models/entity/conduit_ports.geo.json").read_text())
        bones = {bone["name"] for bone in model["minecraft:geometry"][0]["bones"]}
        controllers = json.loads((RESOURCES / "render_controllers/conduit_ports.json").read_text())
        renderer = controllers["render_controllers"]["controller.render.enderio.conduit_ports"]
        visibility = {name: condition for row in renderer["part_visibility"] for name, condition in row.items()}
        self.assertEqual(set(visibility), bones)
        for index, face in enumerate(FACES):
            for mode, check in (("plate", "> 0.0"), ("insert", "== 1.0"), ("extract", "== 2.0"), ("both", "== 3.0")):
                self.assertEqual(visibility["port_{}_{}".format(face, mode)],
                                 "math.mod(math.floor(variable.enderio_ports / {:.1f}), 4.0) {}".format(4 ** index, check))

    def test_overlay_arms_match_native_connections_and_plate_hitboxes(self):
        model = json.loads((RESOURCES / "models/entity/conduit_ports.geo.json").read_text())
        bones = {bone["name"]: bone for bone in model["minecraft:geometry"][0]["bones"]}
        arm_bounds = DEFINITION["components"]["netease:aabb"]["collision"][1:]

        def model_bounds(cube):
            x, y, z = cube["origin"]
            width, height, depth = cube["size"]
            return ((-x - width, y, z), (-x, y + height, z + depth))

        for index, (face, offset) in enumerate(FACES.items()):
            with self.subTest(face=face):
                *plates, arm = bones["port_" + face + "_plate"]["cubes"]
                connector, = bones["port_" + face + "_extract"]["cubes"]
                plates.append(connector)
                expected_arm = tuple(tuple(value * 16 for value in arm_bounds[index][key]) for key in ("min", "max"))
                self.assertEqual(model_bounds(arm), expected_arm)
                plate_bounds = tuple(tuple(tuple(coord / 16 for coord in corner) for corner in model_bounds(plate))
                                     for plate in plates)
                self.assertEqual(self.engine.port_boxes[index], plate_bounds)
                low, high = plate_bounds[0]
                for axis, normal in enumerate(offset):
                    self.assertTrue(0 <= low[axis] < high[axis] <= 1)
                    if normal:
                        self.assertEqual(low[axis] if normal < 0 else high[axis], int(normal > 0))
                    else:
                        self.assertEqual((low[axis], high[axis]), (2.5 / 16, 13.5 / 16))

    def test_each_connector_side_aligns_the_arrow_with_the_port_axis(self):
        model = json.loads((RESOURCES / "models/entity/conduit_ports.geo.json").read_text())["minecraft:geometry"][0]
        bones = {bone["name"]: bone for bone in model["bones"]}
        # These are the axes for positive UV sizes in Bedrock geometry.
        uv_axes = {
            "down": ((-1, 0, 0), (0, 0, 1)), "up": ((-1, 0, 0), (0, 0, -1)),
            "north": ((-1, 0, 0), (0, -1, 0)), "south": ((1, 0, 0), (0, -1, 0)),
            "west": ((0, 0, 1), (0, -1, 0)), "east": ((0, 0, -1), (0, -1, 0)),
        }
        for face, outward in FACES.items():
            lateral_faces = {name for name, normal in FACES.items()
                             if sum(a * b for a, b in zip(normal, outward)) == 0}
            for mode_index, mode in enumerate(("insert", "extract", "both")):
                with self.subTest(face=face, mode=mode):
                    connector, = bones["port_" + face + "_" + mode]["cubes"]
                    self.assertTrue(all(length > 0 for length in connector["size"]))
                    for lateral in lateral_faces:
                        patch = connector["uv"][lateral]
                        self.assertNotIn("uv_rotation", patch)
                        left, top = patch["uv"]
                        tile = left // 64 + (top // 64) * 4
                        self.assertEqual((left % 64, top % 64), (0, 0))
                        self.assertEqual((tile - 2) // 4, mode_index)
                        turns = (tile - 2) % 4
                        u, v = uv_axes[lateral]
                        source_v = (v, tuple(-axis for axis in u), tuple(-axis for axis in v), u)[turns]
                        self.assertEqual(source_v, outward)
                        self.assertEqual(patch["uv_size"], [32, 24] if turns % 2 else [24, 32])

    def setup_route(self, source_block="minecraft:chest", target_block="minecraft:chest"):
        self.server.events["LoadServerAddonScriptsAfter"]({})
        self.route = [(x, 64, 8) for x in (7, 8, 9)]
        self.source_pos, self.target_pos = (6, 64, 8), (10, 64, 8)
        self.source = Container(self.source_pos, 10, source_block)
        self.target = Container(self.target_pos, 60, target_block)
        self.engine.containers[0, self.source_pos] = self.source
        self.engine.containers[0, self.target_pos] = self.target
        for position in self.route:
            self.place(0, position)
        self.server.Update()

    def click(self, position, face, block="minecraft:chest", point=(0.5, 0.5, 0.5)):
        x, y, z = position
        args = dict(playerId="player", dimensionId=0, x=x, y=y, z=z, face=face,
                    clickX=point[0], clickY=point[1], clickZ=point[2], blockName=block, cancel=False)
        self.server.events["ServerBlockUseEvent"](args)
        return args["cancel"]

    def change(self, option, enabled):
        session = self.server.messages[-1][2]["session"]
        self.server.events["ConduitPortAction"](
            {"__id__": "player", "session": session, "option": option, "enabled": enabled})

    def test_configured_endpoints_move_through_three_pipes_and_stop_after_cut(self):
        self.setup_route()
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (10, 60))
        self.assertTrue(self.click(self.target_pos, 4))
        self.assertEqual(self.server.messages[-1][2]["face"], "east")
        self.change("extract", False)
        self.change("insert", True)
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (0, 70))
        self.assertEqual(self.target.inventory[0]["count"], 64)
        self.assertEqual(self.target.inventory[1]["count"], 6)
        self.assertIn((0, self.target_pos, "west", "item"), self.engine.port_queries)
        self.assertIn((0, self.source_pos, "east", "item"), self.engine.port_queries)
        self.source.inventory[0]["count"] = 10
        self.remove(0, self.route[1])
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (10, 70))
        self.place(0, self.route[1])
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (0, 80))

    def test_barrel_and_shulker_box_can_open_and_transfer_after_configuration(self):
        barrel, shulker = "minecraft:barrel", "minecraft:purple_shulker_box"
        self.setup_route(barrel, shulker)
        self.assertIn(barrel + ":*", self.engine.use_whitelist)
        self.assertIn(shulker + ":*", self.engine.use_whitelist)
        self.assertEqual(self.server.port_views.get_mode(0, self.route[0], 4), 2)
        self.assertEqual(self.server.port_views.get_mode(0, self.route[-1], 5), 2)
        self.source.inventory[0]["count"] = 40
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (40, 60))
        self.assertTrue(self.click(self.source_pos, 5, barrel))
        self.assertTrue(self.click(self.target_pos, 4, shulker))
        self.change("extract", False)
        self.change("insert", True)
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (8, 92))
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (0, 100))
        self.assertIn((0, self.target_pos, "west", "item"), self.engine.port_queries)

    def test_placing_and_removing_barrels_and_shulkers_updates_existing_pipe(self):
        self.server.events["LoadServerAddonScriptsAfter"]({})
        pipe, neighbor = (8, 64, 8), (8, 65, 8)
        self.place(0, pipe)
        self.server.Update()
        notify = self.server.events["BlockNeighborChangedServerEvent"]
        for identifier in ("minecraft:barrel", "minecraft:shulker_box", "minecraft:undyed_shulker_box"):
            with self.subTest(identifier=identifier):
                self.engine.containers[0, neighbor] = Container(neighbor, 0, identifier)
                notify(dict(chunk_entry(pipe), dimensionId=0, fromBlockName="minecraft:air", toBlockName=identifier))
                self.server.Update()
                self.assertEqual(self.server.port_views.get_mode(0, pipe, 1), 2)
                del self.engine.containers[0, neighbor]
                notify(dict(chunk_entry(pipe), dimensionId=0, fromBlockName=identifier, toBlockName="minecraft:air"))
                self.server.Update()
                self.assertEqual(self.server.port_views.get_mode(0, pipe, 1), 0)

    def test_registered_component_uses_each_face_own_port(self):
        self.server.events["LoadServerAddonScriptsAfter"]({})
        machine_id = "example:machine"
        machine = (8, 64, 8)
        west_pipe, north_pipe, source_pos = (7, 64, 8), (8, 64, 7), (6, 64, 8)
        source = Container(source_pos, 10)
        inlet = Container(machine, 0, machine_id)
        outlet = Container((8, 65, 8), 0, machine_id)
        inlet.get_slots = lambda: (0,)
        outlet.get_slots = lambda: (0,)
        self.engine.containers[0, source_pos] = source
        self.engine.containers[0, machine] = inlet
        self.engine.sided_item_ports[0, machine] = {"west": outlet}
        for position in (west_pipe, (7, 64, 7), north_pipe):
            self.place(0, position)
        self.server.Update()
        self.assertNotIn(machine_id + ":*", self.engine.use_whitelist)
        self.assertEqual(self.server.port_views.get_mode(0, west_pipe, 5), 2)
        self.assertEqual(self.server.port_views.get_mode(0, north_pipe, 3), 0)

        self.engine.sided_item_ports[0, machine]["north"] = inlet
        self.server.events["BlockNeighborChangedServerEvent"](
            dict(chunk_entry(north_pipe), dimensionId=0, fromBlockName=machine_id, toBlockName=machine_id))
        self.server.Update()
        self.assertEqual(self.server.port_views.get_mode(0, north_pipe, 3), 2)
        self.assertTrue(self.click(machine, 2, machine_id))
        self.assertEqual(self.server.messages[-1][2]["face"], "south")
        self.change("extract", False)
        self.change("insert", True)
        self.engine.timer()
        self.assertEqual((source.total(), inlet.total(), outlet.total()), (0, 10, 0))

    def test_shared_inventory_across_two_blocks_does_not_transfer_to_itself(self):
        self.setup_route()
        self.engine.containers[0, self.target_pos] = self.source
        self.assertTrue(self.click(self.target_pos, 4))
        self.change("extract", False)
        self.change("insert", True)
        self.engine.timer()
        self.assertEqual(self.source.inventory, {0: {"newItemName": "minecraft:apple", "count": 10}})

    def test_endpoint_modes_and_reopening_hidden_endpoint(self):
        self.setup_route()
        endpoint = (0, self.route[0])
        state = "enderio:connected_west"
        self.assertEqual(self.engine.states[endpoint][state], 0)
        self.assertEqual(self.server.port_views.get_mode(*endpoint, 4), 2)
        self.assertFalse(self.click(self.source_pos, 5, point=(1, 0.01, 0.5)))
        self.assertTrue(self.click(self.source_pos, 5))
        self.change("insert", True)
        self.assertEqual(self.server.port_views.get_mode(*endpoint, 4), 3)
        self.change("extract", False)
        self.assertEqual(self.server.port_views.get_mode(*endpoint, 4), 1)
        self.change("insert", False)
        self.assertEqual(self.server.port_views.get_mode(*endpoint, 4), 0)
        self.assertEqual(self.engine.states[endpoint][state], 0)
        self.assertEqual(self.engine.states[endpoint]["enderio:connected_east"], 1)
        self.assertFalse(self.click(self.source_pos, 5))
        self.assertTrue(self.click(self.route[0], 4, BLOCK_ID))
        self.assertFalse(self.server.messages[-1][2]["extract"])
        self.assertFalse(self.server.messages[-1][2]["insert"])

    def test_remote_or_stale_session_cannot_edit_port(self):
        self.setup_route()
        self.assertTrue(self.click(self.source_pos, 5))
        self.engine.player_dimension = 1
        self.change("insert", True)
        self.assertTrue(self.server.messages[-1][2]["closed"])
        self.assertEqual(self.server.port_views.get_mode(0, self.route[0], 4), 2)

    def test_chest_chunk_without_custom_blocks_refreshes_existing_border_conduit(self):
        self.server.events["LoadServerAddonScriptsAfter"]({})
        chute, chest = (15, 64, 0), (16, 64, 0)
        self.place(0, chute)
        self.engine.unloaded.add((0, 1, 0))
        self.engine.containers[0, chest] = Container(chest, 0)
        self.server.Update()
        self.assertEqual(self.engine.states[0, chute]["enderio:connected_east"], 0)
        self.engine.unloaded.clear()
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, chest, []))
        self.server.Update()
        self.assertEqual(self.server.port_views.get_mode(0, chute, 5), 2)

    def test_short_write_preserves_full_stack_data_in_recovery(self):
        self.setup_route()
        self.click(self.target_pos, 4)
        self.change("insert", True)
        self.change("extract", False)
        self.target.write_limit = 62
        self.source.reject_returns = True
        self.source.inventory[0]["extraId"] = "marked"
        self.target.inventory[0]["extraId"] = "marked"
        self.server.transfer_items()
        self.assertEqual((self.source.total(), self.target.total()), (6, 62))
        key = self.server.recovery.key(0, self.source_pos)
        self.assertEqual(self.engine.world_data[key]["stack"]["extraId"], "marked")
        self.assertEqual(self.engine.world_data[key]["stack"]["count"], 2)
        self.source.reject_returns = False
        self.server.transfer_items()
        self.assertEqual((self.source.total(), self.target.total()), (8, 62))
        self.assertEqual(self.engine.world_data[key], {})

    def test_oblique_port_click_can_open_gui_without_a_native_block_hit(self):
        self.setup_route()
        position = self.route[0]
        cells = [(position, 2 << (4 * 2))]
        # The ray meets the broad plate off-center, beyond the 2/16-wide native pipe.
        pick = self.engine.pick_port((6.5, 64.75, 5.5), (0.2, 0, 1), cells, 6)
        self.assertEqual(pick, (position, 4))
        self.assertIsNone(self.engine.pick_port((6.5, 64.75, 5.5), (0.2, 0, 1), cells, 1))
        self.assertIsNone(self.engine.pick_port((6.5, 64.96, 5.5), (0.2, 0, 1), cells, 6))
        self.server.events["ConduitPortAction"](
            {"__id__": "player", "option": "open", "position": list(position), "face": 4})
        self.assertEqual(self.server.messages[-1][2]["face"], "west")
        self.assertTrue(self.server.messages[-1][2]["open"])

    def test_port_snapshot_deltas_and_reentry(self):
        self.setup_route()
        actions = self.server.events["ConduitPortInterest"]
        actions({"__id__": "player", "chunk": [0, 0, 0]})
        self.assertTrue(self.server.messages[-1][2]["snapshot"])
        self.assertEqual(len(self.server.messages[-1][2]["ports"]), 2)
        self.assertTrue(self.click(self.source_pos, 5))
        self.change("extract", False)
        self.assertIn(("player", "ConduitPortAppearance", {"chunk": [0, 0, 0],
                       "ports": [list(self.route[0]) + [0]]}), self.server.messages)
        actions({"__id__": "player", "chunk": [0, 0, 0], "leave": True})
        self.server.on_chunk_unloaded(chunk_event(0, self.route[0], []))
        self.server.on_chunk_loaded(chunk_event(0, self.route[0], self.route))
        self.server.Update()
        actions({"__id__": "player", "chunk": [0, 0, 0]})
        self.assertEqual(len(self.server.messages[-1][2]["ports"]), 1)
        self.assertEqual(self.server.port_views.get_mode(0, self.route[0], 4), 0)
