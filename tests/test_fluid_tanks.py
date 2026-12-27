from copy import deepcopy
import importlib
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, BLOCK_FILES, ITEM_FILES, RESOURCES
from server_fixture import BlockEntityData
from test_modern_power import MachineWorld, Refuse, POS, SOUL, VAT, WATER, FOOD, LAVA, stack

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.block_faces import FACES
    from EnderIOScripts.fluids import (BUCKET, BUCKETS, CAPACITIES, INDICES, NAMES, PRESSURIZED,
                                      SCREEN, TANK, TEXTURES, TYPES)

EAST = (9, 64, 8)
END = (10, 64, 8)
XP = "enderio:fluid_xp_juice_still"


class TankTests(MachineWorld, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tank = self.server.tanks[TANK]
        self.fluid = self.iml.create_fluid_stack

    def port(self, pos=POS, face="up"):
        return self.iml.get_block_fluid_handler(0, pos, face)

    def connect(self, pipe="enderio:fluid_conduit"):
        self.place(pipe, EAST)
        self.events["ChunkLoadedServerEvent"](dict(dimension=0, chunkPosX=0, chunkPosZ=0, blockEntities=[
            dict(blockName=pipe, posX=9, posY=64, posZ=8)]))
        self.server.Update()
        net = self.server.conduits
        net.set_part_port_field(0, EAST, FACES.index("west"), "fluid", "extract_redstone_control", "always_active")
        net.set_part_port_field(0, EAST, FACES.index("east"), "fluid", "insert", True)
        return net.fluid

    def test_all_thirteen_hand_to_pipe_to_bucket(self):
        self.place(TANK)
        self.place(PRESSURIZED, END)
        pipe = self.connect()
        self.assertEqual(len(BUCKETS), 13)
        for fluid, bucket in BUCKETS.items():
            with self.subTest(fluid=fluid):
                hand = {0: stack(bucket)}
                self.use_bucket(self.tank, hand)
                self.assertEqual(hand[0], stack(BUCKET))
                target = self.port(END)
                for amount in range(200, 1001, 200):
                    pipe.tick()
                    received = target.get_fluid_in_tank(0)
                    self.assertEqual((received.fluid_id, received.amount), (fluid, amount))
                    self.assertEqual(self.port().get_fluid_in_tank(0).amount, 1000 - amount)
                self.slots[END, 2] = hand[0]
                self.tick(5, (END,))
                self.assertIsNone(self.slots[END, 2])
                self.assertEqual(self.slots.pop((END, 3)), stack(bucket))
                self.assertEqual(target.get_fluid_in_tank(0).amount, 0)

    def test_bucket_item_use_cannot_pour_on_machines_or_commit_a_second_exchange(self):
        from client_fixture import ClientSystem
        _, client, api = make_client_screen()
        api.GetClientSystemCls = lambda: ClientSystem
        with client_modules(api):
            on_client = importlib.import_module("EnderIOScripts.client").EnderIOClient.on_item_use

        def item_use(block, item, blocked):
            event = dict(blockName=block, entityId="p", itemDict=item, x=8, y=64, z=8, face=1, ret=False)
            on_client(client, event)
            self.assertEqual(event["ret"], blocked)
            # Replay the server fallback as if a client had allowed prediction.
            event.update(ret=False, dimensionId=0)
            self.events["ServerItemUseOnEvent"](event)
            self.assertEqual(event["ret"], blocked)

        for block in (TANK, PRESSURIZED, SOUL, VAT):
            for name in [BUCKET] + list(BUCKETS.values()):
                item_use(block, stack(name), True)
            for aux in (0, 8, 10):
                item_use(block, {"itemName": BUCKET, "auxValue": aux, "count": 1}, True)
            for item in (None, stack("minecraft:stick"), stack("minecraft:milk_bucket")):
                item_use(block, item, False)
        for block in ("minecraft:grass", "minecraft:water", "enderio:stirling_generator"):
            for name in (BUCKET, "enderio:hootch_bucket", "minecraft:water_bucket"):
                item_use(block, stack(name), False)
        self.assertFalse(client.sent)

        for mode in (0, 1):
            self.world.GetPlayerGameType = lambda _: mode
            data = self.place(TANK)
            liquor = stack("enderio:hootch_bucket")
            hand = {0: liquor}
            item_use(TANK, liquor, True)
            self.use_bucket(self.tank, hand)
            item_use(TANK, liquor, True)
            self.assertEqual(data[TANK]["input_mb"], 1000)
            self.assertEqual(hand[0], liquor if mode else stack(BUCKET))
            for fluid, amount in ((WATER, 1000), ("enderio:fluid_hootch_still", 16000)):
                data = self.place(TANK, input=fluid, input_mb=amount)
                hand = {0: liquor}
                self.use_bucket(self.tank, hand)
                item_use(TANK, liquor, True)
                self.assertEqual((data[TANK]["input"], data[TANK]["input_mb"]), (fluid, amount))
                self.assertEqual(hand[0], liquor)

    def test_small_amounts_to_engine(self):
        data = self.place(TANK, input=FOOD, input_mb=250)
        engine = self.place(SOUL, END, soul="minecraft:zombie")
        pipe = self.connect()
        for amount in (200, 250):
            pipe.tick()
            self.assertEqual((data[TANK]["input_mb"], engine[SOUL]["input_mb"]), (250 - amount, amount))
        self.slots[END, 0] = stack("enderio:basic_capacitor")
        self.tick(19, (END,))
        self.assertEqual((engine[SOUL]["energy"], engine[SOUL]["input_mb"]), (1000, 249))

    def test_pressurized_conduit(self):
        self.check_rate("enderio:pressurized_fluid_conduit", 1000)

    def test_ender_conduit(self):
        self.check_rate("enderio:ender_fluid_conduit", 8000)

    def check_rate(self, pipe, amount):
        source = self.place(PRESSURIZED, input=XP, input_mb=8000)
        target = self.place(TANK, END)
        self.connect(pipe).tick()
        self.assertEqual((source[PRESSURIZED]["input_mb"], target[TANK]["input_mb"]), (8000 - amount, amount))

    def test_tank_pulls_from_vat_output_only(self):
        tank = self.place(TANK, faces={"east": "pull"})
        vat = self.place(VAT, EAST, input=WATER, input_mb=600, output=FOOD, output_mb=125)
        self.server.conduits.fluid.tick()
        self.tick(5)
        self.assertEqual((tank[TANK]["input"], tank[TANK]["input_mb"]), (FOOD, 125))
        self.assertEqual((vat[VAT]["input_mb"], vat[VAT]["output_mb"]), (600, 0))

    def test_vat_and_storage_validate_the_request_before_debit_and_obey_disabled_faces(self):
        for machine, key, index in ((VAT, "output", 1), (TANK, "input", 0)):
            with self.subTest(machine=machine):
                data = self.place(machine, **{key: FOOD, key + "_mb": 250})
                port = self.port()
                for request in (0.5, 300.5, True):
                    with self.assertRaises(TypeError):
                        port.drain(request)
                with self.assertRaises(ValueError):
                    port.drain(-1)
                self.assertEqual(data[machine][key + "_mb"], 250)
                self.assertEqual(port.drain(self.fluid(FOOD, 25, {"pack:extra": 1})).amount, 0)
                self.assertEqual(port.drain(self.fluid(FOOD, 25), True).amount, 25)
                self.assertEqual(data[machine][key + "_mb"], 250)
                data[machine]["faces"] = {"up": "disable"}
                self.assertFalse(port.is_fluid_valid(0, self.fluid(WATER, 1)))
                self.assertEqual(port.get_fluid_in_tank(index).amount, 0)
                self.assertEqual(port.drain(10).amount, 0)
                self.assertEqual(port.fill(self.fluid(FOOD, 1)), 0)
                data[machine]["faces"] = {}
                self.assertEqual(port.drain(250).amount, 250)
                self.assertEqual(port.get_fluid_in_tank(index).amount, 0)

    def test_cloud_recipe_cold_sources_snow_layer_and_output_overflow(self):
        state = dict(input=WATER, input_mb=1000)
        self.place(VAT, **state)
        inv = self.vat.inventory(0, POS)
        self.slots[POS, 1] = stack("minecraft:prismarine_shard")
        for name, expected in (("snowball", 110), ("snow_layer", 120), ("snow", 1000), ("ice", 1000),
                               ("packed_ice", 9000), ("blue_ice", 81000)):
            self.slots[POS, 0] = stack("minecraft:" + name)
            before = deepcopy(self.slots)
            recipe = self.vat.ferment.match([inv.read(0), inv.read(1)], WATER)
            self.assertEqual(recipe["amount"], expected)
            result = self.vat.ferment.advance(state, inv, True)
            if expected > 8000:
                self.assertEqual(result, (state, "blocked"))
            else:
                self.assertEqual(result[1], "active")
            self.assertEqual(before, self.slots)
        for cane in ("reeds", "sugar_cane"):
            row = self.vat.ferment.match([stack("minecraft:" + cane), stack("minecraft:wheat_seeds")], WATER)
            self.assertEqual(row["amount"], 125)

    def test_all_new_fermenting_recipes_finish_once_and_charge_full_batches(self):
        names = {name: "enderio:fluid_" + name + "_still" for name, _, _ in TYPES}
        self.assertEqual(len(self.vat.ferment.rows), 10)
        for source, left, right, result in (
                ("hootch", "minecraft:redstone", "minecraft:blaze_powder", "fire_water"),
                ("dew_of_the_void", "enderio:prescient_powder", "enderio:pulsating_powder", "vapor_of_levity"),
                ("water", "minecraft:ice", "minecraft:prismarine_shard", "cloud_seed"),
                ("cloud_seed", "minecraft:wind_charge", "minecraft:lightning_rod", "cloud_seed_concentrated")):
            batches, ticks = (2, 600) if source == "cloud_seed" else (1, 400)
            fluid = WATER if source == "water" else names[source]
            data = self.place(VAT, input=fluid, input_mb=batches * 1000)
            self.slots[POS, 0], self.slots[POS, 1] = stack(left, batches), stack(right, batches)
            self.tick(ticks - 1)
            self.assertEqual(data[VAT].get("output_mb", 0), 0)
            self.assertEqual(data[VAT]["input_mb"], batches * 1000)
            self.tick()
            if batches == 2:
                self.assertEqual(data[VAT]["output_mb"], 500)
                self.tick(ticks)
            self.assertEqual((data[VAT]["input_mb"], data[VAT]["output_mb"]), (0, 1000))
            self.assertEqual(data[VAT]["output"], names[result])
            self.assertFalse(self.slots[POS, 0] or self.slots[POS, 1])

    def test_two_tiers_simulation_capacity_and_whole_buckets(self):
        self.assertEqual(CAPACITIES, {TANK: 16000, PRESSURIZED: 32000})
        for block, size in CAPACITIES.items():
            self.place(block)
            p = self.port()
            self.assertEqual((p.get_tanks(), p.get_tank_capacity(0)), (1, size))
            self.assertIsNone(self.iml.get_block_energy(0, POS, "up"))
            self.assertEqual(p.fill(self.fluid(WATER, size + 1), True), size)
            self.assertEqual(p.fill(self.fluid(WATER, size - 1)), size - 1)
            hand = {0: stack(BUCKETS[WATER])}
            self.use_bucket(self.server.tanks[block], hand)
            self.assertEqual(hand[0], stack(BUCKETS[WATER]))
            self.assertEqual(self.port(POS, "west").fill(self.fluid(WATER, 57)), 1)
            self.assertEqual(p.drain(size + 10, True).amount, size)
            self.assertEqual(p.drain(size - 999).amount, size - 999)
            for name in (BUCKET, BUCKETS[LAVA]):
                hand = {0: stack(name)}
                self.use_bucket(self.server.tanks[block], hand)
                self.assertEqual(hand[0], stack(name))
            self.assertEqual(p.drain(1000).amount, 999)
            self.assertEqual(p.fill(self.fluid(LAVA, 1)), 1)

    def test_different_components_and_flowing_ids(self):
        self.place(TANK)
        p = self.port()
        for name in ("minecraft:flowing_water", "enderio:flowing_fluid_xp_juice_still",
                     "enderio:fluid_xp_juice_flowing"):
            self.assertEqual(p.fill(self.fluid(name, 1000)), 0)
        tagged = self.fluid(XP, 1000, {"demo:kind": ["red", 1]})
        self.assertEqual(p.fill(tagged), 1000)
        self.assertEqual(p.fill(tagged), 1000)
        with self.assertRaises(TypeError):
            p.drain(0.5)
        self.assertEqual(p.get_fluid_in_tank(0).amount, 2000)
        for other in (self.fluid(XP, 20), self.fluid(LAVA, 20), self.fluid(XP, 20, {"demo:kind": "blue"})):
            self.assertEqual(p.fill(other), 0)
            self.assertEqual(p.drain(other).amount, 0)
        hand = {0: stack(BUCKET)}
        self.use_bucket(self.tank, hand)
        self.assertEqual(hand[0], stack(BUCKET))
        self.assertEqual(p.drain(tagged).amount, 1000)
        self.assertEqual(p.drain(1000).components, tagged.components)

    def test_five_ticks_fill_before_drain_and_full_outputs(self):
        data = self.place(TANK)
        self.slots[POS, 0] = stack(BUCKETS[XP])
        self.slots[POS, 1] = stack(BUCKET, 16)
        self.slots[POS, 2] = stack(BUCKET, 3)
        self.tick(5)
        self.assertEqual(self.slots[POS, 0], stack(BUCKETS[XP]))
        self.slots[POS, 1] = stack(BUCKET, 15)
        self.tick(4)
        self.assertEqual(self.slots[POS, 2], stack(BUCKET, 3))
        self.tick()
        self.assertEqual([self.slots[POS, i] for i in range(4)],
                         [None, stack(BUCKET, 16), stack(BUCKET, 2), stack(BUCKETS[XP])])
        self.assertEqual(data[TANK]["input_mb"], 0)
        self.port().fill(self.fluid(XP, 1000))
        self.tick(5)
        self.assertEqual(self.slots[POS, 2], stack(BUCKET, 2))
        self.assertEqual(data[TANK]["input_mb"], 1000)

    def test_input_and_output_slot_permissions_and_legacy_buckets(self):
        self.place(TANK)
        port = self.tank.item_port(0, POS, "west")
        self.assertEqual([port.get_slot_limit(i) for i in range(4)], [64] * 4)
        self.assertEqual(port.insert(0, stack(BUCKETS[WATER], 2), True), stack(BUCKETS[WATER]))
        self.assertEqual(port.insert(0, stack(BUCKET)), stack(BUCKET))
        self.assertEqual(port.insert(2, stack(BUCKETS[WATER])), stack(BUCKETS[WATER]))
        self.assertEqual(port.insert(1, stack(BUCKET)), stack(BUCKET))
        self.assertIsNone(port.insert(0, dict(stack(BUCKET), newAuxValue=8)))
        self.assertIsNone(port.extract(0, 1))
        self.assertEqual(port.insert(2, stack(BUCKET, 18)), stack(BUCKET, 2))
        self.tick(5)
        self.assertEqual(port.extract(1, 1), stack(BUCKET))
        self.assertEqual(port.extract(3, 1), stack(BUCKETS[WATER]))

    def test_all_tank_recipes_through_item_ports(self):
        cases = [("wet_sponge", "sponge", WATER, 1000),
                 ("sponge", "wet_sponge", WATER, -1000),
                 ("experience_bottle", "glass_bottle", XP, 250),
                 ("glass_bottle", "experience_bottle", XP, -250),
                 ("stick", "enderio:nutritious_stick", FOOD, -1000)]
        for color in ("black blue brown cyan gray green light_blue light_gray lime magenta orange "
                      "pink purple red white yellow").split():
            cases.append((color + "_concrete_powder", color + "_concrete", WATER, -1000))
        for material, result, fluid, delta in cases:
            with self.subTest(material=material):
                self.place(TANK, input=fluid, input_mb=2000)
                self.slots.clear()
                port = self.tank.item_port(0, POS, "east")
                slot = 0 if delta > 0 else 2
                item = stack("minecraft:" + material, 2)
                self.assertEqual(port.insert(2 - slot, item), item)
                self.assertIsNone(port.insert(slot, item))
                self.tick(5)
                self.assertEqual(self.port().get_fluid_in_tank(0).amount, 2000 + delta)
                self.assertEqual(port.get_stack(slot), dict(item, count=1))
                self.tick(5)
                self.assertIsNone(port.get_stack(slot))
                self.assertEqual(port.extract(slot + 1, 64), stack(result if ":" in result else "minecraft:" + result, 2))
                self.assertEqual(self.port().get_fluid_in_tank(0).amount, 2000 + delta * 2)

    def test_xp_bottles_whole_only_and_blocked_outputs(self):
        data = self.place(TANK)
        bottles = stack("minecraft:experience_bottle", 4)
        glass = stack("minecraft:glass_bottle", 64)
        self.slots[POS, 0], self.slots[POS, 1] = bottles, glass
        self.tick(5)
        self.assertEqual(self.slots[POS, 0], bottles)
        self.assertFalse(data[TANK].get("input_mb"))
        self.slots[POS, 1] = None
        self.tick(20)
        self.assertEqual((data[TANK]["input"], data[TANK]["input_mb"]), (XP, 1000))
        self.assertEqual(self.slots[POS, 1], dict(glass, count=4))
        self.slots[POS, 2] = stack(BUCKET)
        self.tick(5)
        self.assertEqual(self.slots[POS, 3], stack(BUCKETS[XP]))
        self.assertEqual(data[TANK]["input_mb"], 0)
        self.port().fill(self.fluid(XP, 249))
        self.slots[POS, 2], self.slots[POS, 3] = dict(glass, count=1), None
        self.tick(5)
        self.assertEqual(data[TANK]["input_mb"], 249)
        self.assertIsNone(self.slots[POS, 3])
        self.port().fill(self.fluid(XP, 1))
        self.slots[POS, 3] = dict(bottles, count=1, customName="other")
        self.tick(5)
        self.assertEqual(data[TANK]["input_mb"], 250)
        self.assertEqual(self.slots[POS, 3]["customName"], "other")

    def test_mending_preserves_native_data_and_charges_available_xp_once(self):
        self.tank.items.GetItemBasicInfo = lambda *_: {"maxDurability": 100, "maxStackSize": 1}
        tool = dict(stack("minecraft:iron_pickaxe"), customName="矿镐", customTips="%name%\n说明",
                    enchantData=[(26, 1), (17, 3)], modEnchantData=[("test:luck", 2)], durability=75,
                    userData={"Damage": {"__type__": 3, "__value__": 25}, "test:key": {"__value__": "ok"}})
        for amount, cost, repaired in ((1000, 240, 24), (55, 55, 5)):
            data = self.place(TANK, input=XP, input_mb=amount)
            self.slots[POS, 2], self.slots[POS, 3] = deepcopy(tool), stack(BUCKET)
            self.tick(5)
            self.assertEqual(self.slots[POS, 2], tool)
            self.assertEqual(data[TANK]["input_mb"], amount)
            self.slots[POS, 3] = None
            self.tick(10)
            self.assertEqual(data[TANK]["input_mb"], amount - cost)
            self.assertIsNone(self.slots[POS, 2])
            expected = deepcopy(tool)
            expected["durability"] += repaired
            expected["userData"]["Damage"]["__value__"] -= repaired
            self.assertEqual(self.slots[POS, 3], expected)

    def test_mending_rejects_wrong_fuel_or_no_repair_and_recovers_native_data_loss(self):
        self.tank.items.GetItemBasicInfo = lambda *_: {"maxDurability": 100, "maxStackSize": 1}
        tool = dict(stack("minecraft:shears"), enchantData=[(26, 1)], userData={"Damage": 10}, customName="剪刀")
        for liquid, amount, item in ((WATER, 1000, tool), (XP, 9, tool), (XP, 1000, dict(tool, enchantData=[])),
                                     (XP, 1000, dict(tool, userData={"Damage": 0}))):
            data = self.place(TANK, input=liquid, input_mb=amount)
            self.slots[POS, 2] = item
            self.tick(5)
            self.assertEqual(data[TANK]["input_mb"], amount)
            self.assertEqual(self.slots[POS, 2], item)
        data = self.place(TANK, input=XP, input_mb=250)
        self.slots[POS, 2] = tool
        self.tank.items.SpawnItemToContainer = lambda obj, slot, pos, dim: self.write(
            dict(obj, userData={}) if slot == 3 and obj else obj, slot, pos, dim)
        self.tick(5)
        self.assertIsNone(self.slots[POS, 3])
        self.assertIn("delivery", data[TANK])
        self.assertEqual(data[TANK]["input_mb"], 250)
        restored = BlockEntityData(json.loads(json.dumps(data)))
        self.world.block_entities[0, POS] = restored
        self.tank.items.SpawnItemToContainer = self.write
        self.tick(10)
        self.assertNotIn("delivery", restored[TANK])
        self.assertEqual(restored[TANK]["input_mb"], 150)
        self.assertEqual(self.slots[POS, 3], dict(tool, durability=100, userData={"Damage": 0},
                                                 enchantData=[[26, 1]]))

    def test_redstone_and_face_permissions_and_both_prefers_push(self):
        data = self.place(TANK, input=WATER, input_mb=2500, redstone="never_active",
                          faces={"east": "both", "north": "disable", "west": "pull", "up": "push"})
        target = self.place(PRESSURIZED, EAST)
        self.server.conduits.fluid.tick()
        self.assertIsNone(self.port(POS, "north"))
        self.assertEqual(self.port().fill(self.fluid(WATER, 2)), 0)
        self.assertEqual(self.port(POS, "west").drain(1).amount, 0)
        self.assertEqual(self.port(POS, "west").fill(self.fluid(WATER, 1)), 1)
        self.tick(5)
        self.assertEqual(data[TANK]["input_mb"], 2501)
        data[TANK]["redstone"] = "always_active"
        self.tick(5)
        self.assertEqual((data[TANK]["input_mb"], target[PRESSURIZED]["input_mb"]), (0, 2501))
        data[TANK]["faces"]["east"] = "pull"
        self.tick(5)
        self.assertEqual((data[TANK]["input_mb"], target[PRESSURIZED]["input_mb"]), (2501, 0))

    def test_cached_item_port_rechecks_live_mode_journal_unload_and_replacement(self):
        data = self.place(TANK)
        item_port = self.server.item_port(0, POS, 4)
        self.assertEqual(set(item_port.get_slots()), {0, 1, 2, 3})
        self.slots[POS, 1] = stack(BUCKET)
        item = stack(BUCKETS[WATER])

        def locked():
            self.assertFalse(item_port.get_slots())
            self.assertIsNone(item_port.get_stack(1))
            self.assertEqual(item_port.insert(0, item), item)
            self.assertIsNone(item_port.extract(1, 1))
            self.assertEqual(self.slots[POS, 1], stack(BUCKET))
            self.assertFalse(self.slots.get((POS, 0)))

        data[TANK]["delivery"] = "{}"
        locked()
        data[TANK].pop("delivery")
        data[TANK]["faces"] = {"west": "disable"}
        locked()
        data[TANK]["faces"]["west"] = "pull"
        self.assertEqual(item_port.get_slots(), (0, 2))
        self.assertIsNone(item_port.extract(1, 1))
        self.world.block_entities.pop((0, POS))
        locked()
        self.place(VAT)
        locked()

    def test_automatic_output_to_neighbor_item_port_and_redstone_pause(self):
        data = self.place(TANK, faces={"east": "push"}, redstone="never_active")
        self.place(PRESSURIZED, EAST)
        self.slots[POS, 1] = stack("minecraft:glass_bottle", 4)
        self.tick(20)
        self.assertEqual(self.slots[POS, 1]["count"], 4)
        data[TANK]["redstone"] = "always_active"
        self.tick(19)
        self.assertIsNone(self.slots.get((EAST, 2)))
        self.tick()
        self.assertIsNone(self.slots[POS, 1])
        self.assertEqual(self.slots[EAST, 2], stack("minecraft:glass_bottle", 4))
        self.assertIsNone(self.slots.get((EAST, 0)))

    def test_interrupted_slot_write_locks_ports_hand_and_harvest_until_recovery(self):
        data = self.place(TANK, input=XP, input_mb=1234)
        self.slots[POS, 2] = stack(BUCKET, 2)
        self.tank.items.SpawnItemToContainer = lambda s, i, p, d: i != 3 and self.write(s, i, p, d)
        self.tick(5)
        self.assertIn("delivery", data[TANK])
        self.assertEqual(data[TANK]["input_mb"], 1234)
        self.assertIsNone(self.tank.item_port(0, POS, "west"))
        self.assertEqual(self.port().fill(self.fluid(XP, 1)), 0)
        self.assertEqual(self.port().drain(1).amount, 0)
        hand = {0: stack(BUCKET)}
        self.use_bucket(self.tank, hand)
        self.assertEqual(hand[0], stack(BUCKET))
        event = dict(fullName=TANK, dimensionId=0, x=8, y=64, z=8, playerId="p")
        self.events["ServerPlayerTryDestroyBlockEvent"](event)
        self.assertTrue(event["cancel"])
        restored = BlockEntityData(json.loads(json.dumps(data)))
        self.world.block_entities[0, POS] = restored
        self.tank.items.SpawnItemToContainer = self.write
        self.tick(10)
        self.assertNotIn("delivery", restored[TANK])
        self.assertEqual(restored[TANK]["input_mb"], 234)
        self.assertEqual(self.slots[POS, 2], stack(BUCKET))
        self.assertEqual(self.slots[POS, 3], stack(BUCKETS[XP]))

    def test_rejected_commit_replays_output_only_once(self):
        class RejectFinal(BlockEntityData):
            def __setitem__(self, key, value):
                if key == TANK and "delivery" not in value and self[key].get("delivery"):
                    return
                super().__setitem__(key, value)

        self.place(TANK)
        data = RejectFinal({TANK: {}})
        self.world.block_entities[0, POS] = data
        self.slots[POS, 0] = stack(BUCKETS[XP])
        self.tick(10)
        self.assertIn("delivery", data[TANK])
        self.assertEqual(self.slots[POS, 1], stack(BUCKET))
        restored = BlockEntityData(deepcopy(data))
        self.world.block_entities[0, POS] = restored
        self.tick(10)
        self.assertEqual(restored[TANK]["input_mb"], 1000)
        self.assertNotIn("delivery", restored[TANK])
        self.assertIsNone(self.slots[POS, 0])
        self.assertEqual(self.slots[POS, 1], stack(BUCKET))

    def test_rejected_hand_and_port_writes_leave_balance(self):
        self.place(TANK)
        self.world.block_entities[0, POS] = Refuse({TANK: dict(input=WATER, input_mb=1000)})
        hand = {0: stack(BUCKET)}
        self.use_bucket(self.tank, hand)
        self.assertEqual(hand[0], stack(BUCKET))
        self.assertEqual(self.port().fill(self.fluid(WATER, 1)), 0)
        self.assertEqual(self.port().drain(300).amount, 0)
        self.assertEqual(self.port().get_fluid_in_tank(0).amount, 1000)

    def test_two_players_take_the_last_bucket_with_both_menus_open(self):
        data = self.place(TANK, input=XP, input_mb=1000)
        hands = {"first": stack(BUCKET), "second": stack(BUCKET)}
        self.api.CreateItem = lambda p: SimpleNamespace(
            GetSelectSlotId=lambda: 0, GetPlayerItem=lambda *_: deepcopy(hands[p]),
            SetPlayerAllItems=lambda items: hands.update({p: deepcopy(items[0, 0])}))
        menus = self.server.machine_menus
        for player in hands:
            menus.open(self.tank, player, 0, POS)
            menus.on_action(dict(__id__=player, session=menus.sessions[player].serial, option="ready"))
        self.tick(5)
        def use(player):
            event = dict(blockName=TANK, itemDict=stack(BUCKET), playerId=player, dimensionId=0, x=8, y=64, z=8)
            self.events["ServerBlockUseEvent"](event)
            self.assertTrue(event["cancel"])
        self.world.player_feet = (200, 64, 8)
        use("second")
        self.world.player_feet = POS
        self.assertEqual(data[TANK]["input_mb"], 1000)
        use("first")
        use("second")
        use("first")  # delayed duplicate for a slot which is now a filled bucket
        self.assertEqual(hands, {"first": stack(BUCKETS[XP]), "second": stack(BUCKET)})
        self.assertEqual(data[TANK]["input_mb"], 0)
        self.tick(5)
        for player in hands:
            self.assertEqual([m["input_mb"] for p, _, m in self.server.messages if p == player and "input_mb" in m],
                             [1000, 0])

    def test_pending_item_return_survives_reload_and_blocks_mining_until_recovered(self):
        data = self.place(TANK, input=XP, input_mb=1000, redstone="never_active")
        self.server.CreateEngineItemEntity.return_value = "-1"
        self.tank.return_at(self.tank.inventory(0, POS), 1, stack(BUCKET))
        self.world.block_entities[0, POS] = BlockEntityData(json.loads(json.dumps(data)))
        event = dict(fullName=TANK, dimensionId=0, x=8, y=64, z=8, playerId="p")
        attempt = dict(event)
        self.events["ServerPlayerTryDestroyBlockEvent"](attempt)
        self.assertTrue(attempt.get("cancel"))
        levels = {"enderio:light": 0}
        self.world.GetBlockStates = lambda p, d: dict(levels)
        self.world.SetBlockStates = lambda pos, states, dim: levels.update(states)
        self.tick(20)
        self.assertEqual(self.slots[POS, 1], stack(BUCKET))
        self.assertEqual(levels["enderio:light"], 0)
        self.slots[POS, 1] = None
        self.tick(20)
        self.assertIsNone(self.slots[POS, 1])
        self.assertEqual(levels["enderio:light"], 10)
        self.events["ServerPlayerTryDestroyBlockEvent"](event)
        self.assertFalse(event.get("cancel"))
        self.assertFalse(event["spawnResources"])

    def packed(self, tier, fluid, amount, components=None):
        placement = self.server.power_placement.before_place.__func__.__globals__
        state = dict(input=fluid, input_mb=amount)
        if components:
            state["components_json"] = placement["encode_record"](components)
        meta = dict(customTips="%name%\n说明", customName="移动罐", userData={"pack:x": {"__value__": 3}})
        return placement["repack"](tier, {tier: state, placement["ORIGINAL"]: placement["encode_record"](meta)})

    def contents(self, item):
        placement = self.server.power_placement.before_place.__func__.__globals__
        return placement["unpack"](self.server, item["newItemName"], item)[0]

    def test_partial_hand_transfer_both_tiers_and_failure_rollback(self):
        for target, portable in ((TANK, PRESSURIZED), (PRESSURIZED, TANK)):
            machine = self.server.tanks[target]
            capacity = CAPACITIES[target]
            data = self.place(target, input=WATER, input_mb=capacity - 300)
            hand = {0: self.packed(portable, WATER, 2000)}
            self.use_bucket(machine, hand)
            self.assertEqual(data[target]["input_mb"], capacity)
            self.assertEqual(self.contents(hand[0]), dict(input=WATER, input_mb=1700))
            self.assertEqual(hand[0]["customTips"].count(" / "), 1)
            self.assertEqual(hand[0]["customName"], "移动罐")
            self.assertEqual(hand[0]["userData"]["pack:x"], {"__value__": 3})
            rest = deepcopy(hand)
            self.use_bucket(machine, hand)
            self.assertEqual(hand, rest)
            self.world.block_entities[0, POS] = Refuse({target: {}})
            self.use_bucket(machine, hand)
            self.assertEqual(hand, rest)
            self.place(target)
            self.use_bucket(machine, hand)
            self.assertEqual(self.contents(hand[0]), {})
            self.assertEqual(hand[0]["customTips"], "%name%\n说明")
            self.use_bucket(machine, hand)
            self.assertEqual(self.contents(hand[0]), dict(input=WATER, input_mb=1700))
            self.assertEqual(self.port().get_fluid_in_tank(0).amount, 0)

    def test_partial_slot_transfer_keeps_components_and_tops_up_only_the_same_fluid(self):
        tags = {"pack:flavor": ["tea", 8]}
        fluid = "pack:drink"
        data = self.place(TANK)
        port = self.tank.item_port(0, POS, "west")
        self.assertEqual(port.insert(0, stack(PRESSURIZED)), stack(PRESSURIZED))
        self.assertIsNone(port.insert(0, self.packed(PRESSURIZED, fluid, 18000, tags)))
        self.tick(5)
        remaining = port.extract(1, 1)
        self.assertEqual(self.contents(remaining)["input_mb"], 2000)
        self.assertEqual(data[TANK]["input_mb"], 16000)
        self.assertEqual(self.port().get_fluid_in_tank(0).components, tags)
        self.slots[POS, 2] = self.packed(TANK, fluid, 14500, {"pack:flavor": ["tea", 9]})
        self.tick(5)
        self.assertIsNone(port.extract(3, 1))
        self.assertEqual(data[TANK]["input_mb"], 16000)
        self.slots[POS, 2] = self.packed(TANK, fluid, 14500, tags)
        self.tick(5)
        full = self.contents(port.extract(3, 1))
        self.assertEqual(full["input_mb"], 16000)
        self.assertEqual(json.loads(full["components_json"]), tags)
        self.assertEqual(data[TANK]["input_mb"], 14500)
        self.assertIsNone(port.insert(2, remaining))
        self.tick(5)
        self.assertEqual(self.contents(port.extract(3, 1))["input_mb"], 16500)
        self.assertEqual(data[TANK]["input_mb"], 0)
        self.assertNotIn("components_json", data[TANK])

    def test_automation_and_menu_reject_incompatible_containers_and_non_tools_before_insertion(self):
        data = self.place(TANK, input=WATER, input_mb=1500)
        inventory = self.tank.inventory(0, POS)
        port = self.tank.item_port(0, POS, "west")
        tool = dict(stack("minecraft:iron_pickaxe"), enchantData=[(26, 1)], durability=100)
        book = dict(stack("minecraft:enchanted_book"), enchantData=[(26, 1)])
        self.tank.items.GetItemBasicInfo = lambda name, *_: {"maxDurability": 250 if name == tool["newItemName"] else 0}

        def check(slot, item, accept):
            self.assertEqual(self.tank.can_insert(data, inventory, slot, item), accept)
            self.assertEqual(port.insert(slot, item, True), None if accept else item)
            if not accept:
                self.assertEqual(port.insert(slot, item), item)
            self.assertIsNone(port.get_stack(slot))

        wrong = self.packed(TANK, LAVA, 500)
        broken = dict(wrong, newItemName=PRESSURIZED)
        check(0, broken, False)
        check(2, broken, False)
        check(2, wrong, False)
        check(2, self.packed(TANK, WATER, 16000), False)
        check(2, self.packed(TANK, WATER, 500), True)
        check(2, self.packed(TANK, WATER, 500, {"pack:x": 1}), False)
        check(2, tool, False)
        data[TANK]["input"] = XP
        check(2, tool, True)
        check(2, book, False)
        data[TANK].update(input="pack:tea", input_mb=500)
        check(2, stack(BUCKET), False)
        check(2, stack(TANK), True)
        data[TANK].clear()
        check(2, stack(BUCKET), True)
        check(2, tool, False)

    def test_portable_tanks_with_vat_engine_and_sneak_placement(self):
        data = self.place(VAT, input=WATER, input_mb=7500, output=FOOD, output_mb=250)
        hand = {0: stack(PRESSURIZED)}
        self.use_bucket(self.vat, hand)
        self.assertEqual(self.contents(hand[0]), dict(input=FOOD, input_mb=250))
        self.assertEqual(data[VAT]["input_mb"], 7500)
        self.assertEqual(data[VAT]["output_mb"], 0)
        data = self.place(SOUL, soul="minecraft:zombie")
        self.use_bucket(self.engine, hand)
        self.assertEqual(data[SOUL]["input_mb"], 250)
        self.assertEqual(hand[0], stack(PRESSURIZED))
        for item in (self.packed(TANK, LAVA, 1000), self.packed(TANK, FOOD, 500, {"pack:t": 1})):
            hand = {0: item}
            self.use_bucket(self.engine, hand)
            self.assertEqual(hand[0], item)
            self.assertEqual(data[SOUL]["input_mb"], 250)
        self.world.player_sneaking = True
        event = dict(blockName=SOUL, playerId="p", entityId="p", dimensionId=0, x=8, y=64, z=8,
                     itemDict=stack(TANK), face=1)
        self.events["ServerBlockUseEvent"](event)
        self.events["ServerItemUseOnEvent"](event)
        self.assertFalse(event.get("ret") or event.get("cancel"))
        self.world.player_sneaking = False
        self.events["ServerItemUseOnEvent"](event)
        self.assertTrue(event["ret"])

    def test_harvest_place_preserves_exact_component_and_single_tooltip(self):
        hand = dict(stack(TANK), customName="保留名称", customTips="%name%\n自定义")
        self.api.CreateItem = lambda _: SimpleNamespace(GetSelectSlotId=lambda: 0, GetPlayerItem=lambda *args: hand)
        event = dict(fullName=TANK, dimensionId=0, x=8, y=64, z=8, playerId="p", entityId="p", face=1)
        self.events["ServerEntityTryPlaceBlockEvent"](dict(event))
        self.place(TANK)
        tagged = self.fluid("demo:tea", 1234, {"demo:add": [1, "milk"]})
        self.assertEqual(self.port().fill(tagged), 1234)
        for _ in range(2):
            harvest = dict(event)
            self.events["ServerPlayerTryDestroyBlockEvent"](harvest)
            self.assertFalse(harvest["spawnResources"])
            self.server.CreateEngineItemEntity.reset_mock()
            self.events["DestroyBlockEvent"](harvest)
            self.events["DestroyBlockEvent"](harvest)
            self.server.CreateEngineItemEntity.assert_called_once()
            hand = self.server.CreateEngineItemEntity.call_args[0][0]
            self.assertEqual(hand["customTips"].count("1234 / 16000 mB"), 1)
            self.assertIn("自定义", hand["customTips"])
            self.assertEqual(hand["customName"], "保留名称")
            wrong = dict(event, fullName=PRESSURIZED)
            hand["newItemName"] = PRESSURIZED
            self.events["ServerEntityTryPlaceBlockEvent"](wrong)
            self.assertTrue(wrong["cancel"])
            hand["newItemName"] = TANK
            self.events["ServerEntityTryPlaceBlockEvent"](dict(event))
            self.place(TANK)
            contents = self.port().get_fluid_in_tank(0)
            self.assertEqual(contents.amount, 1234)
            self.assertTrue(contents.same_fluid_and_components(tagged))

    def test_light_follows_contents_without_rebuilding_an_occupied_container(self):
        levels = {"enderio:light": 0, "minecraft:cardinal_direction": "east"}
        self.world.GetBlockStates = lambda p, d: dict(levels)
        changes = []
        def rebuild(pos, states, dim):
            self.assertEqual(states["minecraft:cardinal_direction"], "east")
            changes.append(states["enderio:light"])
            levels.update(states)
            self.world.block_entities[dim, pos] = BlockEntityData()
            return True
        self.world.SetBlockStates = rebuild
        self.place(TANK)
        port = self.port()
        self.slots[POS, 1] = stack("minecraft:glass_bottle")
        port.fill(self.fluid(XP, 333))
        self.tick(20)
        self.assertEqual(changes, [])
        self.slots[POS, 1] = None
        self.tick(20)
        self.assertEqual(changes, [10])
        self.assertEqual(port.get_fluid_in_tank(0).amount, 333)
        port.fill(self.fluid(XP, 50))
        self.tick(20)
        self.assertEqual(changes, [10])
        self.assertEqual(port.drain(1000).amount, 383)
        self.tick(5)
        self.assertEqual(changes, [10, 0])
        for fluid, light in (("enderio:fluid_dew_of_the_void_still", 3), ("enderio:fluid_fire_water_still", 5),
                             ("enderio:fluid_liquid_sunshine_still", 15), (LAVA, 15)):
            self.assertEqual(port.fill(self.fluid(fluid, 1)), 1)
            self.tick(5)
            self.assertEqual(levels["enderio:light"], light)
            self.assertEqual(port.drain(1).amount, 1)

    def test_appearance_updates_only_on_change_and_on_request(self):
        self.place(PRESSURIZED, input=XP, input_mb=16000)
        models = self.server.machine_models
        models.players = lambda: ["p", "q"]
        self.server.messages.clear()
        self.tick(15)
        def visuals():
            return [(p, msg["liquid"]) for p, _, msg in self.server.messages if "liquid" in msg]
        self.assertEqual(visuals(), [(p, [INDICES[XP], 0.5]) for p in ("p", "q")])
        models.on_request(dict(__id__="join", dimension=0, position=POS))
        self.assertEqual(visuals()[-1], ("join", [INDICES[XP], 0.5]))
        self.port().drain(16000)
        self.tick(5)
        self.assertEqual(len(visuals()), 5)
        self.assertEqual(visuals()[-1][1][1], 0)
        self.events["ChunkAcquireDiscardedServerEvent"](dict(dimension=0, chunkPosX=0, chunkPosZ=0))
        self.assertFalse(self.server.tanks[PRESSURIZED].appearance)

    def test_missing_block_states_on_initial_load_retry_without_broadcasting_the_same_liquid(self):
        self.place(TANK, input=XP, input_mb=555)
        self.server.machine_models.players = lambda: ["p"]
        levels = {}
        self.world.GetBlockStates = lambda p, d: dict(levels)
        self.world.SetBlockStates = Mock(side_effect=lambda p, state, d: levels.update(state))
        self.tick(5)
        self.world.SetBlockStates.assert_not_called()
        levels["enderio:light"] = 0
        self.tick(35)
        self.world.SetBlockStates.assert_called_once()
        self.assertEqual(levels["enderio:light"], 10)
        self.assertEqual(len([m for p, _, m in self.server.messages if "liquid" in m]), 1)

    def test_menu_opened_after_vat_drains_restores_actual_texture_on_next_batch(self):
        node, client, api = make_client_screen(0)
        client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        with client_modules(api):
            views = importlib.import_module("EnderIOScripts.power.client")
            view = views.VatView(client, "")
            panel = view.create_panel(node, "", view.request)
            state = dict(redstone="always_active", energy=0, faces={}, input=WATER, input_mb=0,
                         output=FOOD, output_mb=0)
            empty = dict(self.vat.snapshot(state, 0, "empty", "north"), position=POS)
            panel.draw(empty)
            filled = dict(empty, input_mb=1000, output_mb=250)
            panel.draw(filled)
            panel.draw(dict(filled, progress=0.25))
            for key, fluid in (("input", WATER), ("output", FOOD)):
                image = panel.get("/" + key).asImage()
                image.SetSprite.assert_called_once_with(TEXTURES[fluid])
                self.assertEqual(image.SetSpriteClipRatio.call_count, 2)
                image.SetSpriteClipRatio.assert_called_with(1 - filled[key + "_mb"] / 8000)

    def test_large_component_survives_chunked_storage_and_rejects_missing_part(self):
        data = self.place(TANK)
        original = self.fluid("demo:tea", 1234, {"demo:line": "茶" * 12000})
        self.assertEqual(self.port().fill(original), 1234)
        self.assertIsInstance(data[TANK]["components_json"], dict)
        event = dict(fullName=TANK, dimensionId=0, x=8, y=64, z=8, playerId="p", entityId="p", face=1)
        self.events["ServerPlayerTryDestroyBlockEvent"](dict(event))
        self.events["DestroyBlockEvent"](dict(event))
        hand = self.server.CreateEngineItemEntity.call_args[0][0]
        tags = hand["userData"]
        self.assertTrue(all(len(t["__value__"]) <= 32000 for t in tags.values()))
        self.api.CreateItem = lambda _: SimpleNamespace(GetSelectSlotId=lambda: 0, GetPlayerItem=lambda *args: hand)
        damaged = dict(event)
        part = tags.pop("enderio:power_contents.0")
        self.events["ServerEntityTryPlaceBlockEvent"](damaged)
        self.assertTrue(damaged["cancel"])
        tags["enderio:power_contents.0"] = part
        self.events["ServerEntityTryPlaceBlockEvent"](dict(event))
        self.place(TANK)
        stored = self.port().get_fluid_in_tank(0)
        self.assertEqual(stored.amount, 1234)
        self.assertTrue(stored.same_fluid_and_components(original))

    def test_both_panels_draw_desktop_and_touch(self):
        for platform in (0, 1):
            node, client, api = make_client_screen(platform)
            client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
            with client_modules(api):
                views = importlib.import_module("EnderIOScripts.fluids.client")
                for machine in self.server.tanks.values():
                    view = views.TankView(client, "")
                    panel = view.create_panel(node, "", view.request)
                    snap = machine.snapshot(dict(redstone="always_active", faces={}, input=XP, input_mb=750),
                                            True, "north")
                    panel.draw(dict(snap, position=POS))
                    panel.animate(snap, 10)
                    self.assertEqual(view.screen, machine.screen)
                    self.assertIn("750", panel.tip_content("input")[0])
                    self.assertIn("经验汁", panel.tip_content("input")[0])
                    self.assertIn(str(machine.tank_capacity), panel.tip_content("input")[0])
                    self.assertEqual(panel.preview_entity, machine.block + "_io_preview")
                    preview = panel.preview_appearance(snap)
                    self.assertEqual(preview["entity_identifier"], panel.preview_entity)
                    self.assertEqual(preview["molang_dict"]["variable.eio_fluid"], INDICES[XP])
                    self.assertEqual(preview["molang_dict"]["variable.eio_fill"], 750 / machine.tank_capacity)
                    unknown = panel.preview_appearance(dict(snap, input="test:fluid", input_mb=0))
                    self.assertEqual(unknown["molang_dict"]["variable.eio_fluid"], len(TYPES))
                    self.assertEqual(unknown["molang_dict"]["variable.eio_fill"], 0)
                    self.assertTrue(view.accepts(0, stack(BUCKETS[XP]), False))
                    self.assertTrue(view.accepts(2, stack(BUCKET), False))
                    self.assertFalse(view.accepts(3, stack(BUCKET), False))
                    image = panel.get("/input").asImage()
                    for fraction in (0, 0.5, 1, 0):
                        panel.draw(dict(snap, position=POS, input_mb=int(machine.tank_capacity * fraction)))
                        image.SetSpriteClipRatio.assert_called_with(1.0 - fraction)


def read(path):
    return json.loads(path.read_bytes())


class TankAssetsTests(unittest.TestCase):
    def test_liquid_gauges_tile_the_full_height_without_centering_one_square(self):
        ui = RESOURCES / "ui"
        gauge = read(ui / "enderio_common.json")["liquid_gauge@enderio_common.icon"]
        self.assertTrue(gauge["fill"])
        self.assertFalse(gauge["keep_ratio"])
        self.assertEqual((gauge["uv_size"], gauge["tiled"], gauge["clip_direction"]), ([16, 16], "y", "down"))
        for name, keys in (("tank", ["input"]), ("soul_engine", ["input"]),
                           ("vat", ["input", "output", "progress"])):
            layout = read(ui / ("enderio_" + name + ".json"))["layout"]["controls"]
            panel = next(c["panel"] for c in layout if "panel" in c)
            entries = {k: v for c in panel["controls"] for k, v in c.items()}
            for key in keys:
                item = dict(gauge, **entries[key + "@enderio_common.liquid_gauge"])
                self.assertEqual(item["size"][1], 28 if key == "progress" else 47)

    def test_liquid_pairs_buckets_frames_and_icons(self):
        terrain = read(RESOURCES / "textures/terrain_texture.json")["texture_data"]
        items = read(RESOURCES / "textures/item_texture.json")["texture_data"]
        blocks = read(RESOURCES / "blocks.json")
        animations = read(RESOURCES / "textures/flipbook_textures.json")
        frames = {row["atlas_tile"]: row for row in animations}
        self.assertEqual(len(frames), len(animations))
        colors = set()
        lang = (RESOURCES / "texts/zh_CN.lang").read_text(encoding="utf-8").splitlines()
        for source, bucket in BUCKETS.items():
            if source.startswith("minecraft:"):
                continue
            flowing = source.replace(":", ":flowing_")
            tint = None
            for name, base in ((source, "liquid"), (flowing, "flowing_liquid")):
                path = name.split(":")[1] + ".json"
                block = read(BEHAVIOR / "netease_blocks" / path)["minecraft:block"]
                self.assertEqual(block["description"]["identifier"], name)
                self.assertEqual(block["description"]["base_block"], base)
                random_tick = {"enable": True, "tick_to_script": True} if bucket == "enderio:fire_water_bucket" else None
                self.assertEqual(block["components"].get("netease:random_tick"), random_tick)
                liquid = block["components"]["netease:liquid"]
                self.assertEqual(liquid["bucket_name"], bucket)
                self.assertNotIn("spread_range", liquid)
                self.assertNotIn("spread_delay", liquid)
                self.assertEqual(liquid.get("spread_fire", False), bucket == "enderio:fire_water_bucket")
                if base == "liquid":
                    tint = liquid["liquid_color"]
                    colors.add(tuple(tint))
                else:
                    self.assertEqual(liquid["liquid_color"], tint)
                    self.assertEqual((terrain[name]["quad"], frames[name]["replicate"]), (1, 2))
                self.assertEqual(blocks[name]["blockshape"], "water")
                self.assertEqual(blocks[name]["textures"], dict(up=source, down=source, side=flowing))
                self.assertAlmostEqual(block["components"].get("minecraft:block_light_emission", 0) * 15,
                                       TYPES[INDICES[source]][2])
                sprite = terrain[name]["textures"]
                self.assertEqual(sprite, frames[name]["flipbook_texture"])
                self.assertNotEqual(sprite, TEXTURES[source])
                png = (RESOURCES / (sprite + ".png")).read_bytes()
                width = 32 if name == flowing else 16
                self.assertEqual(int.from_bytes(png[16:20], "big"), width)
                self.assertEqual(int.from_bytes(png[20:24], "big"), width * 32)
            self.assertTrue((RESOURCES / (TEXTURES[source] + ".png")).is_file())
            path = bucket.split(":")[1] + ".json"
            behavior = read(ITEM_FILES[bucket.split(":")[1]])["minecraft:item"]
            item = read(RESOURCES / "netease_items_res" / path)["minecraft:item"]
            self.assertEqual(behavior["description"]["identifier"], bucket)
            self.assertEqual(item["description"]["identifier"], bucket)
            self.assertEqual(behavior["components"]["netease:bucket"]["fill_liquid"], flowing)
            self.assertEqual(behavior["components"]["minecraft:max_stack_size"], 1)
            self.assertIn("item.%s.name=%s桶" % (bucket, NAMES[source]), lang)
            sprite = items[item["components"]["minecraft:icon"]]["textures"]
            self.assertTrue((RESOURCES / (sprite + ".png")).is_file(), sprite)
        self.assertEqual(len(colors), 11)
        self.assertIn((255, 255, 255, 177), colors)

    def test_tank_models_texture_indices_and_native_slots(self):
        blocks = read(RESOURCES / "blocks.json")
        entity = read(RESOURCES / "entity/fluid_tank_model.entity.json")["minecraft:client_entity"]["description"]
        actor = read(BEHAVIOR / "entities/fluid_tank_model.json")["minecraft:entity"]["description"]
        self.assertEqual(actor["identifier"], entity["identifier"])
        self.assertFalse(actor["is_summonable"])
        rc = read(RESOURCES / "render_controllers/tank_liquid.json")["render_controllers"]
        self.assertEqual(entity["materials"]["liquid"], "entity_alphablend")
        self.assertEqual(rc["controller.render.enderio.tank_liquid"]["materials"], [{"*": "Material.liquid"}])
        textures = rc["controller.render.enderio.tank_liquid"]["arrays"]["textures"]["Array.liquids"]
        keys = [name.split(".")[1] for name in textures]
        for name, index in INDICES.items():
            self.assertEqual(entity["textures"][keys[index]], TEXTURES[name])
        self.assertEqual(keys[len(INDICES)], "tank_unknown")
        geo = read(RESOURCES / "models/entity/tank_liquid.geo.json")["minecraft:geometry"][0]
        liquid = next(b for b in geo["bones"] if b["name"] == "liquid")
        animation = read(RESOURCES / "animations/machine_io.animation.json")["animations"]["animation.enderio.io_view"]
        offset = animation["bones"][liquid["parent"]]["position"]
        cube, = liquid["cubes"]
        self.assertEqual([a + b for a, b in zip(cube["origin"], offset)], [-7, 1, -7])
        self.assertEqual([a + b for a, b in zip(liquid["pivot"], offset)], [0, 1, 0])
        self.assertEqual(cube["size"], [14, 14, 14])
        for name in CAPACITIES:
            key = name.split(":")[1]
            preview = read(RESOURCES / "entity" / (key + "_io_preview.entity.json"))["minecraft:client_entity"]["description"]
            self.assertEqual(preview["geometry"]["liquid"], geo["description"]["identifier"])
            self.assertEqual(preview["scripts"]["animate"], ["view", "level"])
            self.assertEqual(preview["textures"], dict(entity["textures"], default="textures/blocks/" + key))
            self.assertEqual(preview["render_controllers"][0], entity["render_controllers"][-1])
            self.assertEqual(preview["render_controllers"][1], "controller.render.enderio.io_body")
            block = read(BLOCK_FILES[key])["minecraft:block"]
            components = block["components"]
            self.assertEqual(block["description"]["states"]["enderio:light"], [0, 3, 5, 10, 15])
            self.assertEqual(components["minecraft:light_emission"], 0)
            for level in [3, 5, 10, 15]:
                self.assertIn({"condition": "query.block_state('enderio:light') == %d" % level,
                               "components": {"minecraft:light_emission": level}}, block["permutations"])
            self.assertEqual(components["minecraft:max_stack_size"]["value"], 1)
            self.assertFalse(components["netease:block_entity"]["movable"])
            container = components["netease:block_container"]
            self.assertEqual((container["container_size"], container["screen_name"]), (4, SCREEN))
            self.assertEqual(blocks[name]["client_entity"]["identifier"], entity["identifier"])
            preview = read(RESOURCES / "entity" / (key + "_io_preview.entity.json"))["minecraft:client_entity"]
            native = read(BEHAVIOR / "entities" / (key + "_io_preview.json"))["minecraft:entity"]
            self.assertEqual(preview["description"]["identifier"], native["description"]["identifier"])
            self.assertEqual(preview["description"]["identifier"], name + "_io_preview")
        self.assertIn("ui/enderio_tank.json", read(RESOURCES / "ui/_ui_defs.json")["ui_defs"])
        ui = read(RESOURCES / "ui/enderio_tank.json")
        panel = next(c["panel"] for c in ui["layout"]["controls"] if "panel" in c)
        slots = [s["$slot"] for c in panel["controls"] for s in c.values() if "$slot" in s]
        self.assertEqual(slots, [0, 1, 2, 3])
        self.assertEqual(panel["size"], [176, 166])

    def test_block_geometry_does_not_parse_netease_connection_queries(self):
        # MC Studio 3.10 rejects the whole block when bone_visibility uses this query.
        for path in (BEHAVIOR / "netease_blocks").glob("*.json"):
            block = read(path)["minecraft:block"]
            for row in [block] + block.get("permutations", []):
                for key, value in row.get("components", {}).items():
                    if key != "netease:aabb":
                        self.assertNotIn("query.is_connect", json.dumps(value), (path.name, key))

    def test_bars_visual_and_collision_conditions_match(self):
        block = read(BLOCK_FILES["dark_steel_bars"])["minecraft:block"]
        name = block["description"]["identifier"]
        comp = block["components"]
        self.assertIn(name, comp["netease:connection"]["blocks"])
        for key in ("minecraft:geometry", "minecraft:material_instances", "minecraft:item_visual"):
            self.assertNotIn(key, comp)
        entry = read(RESOURCES / "blocks.json")[name]
        model = read(RESOURCES / "models/netease_block/dark_steel_bars.json")["netease:block_geometry"]
        desc = model["description"]
        self.assertEqual(entry["netease_model"], desc["identifier"])
        self.assertEqual(desc["textures"], [entry["textures"]])
        self.assertEqual(desc["item_texture"], entry["textures"])
        terrain = read(RESOURCES / "textures/terrain_texture.json")["texture_data"]
        self.assertTrue((RESOURCES / (terrain[desc["item_texture"]]["textures"] + ".png")).is_file())
        bones = {b["name"]: b for b in model["bones"]}
        self.assertEqual(set(bones), {"post", "north", "south", "west", "east"})
        self.assertNotIn("enable", bones["post"])
        for i in range(2, 6):
            self.assertEqual(bones[FACES[i]]["enable"], "query.is_connect(%d)" % i)
        for kind in ("clip", "collision"):
            boxes = comp["netease:aabb"][kind]
            self.assertEqual(len(boxes), 5)
            enabled = {b.get("enable"): b for b in boxes}
            for bone in bones.values():
                box = enabled[bone.get("enable")]
                cube, = bone["cubes"]
                x, y, z = cube["origin"]
                dx, dy, dz = cube["size"]
                # Native block meshes measure X westwards from the corner.
                self.assertEqual([-x - dx, y, z], [v * 16 for v in box["min"]])
                self.assertEqual([-x, y + dy, z + dz], [v * 16 for v in box["max"]])

    def test_bar_recipe_and_both_consumers_use_the_registered_block(self):
        block = read(BLOCK_FILES["dark_steel_bars"])["minecraft:block"]
        name = block["description"]["identifier"]
        def craft(key):
            return read(BEHAVIOR / "netease_recipes" / (key + ".json"))["minecraft:recipe_shaped"]
        self.assertEqual(craft("dark_steel_bars")["result"], {"item": name, "count": 16})
        for key in ("pressurized_fluid_tank", "reinforced_obsidian_block"):
            recipe = craft(key)
            self.assertIn({"item": name}, recipe["key"].values())
            self.assertEqual(recipe["result"]["item"], "enderio:" + key)
