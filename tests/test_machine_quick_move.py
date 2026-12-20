import importlib
import json
import sys
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, RESOURCES
from server_fixture import BlockEntityData, Engine


def stack(name, count=1, **data):
    return dict(dict(newItemName=name, count=count, newAuxValue=0), **data)


class QuickMoveTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.server = self.engine.load_server()
        self.addCleanup(self.server.Destroy)
        self.server.events["LoadServerAddonScriptsAfter"]({})
        self.server.factory.GetMinecraftEnum = lambda: SimpleNamespace(ItemPosType=SimpleNamespace(INVENTORY=0))
        self.server.factory.CreateItem = lambda player: self
        self.engine.GetBlockNew = lambda pos, dim: {"name": self.machine.block}
        self.rejected = set()
        self.debit = True

    def open_machine(self, name):
        self.machine = self.server.machines["enderio:" + name]
        self.slots, self.player = {}, {}
        items = self.machine.items
        items.GetItemBasicInfo = lambda *args: {"maxStackSize": 64}
        items.GetContainerItem = lambda pos, slot, dim, full: deepcopy(self.slots.get(slot))
        items.SpawnItemToContainer = self.write
        pos = self.engine.player_feet
        self.data = self.engine.block_entities[0, pos] = BlockEntityData()
        menus = self.server.machine_menus
        menus.open(self.machine, "player", 0, pos)
        self.serial = menus.sessions["player"].serial
        self.action(option="ready")

    def write(self, item, slot, pos, dim):
        if slot in self.rejected:
            return False
        self.slots[slot] = deepcopy(item)
        return True

    def GetPlayerItem(self, area, slot, full=False):
        self.assertEqual(area, 0)
        return deepcopy(self.player.get(slot))

    def SetInvItemNum(self, slot, count):
        if not self.debit:
            return False
        if count:
            self.player[slot]["count"] = count
        else:
            del self.player[slot]
        return True

    def SetPlayerAllItems(self, changes):
        for (area, slot), item in changes.items():
            self.player[slot] = deepcopy(item)
        return True

    def action(self, **args):
        request = dict(__id__="player", session=self.serial, option="quick_move")
        request.update(args)
        self.server.events["MachineMenuAction"](request)

    def move(self, item, slot=9):
        self.player[slot] = deepcopy(item)
        self.action(slot=slot, item=item["newItemName"], aux=item["newAuxValue"], count=item["count"])

    def test_all_machines_split_capacitors(self):
        for name, targets in (("stirling_generator", (1,)), ("alloy_smelter", (4,)), ("sag_mill", (6,)),
                              ("slice_and_splice", (9, 4)), ("soul_binder", (4,))):
            with self.subTest(name=name):
                self.open_machine(name)
                self.move(stack("enderio:basic_capacitor", 64))
                self.assertEqual(self.slots, {target: stack("enderio:basic_capacitor") for target in targets})
                self.assertEqual(self.player[9]["count"], 64 - len(targets))

    def test_fuel_merge_respects_metadata_and_capacity(self):
        self.open_machine("stirling_generator")
        self.slots[0] = stack("minecraft:coal", 60)
        self.move(stack("minecraft:coal", 17, extraId="different"))
        self.assertEqual(self.player[9]["count"], 17)
        self.move(stack("minecraft:coal", 17))
        self.assertEqual(self.slots[0]["count"], 64)
        self.assertEqual(self.player[9]["count"], 13)
        self.move(stack("minecraft:coal", 13))
        self.assertEqual(self.player[9]["count"], 13)

    def furnace(self):
        self.open_machine("alloy_smelter")
        self.machine.native_recipes.furnace = lambda *args: stack("minecraft:glass")
        self.data[self.machine.block] = {"mode": "furnace"}
        self.slots[1] = stack("minecraft:sand", 63)

    def test_alloy_merges_before_first_empty_and_checks_mode(self):
        self.furnace()
        self.slots[3] = stack("minecraft:sand", 9)
        self.move(stack("minecraft:sand", 4))
        self.assertEqual([self.slots[i]["count"] for i in (0, 1, 3)], [3, 64, 9])
        self.assertFalse(self.player)
        self.data[self.machine.block]["mode"] = "alloys"
        self.move(stack("minecraft:sand", 4))
        self.assertEqual(self.player[9]["count"], 4)

    def test_mill_reserve_and_input(self):
        self.open_machine("sag_mill")
        self.move(stack("minecraft:flint", 12))
        self.move(stack("minecraft:rose_bush", 7))
        self.assertEqual(self.slots, {5: stack("minecraft:flint", 12), 0: stack("minecraft:rose_bush", 7)})
        self.assertFalse(self.player)

    def test_slicer_equipment_before_recipe_and_single_slots(self):
        self.open_machine("slice_and_splice")
        axe = stack("minecraft:iron_axe", durability=23, enchantData=[(1, 2)])
        self.move(axe, 0)
        self.move(stack("minecraft:shears"), 1)
        self.move(stack("minecraft:skull", 10, newAuxValue=2), 2)
        self.move(stack("enderio:basic_capacitor", 4))
        self.assertEqual(self.slots, {6: axe, 7: stack("minecraft:shears"), 1: stack("minecraft:skull", newAuxValue=2),
                                      9: stack("enderio:basic_capacitor"), 4: stack("enderio:basic_capacitor")})
        self.assertEqual((self.player[2]["count"], self.player[9]["count"]), (9, 2))

    def test_one_click_per_ingredient_completes_z_logic_grid(self):
        self.open_machine("slice_and_splice")
        tags = {"enderio:soularium_ingot": ["c:ingots/soularium"], "enderio:silicon": ["c:silicon"]}
        self.machine.items.GetItemTags = lambda name, aux: tags.get(name, [])
        self.move(stack("enderio:soularium_ingot", 2), 0)
        self.move(stack("enderio:silicon", 64), 35)
        self.move(stack("minecraft:zombie_head"), 5)
        self.move(stack("minecraft:redstone", 8), 9)
        self.assertEqual(self.player, {35: stack("enderio:silicon", 62), 9: stack("minecraft:redstone", 7)})
        grid = [self.slots[i] for i in range(6)]
        self.assertEqual([item["count"] for item in grid], [1] * 6)
        self.assertEqual(self.machine.recipes.find(grid)["recipe"], "z_logic_controller")

    def test_replaced_source_stops_before_second_slot(self):
        self.open_machine("slice_and_splice")

        def replace_source(item, slot, pos, dim):
            self.player[9] = stack("minecraft:coal")
            return self.write(item, slot, pos, dim)

        self.machine.items.SpawnItemToContainer = replace_source
        self.move(stack("minecraft:rotten_flesh", 2))
        self.assertEqual(self.slots, {3: stack("minecraft:rotten_flesh")})
        self.assertEqual(self.player, {9: stack("minecraft:coal")})

    def test_single_item_stops_at_first_slot_and_occupied_slots_are_skipped(self):
        self.open_machine("slice_and_splice")
        self.move(stack("enderio:basic_capacitor"))
        self.assertEqual(self.slots, {9: stack("enderio:basic_capacitor")})
        self.assertFalse(self.player)
        self.slots[3] = stack("enderio:silicon")
        self.move(stack("minecraft:rotten_flesh", 6))
        self.assertEqual(self.slots[3], stack("enderio:silicon"))
        self.assertEqual(self.slots[5], stack("minecraft:rotten_flesh"))
        self.assertEqual(self.player[9]["count"], 5)
        self.move(self.player[9])
        self.assertEqual(self.player[9]["count"], 5)

    def test_rejected_second_single_slot_keeps_first_and_refunds_one(self):
        self.open_machine("slice_and_splice")
        self.rejected.add(5)
        self.SetPlayerAllItems = Mock(wraps=self.SetPlayerAllItems)
        self.move(stack("minecraft:rotten_flesh", 2))
        self.SetPlayerAllItems.assert_called_once()
        self.assertEqual(self.slots, {3: stack("minecraft:rotten_flesh")})
        self.assertEqual(self.player, {9: stack("minecraft:rotten_flesh")})

    def test_binder_preserves_captured_entity_and_rejects_empty_vials(self):
        self.open_machine("soul_binder")
        with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            from EnderIOScripts.api.soul import Soul
            from EnderIOScripts.tools.soul_vial.inventory import filled_stack
        soul = Soul.of({"identifier":"minecraft:zombie", "CustomName":"Steve"}, "monster", "僵尸")
        vial = filled_stack(soul, 12, 20, "Steve")
        vial["extraId"] = "soul"
        invalid = stack("enderio:soul_vial", newAuxValue=1, userData={"soul": {"value": "Steve"}}, extraId="soul")
        self.move(invalid, 7)
        self.assertEqual(self.player.pop(7), invalid)
        self.assertFalse(self.slots)
        self.move(stack("enderio:soul_vial"), 6)
        self.move(vial, 8)
        self.move(stack("enderio:z_logic_controller", 20), 35)
        self.assertEqual(self.slots, {0: vial, 1: stack("enderio:z_logic_controller")})
        self.assertEqual(self.server.souls.get_vial_soul(self.slots[0]).entity_tag, soul.entity_tag)
        self.assertEqual(self.player, {6: stack("enderio:soul_vial"), 35: stack("enderio:z_logic_controller", 19)})

    def test_quick_move_does_not_accept_a_container_write_that_loses_the_soul(self):
        self.open_machine("soul_binder")
        from EnderIOScripts.api.soul import Soul
        from EnderIOScripts.tools.soul_vial.inventory import filled_stack
        source = filled_stack(Soul.of({"identifier": "minecraft:pig", "Variant": 4}), 8, 10, None)
        def strip_metadata(value, slot, pos, dim):
            damaged = deepcopy(value)
            damaged.pop("userData", None)
            return self.write(damaged, slot, pos, dim)
        self.machine.items.SpawnItemToContainer = strip_metadata
        self.move(source)
        self.assertFalse(self.slots.get(0, {}).get("count"))
        self.assertEqual(self.player, {9: source})

    def test_native_debit_returning_success_without_changing_count_cannot_duplicate_items(self):
        self.open_machine("sag_mill")
        self.SetInvItemNum = Mock(return_value=True)
        self.move(stack("minecraft:flint", 6))
        self.assertFalse(self.slots)
        self.assertEqual(self.player, {9: stack("minecraft:flint", 6)})

    def test_partial_player_debit_is_refunded_before_insertion(self):
        self.open_machine("sag_mill")
        def debit_one(slot, count):
            self.player[slot]["count"] -= 1
            return accepted
        self.SetInvItemNum = debit_one
        for accepted in (True, False):
            with self.subTest(accepted=accepted):
                self.move(stack("minecraft:flint", 6))
                self.assertFalse(self.slots)
                self.assertEqual(self.player, {9: stack("minecraft:flint", 6)})

    def test_native_readback_preserves_utf8_names_and_enchantment_pairs(self):
        self.open_machine("sag_mill")
        original = stack("minecraft:flint", 6, customTips="磨珠", customName="燧石",
                         enchantData=[(22, 1)], modEnchantData=[("test:example", 2)])
        def native_strings(value, slot, pos, dim):
            if not value:
                return self.write(value, slot, pos, dim)
            stored = dict(value, customTips=value["customTips"].encode("utf8"),
                          customName=value["customName"].encode("utf8"),
                          enchantData=[[22, 1]], modEnchantData=[["test:example", 2]])
            return self.write(stored, slot, pos, dim)
        self.machine.items.SpawnItemToContainer = native_strings
        self.move(original)
        self.assertEqual(self.slots[5]["count"], 6)
        self.assertFalse(self.player)

    def test_failed_or_partial_native_extraction_only_offers_the_actual_debit(self):
        self.open_machine("sag_mill")
        self.slots[1] = stack("minecraft:iron_ingot", 7)
        inv = self.machine.inventory(0, self.engine.player_feet)
        port = self.machine.port(inv, "push")
        self.machine.items.SpawnItemToContainer = Mock(return_value=True)
        self.assertIsNone(port.extract(1, 6))
        def partial(value, slot, pos, dim):
            self.slots[slot] = dict(value, count=5)
            return False
        self.machine.items.SpawnItemToContainer = partial
        self.assertEqual(port.extract(1, 6), stack("minecraft:iron_ingot", 2))
        self.assertEqual(self.slots[1]["count"], 5)

    def test_large_pending_returns_round_trip_and_read_old_unsegmented_data(self):
        self.open_machine("soul_binder")
        inv = self.machine.inventory(0, self.engine.player_feet)
        self.server.CreateEngineItemEntity = Mock(return_value=None)
        key = self.machine.returns_key
        pending = [[0, stack("enderio:soul_vial", userData={"test:label": "村民" * 9000})]]
        self.machine.return_at(inv, 0, pending[0][1])
        self.assertTrue(isinstance(self.data[key], dict))
        self.assertTrue(all(len(s) <= 32000 for s in self.data[key].values()))
        self.machine.retry_returns(self.data, inv)
        self.assertEqual(self.slots.pop(0), pending[0][1])
        self.data[key] = json.dumps(pending)
        self.machine.retry_returns(self.data, inv)
        self.assertEqual(self.slots.pop(0), pending[0][1])

    def test_different_mod_enchantments_do_not_merge(self):
        self.open_machine("stirling_generator")
        self.slots[0] = stack("minecraft:coal", 3, modEnchantData=[("test:heat", 1)])
        self.move(stack("minecraft:coal", 7, modEnchantData=[("test:heat", 2)]))
        self.assertEqual((self.slots[0]["count"], self.player[9]["count"]), (3, 7))

    def test_rejected_write_only_restores_untransferred_items(self):
        self.furnace()
        self.rejected.add(0)
        self.move(stack("minecraft:sand", 4))
        self.assertEqual(self.slots, {1: stack("minecraft:sand", 64)})
        self.assertEqual(self.player, {9: stack("minecraft:sand", 3)})
        self.debit = False
        self.rejected.clear()
        self.move(self.player[9])
        self.assertNotIn(0, self.slots)
        self.assertEqual(self.player[9]["count"], 3)

    def test_partial_write_refunds_only_the_shortfall(self):
        self.open_machine("stirling_generator")
        self.slots[0] = stack("minecraft:coal", 10)

        def short_write(item, slot, pos, dim):
            self.slots[slot] = dict(item, count=12)
            return False

        self.machine.items.SpawnItemToContainer = short_write
        self.move(stack("minecraft:coal", 9))
        self.assertEqual(self.player, {9: stack("minecraft:coal", 7)})
        self.assertEqual(self.slots[0]["count"], 12)

    def test_failed_restore_drops_only_the_debited_capacitor(self):
        self.open_machine("stirling_generator")
        self.rejected.add(1)
        self.SetPlayerAllItems = Mock(return_value=False)
        self.server.CreateEngineItemEntity = Mock()
        self.move(stack("enderio:basic_capacitor", 64))
        self.assertEqual(self.player[9]["count"], 63)
        self.server.CreateEngineItemEntity.assert_called_once_with(
            stack("enderio:basic_capacitor"), 0, self.engine.player_feet)

    def test_stale_locked_and_out_of_bounds_requests(self):
        self.open_machine("soul_binder")
        self.player[0] = stack("enderio:soul_vial", newAuxValue=75)
        request = dict(slot=0, count=1, item="enderio:soul_vial", aux=75)
        for change in (dict(slot=-1), dict(slot=36), dict(slot=False), dict(session=0), dict(__id__="other"),
                       dict(count=2), dict(aux=1), dict(item="minecraft:stone")):
            self.action(**dict(request, **change))
        self.player[0]["userData"] = {"minecraft:item_lock": {"value": 1}}
        self.action(**request)
        self.player[0].pop("userData")
        self.data[self.machine.block] = {"delivery": {"next": 1}}
        self.action(**request)
        self.assertFalse(self.slots)
        self.data.clear()
        self.action(**request)
        self.assertEqual(self.slots[0], stack("enderio:soul_vial", newAuxValue=75))

    def test_desktop_bindings_map_all_source_slots_to_menu(self):
        class Binder:
            BF_ButtonClick, BF_ButtonClickDown = range(2)

            @staticmethod
            def binding(kind, action):
                def decorate(fn):
                    fn.action = action
                    return fn
                return decorate

        self.open_machine("stirling_generator")
        _, system, api = make_client_screen()
        api.GetViewBinderCls = lambda: Binder
        api.GetUIScreenProxyCls = lambda: object
        api.GetEngineCompFactory().CreateItem = lambda _: self
        with client_modules(api):
            proxy = importlib.import_module("EnderIOScripts.machines.client.proxy").MachineScreenProxy()
            view = importlib.import_module("EnderIOScripts.machines.client.view").MachineView(
                system, "", self.machine.screen, "", None)
        view.pushed, view.panel, view.state = True, SimpleNamespace(io=None), {"session": self.serial}
        system.machine_views = {view.screen: view}
        proxy.GetScreenName = lambda: view.screen
        ui = json.loads((RESOURCES / "ui/enderio_machine.json").read_bytes())
        for machine in self.server.machines.values():
            path = RESOURCES / "ui" / (machine.screen.split(".")[0] + ".json")
            self.assertIn('"inventory@enderio_machine.player_inventory"', path.read_text(encoding="utf-8"))
        actions = ui["inventory_button@common.container_slot_button_prototype"]["button_mappings"]
        self.assertEqual([m["from_button_id"] for m in actions if m["to_button_id"] == "$quick_action"],
                         ["button.menu_auto_place"])
        for grid, start, count in (("hotbar", 0, 9), ("backpack", 9, 27)):
            self.assertEqual(len(ui[grid]["controls"]), count)
            for index, control in enumerate(ui[grid]["controls"]):
                slot = start + index
                cell = next(iter(control.values()))
                self.assertEqual(cell["collection_index"], index)
                callback = getattr(proxy, "quick_move_" + str(slot))
                self.assertEqual(cell["$quick_action"], callback.action)
                self.player[slot] = stack("minecraft:coal", 1)
                callback({})
                event, args = system.sent[-1]
                self.assertEqual(args["slot"], slot)
                self.server.events[event](dict(args, __id__="player"))
        self.assertFalse(self.player)
        self.assertEqual(self.slots, {0: stack("minecraft:coal", 36)})
        self.player[35] = stack("minecraft:coal")
        view.panel.io = SimpleNamespace(visible=True)
        proxy.quick_move_35({})
        self.assertEqual(len(system.sent), 36)
