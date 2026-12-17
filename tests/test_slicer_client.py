import importlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from client_fixture import client_modules, make_client_screen
from pack_paths import RESOURCES


class SlicerClientTests(unittest.TestCase):
    def open_view(self, platform):
        node, system, api = make_client_screen(platform)
        api.GetTopUINode = Mock(return_value=node)
        system.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        with client_modules(api):
            slicer = importlib.import_module("EnderIOScripts.slice_and_splice.client")
            for path in ("slice_and_splice.client", "machines.client.screen", "machines.client.view",
                         "machines.client.ioconfig.overlay"):
                self.enterContext(patch.object(importlib.import_module("EnderIOScripts." + path), "clientApi", api))
            view = slicer.SlicerView(system, "")
        rules = [{"items": [], "tags": []} for _ in range(6)]
        rules[0]["tags"] = ["c:ingots/soularium"]
        rules[1]["items"] = ["minecraft:zombie_head"]
        view.on_state(dict(open=True, screen=view.screen, session=4, input_rules=rules))
        view.on_push({"screenDef": view.screen})
        view.update()
        return view, node, api

    def test_native_input_on_pc_and_touch(self):
        for platform in (0, 1):
            view, _, _ = self.open_view(platform)
            view.items.GetItemTags = lambda name, aux: ["c:ingots/soularium"] if name == "example:alloy" else []
            view.items.GetItemBasicInfo = lambda *args: {}
            self.assertEqual(view.system.sent[-1][1], dict(session=4, option="ready"))
            view.on_state(dict(open=True, session=3, input_rules=[]))
            for slot, item, aux, count, put, add in (
                (0, "example:alloy", 0, 1, True, False), (1, "example:alloy", 0, 1, False, False),
                (1, "minecraft:skull", 2, 1, True, False), (1, "minecraft:skull", 2, 2, False, False),
                (6, "minecraft:wooden_axe", 0, 1, False, False),
                (6, "minecraft:iron_axe", 0, 1, True, False), (7, "minecraft:shears", 0, 1, True, False),
                (8, "minecraft:iron_axe", 0, 1, False, False), (8, "minecraft:air", 0, 0, True, True),
                (9, "enderio:basic_capacitor", 0, 1, True, False),
            ):
                for method, allowed in ((view.on_put, put), (view.on_add, add)):
                    event = dict(collectionType=view.collection, collectionName=view.title, collectionIndex=slot,
                                 itemDict=dict(newItemName=item, newAuxValue=aux, count=count))
                    method(event)
                    self.assertEqual(not event.get("cancel"), allowed, (platform, item, slot, method.__name__))
            view.state["delivering"] = True
            for method in (view.on_put, view.on_add, view.on_remove):
                mine = dict(collectionType=view.collection, collectionName=view.title, collectionIndex=8)
                other = dict(mine, collectionName="Another machine")
                method(mine)
                method(other)
                self.assertTrue(mine["cancel"])
                self.assertNotIn("cancel", other)

    def test_progress_and_status_and_io_front(self):
        view, node, _ = self.open_view(1)
        state = dict(session=4, installed=True, energy=1000, capacity=100000, progress=0.25,
                     progress_input="ender_resonator", completed=False, status="active", reasons=["active"],
                     redstone="always_active", position=(1, 64, 2), facing="south", faces={})
        with patch("time.time", return_value=10.0) as clock:
            view.on_state(state)
            clock.return_value += 0.2
            view.on_state(dict(state, progress=0.50))
            view.panel.render_progress(10.3)
            clip = node.GetBaseUIControl("/panel/progress").asImage().SetSpriteClipRatio
            self.assertAlmostEqual(clip.call_args.args[0], 1 - 0.375)
            view.on_state(dict(state, progress=0.50, status="error", reasons=["tools"]))
            view.panel.render_progress(11)
            clip.assert_called_with(0.5)
            self.assertEqual(view.panel.tip_content("progress"), ("进度 50％",))
            self.assertIn("剪刀", view.panel.tip_content("status")[0])
        self.assertEqual(view.panel.io.preview.appearance["entity_identifier"], "enderio:slice_and_splice_io_preview")

    def test_effect_uses_slicer_sound_and_machine_soul_flame(self):
        view, _, api = self.open_view(0)
        factory = api.GetEngineCompFactory()
        factory.CreateGame, factory.CreateCustomAudio, factory.CreateParticleSystem = Mock(), Mock(), Mock()
        factory.CreateGame.return_value.GetCurrentDimension.return_value = 1
        event = dict(pos=[0, 64, 0], dimension=1, particle=[0.1, 64.6, -0.02])
        view.on_effect(dict(event, dimension=2))
        view.on_effect(event)
        factory.CreateCustomAudio.return_value.PlayCustomMusic.assert_called_once_with(
            "enderio.slice_and_splice.slice", (0.5, 64, 0.5), 1.0, 1.0, True)
        factory.CreateParticleSystem.return_value.Create.assert_called_once_with(
            "enderio:machine_soul_flame", tuple(event["particle"]))

    def test_both_machines_use_a_stationary_flame_without_external_molang_inputs(self):
        effect = json.loads((RESOURCES / "particles/machine_soul_flame.json").read_bytes())["particle_effect"]
        slicer, _, api = self.open_view(0)
        with client_modules(api):
            binder = importlib.import_module("EnderIOScripts.soul_binder.client").SoulBinderView
        for machine in (slicer, binder):
            self.assertEqual(machine.effect_particles, (effect["description"]["identifier"],))
        components = effect["components"]
        self.assertEqual(components["minecraft:emitter_shape_point"]["direction"], [0, 1, 0])
        self.assertEqual(components["minecraft:particle_initial_speed"], 0)
        for variable in ("variable.direction", "variable.particle_initial_speed"):
            self.assertNotIn(variable, json.dumps(components))

    def test_layout_matches_java_screen_menu_and_single_slot_buttons(self):
        filename = "ui/enderio_slice_and_splice.json"
        self.assertIn(filename, json.loads((RESOURCES / "ui/_ui_defs.json").read_bytes())["ui_defs"])
        layout = json.loads((RESOURCES / filename).read_bytes())["layout"]
        panel = next(row["panel"] for row in layout["controls"] if "panel" in row)
        entries = {name: v for row in panel["controls"] for name, v in row.items()}
        slots = {v["$slot"]: v for name, v in entries.items() if name.endswith("@enderio_machine.slot")}
        self.assertEqual({i: v["offset"] for i, v in slots.items()},
                         {0: [37, 51], 1: [55, 51], 2: [73, 51], 3: [37, 69], 4: [55, 69],
                          5: [73, 69], 6: [47, 27], 7: [65, 27], 8: [127, 60], 9: [7, 88]})
        self.assertEqual({i for i, v in slots.items() if "$slot_button" in v}, set(range(10)) - {8})
        progress = entries["progress@enderio_common.icon"]
        self.assertEqual((progress["offset"], progress["size"], progress["clip_direction"]),
                         ([98, 61], [24, 16], "left"))
        self.assertFalse(progress["clip_pixelperfect"])

    def test_whole_cursor_stack_uses_native_place_one_action_on_material_slots(self):
        def ui(name):
            return json.loads((RESOURCES / ("ui/" + name + ".json")).read_bytes())

        machine = ui("enderio_machine")
        slicer = ui("enderio_slice_and_splice")
        panel = next(row["panel"] for row in slicer["layout"]["controls"] if "panel" in row)
        material = next(row["material_1@enderio_machine.slot"] for row in panel["controls"]
                        if "material_1@enderio_machine.slot" in row)
        button = material["$slot_button"].split(".")[1] + "@common.container_slot_button_prototype"
        mapped = {row.get("from_button_id"): row["to_button_id"] for row in machine[button]["button_mappings"]}
        for action in ("button.menu_select", "button.menu_secondary_select", "button.menu_ok",
                       "button.controller_select"):
            self.assertEqual(mapped[action], "button.container_take_half_place_one")
        native_controls = [next(iter(row.values())) for row in machine["slot"]["controls"]]
        self.assertEqual([control["$button_ref"] for control in native_controls], ["$slot_button"] * 2)

        view, _, _ = self.open_view(0)
        view.items.GetItemTags = lambda *args: ["c:ingots/soularium"]
        cursor = {"newItemName": "enderio:soularium_ingot", "count": 64}
        # TryPut describes the attempted deposit. Splitting the cursor is the native button's job.
        event = dict(collectionType=view.collection, collectionName=view.title,
                     collectionIndex=material["$slot"], itemDict=dict(cursor, count=1))
        view.on_put(event)
        self.assertNotIn("cancel", event)
        merge = dict(event)
        view.on_add(merge)
        self.assertTrue(merge["cancel"])
        whole_stack = dict(event, itemDict=cursor)
        view.on_put(whole_stack)
        self.assertTrue(whole_stack["cancel"])
