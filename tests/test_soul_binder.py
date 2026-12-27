from copy import deepcopy
import importlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, RESOURCES, ROOT
from server_fixture import BlockEntityData, Engine

with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
    from EnderIOScripts.soul_binder import BLOCK
    from EnderIOScripts.soul_binder.machine import experience_cost, STATE
    from EnderIOScripts.api.soul import CONFIG
    from EnderIOScripts.tools.soul_vial import CAPTURED, TEMPLATE_AUX, VIAL
    from EnderIOScripts.soul_binder.recipes import SoulBindingRecipes

CONFIG_DATA = json.loads((BEHAVIOR / CONFIG).read_bytes())
IML_PACK = Path(os.environ.get("IML_BEHAVIOR_PACK", ROOT.parent / "Industrial Mod Lib" /
                               "behavior_packs/industrial_mod_lib"))


def item(name, count=1, aux=0, **kwargs):
    return dict(newItemName=name, newAuxValue=aux, count=count, **kwargs)


class BinderTests(unittest.TestCase):
    def test_each_registered_recipe_has_a_distinct_working_pair(self):
        tags = {"minecraft:emerald": "c:gems/emerald", "enderio:vibrant_crystal": "c:gems/vibrant_crystal"}
        items = SimpleNamespace(GetItemTags=lambda name, aux: [tags[name]] if name in tags else [])
        book = SoulBindingRecipes(CONFIG_DATA, items)
        self.assertEqual(len(book.records), 22)
        for key, recipe in book.records.items():
            with self.subTest(key=key):
                name = recipe["input"].get("item") or next(n for n, tag in tags.items() if tag == recipe["input"]["tag"])
                material = item(name)
                matches = [item(VIAL, aux=aux) for aux in book.souls.templates
                           if book.find(item(VIAL, aux=aux), material) == key]
                self.assertTrue(matches)
                self.assertIsNone(book.find(item(VIAL), material))
                self.assertEqual(book.product(recipe, matches[0], material)["newItemName"], recipe["output"]["id"])
        self.assertIsNone(book.find(item(VIAL, aux=16), item("enderio:z_logic_controller")))
        self.assertIsNone(book.find(item(VIAL, aux=16), item("enderio:farming_station")))
        self.assertEqual(experience_cost(4), 800)
        self.assertEqual(experience_cost(14), 5600)

    def test_all_native_vials_match_the_saved_template_in_every_recipe(self):
        tags = {"minecraft:emerald": "c:gems/emerald", "enderio:vibrant_crystal": "c:gems/vibrant_crystal"}
        items = SimpleNamespace(GetItemTags=lambda name, aux: [tags[name]] if name in tags else [])
        book = SoulBindingRecipes(CONFIG_DATA, items)
        for key, recipe in book.records.items():
            material = item(recipe["input"].get("item") or next(n for n in tags if tags[n] == recipe["input"]["tag"]))
            for name, aux in TEMPLATE_AUX.items():
                with self.subTest(recipe=key, vial=name):
                    native, saved = item(name), item(VIAL, aux=aux)
                    self.assertTrue(book.accepts(0, native))
                    found = book.find(native, material)
                    self.assertEqual(found, book.find(saved, material))
                    if found == key:
                        self.assertEqual(book.product(recipe, native, material), book.product(recipe, saved, material))

    def test_soul_binder_classic_widgets_and_hud_regions(self):
        common = json.loads((RESOURCES / "ui/enderio_machine.json").read_bytes())
        for machine in ("stirling", "soul_binder"):
            ui = json.loads((RESOURCES / ("ui/enderio_%s.json" % machine)).read_bytes())
            panel = next(row["panel"] for row in ui["layout"]["controls"] if "panel" in row)
            controls = {key: value for row in panel["controls"] for key, value in row.items()}
            for name, pos in (("capacitor_arrow", [16, 41]), ("capacitor_hint", [12, 27]),
                              ("capacitor_ghost", [12, 60])):
                self.assertIn(name + "@enderio_machine." + name, controls)
                self.assertEqual(common[name + "@enderio_common.icon"]["offset"], pos)
            self.assertEqual(controls["status@enderio_machine.status_button"]["$status_icon"],
                             "textures/ui/enderio/stirling/status_idle")
            self.assertNotIn("energy_error@enderio_common.icon", controls)
            if machine == "soul_binder":
                self.assertNotIn("title@enderio_common.label", controls)
                digits = controls["xp_level@hud.progress_text_label"]
                self.assertEqual(digits["text_alignment"], "center")
                track = controls["xp_track@hud.empty_progress_bar"]
                bar = controls["xp_bar@hud.full_progress_bar"]
                marks = controls["xp_marks@hud.progress_bar_nub"]
                # Remove the player HUD bindings so the menu controls both values.
                self.assertEqual(bar["bindings"], [])
                self.assertEqual(digits["bindings"], [])
                center = track["offset"][0] + track["size"][0] / 2
                for control in (bar, marks, digits):
                    self.assertEqual(control["offset"][0] + control["size"][0] / 2, center)
                self.assertLess(digits["offset"][1] + digits["size"][1], track["offset"][1])
                self.assertEqual(marks["size"], [55, 5])
                for region in (track, bar):
                    self.assertNotIn("uv", region)
                    self.assertEqual((region["offset"], region["size"]), ([56, 68], [65, 5]))

    def test_native_slots_and_experience_action_on_mouse_and_touch(self):
        ui = json.loads((RESOURCES / "ui/enderio_soul_binder.json").read_bytes())
        panel = next(row["panel"] for row in ui["layout"]["controls"] if "panel" in row)
        slots = [entry["$slot"] for row in panel["controls"] for entry in row.values() if "$slot" in entry]
        self.assertEqual(sorted(slots), list(range(5)))
        for platform in (0, 1):
            node, system, api = make_client_screen(platform)
            api.GetTopUINode = Mock(return_value=node)
            system.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
            with client_modules(api):
                client = importlib.import_module("EnderIOScripts.soul_binder.client")
                for path in ("soul_binder.client", "machines.client.screen", "machines.client.view",
                             "machines.client.ioconfig.overlay"):
                    self.enterContext(patch.object(importlib.import_module("EnderIOScripts." + path), "clientApi", api))
                view = client.SoulBinderView(system, "")
            view.on_state(dict(open=True, session=7, recipes=CONFIG_DATA))
            view.on_push({"screenDef": view.screen})
            view.update()
            view.items.GetItemTags = lambda *args: []
            self.assertTrue(view.accepts(0, item(VIAL, aux=75), False))
            self.assertFalse(view.accepts(0, item(VIAL, aux=CAPTURED), False))
            self.assertFalse(view.accepts(0, item(VIAL), False))
            self.assertFalse(view.accepts(2, item("enderio:frank_n_zombie"), False))
            view.on_state(dict(session=7, installed=True, energy=100, capacity=128000, progress=0.2,
                               progress_input="zombie", completed=False, status="active", reasons=["active"],
                               redstone="always_active", position=(8, 64, 8), facing="north", faces={},
                               xp=400, cost=800, required_level=4))
            get = view.panel.get
            get("/status/icon").asImage().SetSprite.assert_called_with("textures/ui/enderio/stirling/status_active")
            for path in ("/capacitor_hint", "/capacitor_arrow", "/capacitor_ghost"):
                get(path).SetVisible.assert_called_with(False)
            get("/xp_level").asLabel().SetText.assert_called_with("4")
            bar = get("/xp_bar").asImage().SetSpriteClipRatio
            bar.assert_called_with(0.5)
            self.assertEqual(view.panel.tip_content("xp"), ("经验液储量 400 / 10000 mB",
                                                           "配方需求 4 级（800 mB）", "还差 400 mB，点击补充"))
            trigger = view.panel.get("/xp_hit")
            trigger.GetGlobalPosition.return_value = (55, 57)
            trigger.GetSize.return_value = (67, 17)
            view.panel.deposit({})
            self.assertEqual(system.sent[-1][1], {"session": 7, "option": "deposit_xp"})
            for xp, fill in ((0, 0.0), (200, 0.25), (800, 1.0), (10000, 1.0)):
                view.on_state(dict(view.state, xp=xp))
                bar.assert_called_with(1 - fill)
            view.on_state(dict(view.state, required_level=14, cost=5600))
            get("/xp_level").asLabel().SetText.assert_called_with("14")
            self.assertEqual(view.panel.tip_content("xp"), ("经验液储量 10000 / 10000 mB", "配方需求 14 级（5600 mB）"))
            view.on_state(dict(view.state, installed=False, energy=0, capacity=0, xp=10000, cost=0,
                               required_level=0, status="error", reasons=["capacitor"]))
            view.clock = 34
            view.update()
            get("/xp_level").asLabel().SetText.assert_called_with("0")
            self.assertEqual(view.panel.tip_content("xp"), ("经验液储量 10000 / 10000 mB",))
            bar.assert_called_with(1.0)
            get("/status/icon").asImage().SetSprite.assert_called_with("textures/ui/enderio/stirling/status_error")
            for path in ("/capacitor_hint", "/capacitor_arrow", "/capacitor_ghost"):
                get(path).SetVisible.assert_called_with(True)
            get("/capacitor_hint").SetPosition.assert_called_with((12, 39))
            get("/capacitor_arrow").asImage().SetSprite.assert_called_with("textures/ui/enderio/stirling/capacitor_arrow_3")
            get("/close_tab").SetVisible.assert_called_with(True)
            node.controls["/tooltip_layer"].GetSize.return_value = (320, 180)
            view.update()
            get("/close_tab").SetVisible.assert_called_with(False)
            node.controls["/compact_close_area"].SetVisible.assert_called_with(True)

    def test_rebinding_preserves_spawner_components_and_outputs_a_separate_empty_vial(self):
        from test_slicing import Items
        with patch.object(sys, "path", [str(BEHAVIOR)] + sys.path):
            from EnderIOScripts.soul_binder.inventory import BinderInventory
        items = Items()
        book = SoulBindingRecipes(CONFIG_DATA, items)
        material = item("enderio:powered_spawner", userData={"upgrades": {"__type__": 3, "__value__": 17}})
        vial = item(VIAL, aux=22)
        items.slots = [vial, material, item(VIAL, 3), None, item("enderio:basic_capacitor")]
        recipe = book.records[book.find(vial, material)]
        inv = BinderInventory(items, 0, (0, 64, 0))
        output = book.product(recipe, vial, material)
        journal = inv.delivery(output, 2240)
        for step in journal["steps"]:
            self.assertTrue(inv.apply_step(step))
            self.assertTrue(inv.apply_step(step))
        self.assertEqual(items.slots[:3], [None, None, item(VIAL, 4)])
        self.assertEqual(items.slots[3]["userData"]["upgrades"], material["userData"]["upgrades"])
        self.assertEqual(book.souls.get_bound_soul(items.slots[3]).entity_type, "minecraft:enderman")

    def test_journal_replay_recognizes_native_enchantment_pairs_after_json_conversion(self):
        from test_slicing import Items
        from EnderIOScripts.soul_binder.inventory import BinderInventory
        items = Items()
        inv = BinderInventory(items, 0, (0, 64, 0))
        items.slots[:2] = [item(VIAL, aux=22), item("enderio:powered_spawner")]
        product = item("enderio:powered_spawner", enchantData=[(17, 2)], modEnchantData=[("example:hot", 1)])
        journal = inv.delivery(product, 2240)
        data = BlockEntityData()
        self.assertTrue(STATE.save(data, {"delivery": journal}))
        self.assertTrue(inv.apply_step(journal["steps"][2]))
        self.assertTrue(inv.apply_step(STATE.read(data)["delivery"]["steps"][2]))
        self.assertEqual(items.slots[2], product)

    def test_pending_delivery_checks_captured_individual_before_spending_its_bottle(self):
        from test_slicing import Items
        from EnderIOScripts.soul_binder.inventory import BinderInventory
        from EnderIOScripts.tools.soul_vial.inventory import filled_stack
        from EnderIOScripts.api.soul import Soul
        first, second = [filled_stack(Soul.of({"identifier": "minecraft:pig", "Variant": n}), 10, 10, None)
                         for n in (1, 2)]
        items = Items()
        inv = BinderInventory(items, 0, (0, 64, 0))
        items.slots[:2] = [first, item("enderio:broken_spawner")]
        journal = inv.delivery(item("enderio:broken_spawner"), 2240)
        items.slots[0] = second
        self.assertFalse(inv.apply_step(journal["steps"][0]))
        self.assertEqual(items.slots[0], second)
        items.slots[0] = first
        self.assertTrue(inv.apply_step(journal["steps"][0]))
        self.assertTrue(inv.apply_step(journal["steps"][0]))

    def test_real_ports_and_authenticated_xp_payment_finish_blocked_batch_once(self):
        if not IML_PACK.is_dir():
            self.skipTest("Set IML_BEHAVIOR_PACK for the machine integration test")
        engine = Engine()
        server = engine.load_server(IML_PACK)
        self.addCleanup(server.Destroy)
        pos = (8, 64, 8)
        data = engine.block_entities[0, pos] = BlockEntityData()
        engine.GetBlockNew = lambda p, d: {"name": BLOCK if p == pos else "minecraft:air"}
        server.events["LoadServerAddonScriptsAfter"]({})
        machine = server.machines[BLOCK]
        slots = [None] * 5
        def write(stack, slot, p, dim):
            slots[slot] = deepcopy(stack) if stack.get("count") else None
            return True
        machine.items.GetContainerItem = lambda p, slot, dim, full: deepcopy(slots[slot])
        machine.items.GetItemBasicInfo = lambda *args: {"maxStackSize": 64}
        machine.items.GetItemTags = lambda *args: []
        machine.items.SpawnItemToContainer = write
        port = server.iml.get_block_capability(0, pos, "up", "item")
        bad = item(VIAL, aux=CAPTURED, userData={"enderio:soul": {"__value__": "{}"}})
        self.assertEqual(port.insert(0, bad), bad)
        self.assertIsNone(slots[0])
        for stack, rejected in ((bad, True), (item(VIAL, aux=75), False)):
            event = dict(collectionType=machine.collection, collectionIndex=0, playerId="player",
                         x=8, y=64, z=8, itemDict=stack)
            server.events["PlayerTryPutCustomContainerItemServerEvent"](event)
            self.assertEqual(bool(event.get("cancel")), rejected)
        for slot, stack in ((0, item("enderio:soul_vial_zombie", 2)), (1, item("enderio:z_logic_controller", 2)),
                            (4, item("enderio:basic_capacitor", 2))):
            self.assertEqual(port.insert(slot, stack)["count"], 1)
        # A native swap is legal, merging two vials is not. Pending delivery freezes all slots.
        for action, blocked in (("Put", False), ("Add", True), ("Remove", False)):
            attempt = dict(event)
            server.events["PlayerTry%sCustomContainerItemServerEvent" % action](attempt)
            self.assertEqual(bool(attempt.get("cancel")), blocked)
        saved = data[BLOCK]
        data[BLOCK] = {"delivery": {"next": 0}}
        for action in ("Put", "Add", "Remove"):
            attempt = dict(event)
            server.events["PlayerTry%sCustomContainerItemServerEvent" % action](attempt)
            self.assertTrue(attempt.get("cancel"))
        data[BLOCK] = saved
        energy = server.iml.get_block_energy(0, pos, "east")
        self.assertEqual(energy.receive_energy(51200), 51200)
        tick = dict(blockName=BLOCK, dimension=0, posX=8, posY=64, posZ=8)
        machine.on_tick(tick)
        self.assertEqual(STATE.read(data)["energy"], 51200)
        supplied = 0
        if hasattr(server.iml, "get_block_fluid_handler"):
            tank = server.iml.get_block_fluid_handler(0, pos, "up")
            xp = server.iml.create_fluid_stack("enderio:fluid_xp_juice_still", 400)
            self.assertEqual(tank.fill(server.iml.create_fluid_stack("minecraft:water", 400)), 0)
            self.assertEqual(tank.fill(xp, True), 400)
            self.assertEqual(tank.get_fluid_in_tank(0).amount, 0)
            supplied = tank.fill(xp)
            self.assertEqual(supplied, 400)
        player = Mock()
        player.GetPlayerTotalExp.return_value = 80
        player.SetPlayerTotalExp.return_value = True
        server.factory.CreateExp = lambda identity: player
        server.events["ServerBlockUseEvent"](dict(blockName=BLOCK, playerId="player", dimensionId=0, x=8, y=64, z=8))
        session = dict(__id__="player", session=server.messages[-1][2]["session"])
        action = server.events["MachineMenuAction"]
        action(dict(session, option="ready"))
        action(dict(session, session=-1, option="deposit_xp"))
        player.SetPlayerTotalExp.assert_not_called()
        action(dict(session, option="deposit_xp"))
        action(dict(session, option="deposit_xp"))
        player.SetPlayerTotalExp.assert_called_once_with(80 - (800-supplied)//20)
        slots[3] = item("minecraft:stone", 64)
        machine.on_tick(tick)
        state = STATE.read(data)
        self.assertEqual(state["task"]["spent"], 60)
        data[BLOCK] = json.loads(json.dumps(data[BLOCK]))
        action(dict(session, option="redstone", value="never_active"))
        machine.on_tick(tick)
        self.assertEqual(STATE.read(data)["task"]["spent"], 60)
        action(dict(session, option="redstone", value="always_active"))
        for _ in range(855):
            machine.on_tick(tick)
        self.assertEqual(STATE.read(data)["xp"], 800)
        self.assertEqual(STATE.read(data)["energy"], 0)
        self.assertIsNone(slots[2])
        slots[3] = None
        machine.on_tick(tick)
        machine.on_tick(tick)
        self.assertEqual(STATE.read(data)["xp"], 0)
        self.assertEqual(slots[:2], [None, None])
        self.assertEqual([s["newItemName"] for s in slots[2:]], ["enderio:frank_n_zombie", VIAL, "enderio:basic_capacitor"])
        self.assertEqual(port.extract(2, 64)["count"], 1)
