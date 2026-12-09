from copy import deepcopy
import importlib
import itertools
import json
from pathlib import Path
import struct
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
BEHAVIOR = ROOT / "behavior_pack_enderio"
RESOURCES = ROOT / "resource_pack_enderio"
BLOCK_ID = "enderio:conduit_bundle"
DEFINITION = json.loads((BEHAVIOR / "netease_blocks/conduit_bundle.json").read_text())["minecraft:block"]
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
        api.CreateItem = lambda _: SimpleNamespace(GetPlayerUIItem=lambda *args: None)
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
        with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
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


class ConduitConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()

    def tearDown(self):
        self.server.Destroy()
        self.assertIsNone(self.engine.timer)

    def place(self, dimension, position):
        self.engine.bundles.add((dimension, position))
        self.engine.block_entities[dimension, position] = BlockEntityData()
        self.server.events["ServerPlaceBlockEntityEvent"](dict(chunk_entry(position), dimension=dimension))

    def remove(self, dimension, position):
        x, y, z = position
        self.server.events["BlockRemoveServerEvent"](dict(fullName=BLOCK_ID, dimension=dimension, x=x, y=y, z=z))
        self.engine.bundles.remove((dimension, position))
        del self.engine.block_entities[dimension, position]

    def network(self, dimension, position):
        return set(self.engine.connected_bundles(
            position, lambda neighbor: self.server.conduits.read_item_sides(dimension, neighbor), set()))

    def test_routing_reads_live_neighbors_in_all_six_directions(self):
        center = (7, 64, 7)
        self.place(0, center)
        self.place(1, center)
        neighbors = [tuple(a + b for a, b in zip(center, offset)) for offset in FACES.values()]
        for layout in itertools.product((False, True), repeat=len(FACES)):
            with self.subTest(layout=layout):
                expected = {neighbor for neighbor, present in zip(neighbors, layout) if present}
                for neighbor, present in zip(neighbors, layout):
                    if present and (0, neighbor) not in self.engine.bundles:
                        self.place(0, neighbor)
                    elif not present and (0, neighbor) in self.engine.bundles:
                        self.remove(0, neighbor)
                self.server.Update()
                self.assertEqual(self.network(1, center), {center})
                for position in expected | {center}:
                    self.assertEqual(self.network(0, position), expected | {center})
                views = self.server.conduits.views.chunks
                appearance = views.get((0, 0, 0), {}).get(center, (0, 0, 0, 0))
                self.assertEqual(appearance, (0, 0, 0, sum(1 << face for face, present in enumerate(layout) if present)))
                self.assertNotIn((1, 0, 0), views)
                for face, position in enumerate(neighbors):
                    if position in expected:
                        self.assertEqual(views[(0, 0, 0)][position], (0, 0, 0, 1 << (face ^ 1)))
                    else:
                        self.assertNotIn(position, views.get((0, 0, 0), {}))

    def test_chunk_reload_restores_network_and_preserves_bundle_data(self):
        west, east = (-1, 64, 0), (0, 64, 0)
        self.place(0, west)
        self.place(0, east)
        saved = self.engine.block_entities[0, east][BLOCK_ID]
        saved["parts"]["enderio:item"]["sides"]["west"] = {"mode": "disabled"}
        self.server.Update()
        views = self.server.conduits.views.chunks
        self.assertEqual(views[(0, -1, 0)][west][3], 1 << 5)
        self.assertEqual(views[(0, 0, 0)][east][3], 1 << 4)
        self.engine.unloaded.add((0, 0, 0))
        self.server.events["ChunkAcquireDiscardedServerEvent"](chunk_event(0, east, []))
        self.server.Update()
        self.assertEqual(self.network(0, west), {west})
        self.assertEqual(self.network(0, east), set())
        self.assertEqual(dict(views), {})
        self.engine.unloaded.clear()
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, east, [east]))
        self.server.Update()
        self.assertEqual(self.network(0, west), {west, east})
        self.assertEqual(self.network(0, east), {west, east})
        self.assertEqual(views[(0, -1, 0)][west][3], 1 << 5)
        self.assertEqual(views[(0, 0, 0)][east][3], 1 << 4)
        self.assertEqual(self.engine.block_entities[0, east][BLOCK_ID]["parts"]["enderio:item"]["sides"],
                         {"west": {"mode": "disabled"}})
    def test_pipe_only_neighbor_notifications_refresh_arms(self):
        center = (8, 64, 8)
        self.place(0, center)
        self.server.Update()
        notify = self.server.events["BlockNeighborChangedServerEvent"]
        for before, after in (("minecraft:air", BLOCK_ID), (BLOCK_ID, "minecraft:air")):
            notify(dict(chunk_entry(center), dimensionId=0, fromBlockName=before, toBlockName=after))
            self.assertEqual(self.server.conduits.pending_ports, {(0, center)})
            self.server.Update()

    def test_single_state_arm_models_match_every_collision_box(self):
        document = json.loads((RESOURCES / "models/blocks/conduit_bundle.geo.json").read_text())
        components = DEFINITION["components"]
        geometries = {geometry["description"]["identifier"]: geometry for geometry in document["minecraft:geometry"]}
        world = geometries["geometry.enderio.conduit_bundle"]
        blocks = json.loads((RESOURCES / "blocks.json").read_text())
        self.assertNotIn("netease_model", blocks[BLOCK_ID])
        self.assertFalse((RESOURCES / "models/netease_block/conduit_bundle_base.json").exists())
        self.assertFalse(DEFINITION["description"].get("states"))
        self.assertFalse(DEFINITION.get("permutations"))
        self.assertEqual(components["netease:connection"]["blocks"], [BLOCK_ID])
        bounds = components["netease:aabb"]
        self.assertEqual(bounds["collision"], bounds["clip"])
        core, = world["bones"]
        self.assertEqual(core["name"], "core")
        self.assertEqual(core["cubes"][0]["size"], [3, 3, 3])
        self.assertEqual(bounds["collision"][0], {"min": [6.5 / 16] * 3, "max": [9.5 / 16] * 3})

        arm_controller_id = "controller.render.enderio.conduit_arms"
        controllers = json.loads((RESOURCES / "render_controllers/conduit_ports.json").read_text())["render_controllers"]
        controller = controllers[arm_controller_id]
        visibility = {name: expression for condition in controller["part_visibility"]
                      for name, expression in condition.items()}
        flipbook, = [animation for animation in json.loads((RESOURCES / "textures/flipbook_textures.json").read_text())
                     if animation["atlas_tile"] == BLOCK_ID]
        frames = controller["arrays"]["textures"]["Array.arm_frames"]
        self.assertEqual(frames, ["Texture.arm_frame_{:02d}".format(frame) for frame in flipbook["frames"]])
        self.assertEqual(controller["materials"], [{"*": "Material.default"}])
        self.assertNotIn("uv_anim", controller)
        for stem in ("conduit_ports", "conduit_port_visual"):
            entity = json.loads((RESOURCES / ("entity/" + stem + ".entity.json")).read_text())
            description = entity["minecraft:client_entity"]["description"]
            self.assertEqual(description["materials"], {"default": "entity_alphatest"})
            self.assertEqual(description["textures"]["arm_frame_00"], "textures/blocks/conduit_bundle")
            for alias in set(frames):
                texture = description["textures"][alias.removeprefix("Texture.")]
                png = (RESOURCES / (texture + ".png")).read_bytes()
                self.assertEqual(struct.unpack(">II", png[16:24]), (64, 64), texture)
            self.assertIn({arm_controller_id: "variable.enderio_arms > 0.0"}, description["render_controllers"])
            models = json.loads((RESOURCES / ("models/entity/" + stem + ".geo.json")).read_text())["minecraft:geometry"]
            bones = next(model["bones"] for model in models if model["description"]["identifier"] == description["geometry"]["arms"])
            self.assertEqual([bone["name"] for bone in bones], ["arm_" + face for face in FACES])
            self.assertEqual(len(bounds["collision"]), len(bones) + 1)
            for face, (bone, box) in enumerate(zip(bones, bounds["collision"][1:])):
                self.assertEqual(box["enable"], "query.is_connect({})".format(face))
                self.assertEqual(visibility[bone["name"]],
                                 "math.mod(math.floor(variable.enderio_arms / {:.1f}), 2.0) > 0.0".format(1 << face))
                cube = bone["cubes"][0]
                x, y, z = cube["origin"]
                if stem == "conduit_port_visual":
                    x, z = x - 8, z + 8
                width, height, depth = cube["size"]
                self.assertEqual([-x - width, y, z], [value * 16 for value in box["min"]])
                self.assertEqual([-x, y + height, z + depth], [value * 16 for value in box["max"]])

    def test_conduit_preview_reuses_world_meshes_and_reads_doll_appearance(self):
        with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            from EnderIOScripts.conduits.port_views import PORT_RENDER_VARIABLES, PORT_ACTOR_QUERIES
        actor = json.loads((RESOURCES / "entity/conduit_port_visual.entity.json").read_text())
        description = actor["minecraft:client_entity"]["description"]
        for var, query in zip(PORT_RENDER_VARIABLES, PORT_ACTOR_QUERIES):
            self.assertIn(f"{var} = variable.enderio_preview ? {var} : {query};", description["scripts"]["pre_animation"])
        core = "controller.render.enderio.conduit_preview_core"
        self.assertIn({core: "variable.enderio_preview"}, description["render_controllers"])
        controllers = json.loads((RESOURCES / "render_controllers/conduit_ports.json").read_text())
        self.assertEqual(controllers["render_controllers"][core]["geometry"], "Geometry.core")
        block_models = json.loads((RESOURCES / "models/blocks/conduit_bundle.geo.json").read_text())
        mesh = next(m for m in block_models["minecraft:geometry"]
                    if m["description"]["identifier"] == description["geometry"]["core"])
        self.assertEqual([bone["name"] for bone in mesh["bones"]], ["core"])

    def test_item_visual_uses_independent_geometry_and_shared_texture(self):
        components = DEFINITION["components"]
        document = json.loads((RESOURCES / "models/blocks/conduit_bundle.geo.json").read_text())
        geometries = {geometry["description"]["identifier"]: geometry for geometry in document["minecraft:geometry"]}
        world = components["minecraft:geometry"]
        self.assertEqual(world["identifier"], "geometry.enderio.conduit_bundle")
        visual = components["minecraft:item_visual"]
        material = visual["material_instances"]
        self.assertEqual(material, components["minecraft:material_instances"])
        self.assertEqual(material["*"]["texture"], BLOCK_ID)

        item = geometries[visual["geometry"]]
        bone, = item["bones"]
        cube, = bone["cubes"]
        self.assertEqual(cube["size"], [12, 12, 12])
        self.assertEqual(cube["origin"], [-6, 2, -6])
        self.assertEqual(cube["uv"], geometries[world["identifier"]]["bones"][0]["cubes"][0]["uv"])
        self.assertEqual(item["item_display_transforms"]["gui"], {
            "rotation": [30, 225, 0], "scale": [0.625] * 3, "fit_to_frame": False,
        })

    def test_port_overlays_are_not_block_permutations(self):
        blocks = json.loads((RESOURCES / "blocks.json").read_text())
        entity = json.loads((RESOURCES / "entity/conduit_ports.entity.json").read_text())
        self.assertEqual(blocks[BLOCK_ID]["client_entity"]["identifier"],
                         entity["minecraft:client_entity"]["description"]["identifier"])
        actor = json.loads((RESOURCES / "entity/conduit_port_visual.entity.json").read_text())
        for entity_definition in (entity, actor):
            links = entity_definition["minecraft:client_entity"]["description"]["render_controllers"]
            self.assertEqual(links[0], {"controller.render.enderio.conduit_ports": "variable.enderio_ports > 0.0"})
        model = json.loads((RESOURCES / "models/entity/conduit_ports.geo.json").read_text())
        bones = {bone["name"] for bone in model["minecraft:geometry"][0]["bones"]}
        controllers = json.loads((RESOURCES / "render_controllers/conduit_ports.json").read_text())
        renderer = controllers["render_controllers"]["controller.render.enderio.conduit_ports"]
        visibility = {name: condition for row in renderer["part_visibility"] for name, condition in row.items()}
        self.assertEqual(set(visibility), bones)
        for index, face in enumerate(FACES):
            for mode in ("plate", "connector"):
                self.assertEqual(visibility["port_{}_{}".format(face, mode)],
                                 "math.mod(math.floor(variable.enderio_ports / {:.1f}), 4.0) > 0.0".format(4 ** index))
            for direction in ("insert", "extract"):
                suffix = "_" + face + "_" + direction
                arrow = controllers["render_controllers"]["controller.render.enderio.conduit_arrow" + suffix]
                self.assertEqual(arrow["textures"], [
                    "Array.channel[math.mod(math.floor(variable.enderio_%s_colors / %.1f), 16.0)]"
                    % (direction, 16 ** index)])
                self.assertEqual(len(arrow["arrays"]["textures"]["Array.channel"]), 16)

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
                connector, = bones["port_" + face + "_connector"]["cubes"]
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
        models = json.loads((RESOURCES / "models/entity/conduit_ports.geo.json").read_text())["minecraft:geometry"]
        geometry = {model["description"]["identifier"]: model for model in models}
        base = {bone["name"]: bone for bone in models[0]["bones"]}
        # These are the axes for positive UV sizes in Bedrock geometry.
        uv_axes = {
            "down": ((-1, 0, 0), (0, 0, 1)), "up": ((-1, 0, 0), (0, 0, -1)),
            "north": ((-1, 0, 0), (0, -1, 0)), "south": ((1, 0, 0), (0, -1, 0)),
            "west": ((0, 0, 1), (0, -1, 0)), "east": ((0, 0, -1), (0, -1, 0)),
        }
        for face, outward in FACES.items():
            lateral_faces = {name for name, normal in FACES.items()
                             if sum(a * b for a, b in zip(normal, outward)) == 0}
            body, = base["port_" + face + "_connector"]["cubes"]
            for direction_index, direction in enumerate(("insert", "extract")):
                model = geometry["geometry.enderio.conduit_arrow_" + face + "_" + direction]
                for variant, bone in enumerate(model["bones"]):
                    self.assertEqual({next(iter(cube["uv"])) for cube in bone["cubes"]}, lateral_faces)
                    for cube in bone["cubes"]:
                        lateral, = cube["uv"]
                        patch = cube["uv"][lateral]
                        self.assertNotIn("uv_rotation", patch)
                        left, top = patch["uv"]
                        self.assertEqual((left % 32, top % 32), (0, 0))
                        self.assertEqual(top // 32, direction_index + 2 * variant)
                        turns = left // 32
                        u, v = uv_axes[lateral]
                        source_v = (v, tuple(-axis for axis in u), tuple(-axis for axis in v), u)[turns]
                        self.assertEqual(source_v, outward)
                        self.assertEqual(patch["uv_size"], [24, 24])
                        axis = next(index for index, normal in enumerate(FACES[lateral]) if normal)
                        positive = FACES[lateral][axis] > 0
                        if axis == 0:
                            positive = not positive
                        origin_delta = cube["origin"][axis] - body["origin"][axis]
                        separation = (origin_delta + cube["size"][axis] - body["size"][axis]
                                      if positive else -origin_delta)
                        self.assertAlmostEqual(separation, 0.04, delta=0.001)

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

    def click(self, position, face, block="minecraft:chest", point=(0.5, 0.5, 0.5), item=None):
        x, y, z = position
        args = dict(playerId="player", dimensionId=0, x=x, y=y, z=z, face=face,
                    clickX=point[0], clickY=point[1], clickZ=point[2], blockName=block, itemDict=item, cancel=False)
        self.server.events["ServerBlockUseEvent"](args)
        return args["cancel"]

    def change(self, option, value):
        session = self.server.messages[-1][2]["session"]
        self.server.events["ConduitPortAction"](
            {"__id__": "player", "session": session, "option": option, "value": value})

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

    def test_dynamic_ports_update_movement_and_appearance_without_neighbor_events(self):
        self.setup_route()
        self.assertTrue(self.click(self.target_pos, 4))
        self.change("extract", False)
        self.change("insert", True)
        self.server.events["ConduitPortInterest"]({"__id__": "player", "chunk": [0, 0, 0]})
        self.server.messages.clear()
        endpoints = self.engine.sided_item_ports
        endpoints[0, self.source_pos] = {}
        self.engine.timer()
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[0], 4), 0)
        self.assertEqual((self.source.total(), self.target.total()), (10, 60))
        endpoints[0, self.source_pos]["east"] = self.source
        self.engine.timer()
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[0], 4), 2)
        self.assertEqual((self.source.total(), self.target.total()), (0, 70))
        self.assertEqual(len(self.server.messages), 2)
        self.assertTrue(all(event == "ConduitPortAppearance" for _, event, _ in self.server.messages))
        self.engine.timer()
        self.assertEqual(len(self.server.messages), 2)

        endpoints[0, self.target_pos] = {}
        self.source.inventory[0]["count"] = 10
        self.engine.timer()
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[-1], 5), 0)
        self.assertEqual((self.source.total(), self.target.total()), (10, 70))
        endpoints[0, self.target_pos]["west"] = self.target
        self.engine.timer()
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[-1], 5), 1)
        self.assertEqual((self.source.total(), self.target.total()), (0, 80))

    def test_idle_port_probes_are_bounded_and_rotate_across_loaded_candidates(self):
        self.server.events["LoadServerAddonScriptsAfter"]({})
        budget = self.engine.port_probe_budget
        containers = []
        for x in range(budget * 2 + 1):
            pos = (x * 4, 64, 8)
            containers.append(pos)
            # Ordinary solid blocks also lack a provider in IML. They must never cause a full polling sweep.
            self.engine.containers[0, pos] = Container(pos, 0, "minecraft:stone")
            self.engine.sided_item_ports[0, pos] = {}
            self.place(0, (pos[0], pos[1], pos[2] + 1))
        self.server.Update()
        probed = set()
        for _ in range(3):
            self.engine.port_queries.clear()
            self.engine.timer()
            self.assertLessEqual(len(self.engine.port_queries), budget)
            probed.update(position for _, position, _, _ in self.engine.port_queries)
        self.assertEqual(probed, set(containers))
        removed_chunk = (0, 0, 0)
        self.engine.unloaded.add(removed_chunk)
        self.server.events["ChunkAcquireDiscardedServerEvent"](chunk_event(0, (0, 64, 9), []))
        for _ in range(3):
            self.engine.port_queries.clear()
            self.engine.timer()
            self.assertTrue(all(position[0] >= 16 for _, position, _, _ in self.engine.port_queries))

    def test_loaded_conduit_waits_for_block_entity_data_without_losing_its_endpoint(self):
        self.setup_route()
        self.assertTrue(self.click(self.target_pos, 4))
        self.change("extract", False)
        self.change("insert", True)
        position = self.route[0]
        del self.engine.block_entities[0, position]
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, position, [position]))
        self.server.Update()
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (10, 60))
        self.engine.block_entities[0, position] = BlockEntityData()
        self.engine.timer()
        self.assertEqual(self.server.conduits.views.get_mode(0, position, 4), 2)
        self.assertEqual((self.source.total(), self.target.total()), (0, 70))

    def test_long_route_queries_only_loaded_pipes_and_real_endpoints_per_cycle(self):
        self.server.events["LoadServerAddonScriptsAfter"]({})
        route = [(x, 64, 8) for x in range(1, 129)]
        source_pos, target_pos = (0, 64, 8), (129, 64, 8)
        source, target = Container(source_pos, 64), Container(target_pos, 0)
        self.engine.containers[0, source_pos] = source
        self.engine.containers[0, target_pos] = target
        for position in route:
            self.place(0, position)
        self.server.Update()
        self.engine.player_feet = target_pos
        self.assertTrue(self.click(target_pos, 4))
        self.change("extract", False)
        self.change("insert", True)
        self.engine.port_queries.clear()
        with patch.object(self.engine, "GetBlockNew", wraps=self.engine.GetBlockNew) as blocks:
            self.engine.timer()
        self.assertEqual(len(self.engine.port_queries), 2)
        self.assertEqual(blocks.call_count, len(route) + 2)
        self.assertEqual((source.total(), target.total()), (32, 32))

    def test_independent_networks_each_keep_their_transfer_budget(self):
        self.setup_route()
        self.assertTrue(self.click(self.target_pos, 4))
        self.change("insert", True)
        self.change("extract", False)
        west_pos = (4, 64, 8)
        west = Container(west_pos, 0)
        self.engine.containers[0, west_pos] = west
        self.place(0, (5, 64, 8))
        self.server.Update()
        self.assertTrue(self.click(west_pos, 5))
        self.change("insert", True)
        self.change("extract", False)
        self.source.inventory[0]["count"] = 64
        self.engine.timer()
        self.assertEqual((self.source.total(), west.total(), self.target.total()), (0, 32, 92))

    def test_redstone_modes_gate_only_extraction_and_resume_on_signal_changes(self):
        self.setup_route()
        self.assertEqual(DEFINITION["components"]["netease:redstone"], {"type": "consumer"})
        self.assertTrue(self.click(self.target_pos, 4))
        self.change("extract", False)
        self.change("insert", True)
        self.change("extract_redstone_control", "never_active")

        location = (0, self.route[0])
        self.assertTrue(self.click(self.source_pos, 5))
        self.assertEqual(self.server.messages[-1][2]["extract_redstone_control"], "always_active")
        for mode, expected in (("always_active", (True, True, True)),
                               ("active_with_signal", (False, True, True)),
                               ("active_without_signal", (True, False, False)),
                               ("never_active", (False, False, False))):
            self.change("extract_redstone_control", mode)
            for (strength, powered), moves in zip(((0, 0), (15, 0), (0, 2)), expected):
                with self.subTest(mode=mode, strength=strength, powered=powered):
                    self.engine.redstone_strength[location] = strength
                    self.engine.powered_blocks[location] = powered
                    previous = self.target.total()
                    self.source.inventory[0]["count"] = 10
                    self.engine.timer()
                    self.assertEqual(self.source.total(), 0 if moves else 10)
                    self.assertEqual(self.target.total() - previous, 10 if moves else 0)

        self.change("extract_redstone_control", "always_active")
        self.change("extract", False)
        self.source.inventory[0]["count"] = 10
        self.engine.timer()
        self.assertEqual(self.source.total(), 10)

    def test_channel_and_priority_order_real_transfers_on_a_shared_network(self):
        self.setup_route()
        near_pos, blue_pos = (7, 64, 7), (8, 64, 9)
        near, blue = Container(near_pos, 0), Container(blue_pos, 0)
        self.engine.containers[0, near_pos] = near
        self.engine.containers[0, blue_pos] = blue
        self.server.conduits.queue_port_refresh(0, self.route[0])
        self.server.Update()
        for position, face in ((self.target_pos, 4), (near_pos, 3), (blue_pos, 2)):
            self.assertTrue(self.click(position, face))
            self.change("extract", False)
            self.change("insert", True)
        self.change("insert_channel", "blue")
        self.change("priority_step", 100)

        # Equal green priorities choose the shorter route. Blue never receives green.
        self.engine.timer()
        self.assertEqual((self.source.total(), near.total(), self.target.total(), blue.total()), (0, 10, 60, 0))

        # The more distant green target wins at a higher priority. Fill all but two slots' worth
        # of space in its final slot, so the surplus must go to the other green target.
        self.assertTrue(self.click(self.target_pos, 4))
        self.change("priority_step", 1)
        self.target.inventory = {slot: dict(newItemName="minecraft:apple", count=64) for slot in range(27)}
        self.target.inventory[26]["count"] = 62
        self.source.inventory[0]["count"] = 10
        self.engine.timer()
        self.assertEqual((self.source.total(), near.total(), self.target.total(), blue.total()),
                         (0, 18, 27 * 64, 0))

        # Reconfiguring just extraction selects the blue inputs on the same physical network.
        self.assertTrue(self.click(self.source_pos, 5))
        self.change("extract_channel", "blue")
        self.source.inventory[0]["count"] = 10
        self.engine.timer()
        self.assertEqual((self.source.total(), near.total(), blue.total()), (0, 18, 10))

    def test_config_edits_remain_per_face_and_survive_chunk_reload(self):
        self.setup_route()
        conduit = self.route[0]
        self.assertTrue(self.click(self.source_pos, 5))
        state = self.server.messages[-1][2]
        self.assertEqual((state["insert_channel"], state["extract_channel"], state["priority"]),
                         ("green", "green", 0))
        saved = self.engine.block_entities[0, conduit][BLOCK_ID]
        saved["parts"]["enderio:item"]["sides"]["west"] = {"insert": True, "legacy_field": "keep"}
        self.change("insert_channel", "pink")
        self.change("extract_channel", "cyan")
        self.change("extract_redstone_control", "active_with_signal")
        self.change("priority_step", -10)
        self.change("priority_step", -10)
        message_count = len(self.server.messages)
        for option, value in (("insert_channel", "invalid"), ("extract_channel", ["red"]),
                              ("extract_redstone_control", "invalid"),
                              ("priority_step", True), ("priority_step", 9999), ("insert", 1)):
            self.change(option, value)
        self.assertEqual(len(self.server.messages), message_count)

        event = chunk_event(0, conduit, self.route)
        self.server.events["ChunkAcquireDiscardedServerEvent"](event)
        self.server.events["ChunkLoadedServerEvent"](event)
        self.server.Update()
        self.assertTrue(self.click(self.source_pos, 5))
        state = self.server.messages[-1][2]
        self.assertEqual((state["insert_channel"], state["extract_channel"], state["priority"]),
                         ("pink", "cyan", -20))
        self.assertTrue(state["insert"])
        self.assertEqual(state["extract_redstone_control"], "active_with_signal")
        sides = self.engine.block_entities[0, conduit][BLOCK_ID]["parts"]["enderio:item"]["sides"]
        self.assertEqual(sides, {"west": {"insert": True, "legacy_field": "keep", "insert_channel": "pink",
                                          "extract_channel": "cyan", "extract_redstone_control": "active_with_signal",
                                          "priority": -20}})
        sides["west"]["priority"] = 9990
        self.change("priority_step", 100)
        self.assertEqual(self.server.messages[-1][2]["priority"], 9999)
        self.engine.block_entities[0, conduit][BLOCK_ID]["parts"]["enderio:item"]["sides"]["west"]["priority"] = -9990
        self.change("priority_step", -100)
        self.assertEqual(self.server.messages[-1][2]["priority"], -9999)

    def test_round_robin_crosses_priorities_and_advances_only_after_delivery(self):
        self.setup_route()
        near_pos = (7, 64, 7)
        near = Container(near_pos, 0)
        near.get_slots = lambda: (0,)
        self.engine.containers[0, near_pos] = near
        self.server.conduits.queue_port_refresh(0, self.route[0])
        self.server.Update()
        for position, face in ((near_pos, 3), (self.target_pos, 4)):
            self.assertTrue(self.click(position, face))
            self.change("extract", False)
            self.change("insert", True)
        self.change("priority_step", 100)
        self.assertTrue(self.click(self.source_pos, 5))
        self.change("round_robin", True)
        for index, (near_count, far_count) in enumerate(((0, 70), (10, 70), (10, 80), (64, 90))):
            if index == 3:
                near.inventory[0]["count"] = 64
            self.source.inventory[0]["count"] = 10
            self.engine.timer()
            self.assertEqual((self.source.total(), near.total(), self.target.total()), (0, near_count, far_count))
        location = 0, self.route[0]
        self.target.inventory = {slot: dict(newItemName="minecraft:apple", count=64) for slot in range(27)}
        cursor = dict(self.server.conduits.rotation[location])
        self.source.inventory[0]["count"] = 10
        self.engine.timer()
        self.assertEqual(self.source.total(), 10)
        self.assertEqual(self.server.conduits.rotation[location], cursor)
        self.change("round_robin", False)
        self.assertNotIn(location, self.server.conduits.rotation)

    def test_self_feed_moves_to_a_different_slot_without_recursion(self):
        self.setup_route()
        self.source.get_slots = lambda: (0, 1)
        self.assertTrue(self.click(self.target_pos, 4))
        self.change("extract", False)
        self.assertTrue(self.click(self.source_pos, 5))
        self.change("insert", True)
        self.engine.timer()
        self.assertEqual(self.source.inventory[0]["count"], 10)
        self.assertNotIn(1, self.source.inventory)
        self.change("self_feed", True)
        self.engine.timer()
        self.assertEqual(self.source.total(), 10)
        self.assertEqual((self.source.inventory[0]["count"], self.source.inventory[1]["count"]), (0, 10))

    def test_color_delta_is_independent_for_each_arrow(self):
        self.setup_route()
        conduit = self.route[0]
        self.server.events["ConduitPortInterest"]({"__id__": "player", "chunk": [0, 0, 0]})
        self.assertTrue(self.click(self.source_pos, 5))
        self.change("insert", True)
        self.change("insert_channel", "blue")
        self.change("extract_channel", "red")
        appearances = [payload for _, event, payload in self.server.messages if event == "ConduitPortAppearance"]
        self.assertEqual(appearances[-1]["ports"], [list(conduit) + [3 << 8, 2 << 16, 15 << 16, 1 << 5]])
        self.change("extract", False)
        appearances = [payload for _, event, payload in self.server.messages if event == "ConduitPortAppearance"]
        self.assertEqual(appearances[-1]["ports"], [list(conduit) + [1 << 8, 2 << 16, 0, 1 << 5]])

    def test_barrel_and_shulker_box_can_open_and_transfer_after_configuration(self):
        barrel, shulker = "minecraft:barrel", "minecraft:purple_shulker_box"
        self.setup_route(barrel, shulker)
        self.assertIn(barrel + ":*", self.engine.use_whitelist)
        self.assertIn(shulker + ":*", self.engine.use_whitelist)
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[0], 4), 2)
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[-1], 5), 2)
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
                self.assertEqual(self.server.conduits.views.get_mode(0, pipe, 1), 2)
                del self.engine.containers[0, neighbor]
                notify(dict(chunk_entry(pipe), dimensionId=0, fromBlockName=identifier, toBlockName="minecraft:air"))
                self.server.Update()
                self.assertEqual(self.server.conduits.views.get_mode(0, pipe, 1), 0)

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
        self.assertEqual(self.server.conduits.views.get_mode(0, west_pipe, 5), 2)
        self.assertEqual(self.server.conduits.views.get_mode(0, north_pipe, 3), 0)

        self.engine.sided_item_ports[0, machine]["north"] = inlet
        self.server.events["BlockNeighborChangedServerEvent"](
            dict(chunk_entry(north_pipe), dimensionId=0, fromBlockName=machine_id, toBlockName=machine_id))
        self.server.Update()
        self.assertEqual(self.server.conduits.views.get_mode(0, north_pipe, 3), 2)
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
        self.assertEqual(self.server.conduits.views.get_mode(*endpoint, 4), 2)
        stone = {"newItemName": "minecraft:stone"}
        before = len(self.server.messages)
        self.assertFalse(self.click(self.source_pos, 5, point=(1, 0.01, 0.5), item=stone))
        self.assertFalse(self.click(self.source_pos, 4, item=stone))
        self.assertFalse(self.click(self.route[0], 4, BLOCK_ID, item=stone))
        self.engine.player_sneaking = True
        self.assertFalse(self.click(self.source_pos, 5, item=stone))
        self.assertEqual(len(self.server.messages), before)
        self.engine.player_sneaking = False
        self.assertTrue(self.click(self.source_pos, 5, item=stone))
        self.assertEqual(self.server.messages[-1][2]["face"], "west")
        self.change("insert", True)
        self.assertEqual(self.server.conduits.views.get_mode(*endpoint, 4), 3)
        self.change("extract", False)
        self.assertEqual(self.server.conduits.views.get_mode(*endpoint, 4), 1)
        self.change("insert", False)
        self.assertEqual(self.server.conduits.views.get_mode(*endpoint, 4), 0)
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
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[0], 4), 2)

    def test_filter_slots_use_real_items_and_enforce_both_directions_of_transfer(self):
        self.setup_route()
        inventory = [None] * 36
        filter_item = {"newItemName": "enderio:basic_item_filter", "count": 1, "customTips": "named filter"}
        template = {"newItemName": "minecraft:apple", "count": 5}
        inventory[:3] = [dict(filter_item, customTips=""), filter_item, template]
        items = Mock()
        self.server.game.AddTimer = Mock()
        native_slots = {}
        items.GetPlayerUIItem.side_effect = lambda _, slot, *args: native_slots.get(slot)

        def set_native(_, slot, stack, need_back, netease):
            self.assertTrue(netease)
            self.assertFalse(need_back)
            native_slots[slot] = stack
            return True

        items.SetPlayerUIItem.side_effect = set_native
        self.server.factory.CreateItem = lambda _: items
        self.server.CreateEngineItemEntity = Mock(return_value="dropped")

        def act(option, value=None):
            session = self.server.conduits.menu.sessions["player"][0]
            self.server.events["ConduitPortAction"]({
                "__id__": "player", "session": session, "option": option,
                "request_id": 4, "value": value,
            })
            return self.server.messages[-1][2]

        def try_put(slot, stack, collection="netease_ui_container"):
            event = {"playerId": "player", "collectionType": collection, "collectionIndex": slot,
                     "itemDict": stack, "cancel": False}
            self.server.events["PlayerTryPutCustomContainerItemServerEvent"](event)
            return event["cancel"]

        def slot_changed(slot, removed=False):
            event = "PlayerRemoveCustomContainerItemServerEvent" if removed else "PlayerAddCustomContainerItemServerEvent"
            self.server.events[event]({
                "playerId": "player", "collectionType": "netease_ui_container", "collectionIndex": slot,
            })

        def put_filter(slot, source):
            self.assertFalse(try_put(slot, inventory[source]))
            native_slots[slot], inventory[source] = inventory[source], None
            slot_changed(slot)
            self.assertIsNotNone(native_slots[slot])
            return self.server.messages[-1][2]

        def take_filter(slot):
            event = {"playerId": "player", "collectionType": "netease_ui_container", "collectionIndex": slot}
            self.server.events["PlayerTryRemoveCustomContainerItemServerEvent"](event)
            self.assertFalse(event.get("cancel"))
            cursor = native_slots.pop(slot)
            slot_changed(slot, removed=True)
            return cursor

        self.assertTrue(self.click(self.source_pos, 5))
        self.engine.OpenNeteaseContainer.assert_called_once_with(
            "enderio_port.conduit_port_screen", "物品导管".encode(), False)
        self.assertTrue(try_put(43, filter_item))
        act("ready")
        self.assertFalse(try_put(43, template, collection="netease_container"))
        self.assertTrue(try_put(43, template))
        self.assertEqual(inventory[2], template)
        self.assertTrue(act("filter_quick_install")["rejected"])
        items.SetInvItemNum.assert_not_called()
        self.assertFalse(native_slots)
        state = put_filter(43, 0)
        self.assertEqual(state["filters"]["extract_filter"]["samples"], [None] * 9)
        self.assertIsNone(inventory[0])
        state = put_filter(44, 1)
        self.assertIsNotNone(state["filters"]["insert_filter"])
        self.assertIsNone(inventory[1])
        inventory[0] = take_filter(44)
        self.assertEqual(inventory[0]["customTips"], "named filter")
        act("filter_editor", "extract_filter")
        self.assertTrue(try_put(43, filter_item))
        self.assertTrue(try_put(45, template))
        state = self.server.messages[-1][2]
        self.assertEqual(state["filters"]["extract_filter"]["samples"][0], ["minecraft:apple", 0])
        self.assertEqual(inventory[2], template)
        self.assertTrue(self.click(self.target_pos, 4))
        self.assertIsNone(native_slots.get(43))
        self.change("extract", False)
        self.change("insert", True)
        act("ready")
        state = put_filter(44, 0)
        self.assertIsNotNone(state["filters"]["insert_filter"])
        act("filter_editor", "insert_filter")
        self.assertTrue(try_put(53, template))
        self.assertEqual(self.server.messages[-1][2]["filters"]["insert_filter"]["samples"][8], ["minecraft:apple", 0])
        state = act("filter_clear", {"field": "insert_filter", "sample": 8})
        self.assertIsNone(state["filters"]["insert_filter"]["samples"][8])
        self.assertTrue(try_put(53, template))
        act("filter_mode", {"field": "insert_filter", "deny": True})
        self.source.inventory[1] = {"newItemName": "minecraft:bread", "count": 8}
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (18, 60))
        act("filter_mode", {"field": "insert_filter", "deny": False})
        self.engine.timer()
        self.assertEqual((self.source.total(), self.target.total()), (8, 70))

        act("filter_editor")
        inventory[:] = [template] * 36
        cursor = take_filter(44)
        self.assertIsNone(self.server.messages[-1][2]["filters"]["insert_filter"])
        self.assertEqual(cursor["customTips"], "named filter")
        self.assertIn("minecraft:apple", cursor["extraId"])
        self.assertEqual(inventory, [template] * 36)
        items.SpawnItemToPlayerInv.assert_not_called()
        inventory[13] = cursor

        _, dimension, position, face = self.server.conduits.menu.sessions["player"]
        sides = self.server.conduits.read_item_sides(dimension, position)
        self.server.conduits.menu.open("observer", dimension, position, face, sides)
        self.assertEqual(self.server.messages[-1], ("observer", "ConduitPortState", {"busy": True}))
        self.assertNotIn("observer", self.server.conduits.menu.sessions)

        # Move into the other slot and close before the completion event. The close
        # handler commits it and clears the actual native slot exactly once.
        self.assertFalse(try_put(43, inventory[13]))
        native_slots[43], inventory[13] = inventory[13], None
        act("close")
        self.assertIsNone(native_slots[43])
        self.assertTrue(self.click(self.target_pos, 4))
        act("ready")
        self.assertEqual(native_slots[43], cursor)
        self.assertIsNone(native_slots.get(44))
        self.server.events["PlayerIntendLeaveServerEvent"]({"playerId": "player"})
        self.assertIsNone(native_slots[43])
        self.assertNotIn("player", self.server.conduits.menu.sessions)

        self.assertTrue(self.click(self.target_pos, 4))
        act("ready")
        self.server.events["DelServerPlayerEvent"]({"id": "player"})
        self.assertEqual(native_slots[43], cursor)
        native_slots[44] = template
        self.server.events["AddServerPlayerEvent"]({"id": "player"})
        self.assertIsNone(native_slots[43])
        self.assertEqual(native_slots.pop(44), template)
        self.assertTrue(self.click(self.target_pos, 4))
        act("ready")
        self.assertEqual(native_slots[43], cursor)

        # Break the open bundle between the engine move and the completion callback.
        # A filter already on the cursor is not dropped; a newly installed one is.
        self.server.events["PlayerTryRemoveCustomContainerItemServerEvent"]({
            "playerId": "player", "collectionType": "netease_ui_container", "collectionIndex": 43,
        })
        self.assertEqual(native_slots.pop(43), cursor)
        self.assertFalse(try_put(44, filter_item))
        native_slots[44] = filter_item
        self.remove(0, self.route[-1])
        self.server.CreateEngineItemEntity.assert_called_once()
        self.assertEqual(self.server.CreateEngineItemEntity.call_args.args[0], filter_item)
        self.assertIsNone(native_slots[44])
        self.server.CreateEngineItemEntity.reset_mock()

        self.server.events["ChunkAcquireDiscardedServerEvent"](chunk_event(0, self.route[0], []))
        self.server.CreateEngineItemEntity.assert_not_called()
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, self.route[0], self.route))
        self.server.Update()
        self.remove(0, self.route[0])
        self.server.CreateEngineItemEntity.assert_called_once()
        dropped, dimension, _ = self.server.CreateEngineItemEntity.call_args.args
        self.assertEqual(dimension, 0)
        self.assertIn("minecraft:apple", dropped["extraId"])
        self.assertIn("白名单".encode(), dropped["customTips"])

    def test_setting_acknowledgement_and_exclusive_port_sessions(self):
        self.setup_route()
        position = self.route[0]
        self.assertTrue(self.click(self.source_pos, 5))
        session = self.server.messages[-1][2]["session"]
        sides = self.server.conduits.read_item_sides(0, position)
        self.assertTrue(self.server.conduits.menu.open("observer", 0, position, 4, sides))
        self.assertNotIn("observer", self.server.conduits.menu.sessions)
        self.assertEqual(self.server.messages[-1][2], {"busy": True})
        action = self.server.events["ConduitPortAction"]
        request = dict(__id__="player", session=session, option="round_robin", value=True, request_id=1)
        self.server.messages.clear()
        action(request)
        states = {viewer: state for viewer, event, state in self.server.messages if event == "ConduitPortState"}
        self.assertTrue(states["player"]["round_robin"])
        self.assertEqual(states["player"]["request_id"], 1)
        self.assertNotIn("observer", states)
        self.server.messages.clear()
        action(dict(request, request_id=2))
        self.assertEqual(len(self.server.messages), 1)
        self.assertEqual(self.server.messages[0][2]["request_id"], 2)
        action(dict(request, request_id=3, value="invalid"))
        self.assertEqual(len(self.server.messages), 2)
        reply = self.server.messages[-1][2]
        self.assertEqual(reply["request_id"], 3)
        self.assertTrue(reply["rejected"])
        self.assertTrue(reply["round_robin"])
        action(dict(request, option="close"))
        self.assertTrue(self.server.conduits.menu.open("observer", 0, position, 4, self.server.conduits.read_item_sides(0, position)))
        self.assertTrue(self.server.messages[-1][2]["round_robin"])

    def test_chest_chunk_without_custom_blocks_refreshes_existing_border_conduit(self):
        self.server.events["LoadServerAddonScriptsAfter"]({})
        chute, chest = (15, 64, 0), (16, 64, 0)
        self.place(0, chute)
        self.engine.unloaded.add((0, 1, 0))
        self.engine.containers[0, chest] = Container(chest, 0)
        self.server.Update()
        self.assertEqual(self.server.conduits.views.get_mode(0, chute, 5), 0)
        self.engine.unloaded.clear()
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, chest, []))
        self.server.Update()
        self.assertEqual(self.server.conduits.views.get_mode(0, chute, 5), 2)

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
        stash = self.engine.world_data[key]["returns"][0]["stack"]
        self.assertEqual(stash["extraId"], "marked")
        self.assertEqual(stash["count"], 2)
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
        self.assertEqual({tuple(row[:3]) for row in self.server.messages[-1][2]["ports"]}, set(self.route))
        self.assertTrue(self.click(self.source_pos, 5))
        self.change("extract", False)
        self.assertIn(("player", "ConduitPortAppearance", {"chunk": [0, 0, 0],
                       "ports": [list(self.route[0]) + [0, 0, 0, 1 << 5]]}), self.server.messages)
        actions({"__id__": "player", "chunk": [0, 0, 0], "leave": True})
        self.server.events["ChunkAcquireDiscardedServerEvent"](chunk_event(0, self.route[0], []))
        self.server.events["ChunkLoadedServerEvent"](chunk_event(0, self.route[0], self.route))
        self.server.Update()
        actions({"__id__": "player", "chunk": [0, 0, 0]})
        self.assertEqual({tuple(row[:3]) for row in self.server.messages[-1][2]["ports"]}, set(self.route))
        self.assertEqual(self.server.conduits.views.get_mode(0, self.route[0], 4), 0)
