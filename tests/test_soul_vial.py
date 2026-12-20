from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch
import importlib
import json
import sys
import unittest

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, RESOURCES, ROOT, creative_panel
from server_fixture import Engine

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.tools.soul_vial import CAPTURE_EVENT, CAPTURED, VIAL, RELEASE_EVENT, RESULT_EVENT, TEMPLATE_AUX
    from EnderIOScripts.block_faces import OFFSETS
    from EnderIOScripts.api.soul.soul_bound_utils import NBT_KEY, SOUL_KEY
    from EnderIOScripts.tools.soul_vial.inventory import FILLED_LAYER
    from EnderIOScripts.soul_binder.recipes import SoulBindingRecipes


def item(name, count=1):
    return dict(newItemName=name, newAuxValue=0, count=count)


PIG, VILLAGER, COW = 43, 68, 16


def bottle(aux=0, count=1):
    return dict(newItemName=VIAL, newAuxValue=aux, count=count)


class SoulVialTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.addCleanup(self.server.Destroy)
        self.api = api = self.server.factory
        enum = SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0), AttrType=SimpleNamespace(HEALTH=0),
                               EntityType=SimpleNamespace(Mob=256), RayFilterType=SimpleNamespace(BothEntitiesAndBlock=3,OnlyBlocks=2))
        api.GetMinecraftEnum = lambda: enum
        self.target = "mob"
        self.native = "minecraft:villager_v2"
        self.nbt = {"identifier": {"__type__": 8, "__value__": self.native}, "UniqueID": 825, "OwnerNew": 831,
                    "CustomName": "北门的图书管理员", "Offers": {"Recipes": ["A" * 40000]}, "Health": 12,
                    "Armor": [{"Name": "minecraft:iron_boots"}], "Variant": 2, "Pos": [4, 1, 4]}
        self.slots = {3: bottle()}
        self.sequence = 0
        self.support = "minecraft:stone"
        self.drops = {}
        self.args = {"__id__": "player", "target": self.target, "point": [3, 65, 0], "slot": 3}
        self.attrs = Mock()
        self.attrs.GetAttrValue.return_value = 12
        self.attrs.GetAttrMaxValue.return_value = 20
        self.attrs.GetTypeFamily.return_value = ["villager", "mob"]
        self.engine.GetPos = lambda: (0, 65, 0)
        self.engine.GetPlayerGameType = lambda player: 0
        self.engine.player_dimension = 1
        api.getEntitiesOrBlockFromRay = Mock(return_value=[{"entityId": "player"}, {"entityId": self.target}])
        api.CreateCollisionBox = lambda target: SimpleNamespace(GetSize=lambda: (0.6, 1.8))
        api.CreateAttr = lambda target: self.attrs
        api.CreateEngineType = lambda target: SimpleNamespace(GetEngineTypeStr=lambda: self.native,
                                                              GetEngineType=lambda: 256)
        self.links = {}
        api.CreateRide = Mock(side_effect=AssertionError("GetRiders called on an unlinked mob"))
        api.CreateEntityDefinitions = lambda target: SimpleNamespace(
            GetEntityNBTTags=lambda: deepcopy(self.nbt), GetLeashHolder=lambda: None,
            GetEntityLinksTag=lambda: self.links)
        api.CreateMsg = lambda player: SimpleNamespace(NotifyOneMessage=Mock())
        self.items = Mock()
        self.items.GetSelectSlotId.return_value = 3
        self.items.GetPlayerItem.side_effect = lambda area, slot, full: deepcopy(self.slots.get(slot))
        self.items.SetInvItemNum.side_effect = self.set_count
        self.items.SetPlayerAllItems.side_effect = self.write
        self.items.GetItemLayer.side_effect = lambda stack, layer: stack.get("userData", {}).get(
            "test_layer_" + str(layer), {}).get("__value__")
        self.items.SetItemLayer.side_effect = self.set_layer
        self.items.RemoveItemLayer.side_effect = lambda stack, layer: stack["userData"].pop(
            "test_layer_" + str(layer), None) is not None
        self.items.GetDroppedItem.side_effect = lambda actor, full: self.drops.get(actor)
        self.items.GetItemTags.side_effect = lambda name, aux: ["c:gems/emerald"] if name == "minecraft:emerald" else []
        api.CreateItem = lambda player: self.items
        self.server.DestroyEntity = Mock(side_effect=self.destroy)
        self.server.CreateEngineEntityByNBT = Mock(return_value="restored")
        self.server.CreateEngineEntityByTypeStr = Mock(return_value="template")
        self.server.CreateEngineItemEntity = Mock(side_effect=self.drop)

    @staticmethod
    def set_layer(stack, layer, texture):
        stack.setdefault("userData", {})["test_layer_" + str(layer)] = {"__type__": 8, "__value__": texture}
        return True

    def set_count(self, slot, count):
        if count:
            self.slots[slot]["count"] = count
        else:
            self.slots.pop(slot, None)
        return True

    def write(self, slots):
        for (_, slot), stack in slots.items():
            # 3.10 logged "unknown tag type:10" and returned the item without
            # the wrapped compound. A successful slot write is not proof of NBT.
            stored = deepcopy(stack)
            for name, field in stack.get("userData", {}).items():
                if isinstance(field, dict) and field.get("__type__") == 10:
                    del stored["userData"][name]
            self.slots[slot] = stored
        return {key: True for key in slots}

    def drop(self, stack, dim, pos):
        self.drops["drop"] = deepcopy(stack)
        return "drop"

    def destroy(self, actor):
        if actor == self.target:
            self.api.getEntitiesOrBlockFromRay.return_value = []
        self.drops.pop(actor, None)
        return True

    def capture(self):
        self.server.events[CAPTURE_EVENT](self.args)

    def release(self, aux, face=5, player="player"):
        self.sequence += 1
        click = [0.5 + n * 0.5 for n in OFFSETS[face]]
        self.send_release(dict(__id__=player, aux=aux, dimension=1, pos=[2,64,4], face=face,
                               click=click, sequence=self.sequence))

    def send_release(self, args, blocked=False):
        args.setdefault("slot", 3)
        hit = tuple(v + c for v, c in zip((2,64,4), args["click"]))
        origin = tuple(v + 2*n for v,n in zip(hit, OFFSETS[args["face"]]))
        hits = [{"type":"Block", "pos":(3,64,4) if blocked else (2,64,4), "hitPos":hit}]
        with patch.object(self.engine, "GetPos", return_value=origin), \
             patch.object(self.engine, "GetBlockNew", return_value={"name":self.support}), \
             patch.object(self.api, "getEntitiesOrBlockFromRay", return_value=hits):
            self.server.events[RELEASE_EVENT](args)

    @staticmethod
    def vector(*values):
        return {"__type__": 9, "__value__": [{"__type__": 5, "__value__": v} for v in values]}

    def assert_spawn_vectors(self, record, position, rotation):
        self.assertEqual(record["Pos"], self.vector(*position))
        self.assertEqual(record["Rotation"], self.vector(rotation[1], rotation[0]))
        self.assertTrue(all(isinstance(n, float) for n in position + rotation))
        self.assertNotIn("UniqueID", record)
        self.assertNotIn("LeasherID", record)

    def test_all_captured_species_use_one_native_restore_including_nonstandard_slimes(self):
        for kind in ("minecraft:slime", "minecraft:pig", "minecraft:villager_v2", "minecraft:horse",
                     "minecraft:magma_cube", "other:slime", "other:beast"):
            with self.subTest(kind=kind):
                self.server.soul_vials.update()
                self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId": self.target}]
                self.server.CreateEngineEntityByNBT.reset_mock()
                self.items.GetSelectSlotId.return_value = 3
                self.native = kind
                self.nbt = {
                    "identifier": {"__type__": 8, "__value__": kind},
                    "UniqueID": {"__type__": 4, "__value__": 345},
                    "Pos": self.vector(77., 61., -22.), "Rotation": self.vector(80., 34.),
                    "Motion": self.vector(0., -1.2, 0.4),
                    "Size": {"__type__": 1, "__value__": 8},
                    "Variant": {"__type__": 3, "__value__": 4},
                    "Attributes": {"__type__": 9, "__value__": [
                        {"__type__": 10, "__value__": {
                            "Name": {"__type__": 8, "__value__": "minecraft:health"},
                            "Current": {"__type__": 5, "__value__": 7.5}}}]},
                    "CustomName": {"__type__": 8, "__value__": "果冻"},
                    "ActiveEffects": [{"Id": 1, "Duration": 450}],
                    "Persistent": {"__type__": 1, "__value__": 1},
                    "addon:data": {"id": 891245673824234964, "labels": ["A", "B"]},
                }
                self.slots = {3: bottle(count=64)}
                self.capture()
                self.assertEqual(self.slots[3], bottle(count=63))
                self.slots[0] = json.loads(json.dumps(self.slots[0]))
                self.items.GetSelectSlotId.return_value = 0
                self.sequence += 1
                self.send_release(dict(__id__="player", aux=1, slot=0, dimension=1, pos=[2,64,4],
                                       face=5, click=[1,0.5,0.5], sequence=self.sequence))
                self.server.CreateEngineEntityByNBT.assert_called_once()
                data, pos, rot, dim = self.server.CreateEngineEntityByNBT.call_args.args
                self.assertEqual((pos, dim), ((3.5, 64., 4.5), 1))
                self.assert_spawn_vectors(data, pos, rot)
                self.assertEqual(data["Motion"], self.vector(0., 0., 0.))
                for key in ("identifier", "Variant", "Size", "Attributes", "CustomName", "ActiveEffects",
                            "Persistent", "addon:data"):
                    self.assertEqual(data[key], self.nbt[key])
                self.assertEqual(self.slots, {0: bottle(), 3: bottle(count=63)})
                self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_dispenser_repairs_pre_140_snapshot_without_rewriting_or_replacing_mob(self):
        from EnderIOScripts.api.soul import Soul
        from EnderIOScripts.tools.soul_vial.inventory import filled_stack
        old = {"identifier": {"__type__":8, "__value__":"minecraft:slime"},
               "Size": {"__type__":1, "__value__":4}, "Health":{"__type__":5, "__value__":7.5}}
        soul = Soul("minecraft:slime", "monster", "史莱姆", (json.dumps(old),))
        source = filled_stack(soul, 7.5, 16, None)
        self.pulse(*self.dispenser(source, face=1))
        self.assertEqual(self.slots, {3: bottle()})
        data, pos, rot, dim = self.server.CreateEngineEntityByNBT.call_args.args
        self.assertEqual((pos, dim), ((2.5,65.,4.5),1))
        self.assert_spawn_vectors(data, pos, rot)
        self.assertEqual(data["Health"], old["Health"])
        self.assertEqual(soul.entity_tag, old)
        self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_invalid_saved_geometry_never_reaches_native_creation_or_changes_inventory(self):
        from EnderIOScripts.api.soul import Soul
        from EnderIOScripts.tools.soul_vial.inventory import filled_stack
        for field, value in (("Pos", self.vector(2., 4.)), ("Rotation", self.vector(7.)),
                             ("Motion", {"__type__":9, "__value__":"broken"}),
                             ("Pos", self.vector(1., "NaN", 2.))):
            with self.subTest(field=field):
                self.server.soul_vials.update()
                old = {"identifier":"minecraft:cow", field:value}
                source = Soul("minecraft:cow", "creature", "牛", (json.dumps(old),))
                self.slots[3] = filled_stack(source, 8, 10, None)
                before = deepcopy(self.slots)
                self.release(CAPTURED)
                self.assertEqual(self.slots, before)
                self.items.SetPlayerAllItems.assert_not_called()
                self.server.CreateEngineEntityByNBT.assert_not_called()
                self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_malformed_source_is_rejected_before_removing_animal(self):
        self.nbt["Rotation"] = self.vector(1., None)
        self.capture()
        self.assertEqual(self.slots, {3: bottle()})
        self.server.DestroyEntity.assert_not_called()

    def test_untagged_list_and_tagged_float_list_keep_their_native_format(self):
        self.nbt["Pos"] = [{"__type__":5,"__value__":n} for n in (1., 2., 3.)]
        self.nbt["Rotation"] = [1., 2.]
        self.capture()
        self.release(CAPTURED)
        record, pos, rot, dim = self.server.CreateEngineEntityByNBT.call_args.args
        self.assertEqual(record["Pos"], self.vector(*pos)["__value__"])
        self.assertEqual(record["Rotation"], [rot[1], rot[0]])

    def test_capture_save_reload_release_preserves_native_data_and_uses_clicked_face(self):
        self.capture()
        vial = self.slots[3]
        self.assertEqual(vial["newItemName"], VIAL)
        self.assertEqual(vial["newAuxValue"], CAPTURED)
        self.assertEqual(self.items.GetItemLayer(vial, -1), FILLED_LAYER)
        self.assertEqual(vial["userData"]["ench"], [])
        self.assertIn(self.nbt["CustomName"], vial["customTips"])
        self.assertIn("12 / 20", vial["customTips"])
        data = vial["userData"]
        self.assertGreater(json.loads(data[SOUL_KEY]["__value__"])["parts"], 1)
        self.assertTrue(all(tag["__type__"] == 8 and isinstance(tag["__value__"], str)
                            and len(tag["__value__"].encode("utf8")) <= 16000
                            for key, tag in data.items() if key != "ench"))
        self.slots[3] = json.loads(json.dumps(vial))
        self.release(CAPTURED)
        nbt, position, rotation, dimension = self.server.CreateEngineEntityByNBT.call_args.args
        expected = dict(self.nbt, Pos=list(position), Rotation=[rotation[1], rotation[0]])
        del expected["UniqueID"]
        self.assertEqual(nbt, expected)
        self.assertEqual((position, rotation[0], dimension), ((3.5, 64, 4.5), 0, 1))
        self.assertEqual(self.slots, {3: bottle()})
        self.server.DestroyEntity.assert_called_once_with(self.target)

    def test_capture_copies_one_named_bottle_with_its_existing_components(self):
        original = dict(bottle(count=2), extraId="test-id", customTips="%name%\n原有说明".encode("utf8"),
                        enchantData=[(17, 1)], userData={"display": {"Name": "收藏瓶"}, "other:label": "A"})
        self.slots[3] = deepcopy(original)
        self.capture()
        self.assertEqual(self.slots[3], dict(original, count=1))
        filled = self.slots[0]
        self.assertEqual((filled["count"], filled["newAuxValue"]), (1, CAPTURED))
        for key in ("extraId", "enchantData"):
            self.assertEqual(filled[key], original[key])
        for key, value in original["userData"].items():
            self.assertEqual(filled["userData"][key], value)
        self.assertNotIn("ench", filled["userData"])
        self.assertTrue(filled["customTips"].startswith("%name%\n原有说明\n§7村民"))
        self.assertTrue(self.server.souls.is_filled_vial(filled))

    def test_full_backpack_drops_exactly_one_filled_vial_and_repeated_click_is_ignored(self):
        self.slots = {i:item("minecraft:stone", 64) for i in range(36)}
        self.slots[3] = bottle(0, 32)
        self.capture()
        # The engine may retain a discarded actor in its ray index until the end of the tick.
        self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId":self.target}]
        self.capture()
        self.assertEqual(self.slots[3], bottle(0, 31))
        self.assertEqual(self.server.souls.get_bound_soul(self.drops["drop"]).entity_tag["OwnerNew"], 831)
        self.server.DestroyEntity.assert_called_once_with(self.target)

    def test_stack_split_and_failed_destruction_restore_both_slots(self):
        self.slots[3] = bottle(0, 2)
        self.server.DestroyEntity.side_effect = lambda target: False
        self.capture()
        self.assertEqual(self.slots, {3:bottle(0, 2)})

    def test_rejected_metadata_write_leaves_animal_and_stack(self):
        self.items.SetPlayerAllItems.side_effect = lambda slots: None
        self.capture()
        self.assertEqual(self.slots, {3:bottle()})
        self.server.DestroyEntity.assert_not_called()

    def test_pig_capture_keeps_typed_entity_data_inside_a_string_on_stacked_bottles(self):
        self.native = "minecraft:pig"
        self.nbt = {"__type__": 10, "__value__": {
            "identifier": {"__type__": 8, "__value__": self.native},
            "CustomName": {"__type__": 8, "__value__": "小猪"}}}
        self.slots[3] = bottle(count=64)
        self.capture()
        self.assertEqual(self.slots[3], bottle(count=63))
        self.assertEqual(self.slots[0]["newAuxValue"], CAPTURED)
        self.assertEqual(self.server.souls.get_vial_soul(self.slots[0]).entity_tag, self.nbt)
        self.server.DestroyEntity.assert_called_once_with(self.target)
        self.slots[0], self.slots[3] = self.slots[3], self.slots[0]
        self.release(CAPTURED)
        data, pos, rot, dim = self.server.CreateEngineEntityByNBT.call_args.args
        self.assertEqual(data["__type__"], 10)
        self.assertEqual(data["__value__"], dict(self.nbt["__value__"], Pos=self.vector(*pos),
                                                  Rotation=self.vector(rot[1], rot[0])))
        self.assertEqual(self.slots[3], bottle())

    def test_partial_snapshot_write_rolls_back_without_removing_mob(self):
        def drop_middle(slots):
            result = self.write(slots)
            for _, slot in slots:
                self.slots[slot].get("userData", {}).pop(NBT_KEY + ".1", None)
            return result
        self.items.SetPlayerAllItems.side_effect = drop_middle
        for count in (1, 64):
            self.slots = {3: bottle(count=count)}
            self.capture()
            self.assertEqual(self.slots, {3: bottle(count=count)})
            self.server.DestroyEntity.assert_not_called()

    def test_invalid_or_stale_capture_requests(self):
        for change in ({"__id__":None}, {"target":"player"}, {"point":[130,65,0]}, {"point":[float("nan"),65,0]}):
            self.server.events[CAPTURE_EVENT](dict(self.args, **change))
        self.api.getEntitiesOrBlockFromRay.return_value = [{"hitPos": [1,65,0]}, {"entityId":self.target}]
        self.capture()
        self.engine.GetPlayerGameType = lambda player: 3
        self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId":self.target}]
        self.capture()
        self.assertEqual(self.slots, {3:bottle()})
        self.server.DestroyEntity.assert_not_called()

    def test_moving_mob_is_rechecked_at_current_body_height(self):
        self.engine.GetFootPos = lambda: (3, 64, 1)
        self.api.getEntitiesOrBlockFromRay.side_effect = [[], [{"entityId": self.target}]]
        self.capture()
        dim, origin, direction, reach, through, mode = self.api.getEntitiesOrBlockFromRay.call_args.args
        self.assertEqual((dim, origin, reach), (1, (0,65,0), 5))
        self.assertAlmostEqual(direction[1] / direction[0], -0.1 / 3)
        self.assertAlmostEqual(direction[2] / direction[0], 1.0 / 3)
        self.server.DestroyEntity.assert_called_once_with(self.target)

    def test_missing_pick_point_still_requires_an_unobstructed_server_ray(self):
        self.engine.GetFootPos = lambda: (3, 64, 1)
        del self.args["point"]
        self.api.getEntitiesOrBlockFromRay.return_value = [{"type":"Block"}, {"entityId":self.target}]
        self.capture()
        self.server.DestroyEntity.assert_not_called()
        self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId":self.target}]
        self.capture()
        self.assertEqual(self.slots[3]["newAuxValue"], CAPTURED)

    def test_blacklist_whitelist_riders_and_leashes(self):
        for self.native in ("minecraft:player","minecraft:ender_dragon","minecraft:wither","minecraft:warden"):
            self.nbt["identifier"] = self.native
            self.capture()
        self.server.soul_vials.rules["whitelist"] = ["minecraft:ender_dragon","minecraft:warden"]
        self.native = self.nbt["identifier"] = "minecraft:ender_dragon"
        self.capture()
        self.native = self.nbt["identifier"] = "minecraft:warden"
        self.nbt["LeasherID"] = 111
        self.capture()
        del self.nbt["LeasherID"]
        self.links = {"0": "passenger"}
        self.api.CreateRide = lambda target: SimpleNamespace(GetRiders=lambda:["passenger"])
        self.capture()
        self.server.DestroyEntity.assert_not_called()
        self.api.CreateRide = lambda target: SimpleNamespace(GetRiders=lambda:[])
        self.capture()
        self.server.DestroyEntity.assert_called_once_with(self.target)

    def test_failed_release_and_corrupt_snapshot_keep_the_bottle(self):
        self.capture()
        vial = deepcopy(self.slots[3])
        self.server.CreateEngineEntityByNBT.return_value = None
        self.release(CAPTURED)
        self.assertEqual(self.slots[3], vial)
        self.server.Update()
        del self.slots[3]["userData"][NBT_KEY + ".0"]
        self.release(CAPTURED)
        self.assertEqual(self.slots[3]["newAuxValue"], CAPTURED)
        self.server.CreateEngineEntityByNBT.assert_called_once()
        self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_stacked_villager_vial_uses_native_type_and_merges_returned_empty(self):
        self.slots = {3:bottle(VILLAGER, 4), 11:bottle(0, 20)}
        self.release(VILLAGER, 1)
        kind, pos, _, dim = self.server.CreateEngineEntityByTypeStr.call_args.args
        self.assertEqual((kind, pos, dim), ("minecraft:villager_v2", (2.5,65,4.5), 1))
        self.assertEqual(self.slots[11], bottle(0, 21))
        self.assertEqual(self.slots[3]["count"], 3)

    def test_empty_return_never_refills_another_template_or_individual(self):
        self.capture()
        individual = deepcopy(self.slots[3])
        self.slots = {0:bottle(PIG, 4), 1:bottle(COW, 5), 2:deepcopy(individual), 3:bottle(PIG, 8)}
        self.release(PIG)
        self.assertEqual(self.slots, {0:bottle(PIG, 4), 1:bottle(COW, 5), 2:individual,
                                      3:bottle(PIG, 7), 4:bottle()})

    def test_full_damaged_or_unknown_vials_never_capture_another_mob(self):
        for stack in (bottle(PIG), bottle(CAPTURED), bottle(999),
                      dict(bottle(), userData={NBT_KEY: {}})):
            self.slots[3] = deepcopy(stack)
            self.capture()
            self.assertEqual(self.slots, {3:stack})
        self.server.DestroyEntity.assert_not_called()

    def test_aux_write_must_be_confirmed_even_if_id_and_count_are_unchanged(self):
        def strip_aux(slots):
            return self.write({k:dict(v,newAuxValue=0) for k,v in slots.items()})
        self.items.SetPlayerAllItems.side_effect = strip_aux
        self.capture()
        self.assertEqual(self.slots, {3:bottle()})
        self.server.DestroyEntity.assert_not_called()

    def test_switching_slots_missed_captures_and_failed_releases_are_silent(self):
        self.assertNotIn("OnCarriedNewItemChangedServerEvent", self.server.events)
        self.api.getEntitiesOrBlockFromRay.return_value = []
        self.capture()
        self.slots[3] = bottle(PIG)
        self.server.CreateEngineEntityByTypeStr.return_value = "-1"
        self.release(PIG)
        self.server.CreateEngineEntityByTypeStr.assert_called_once()
        self.assertEqual(self.slots, {3:bottle(PIG)})
        self.assertFalse([m for m in self.server.messages if m[1] == RESULT_EVENT])

    def test_duplicate_and_reentrant_use_only_spend_one_vial_per_player(self):
        aux = PIG
        self.slots = {3:bottle(aux,64)}
        self.engine.GetPlayerGameType = lambda player: 1
        def spawn(*args):
            self.release(aux)
            return "spawned"
        self.server.CreateEngineEntityByTypeStr.side_effect = spawn
        for face in range(6):
            self.release(aux, face)
        self.server.CreateEngineEntityByTypeStr.assert_called_once()
        self.assertEqual(self.slots, {3:bottle(aux,63),0:bottle()})
        self.server.Update()
        self.release(aux)
        self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_count, 2)
        self.assertEqual(self.slots, {3:bottle(aux,62),0:bottle(0,2)})

    def test_release_limits_are_independent_and_expire_on_next_tick(self):
        aux = PIG
        inventories = {player:{3:bottle(aux,4)} for player in ("player", "friend")}
        for player in ("player", "friend", "player", "friend"):
            self.slots = inventories[player]
            self.release(aux, player=player)
        self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_count, 2)
        for slots in inventories.values():
            self.assertEqual(slots, {3:bottle(aux,3),0:bottle()})
        self.server.Update()
        self.release(aux, player="friend")
        self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_count, 3)

    def test_unconfirmed_stack_decrement_never_spawns_or_removes_mob(self):
        aux = PIG
        self.slots = {3:bottle(aux,10), 0:bottle(0,6)}
        self.items.SetInvItemNum.side_effect = lambda slot, count: True if count else self.set_count(slot, count)
        self.release(aux)
        self.assertEqual(self.slots, {3:bottle(aux,10),0:bottle(0,6)})
        self.server.CreateEngineEntityByTypeStr.assert_not_called()
        self.slots[3] = bottle(0,2)
        self.capture()
        self.assertEqual(self.slots, {3:bottle(0,2),0:bottle(0,6)})
        self.server.DestroyEntity.assert_not_called()

    def test_captured_mobs_match_binder_and_transfer_full_soul_only_to_bound_product(self):
        cfg = self.api.GetModConfigJson("modconfigs/enderio_soul_binding.json")
        book = SoulBindingRecipes(cfg, self.items)
        self.capture()
        vial = self.slots[3]
        self.assertEqual(book.find(vial, item("minecraft:emerald")), "enderio:soulbinding/enticing_crystal")
        spawner = item("enderio:powered_spawner")
        result = book.product(book.records[book.find(vial, spawner)], vial, spawner)
        bound = book.souls.get_bound_soul(result)
        self.assertEqual(bound.entity_tag, book.souls.get_bound_soul(vial).entity_tag)
        binder = self.server.machines["enderio:soul_binder"]
        data = {}
        self.assertTrue(binder.state_store.save(data, {"delivery":{"product":result}}))
        self.assertEqual(binder.state_store.read(data)["delivery"]["product"], result)
        self.assertEqual(bound.entity_type, "minecraft:villager")
        emerald = item("minecraft:emerald")
        crystal = book.product(book.records[book.find(vial, emerald)], vial, emerald)
        self.assertNotIn("userData", crystal)
        self.server.Update()
        self.native = self.nbt["identifier"] = "minecraft:pig"
        self.slots[3] = bottle()
        self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId":self.target}]
        self.capture()
        self.assertEqual(book.find(self.slots[3], item("enderio:soularium_grinding_ball")), "enderio:soulbinding/animal_token")

    def test_vial_registration_creative_order_and_icons(self):
        order = json.loads((ROOT/"docs/java-creative-order.json").read_bytes())
        self.assertEqual([n for n in order if "soul_vial" in n], [VIAL])
        ids = []
        for root, folder in ((BEHAVIOR, "netease_items_beh"), (RESOURCES, "netease_items_res")):
            names = [json.loads(file.read_bytes())["minecraft:item"]["description"]["identifier"]
                     for file in (root/folder).glob("*.json")]
            self.assertCountEqual([n for n in names if "soul_vial" in n], [VIAL] + list(TEMPLATE_AUX))
        for folder, kind in (("netease_items_beh", "item"), ("netease_blocks", "block")):
            for path in (BEHAVIOR/folder).glob("*.json"):
                desc = json.loads(path.read_bytes())["minecraft:"+kind]["description"]
                if desc.get("category") == "enderio":
                    ids.append(desc["identifier"])
        ids = sorted(set(ids) - set(TEMPLATE_AUX))
        self.assertCountEqual(order, ids)
        panels = json.loads((RESOURCES/"ui/enderio_creative.json").read_bytes())
        for mode in ("classic", "pocket"):
            slots = creative_panel(panels, mode)["controls"]
            from_indices = [next(iter(s.values()))["collection_index"] for s in slots]
            self.assertEqual(from_indices, list(range(len(order) + 1 + len(TEMPLATE_AUX))))
        behavior = json.loads((BEHAVIOR/"netease_items_beh/soul_vial.json").read_bytes())["minecraft:item"]
        self.assertTrue(behavior["components"]["minecraft:stacked_by_data"])
        self.assertTrue(behavior["components"]["netease:liquid_clipped"])
        self.assertNotIn("minecraft:foil", behavior["components"])
        crafting = json.loads((BEHAVIOR/"netease_recipes/soul_binder.json").read_bytes())["minecraft:recipe_shaped"]
        self.assertEqual(crafting["key"]["V"], {"item": VIAL, "data": 0})
        atlas = json.loads((RESOURCES/"textures/item_texture.json").read_bytes())["texture_data"]
        resource = json.loads((RESOURCES/"netease_items_res/soul_vial.json").read_bytes())["minecraft:item"]
        empty = atlas[resource["components"]["minecraft:icon"]]["textures"]
        full = atlas[FILLED_LAYER]["textures"]
        self.assertEqual(empty, "textures/items/soul_vial")
        self.assertEqual(full, "textures/items/soul_vial_filled")
        for texture in (empty, full):
            self.assertTrue((RESOURCES/(texture+".png")).is_file())
        for locale in ("zh_CN","en_US"):
            lines = (RESOURCES/"texts"/(locale+".lang")).read_text(encoding="utf8").splitlines()
            self.assertCountEqual([s.split("=")[0] for s in lines if s.startswith("item.") and "soul_vial" in s],
                                  ["item."+name+".name" for name in [VIAL]+list(TEMPLATE_AUX)])

    def test_creative_tab_has_no_grant_or_player_inventory_write_handler(self):
        self.assertNotIn("SoulVialCreative", self.server.events)
        self.assertFalse(hasattr(self.server.soul_vials, "take_creative"))

    def test_native_templates_are_never_rewritten_or_given_a_script_tooltip(self):
        native = item("enderio:soul_vial_pig", 64)
        self.slots[3] = native
        event = self.server.events["InventoryItemChangedServerEvent"]
        # A queued icon refresh for an older stack must not touch the replacement.
        event(dict(playerId="player", slot=3, newItemDict=bottle(COW)))
        event(dict(playerId="player", slot=3, newItemDict=native))
        self.server.Update()
        self.items.SetPlayerAllItems.assert_not_called()
        self.assertEqual(self.slots, {3:native})
        self.assertFalse([m for m in self.server.messages if m[1] == RESULT_EVENT])

    def test_inventory_icon_upgrade_reads_final_slot_and_preserves_soul_and_count(self):
        event = self.server.events["InventoryItemChangedServerEvent"]
        self.capture()
        old = self.slots[3]
        del old["userData"]["test_layer_-1"]
        del old["userData"]["ench"]
        self.set_layer(old, 1, FILLED_LAYER)
        self.slots[1] = bottle()
        self.slots[2] = item("minecraft:stone")
        self.slots[4] = bottle(CAPTURED)
        self.slots[5] = bottle(999)
        self.slots[6] = bottle(PIG, 33)
        before = deepcopy(self.slots)
        self.items.SetPlayerAllItems.reset_mock()
        for slot in (1, 2, 3, 3, 4, 5, 6):
            event(dict(playerId="player", slot=slot, newItemDict=bottle(PIG)))
        self.assertEqual(self.slots, before)
        self.server.Update()
        self.assertEqual(self.items.SetPlayerAllItems.call_count, 2)
        for slot in (3, 6):
            self.set_layer(before[slot], -1, FILLED_LAYER)
            before[slot]["userData"].pop("test_layer_1", None)
            before[slot]["userData"]["ench"] = []
            event(dict(playerId="player", slot=slot, newItemDict=self.slots[slot]))
        before[6]["customTips"] = "%name%\n§7" + self.server.souls.templates[PIG].name
        self.assertEqual(self.slots, before)
        self.server.Update()
        self.assertEqual(self.items.SetPlayerAllItems.call_count, 2)
        self.release(CAPTURED)
        self.assertEqual(self.slots[3], bottle())
        self.assertEqual(self.server.CreateEngineEntityByNBT.call_args.args[0]["Offers"], self.nbt["Offers"])

    def test_existing_tooltip_enchantments_and_other_item_layers_survive_vial_update(self):
        event = self.server.events["InventoryItemChangedServerEvent"]
        enchanted = dict(bottle(PIG), customTips="%name%\n保留原说明",
                         enchantData=[(17, 1)], userData={"ench": [{"id": 17, "lvl": 1}]})
        self.set_layer(enchanted, 1, "other_mod_overlay")
        self.slots[3] = deepcopy(enchanted)
        event(dict(playerId="player", slot=3, newItemDict=enchanted))
        self.server.Update()
        self.set_layer(enchanted, -1, FILLED_LAYER)
        self.assertEqual(self.slots[3], enchanted)
        self.items.RemoveItemLayer.assert_not_called()

    def test_layer_failure_cannot_erase_captured_data(self):
        def corrupt(stack, layer, texture):
            stack["userData"] = {}
            return True
        self.items.SetItemLayer.side_effect = corrupt
        self.capture()
        self.assertEqual(self.server.souls.get_vial_soul(self.slots[3]).entity_tag["OwnerNew"], 831)
        self.release(CAPTURED)
        self.assertEqual(self.slots[3], bottle())

    def test_template_aux_values_are_stable_and_carry_no_snapshot(self):
        samples = self.server.soul_config["vials"]
        self.assertEqual(set(map(int, samples)), set(range(2,80)))
        self.assertEqual(samples["78"]["entity"], "minecraft:zombified_piglin")
        self.assertEqual(samples["79"]["entity"], "minecraft:trader_llama")
        for key, info in samples.items():
            soul = self.server.souls.get_bound_soul(bottle(int(key)))
            self.assertEqual((soul.entity_type, soul.category, soul.name), (info["entity"], info["category"], info["name"]))
            self.assertIsNone(soul.entity_tag)
        self.assertEqual(self.server.souls.get_vial_soul(bottle(2)).entity_type, "minecraft:allay")
        self.assertEqual(self.server.souls.get_vial_soul(bottle(PIG)).entity_type, "minecraft:pig")

    def test_pc_and_touch_capture_only_after_real_input(self):
        _, client, api = make_client_screen()
        api.GetEngineCompFactory().CreateItem = lambda p: SimpleNamespace(GetCarriedItem=lambda:bottle(), GetSlotId=lambda:3)
        camera = Mock()
        point = [1,2,3]
        camera.GetPosition.return_value = (0,0,0)
        camera.GetForward.return_value = (0,0,2)
        api.GetEngineCompFactory().CreateGame = Mock()
        camera.PickFacing.return_value = dict(type="Entity",entityId="pig",hitPosX=1,hitPosY=0,hitPosZ=3)
        camera.GetWorldRayFromScreenPoint.return_value = {"origin":(0,0,0),"direction":(1,0,0)}
        api.GetTouchPos = lambda: (12,34)
        api.GetMinecraftEnum = lambda: SimpleNamespace(RayFilterType=SimpleNamespace(BothEntitiesAndBlock=3))
        api.GetEngineCompFactory().CreateCamera = lambda level: camera
        api.getEntitiesOrBlockFromRay = Mock(return_value=[{"entityId":api.GetLocalPlayerId()},
                                                          {"entityId":"pig","hitPos":point}])
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                for touch in (False,True):
                    args = {}
                    self.assertTrue(module.request_capture(client,args,touch))
                    self.assertTrue(args["cancel"])
                    expected = {"target":"pig","point":point} if touch else {"target":"pig"}
                    self.assertEqual(client.sent[-1],(CAPTURE_EVENT,dict(expected, slot=3)))
                    if not touch:
                        api.getEntitiesOrBlockFromRay.assert_not_called()
                camera.PickFacing.return_value = {"type":"None"}
                self.assertTrue(module.request_capture(client,{},False))
                self.assertEqual(api.getEntitiesOrBlockFromRay.call_args.args[1], (0,0,1))
                use = dict(entityId=api.GetLocalPlayerId(),itemDict=bottle(CAPTURED))
                module.filter_release(client,use)
                self.assertTrue(use["ret"])
                api.getEntitiesOrBlockFromRay.return_value = [{"type":"Block"},{"entityId":"pig","hitPos":point}]
                self.assertFalse(module.request_capture(client,{},False))

    def test_water_and_custom_liquid_allow_capture_but_solid_and_waterlogged_blocks_stop_it(self):
        water = {"type":"Block", "identifier":"minecraft:flowing_water", "pos":(1,65,0)}
        oil = dict(water, identifier="addon:oil", pos=(2,65,0))
        mob = {"type":"Entity", "entityId":self.target}
        self.server.blocks.GetLiquidBlock = Mock(return_value={"name":"addon:oil"})
        for name in ("minecraft:glass", "addon:fence"):
            self.api.getEntitiesOrBlockFromRay.return_value = [water, dict(oil, identifier=name), mob]
            self.capture()
            self.server.DestroyEntity.assert_not_called()
        self.api.getEntitiesOrBlockFromRay.return_value = [water, oil, mob]
        self.capture()
        self.server.DestroyEntity.assert_called_once_with(self.target)

    def test_submerged_floor_and_deep_surface_keep_line_of_sight(self):
        self.slots[3] = bottle(PIG, 3)
        water = dict(type="Block", identifier="minecraft:water", pos=(2,65,4), hitPos=(2.5,65.9,4.5))
        floor = dict(water, identifier="minecraft:stone", pos=(2,64,4), hitPos=(2.5,65,4.5))
        args = dict(__id__="player", aux=PIG, dimension=1, pos=[2,64,4], face=1, click=[.5,1,.5], slot=3)
        self.engine.GetPos = lambda: (2.5,68,4.5)
        self.engine.GetBlockNew = lambda pos, dim: {"name": "minecraft:water" if pos[1] == 65 else "minecraft:stone"}
        self.api.getEntitiesOrBlockFromRay.return_value = [dict(water,identifier="minecraft:glass"), floor]
        self.server.events[RELEASE_EVENT](dict(args, sequence=1))
        self.server.CreateEngineEntityByTypeStr.assert_not_called()
        self.api.getEntitiesOrBlockFromRay.return_value = [water, floor]
        self.server.events[RELEASE_EVENT](dict(args, sequence=2))
        self.assertTrue(self.api.getEntitiesOrBlockFromRay.call_args.args[4])
        self.server.Update()
        deep = dict(args, pos=[2,65,4], click=[.5,.9,.5], face=None)
        self.api.getEntitiesOrBlockFromRay.return_value = [dict(floor,pos=(2,66,4),hitPos=(2.5,67,4.5))]
        self.server.events[RELEASE_EVENT](dict(deep, sequence=3))
        self.server.CreateEngineEntityByTypeStr.assert_called_once()
        self.api.getEntitiesOrBlockFromRay.return_value = []
        self.server.events[RELEASE_EVENT](dict(deep, sequence=4))
        calls = self.server.CreateEngineEntityByTypeStr.call_args_list
        self.assertEqual([c.args[1] for c in calls], [(2.5,65.,4.5)] * 2)

    def test_touch_uses_current_ray_in_water_and_never_uses_a_previous_chosen_mob(self):
        _, client, api = make_client_screen(platform=1)
        client.vial_sequence = 0
        factory = api.GetEngineCompFactory()
        factory.CreateGame = Mock()
        factory.CreateGame.return_value.GetCurrentDimension.return_value = 1
        held = bottle()
        factory.CreateItem = lambda p: SimpleNamespace(GetCarriedItem=lambda:held, GetSlotId=lambda:3)
        camera = Mock()
        factory.CreateCamera = lambda _: camera
        camera.GetChosen.return_value = {"type":"Entity", "entityId":"previous"}
        camera.GetWorldRayFromScreenPoint.return_value = {"origin":(1.5,67,1.5),"direction":(0,-1,0)}
        api.GetTouchPos = lambda: (20,30)
        api.GetMinecraftEnum = self.api.GetMinecraftEnum
        water = dict(type="Block", identifier="minecraft:water", pos=(1,65,1), hitPos=(1.5,65.9,1.5))
        api.getEntitiesOrBlockFromRay = Mock(return_value=[water, {"type":"Entity","entityId":"fish","hitPos":(1.5,65.5,1.5)}])
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                self.assertTrue(module.request_capture(client, {}, True))
                self.assertEqual(client.sent[-1],(CAPTURE_EVENT,dict(target="fish",point=[1.5,65.5,1.5],slot=3)))
                api.getEntitiesOrBlockFromRay.return_value = []
                args = {}
                self.assertTrue(module.request_capture(client, args, True))
                self.assertTrue(args["cancel"])
                self.assertEqual(len(client.sent), 1)
                factory.CreateGame.return_value.SetTipMessage.assert_not_called()
                held.update(item("enderio:soul_vial_pig"))
                floor = dict(water, identifier="minecraft:stone", pos=(1,64,1), hitPos=(1.5,65.,1.5))
                api.getEntitiesOrBlockFromRay.return_value = [water, floor]
                self.assertTrue(module.request_capture(client, {}, True))
                self.assertEqual(client.sent[-1],(RELEASE_EVENT,dict(slot=3,aux=PIG,dimension=1,sequence=1,
                                                                     pos=[1,64,1],face=1,click=[.5,1.,.5])))
                api.getEntitiesOrBlockFromRay.return_value = [water]
                self.assertTrue(module.request_capture(client, {}, True))
                self.assertEqual(client.sent[-1][1]["pos"], [1,65,1])
                camera.GetChosen.assert_not_called()
                camera.PickFacing.assert_not_called()

    def test_touch_near_miss_recovers_a_single_visible_mob_at_normal_range(self):
        _, client, api = make_client_screen(platform=1)
        factory = api.GetEngineCompFactory()
        factory.CreateGame = Mock()
        factory.CreateItem = lambda _: SimpleNamespace(GetCarriedItem=bottle, GetSlotId=lambda:3)
        camera = Mock()
        factory.CreateCamera = lambda _:camera
        camera.GetWorldRayFromScreenPoint.return_value = {"origin":(0,65,0),"direction":(0,0,1)}
        api.GetTouchPos = Mock(return_value=(1270,470))
        api.GetMinecraftEnum = self.api.GetMinecraftEnum
        water = dict(identifier="minecraft:water", hitPos=(0,65,1))
        def cast(origin, direction, reach, through, mode):
            self.assertAlmostEqual(sum(n*n for n in direction), 1)
            # The projected body at z=4.5 starts 0.16 blocks right of the tap.
            x, y = [4.5*n/direction[2] for n in direction[:2]]
            if 0.16 <= x <= 0.76 and abs(y) <= 0.4:
                return [water, dict(entityId=self.target,hitPos=(x,65+y,4.5))]
            return [water, dict(identifier="minecraft:stone", hitPos=(0,65,7))]
        api.getEntitiesOrBlockFromRay = Mock(side_effect=cast)
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                self.assertTrue(module.request_capture(client, {}, True))
        api.GetTouchPos.assert_called_once_with()
        camera.GetWorldRayFromScreenPoint.assert_called_once_with(1270,470)
        camera.GetChosen.assert_not_called()
        self.assertEqual(len(client.sent), 1)
        event, request = client.sent[0]
        self.assertEqual(event, CAPTURE_EVENT)
        self.assertAlmostEqual(request["point"][0], .2025)
        self.server.events[event](dict(request, __id__="player"))
        self.server.DestroyEntity.assert_called_once_with(self.target)
        self.assertEqual(self.api.getEntitiesOrBlockFromRay.call_args.args[3],5)

    def test_touch_assist_respects_occlusion_ambiguity_and_exact_hits(self):
        _, _, api = make_client_screen(platform=1)
        camera = Mock()
        api.GetMinecraftEnum = self.api.GetMinecraftEnum
        api.GetTouchPos = lambda:(120,90)
        camera.GetWorldRayFromScreenPoint.return_value = {"origin":(0,65,0),"direction":(0,-1,0)}
        stone = dict(identifier="minecraft:stone", hitPos=(0,64,0))
        first = dict(entityId="a", hitPos=(.1,62,0))
        second = dict(entityId="b", hitPos=(-.1,62,0))
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                for center, edge in (([stone], [first]), ([], [stone, first]), ([], [])):
                    api.getEntitiesOrBlockFromRay = Mock(side_effect=[center]+[edge]*8)
                    self.assertEqual(module.pick_target(camera,"player",True),(None, None))
                    for call in api.getEntitiesOrBlockFromRay.call_args_list:
                        self.assertAlmostEqual(sum(n*n for n in call.args[1]), 1)
                api.getEntitiesOrBlockFromRay = Mock(side_effect=[[], [first], [second]])
                self.assertEqual(module.pick_target(camera,"player",True),(None, None))
                api.getEntitiesOrBlockFromRay = Mock(return_value=[first, second])
                self.assertEqual(module.pick_target(camera,"player",True),("a",first["hitPos"]))
                api.getEntitiesOrBlockFromRay.assert_called_once()
                api.getEntitiesOrBlockFromRay = Mock(return_value=[])
                camera.PickFacing.return_value = {}
                camera.GetPosition.return_value, camera.GetForward.return_value = (0,65,0),(0,0,1)
                self.assertEqual(module.pick_target(camera,"player",False),(None, None))
                api.getEntitiesOrBlockFromRay.assert_called_once()

    def test_native_liquid_clip_and_use_on_share_one_press_and_check_hand(self):
        _, client, api = make_client_screen()
        client.vial_sequence = 0
        client.vial_to_release = (3, PIG)
        factory = api.GetEngineCompFactory()
        factory.CreateGame = lambda _: SimpleNamespace(GetCurrentDimension=lambda:1)
        held = bottle(COW)
        factory.CreateItem = lambda _: SimpleNamespace(GetCarriedItem=lambda:held, GetSlotId=lambda:3)
        args = dict(playerId=api.GetLocalPlayerId(), dimensionId=1, blockPos=(-2,65,1), floatPos=(-1.5,65.75,1.5))
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                module.liquid_release(client,args)
                held.update(item("enderio:soul_vial_pig"))
                module.liquid_release(client,dict(args,dimensionId=0))
                module.liquid_release(client,dict(args,playerId="other"))
                self.assertFalse(client.sent)
                module.liquid_release(client,args)
                module.liquid_release(client,args)
                module.filter_release(client,dict(entityId=args["playerId"], itemDict=held, face=1, x=-2, y=65, z=1))
                self.assertEqual(client.sent,[(RELEASE_EVENT,dict(slot=3,aux=PIG,dimension=1,sequence=1,
                                                                  pos=[-2,65,1],face=None,click=[.5,.75,.5]))])

    def test_success_feedback_waits_for_exchange_and_failures_never_play_effects(self):
        _, _, api = make_client_screen()
        factory = api.GetEngineCompFactory()
        factory.CreateGame = Mock()
        game = factory.CreateGame.return_value
        game.GetCurrentDimension.return_value = 1
        factory.CreatePlayer = Mock()
        factory.CreateCustomAudio = Mock()
        factory.CreateParticleSystem = Mock()
        self.capture()
        self.release(CAPTURED)
        self.server.Update()
        self.slots[3] = bottle(CAPTURED)
        self.release(CAPTURED)
        events = [data for player,event,data in self.server.messages if event == RESULT_EVENT and player == "player"]
        self.assertEqual([event["captured"] for event in events], [True, False])
        for data in events:
            self.assertEqual(set(data), {"dimension", "position", "captured"})
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                module.show_result({"dimension": 1, "message": "legacy"})
                for event in events:
                    module.show_result(event)
                game.GetCurrentDimension.return_value = 2
                module.show_result(events[0])
        game.SetTipMessage.assert_not_called()
        self.assertEqual(factory.CreatePlayer.return_value.Swing.call_count, 2)
        self.assertEqual(factory.CreateParticleSystem.return_value.Create.call_count, 2)
        for i, direction in enumerate(("inwards", "outwards")):
            name = factory.CreateParticleSystem.return_value.Create.call_args_list[i].args[0]
            path = RESOURCES / "particles" / (name.split(":")[1] + ".json")
            effect = json.loads(path.read_bytes())["particle_effect"]
            self.assertEqual(effect["description"]["identifier"],name)
            self.assertEqual(effect["components"]["minecraft:emitter_shape_sphere"]["direction"],direction)
        sounds = factory.CreateCustomAudio.return_value.PlayCustomMusic.call_args_list
        self.assertEqual([c.args[0] for c in sounds], ["bottle.fill", "bottle.empty"])

    def test_full_vial_consumes_precise_press_before_item_use_transaction(self):
        _, client, api = make_client_screen()
        client.vial_sequence = 0
        factory = api.GetEngineCompFactory()
        factory.CreateGame = lambda _: SimpleNamespace(GetCurrentDimension=lambda:1)
        camera = Mock()
        camera.PickFacing.return_value = dict(type="Block", face=1, x=-3, y=64, z=4,
                                              hitPosX=-2.75, hitPosY=64.5, hitPosZ=4.25)
        factory.CreateCamera = lambda level: camera
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                for index, aux in enumerate((CAPTURED, PIG), 1):
                    held = bottle(aux)
                    factory.CreateItem = lambda p: SimpleNamespace(GetCarriedItem=lambda:held, GetSlotId=lambda:3)
                    args = {}
                    self.assertTrue(module.request_capture(client, args, False))
                    self.assertTrue(args["cancel"])
                    self.assertEqual(client.sent[-1], (RELEASE_EVENT, dict(
                        slot=3, aux=aux, dimension=1, face=1, click=[.25,.5,.25], pos=[-3,64,4], sequence=index)))
                    for _ in range(10):
                        use = dict(entityId=api.GetLocalPlayerId(), itemDict=held, face=1, x=-3, y=64, z=4)
                        module.filter_release(client, use)
                        self.assertTrue(use["ret"])
                    self.assertEqual(len(client.sent), index)

    def test_one_release_per_press_even_when_held_across_many_callbacks(self):
        _, client, api = make_client_screen()
        api.GetTouchPos = lambda: None
        client.vial_sequence = 0
        api.GetEngineCompFactory().CreateGame = lambda _: SimpleNamespace(GetCurrentDimension=lambda:1)
        api.GetEngineCompFactory().CreateCamera = lambda _: SimpleNamespace(PickFacing=lambda:{"type":"Block"})
        held = bottle(PIG,64)
        self.slots = {3:deepcopy(held)}
        api.GetEngineCompFactory().CreateItem = lambda p: SimpleNamespace(GetCarriedItem=lambda:held, GetSlotId=lambda:3)
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                for presses, touch in enumerate((False, True, False), 1):
                    self.assertFalse(module.request_capture(client, {}, touch))
                    for i in range(100):
                        args = dict(entityId=api.GetLocalPlayerId(),itemDict=held,face=1,x=2,y=64,z=4,
                                    clickX=0.5,clickY=1,clickZ=0.5)
                        if touch:
                            del args["clickY"]
                        module.filter_release(client,args)
                        self.assertTrue(args["ret"])
                        self.assertEqual(len(client.sent), presses)
                        event, payload = client.sent[-1]
                        self.assertEqual(event, RELEASE_EVENT)
                        self.assertEqual(payload["slot"], 3)
                        self.assertEqual(payload["click"], [0.5,1,0.5])
                        # Even retransmission of the same request after a tick is harmless.
                        self.send_release(dict(payload, __id__="player"))
                        self.server.Update()
                    self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_count, presses)
                    self.assertEqual(self.slots[3]["count"], 64 - presses)
                    self.assertEqual(self.slots[0], bottle(0,presses))
                args = dict(entityId=api.GetLocalPlayerId(),itemDict=item("minecraft:stone"))
                module.filter_release(client,args)
                self.assertNotIn("ret",args)

    def test_binary_storage_identity_is_detached_before_capture_and_native_release(self):
        for index, kind in enumerate(("minecraft:axolotl", "minecraft:armor_stand", "addon:fish")):
            self.server.Update()
            self.native = self.nbt["identifier"] = kind
            key = {"StorageKey": {"__type__": 8, "__value__": b"\x00\xff\x89\xd5\x00\x00\x00\x01"}}
            components = {"EntityStorageKeyComponent": key, "Other": {"value": 42}}
            self.nbt["internalComponents"] = (components, {"__type__": 10, "__value__": components},
                                               {"type": 10, "value": components})[index]
            self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId": self.target}]
            self.capture()
            soul = self.server.souls.get_vial_soul(self.slots[3])
            self.assertEqual(soul.entity_type, kind)
            self.assertNotIn("EntityStorageKeyComponent", "".join(soul.chunks))
            self.assertIn("EntityStorageKeyComponent", components)
            self.release(CAPTURED)
            record = self.server.CreateEngineEntityByNBT.call_args.args[0]
            self.assertEqual(record["Variant"], 2)
            self.assertEqual(record["OwnerNew"], 831)
            saved = record["internalComponents"]
            self.assertEqual(saved.get("__value__", saved.get("value", saved)), {"Other": {"value": 42}})

    def test_legacy_vial_does_not_reuse_even_a_valid_utf8_actor_storage_key(self):
        self.capture()
        part = self.slots[3]["userData"][NBT_KEY + ".0"]
        part["__value__"] = '{"internalComponents":{"EntityStorageKeyComponent":{"StorageKey":"abcdefgh"}},' + part["__value__"][1:]
        self.release(CAPTURED)
        self.assertNotIn("internalComponents", self.server.CreateEngineEntityByNBT.call_args.args[0])

    def test_native_wrapped_tags_and_no_leash_sentinel_preserve_mob(self):
        self.api.CreateEntityDefinitions = lambda actor: SimpleNamespace(
            GetEntityNBTTags=lambda: {"type":10, "value":deepcopy(self.nbt)}, GetLeashHolder=lambda:"0",
            GetEntityLinksTag=lambda: {})
        self.capture()
        self.assertEqual(self.drops,{})
        self.release(CAPTURED)
        tag = self.server.CreateEngineEntityByNBT.call_args.args[0]
        self.assertEqual(tag["type"],10)
        self.assertEqual(tag["value"]["Offers"],self.nbt["Offers"])

    def test_real_leash_returned_once_and_never_restored_inside_bottle(self):
        self.nbt["LeasherID"] = {"__type__":4,"__value__":111}
        self.api.CreateEntityDefinitions = lambda actor: SimpleNamespace(
            GetEntityNBTTags=lambda: deepcopy(self.nbt), GetLeashHolder=lambda:"111", GetEntityLinksTag=lambda: {})
        self.capture()
        self.assertEqual(self.drops, {"drop":item("minecraft:lead")})
        self.assertNotIn("LeasherID", self.server.souls.get_vial_soul(self.slots[3]).entity_tag)
        self.release(CAPTURED)
        self.assertEqual(self.slots[3], bottle())
        self.assertNotIn("LeasherID", self.server.CreateEngineEntityByNBT.call_args.args[0])

    def test_leash_and_bottle_rollback_when_removal_fails(self):
        self.api.CreateEntityDefinitions = lambda actor: SimpleNamespace(
            GetEntityNBTTags=lambda: deepcopy(self.nbt), GetLeashHolder=lambda:"111", GetEntityLinksTag=lambda: {})
        self.server.DestroyEntity.side_effect = lambda actor: False if actor == self.target else self.destroy(actor)
        self.capture()
        self.assertEqual(self.drops,{})
        self.assertEqual(self.slots,{3:bottle()})
        self.server.CreateEngineItemEntity.side_effect = lambda *args: "-1"
        self.capture()
        self.assertEqual(self.slots,{3:bottle()})

    def test_stale_click_cannot_spend_the_newly_selected_bottle(self):
        self.server.events[CAPTURE_EVENT](dict(self.args, slot=4))
        self.server.DestroyEntity.assert_not_called()
        self.capture()
        self.assertTrue(self.server.souls.is_filled_vial(self.slots[3]))
        self.send_release(dict(__id__="player", slot=4, aux=CAPTURED, dimension=1, sequence=1,
                               pos=[2,64,4], face=1, click=[0.5,1,0.5]))
        self.server.CreateEngineEntityByNBT.assert_not_called()
        self.assertTrue(self.server.souls.is_filled_vial(self.slots[3]))

    def test_release_requires_valid_face_dimension_hand_and_line_of_sight(self):
        aux = PIG
        self.slots[3] = bottle(aux,64)
        args = dict(__id__="player", slot=3, aux=aux, dimension=1, pos=[2,64,4], face=1,click=[0.5,1,0.5])
        for i, change in enumerate(({"dimension":2}, {"aux":CAPTURED}, {"pos":[200,64,4]},
                                    {"click":[0.5,float("nan"),0.5]}, {"pos":[2.0,64,4]}, {"face":-1}),1):
            self.server.events[RELEASE_EVENT](dict(args,sequence=i,**change))
        self.send_release(dict(args, sequence=7),blocked=True)
        self.server.events["ServerItemUseOnEvent"](dict(entityId="player", itemDict=bottle(aux),
            dimensionId=1,x=2,y=64,z=4,face=1))
        self.server.CreateEngineEntityByTypeStr.assert_not_called()
        self.assertEqual(self.slots,{3:bottle(aux,64)})
        self.send_release(dict(args, sequence=8))
        self.server.Update()
        self.send_release(dict(args, sequence=8))
        self.server.CreateEngineEntityByTypeStr.assert_called_once()
        self.assertEqual(self.slots, {3:bottle(aux,63),0:bottle()})

    def test_native_item_templates_use_the_same_release_as_saved_aux_templates(self):
        for name, aux in TEMPLATE_AUX.items():
            with self.subTest(name=name):
                self.server.soul_vials.update()
                self.slots = {3:item(name,64)}
                self.release(aux)
                self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_args.args[0],
                                 self.server.souls.templates[aux].native_type)
                self.assertEqual(self.slots, {3:item(name,63),0:bottle()})
        self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_count,78)

    def test_all_templates_release_one_bottle_with_correct_native_type(self):
        for i, aux in enumerate(self.server.souls.templates):
            with self.subTest(aux=aux):
                self.server.soul_vials.update()
                self.slots = {3:bottle(aux,64)}
                self.release(aux, i%6)
                kind, point, _, dim = self.server.CreateEngineEntityByTypeStr.call_args.args
                self.assertEqual(kind,self.server.souls.templates[aux].native_type)
                self.assertEqual(dim,1)
                self.assertEqual(point,tuple(a+b for a,b in zip((2.5,64,4.5),OFFSETS[i%6])))
                self.assertEqual(self.slots,{3:bottle(aux,63),0:bottle()})
        self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_count,78)

    def test_spawner_opt_in_preserves_timers_and_needs_build_permission(self):
        self.support = "minecraft:mob_spawner"
        aux = VILLAGER
        self.slots[3] = bottle(aux,4)
        data = {"EntityIdentifier":{"__type__":8,"__value__":"minecraft:pig"},"Delay":90,"MinSpawnDelay":200}
        self.engine.block_entities[1,(2,64,4)] = data
        def write(dim,pos,record):
            self.engine.block_entities[dim,pos] = deepcopy(record)
            return True
        self.engine.SetBlockEntityData = Mock(side_effect=write)
        self.release(aux)
        self.server.CreateEngineEntityByTypeStr.assert_called_once()
        self.server.soul_vials.rules["allowSpawners"] = True
        self.server.Update()
        self.release(aux)
        self.engine.SetBlockEntityData.assert_not_called()
        self.assertEqual(self.slots[3]["count"],3)
        self.engine.GetPlayerAbilities = lambda: {"build":True}
        self.server.Update()
        self.release(aux)
        self.assertEqual(self.engine.block_entities[1,(2,64,4)], dict(data,EntityIdentifier={
            "__type__":8, "__value__":"minecraft:villager_v2"}))
        self.assertEqual(self.slots,{3:bottle(aux,2),0:bottle(0,2)})
        self.server.CreateEngineEntityByTypeStr.assert_called_once()

    def test_spawner_rejects_custom_pools_and_reverts_unconfirmed_write(self):
        self.support = "minecraft:mob_spawner"
        self.server.soul_vials.rules["allowSpawners"] = True
        self.engine.GetPlayerAbilities = lambda: {"build":True}
        aux = COW
        self.slots[3] = bottle(aux)
        data = {"EntityIdentifier":"minecraft:pig","SpawnPotentials":[{"weight":1}]}
        self.engine.block_entities[1,(2,64,4)] = data
        self.engine.SetBlockEntityData = Mock(return_value=True)
        self.release(aux)
        self.engine.SetBlockEntityData.assert_not_called()
        del data["SpawnPotentials"]
        data["SpawnData"] = {"entity":{"id":"minecraft:sheep"}}
        self.server.Update()
        self.release(aux)
        self.engine.SetBlockEntityData.assert_not_called()
        del data["SpawnData"]
        self.server.Update()
        self.release(aux)
        self.assertEqual(self.engine.SetBlockEntityData.call_count,2)
        self.assertEqual(self.engine.SetBlockEntityData.call_args.args[2],data)
        self.assertEqual(self.slots,{3:bottle(aux)})
        self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def dispenser(self, source, face=5, power=True, name="minecraft:dispenser", pos=(2,64,4)):
        self.engine.GetBlockNew = lambda p,d: {"name":name}
        self.engine.GetBlockStates = lambda p,d: {"facing_direction":face,"triggered_bit":power}
        self.engine.GetEntitiesInSquareArea = Mock(return_value=[self.target])
        self.items.GetContainerItem.side_effect = lambda p,s,d,full: deepcopy(self.slots.get(s))
        def write(stack, slot, p, d):
            if stack:
                self.slots[slot] = deepcopy(stack)
            else:
                self.slots.pop(slot,None)
            return True
        self.items.SpawnItemToContainer.side_effect = write
        remaining = dict(source,count=source["count"]-1) if source["count"] > 1 else None
        self.slots = {3:remaining} if remaining else {}
        self.drops["ejected"] = dict(source,count=1)
        point = tuple(a+0.5+0.7*b for a,b in zip(pos,OFFSETS[face]))
        return (dict(dimensionId=1,pos=pos,slot=3,oldItemDict=source,newItemDict=remaining),
                dict(dimensionId=1,id="ejected",itemName=source["newItemName"],auxValue=source["newAuxValue"],
                     posX=point[0],posY=point[1]-0.125,posZ=point[2]))

    def pulse(self, debit=None, ejected=None, reverse=False):
        events = [("ContainerItemChangedServerEvent",debit), ("AddEntityServerEvent",ejected)]
        for event, args in events[::-1] if reverse else events:
            if args:
                self.server.events[event](args)
        self.server.Update()

    def test_dispenser_uses_the_native_id_when_every_template_has_aux_zero(self):
        name = "enderio:soul_vial_pig"
        debit, drop = self.dispenser(item(name, 2))
        self.pulse(debit, dict(drop, itemName="enderio:soul_vial_cow"))
        self.server.CreateEngineEntityByTypeStr.assert_not_called()
        self.pulse(debit, drop, reverse=True)
        self.assertEqual(self.server.CreateEngineEntityByTypeStr.call_args.args[0], "minecraft:pig")
        self.assertEqual(self.slots, {3:item(name), 0:bottle()})

    def test_dispenser_does_not_claim_another_bottle_with_the_same_aux(self):
        debit, drop = self.dispenser(dict(bottle(PIG), userData={"other:label": "A"}))
        self.drops["ejected"] = dict(bottle(PIG), userData={"other:label": "B"})
        self.pulse(debit, drop)
        self.assertIn("ejected", self.drops)
        self.assertFalse(self.slots)
        self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_dispenser_capture_and_release_preserve_individual(self):
        self.assertTrue({"PlayerTryPutCustomContainerItemServerEvent","PlayerTryAddCustomContainerItemServerEvent",
                         "ContainerItemChangedServerEvent"} <= self.engine.item_data_events)
        self.pulse(*self.dispenser(bottle()), reverse=True)
        self.assertEqual(self.drops,{})
        self.engine.GetEntitiesInSquareArea.assert_called_once_with(None,(3,64,4),(4,65,5),1)
        result = self.slots[3]
        self.assertEqual(self.items.GetItemLayer(result, -1), FILLED_LAYER)
        self.assertEqual(result["userData"]["ench"], [])
        self.assertEqual(self.server.souls.get_vial_soul(result).entity_tag["Offers"],self.nbt["Offers"])
        self.pulse(*self.dispenser(result,face=1))
        self.assertEqual(self.slots, {3:bottle()})
        nbt, point, _, dim = self.server.CreateEngineEntityByNBT.call_args.args
        self.assertEqual((point,dim), ((2.5,65,4.5),1))
        self.assertEqual(nbt["CustomName"],self.nbt["CustomName"])
        self.assertFalse(self.drops)

    def test_dispenser_stack_splits_and_only_first_eligible_mob_is_taken(self):
        args = self.dispenser(bottle(0,8),face=2)
        self.engine.GetEntitiesInSquareArea.return_value = ["player",self.target,"second"]
        original = self.api.CreateEngineType
        self.api.CreateEngineType = lambda t: (SimpleNamespace(GetEngineTypeStr=lambda:"minecraft:player")
                                                if t=="player" else original(t))
        self.pulse(*args)
        self.assertEqual(self.slots[3], bottle(0,7))
        self.assertEqual(self.slots[0]["newAuxValue"],CAPTURED)
        self.assertEqual([c.args[0] for c in self.server.DestroyEntity.call_args_list],["ejected",self.target])
        self.pulse(*self.dispenser(bottle(PIG,8),face=3))
        self.assertEqual(self.slots,{0:bottle(),3:bottle(PIG,7)})
        self.server.CreateEngineEntityByTypeStr.assert_called_once()

    def test_dispenser_returns_bottle_on_empty_target_or_failed_spawn(self):
        args = self.dispenser(bottle())
        self.engine.GetEntitiesInSquareArea.return_value = []
        self.pulse(*args)
        self.assertEqual(self.slots,{3:bottle()})
        self.assertEqual(self.drops,{})
        self.server.CreateEngineEntityByTypeStr.return_value = "-1"
        self.pulse(*self.dispenser(bottle(PIG,2)))
        self.assertEqual(self.slots,{3:bottle(PIG,2)})
        self.assertEqual(self.drops,{})

    def test_dispenser_ignores_hopper_hand_dropper_unpowered_wrong_mouth_and_stale_slot(self):
        source = bottle(COW)
        debit, drop = self.dispenser(source)
        self.pulse(debit)
        self.pulse(None,drop)
        self.pulse(debit,dict(drop,posX=5))
        self.pulse(debit,dict(drop,dimensionId=2))
        self.pulse(debit,dict(drop,auxValue=0))
        self.pulse(*self.dispenser(source,power=False))
        self.pulse(*self.dispenser(source,name="minecraft:dropper"))
        args = self.dispenser(source)
        self.slots[3] = item("minecraft:stone")
        self.pulse(*args)
        self.assertEqual(self.slots[3],item("minecraft:stone"))
        self.assertEqual(self.drops,{"ejected":source})
        self.server.CreateEngineEntityByTypeStr.assert_not_called()
        self.server.DestroyEntity.assert_not_called()

    def test_dispenser_does_not_claim_ambiguous_ejection_or_spend_one_twice(self):
        source = bottle(COW)
        debit, drop = self.dispenser(source)
        self.server.events["ContainerItemChangedServerEvent"](dict(debit,slot=2))
        self.pulse(debit,drop)
        self.server.DestroyEntity.assert_not_called()
        self.server.events["AddEntityServerEvent"](dict(drop,id="other"))
        self.pulse(debit,drop)
        self.server.DestroyEntity.assert_not_called()
        self.pulse(debit,drop)
        self.pulse(debit,drop)
        self.server.CreateEngineEntityByTypeStr.assert_called_once()

    def test_facing_dispensers_leave_ambiguous_drops_alone(self):
        source = bottle(PIG)
        debit, drop = self.dispenser(source)
        self.engine.GetBlockStates = lambda pos,dim: {"facing_direction":5 if pos[0]==2 else 4,"triggered_bit":True}
        for extra in (False,True):
            self.server.events["ContainerItemChangedServerEvent"](dict(debit,pos=(4,64,4)))
            if extra:
                self.server.events["AddEntityServerEvent"](dict(drop,id="other"))
            self.pulse(debit,dict(drop,posX=3.5,posY=64.5))
        self.assertEqual(self.drops,{"ejected":source})
        self.server.DestroyEntity.assert_not_called()
        self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_full_dispenser_ejects_only_the_returned_empty_bottle(self):
        aux = PIG
        args = self.dispenser(bottle(aux,2))
        for slot in range(9):
            self.slots.setdefault(slot, item("minecraft:stone",64))
        self.pulse(*args)
        self.assertEqual(self.drops,{"drop":bottle()})
        self.assertEqual(self.slots[3],bottle(aux))
        self.server.CreateEngineEntityByTypeStr.assert_called_once()

    def test_disabled_dispenser_keeps_vanilla_ejection(self):
        self.server.soul_vials.dispenser.enabled = False
        self.pulse(*self.dispenser(bottle()))
        self.assertEqual(self.drops,{"ejected":bottle()})
        self.server.DestroyEntity.assert_not_called()

    def test_dispenser_rolls_back_if_native_drop_cannot_be_reclaimed(self):
        self.server.DestroyEntity.side_effect = lambda actor: False
        self.pulse(*self.dispenser(bottle(PIG,4)))
        self.assertEqual(self.slots,{3:bottle(PIG,3)})
        self.assertEqual(self.drops,{"ejected":bottle(PIG)})
        self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_dispenser_checks_the_actual_variant_after_the_drop_event(self):
        debit, drop = self.dispenser(bottle(PIG))
        self.drops["ejected"] = bottle(COW)
        self.pulse(debit,drop)
        self.assertEqual(self.drops,{"ejected":bottle(COW)})
        self.assertEqual(self.slots,{})
        self.server.DestroyEntity.assert_not_called()
        self.server.CreateEngineEntityByTypeStr.assert_not_called()
