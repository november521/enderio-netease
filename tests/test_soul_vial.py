from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch
import importlib
import json
import sys
import unittest

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, RESOURCES, ROOT
from server_fixture import Engine

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.tools.soul_vial import CAPTURE_EVENT, EMPTY, FILLED
    from EnderIOScripts.tools.soul_vial.soul import NBT_KEY, contents, entity_snapshot
    from EnderIOScripts.soul_binder.recipes import SoulBindingRecipes


def item(name, count=1):
    return dict(newItemName=name, newAuxValue=0, count=count)


class SoulVialTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.addCleanup(self.server.Destroy)
        self.api = api = self.server.factory
        enum = SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0), AttrType=SimpleNamespace(HEALTH=0),
                               EntityType=SimpleNamespace(Mob=256), RayFilterType=SimpleNamespace(BothEntitiesAndBlock=3))
        api.GetMinecraftEnum = lambda: enum
        self.target = "mob"
        self.native = "minecraft:villager_v2"
        self.nbt = {"identifier": {"__type__": 8, "__value__": self.native}, "UniqueID": 825, "OwnerNew": 831,
                    "CustomName": "北门的图书管理员", "Offers": {"Recipes": ["A" * 40000]}, "Health": 12,
                    "Armor": [{"Name": "minecraft:iron_boots"}], "Variant": 2, "Pos": [4, 1, 4]}
        self.slots = {3: item(EMPTY)}
        self.drops = {}
        self.args = {"__id__": "player", "target": self.target, "point": [3, 65, 0]}
        self.attrs = Mock()
        self.attrs.GetAttrValue.return_value = 12
        self.attrs.GetAttrMaxValue.return_value = 20
        self.attrs.GetTypeFamily.return_value = ["villager", "mob"]
        self.engine.GetPos = lambda: (0, 65, 0)
        self.engine.GetPlayerGameType = lambda player: 0
        self.engine.player_dimension = 1
        api.getEntitiesOrBlockFromRay = Mock(return_value=[{"entityId": "player"}, {"entityId": self.target}])
        api.CreateAttr = lambda target: self.attrs
        api.CreateEngineType = lambda target: SimpleNamespace(GetEngineTypeStr=lambda: self.native,
                                                              GetEngineType=lambda: 256)
        api.CreateRide = lambda target: SimpleNamespace(GetRiders=lambda: [])
        api.CreateEntityDefinitions = lambda target: SimpleNamespace(GetEntityNBTTags=lambda: deepcopy(self.nbt), GetLeashHolder=lambda: None)
        api.CreateMsg = lambda player: SimpleNamespace(NotifyOneMessage=Mock())
        self.items = Mock()
        self.items.GetSelectSlotId.return_value = 3
        self.items.GetPlayerItem.side_effect = lambda area, slot, full: deepcopy(self.slots.get(slot))
        self.items.SetInvItemNum.side_effect = self.set_count
        self.items.SetPlayerAllItems.side_effect = self.write
        self.items.GetDroppedItem.side_effect = lambda actor, full: self.drops.get(actor)
        self.items.GetItemTags.side_effect = lambda name, aux: ["c:gems/emerald"] if name == "minecraft:emerald" else []
        api.CreateItem = lambda player: self.items
        self.server.DestroyEntity = Mock(side_effect=self.destroy)
        self.server.CreateEngineEntityByNBT = Mock(return_value="restored")
        self.server.CreateEngineEntityByTypeStr = Mock(return_value="template")
        self.server.CreateEngineItemEntity = Mock(side_effect=self.drop)

    def set_count(self, slot, count):
        if count:
            self.slots[slot]["count"] = count
        else:
            self.slots.pop(slot, None)
        return True

    def write(self, slots):
        for (_, slot), stack in slots.items():
            self.slots[slot] = deepcopy(stack)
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

    def release(self, name, face=5):
        args = dict(entityId="player", itemDict=item(name), dimensionId=1, x=2, y=64, z=4, face=face)
        self.server.events["ServerItemUseOnEvent"](args)
        self.assertTrue(args["ret"])

    def test_capture_save_reload_release_preserves_native_data_and_uses_clicked_face(self):
        self.capture()
        vial = self.slots[3]
        self.assertEqual(vial["newItemName"], FILLED)
        self.assertIn(self.nbt["CustomName"], vial["customTips"])
        self.assertIn("12 / 20", vial["customTips"])
        self.assertGreater(len(vial["userData"][NBT_KEY]["__value__"]), 1)
        self.slots[3] = json.loads(json.dumps(vial))
        self.release(FILLED)
        nbt, position, rotation, dimension = self.server.CreateEngineEntityByNBT.call_args.args
        self.assertEqual(nbt, {k:v for k,v in self.nbt.items() if k not in ("UniqueID", "Pos")})
        self.assertEqual((position, rotation[0], dimension), ((3.5, 64, 4.5), 0, 1))
        self.assertEqual(self.slots, {3: item(EMPTY)})
        self.server.DestroyEntity.assert_called_once_with(self.target)

    def test_full_backpack_drops_exactly_one_filled_vial_and_repeated_click_is_ignored(self):
        self.slots = {i:item("minecraft:stone", 64) for i in range(36)}
        self.slots[3] = item(EMPTY, 32)
        self.capture()
        # The engine may retain a discarded actor in its ray index until the end of the tick.
        self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId":self.target}]
        self.capture()
        self.assertEqual(self.slots[3], item(EMPTY, 31))
        self.assertEqual(entity_snapshot(self.drops["drop"])["OwnerNew"], 831)
        self.server.DestroyEntity.assert_called_once_with(self.target)

    def test_stack_split_and_failed_destruction_restore_both_slots(self):
        self.slots[3] = item(EMPTY, 2)
        self.server.DestroyEntity.side_effect = lambda target: False
        self.capture()
        self.assertEqual(self.slots, {3:item(EMPTY, 2)})

    def test_rejected_metadata_write_leaves_animal_and_stack(self):
        self.items.SetPlayerAllItems.side_effect = lambda slots: None
        self.capture()
        self.assertEqual(self.slots, {3:item(EMPTY)})
        self.server.DestroyEntity.assert_not_called()

    def test_invalid_or_stale_capture_requests(self):
        for change in ({"__id__":None}, {"target":"player"}, {"point":[130,65,0]}, {"point":[float("nan"),65,0]}):
            self.server.events[CAPTURE_EVENT](dict(self.args, **change))
        self.api.getEntitiesOrBlockFromRay.return_value = [{"hitPos": [1,65,0]}, {"entityId":self.target}]
        self.capture()
        self.engine.GetPlayerGameType = lambda player: 3
        self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId":self.target}]
        self.capture()
        self.assertEqual(self.slots, {3:item(EMPTY)})
        self.server.DestroyEntity.assert_not_called()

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
        self.release(FILLED)
        self.assertEqual(self.slots[3], vial)
        del self.slots[3]["userData"][NBT_KEY]["__value__"]["0"]
        self.release(FILLED)
        self.assertEqual(self.slots[3]["newItemName"], FILLED)
        self.server.CreateEngineEntityByNBT.assert_called_once()
        self.server.CreateEngineEntityByTypeStr.assert_not_called()

    def test_old_stacked_villager_vial_uses_native_type_and_merges_returned_empty(self):
        self.slots = {3:item("enderio:soul_vial_villager", 4), 11:item(EMPTY, 20)}
        self.release("enderio:soul_vial_villager", 1)
        kind, pos, _, dim = self.server.CreateEngineEntityByTypeStr.call_args.args
        self.assertEqual((kind, pos, dim), ("minecraft:villager_v2", (2.5,65,4.5), 1))
        self.assertEqual(self.slots[11], item(EMPTY, 21))
        self.assertEqual(self.slots[3]["count"], 3)

    def test_captured_mobs_match_binder_and_transfer_full_soul_only_to_bound_product(self):
        cfg = self.api.GetModConfigJson("modconfigs/enderio_soul_binding.json")
        book = SoulBindingRecipes(cfg, self.items)
        self.capture()
        vial = self.slots[3]
        self.assertEqual(book.find(vial, item("minecraft:emerald")), "enderio:soulbinding/enticing_crystal")
        spawner = item("enderio:powered_spawner")
        result = book.product(book.records[book.find(vial, spawner)], vial, spawner)
        self.assertEqual(entity_snapshot(result), entity_snapshot(vial))
        binder = self.server.machines["enderio:soul_binder"]
        data = {}
        self.assertTrue(binder.state_store.save(data, {"delivery":{"product":result}}))
        self.assertEqual(binder.state_store.read(data)["delivery"]["product"], result)
        self.assertEqual(result["userData"]["enderio:bound_soul"]["__value__"], "minecraft:villager")
        self.assertIsNone(entity_snapshot(book.product(book.records[book.find(vial, item("minecraft:emerald"))],
                                                      vial, item("minecraft:emerald"))))
        self.server.Update()
        self.native = self.nbt["identifier"] = "minecraft:pig"
        self.slots[3] = item(EMPTY)
        self.api.getEntitiesOrBlockFromRay.return_value = [{"entityId":self.target}]
        self.capture()
        self.assertEqual(book.find(self.slots[3], item("enderio:soularium_grinding_ball")), "enderio:soulbinding/animal_token")

    def test_creative_templates_have_both_definitions_language_icons_and_order(self):
        samples = self.server.soul_vials.samples
        order = json.loads((ROOT/"docs/java-creative-order.json").read_bytes())
        self.assertEqual([v for v in order if v in samples], sorted(samples))
        atlas = json.loads((RESOURCES/"textures/item_texture.json").read_bytes())["texture_data"]
        langs = [(RESOURCES/"texts"/(loc+".lang")).read_text(encoding="utf8") for loc in ("zh_CN","en_US")]
        for key, info in samples.items():
            file = key.split(":")[1]+".json"
            behavior = json.loads((BEHAVIOR/"netease_items_beh"/file).read_bytes())["minecraft:item"]
            resource = json.loads((RESOURCES/"netease_items_res"/file).read_bytes())["minecraft:item"]
            self.assertEqual(behavior["description"]["identifier"], key)
            self.assertTrue(behavior["components"]["minecraft:foil"])
            texture = atlas[resource["components"]["minecraft:icon"]]["textures"]
            self.assertTrue((RESOURCES/(texture+".png")).is_file())
            self.assertTrue(all("item."+key+".name=" in loc for loc in langs))
            self.assertEqual(contents(item(key), samples), info)

    def test_pc_and_touch_capture_only_after_real_input(self):
        _, client, api = make_client_screen()
        api.GetEngineCompFactory().CreateItem = lambda p: SimpleNamespace(GetCarriedItem=lambda:item(EMPTY))
        camera = Mock()
        point = [1,2,3]
        camera.PickFacing.return_value = dict(type="Entity",entityId="pig",hitPosX=1,hitPosY=2,hitPosZ=3)
        camera.GetWorldRayFromScreenPoint.return_value = {"origin":(0,0,0),"direction":(1,0,0)}
        api.GetTouchPos = lambda: (12,34)
        api.GetMinecraftEnum = lambda: SimpleNamespace(RayFilterType=SimpleNamespace(BothEntitiesAndBlock=3))
        api.GetEngineCompFactory().CreateCamera = lambda level: camera
        api.getEntitiesOrBlockFromRay = lambda *a: [{"entityId":"pig","hitPos":point}]
        with client_modules(api):
            module = importlib.import_module("EnderIOScripts.tools.soul_vial.client")
            with patch.object(module, "clientApi", api):
                for touch in (True,False):
                    args = {}
                    self.assertTrue(module.request_capture(client,args,touch))
                    self.assertTrue(args["cancel"])
                    self.assertEqual(client.sent[-1],(CAPTURE_EVENT,{"target":"pig","point":point}))
                camera.PickFacing.return_value = {"type":"Block"}
                self.assertFalse(module.request_capture(client,{},False))
