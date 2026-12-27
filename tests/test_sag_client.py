import importlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from client_fixture import client_modules, make_client_screen
from pack_paths import BLOCK_FILES, RESOURCES


def machine_state(progress, **changes):
    state = dict(session=12, installed=True, energy=1600, capacity=64000, progress=progress,
                 progress_input=["minecraft:coal", 0], completed=False, status="active", reasons=["active"],
                 redstone="always_active", position=(1, 64, 2), facing="south", faces={},
                 ball_remaining=0.25, ball_data=dict(OutputMultiplier=1.35, BonusMultiplier=1.4, PowerUse=1.13))
    state.update(changes)
    return state


class SagMillClientTests(unittest.TestCase):
    def make_view(self, platform=0):
        node, system, api = make_client_screen(platform)
        api.GetTopUINode = Mock(return_value=node)
        system.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
        with client_modules(api):
            sag = importlib.import_module("EnderIOScripts.sag_mill.client")
            for path in ("sag_mill.client", "machines.client.screen", "machines.client.view",
                         "machines.client.ioconfig.overlay"):
                self.enterContext(patch.object(importlib.import_module("EnderIOScripts." + path), "clientApi", api))
            view = sag.SagMillView(system, "")
        return view, node, api

    @staticmethod
    def open_view(view):
        view.on_state(dict(open=True, session=12, input_rules={"items": ["minecraft:coal"], "tags": ["example:ore"]},
                           ball_items=["minecraft:flint", "enderio:dark_steel_grinding_ball"]))
        view.on_push({"screenDef": view.screen})
        view.update()

    def test_close_clears_ball_and_durability_bar_on_short_screens(self):
        view, node, _ = self.make_view(1)
        self.open_view(view)
        move = node.controls["/compact_close_area/close"].SetFullPosition
        for height, offset in ((166, -56), (180, -8), (160, -56), (178, -8)):
            node.controls["/tooltip_layer"].GetSize.return_value = (320, height)
            view.update()
            move.assert_called_with("x", {"absoluteValue": offset})
            left = 176 + offset - 18
            bottom = (208 - height) / 2 + 4 + 18
            self.assertTrue(bottom <= 37 or (97 <= left and left + 18 <= 121))

    def test_slot_rules_use_current_session_and_retain_native_removal(self):
        for platform in (0, 1):
            view, _, _ = self.make_view(platform)
            self.open_view(view)
            self.assertEqual(view.system.sent[-1][1], {"session": 12, "option": "ready"})
            view.items.GetItemTags = lambda name, aux: ["example:ore"] if name == "example:ore_chunk" else []
            view.on_state(dict(open=True, session=11, input_rules={}, ball_items=[]))
            view.state = {"session": 12, "installed": True}
            for method in (view.on_add, view.on_put):
                for slot, item, count, allow in (
                        (0, "example:ore_chunk", 2, True), (0, "minecraft:coal", 1, True),
                        (0, "minecraft:stick", 1, False), (5, "minecraft:flint", 20, True),
                        (5, "enderio:dark_steel_grinding_ball", 2, True), (5, "minecraft:stick", 1, False),
                        (6, "enderio:basic_capacitor", 1, method == view.on_put),
                        (6, "enderio:basic_capacitor", 2, False), (6, "minecraft:flint", 1, False),
                        (1, "minecraft:coal", 1, False), (4, "minecraft:air", 0, True)):
                    with self.subTest(platform=platform, method=method.__name__, slot=slot, item=item):
                        event = dict(collectionType="netease_container", collectionName="EnderIO SAG Mill",
                                     collectionIndex=slot, itemDict={"newItemName": item, "count": count})
                        method(event)
                        self.assertEqual(not event.get("cancel"), allow)

    def test_delivery_lock_applies_only_to_the_pushed_mill_and_clears_on_recovery(self):
        view, _, _ = self.make_view()
        view.on_state(dict(open=True, session=12, input_rules={"items": ["minecraft:coal"]}))
        view.on_push({"screenDef": view.screen})
        event = dict(collectionType="netease_container", collectionName="EnderIO SAG Mill",
                     collectionIndex=0, itemDict={"newItemName": "minecraft:coal", "count": 1})
        for delivering in (True, False):
            view.on_state(dict(session=12, delivering=delivering))
            for method in (view.on_remove, view.on_put, view.on_add):
                for changes, blocked in (({}, delivering), ({"collectionName": "Other Mill"}, False),
                                         ({"collectionType": "netease_ui_container"}, False)):
                    attempt = dict(event, **changes)
                    method(attempt)
                    self.assertEqual(bool(attempt.get("cancel")), blocked)
        view.on_state(dict(session=12, delivering=True))
        view.on_pop({"screenDef": view.screen})
        view.on_remove(event)
        self.assertFalse(event.get("cancel"))

    def test_panel_shows_paid_progress_and_active_ball_independently_of_the_reserve(self):
        view, node, _ = self.make_view(1)
        self.open_view(view)
        state = machine_state(0.375)
        view.on_state(state)
        node.GetBaseUIControl("/panel/progress").asImage().SetSpriteClipRatio.assert_called_with(0.625)
        node.GetBaseUIControl("/panel/ball_remaining").asImage().SetSpriteClipRatio.assert_called_with(0.75)
        self.assertEqual(view.panel.tip_content("ball"), ("剩余耐久 25％", "半自磨机的磨珠",
                         "主产物产出 135％", "副产物产出 140％", "能量消耗 113％"))
        view.on_state(dict(state, ball_data={}, ball_remaining=0))
        self.assertEqual(view.panel.tip_content("ball"), ("当前没有生效的磨珠",))
        self.assertEqual(view.panel.io.preview.appearance["entity_identifier"], "enderio:sag_mill_io_preview")

    def test_durability_fills_whole_rows_of_the_background_from_the_bottom(self):
        ui = json.loads((RESOURCES / "ui/enderio_sag_mill.json").read_bytes())
        controls = next(row["panel"]["controls"] for row in ui["layout"]["controls"] if "panel" in row)
        layout = {key.split("@")[0]: value for row in controls for key, value in row.items()}
        gauge = layout["ball_remaining"]
        self.assertEqual((gauge["offset"], gauge["size"]), ([142, 39], [4, 16]))
        with Image.open(RESOURCES / (gauge["texture"] + ".png")) as sprite:
            self.assertEqual(sprite.size, (5, 16))
        self.assertFalse(gauge["keep_ratio"])
        self.assertTrue(gauge["fill"])
        self.assertEqual(gauge["clip_direction"], "down")
        self.assertTrue(gauge["clip_pixelperfect"])
        self.assertEqual(layout["progress"]["clip_direction"], "up")
        self.assertFalse(layout["progress"]["clip_pixelperfect"])
        view, node, _ = self.make_view()
        self.open_view(view)
        clip = node.GetBaseUIControl("/panel/ball_remaining").asImage().SetSpriteClipRatio
        for remaining, visible_rows in ((1, 16), (0.90, 14), (0.58, 9), (1.0 / 16, 1), (0.01, 0), (0, 0)):
            view.on_state(machine_state(0, ball_remaining=remaining))
            clip.assert_called_with(1.0 - visible_rows / 16.0)

    def test_arrow_moves_on_render_frames_and_stops_at_confirmed_progress(self):
        view, node, _ = self.make_view()
        self.open_view(view)
        clip = node.GetBaseUIControl("/panel/progress").asImage().SetSpriteClipRatio
        with patch("time.time", return_value=10.0) as clock:
            view.on_state(machine_state(0.2))
            clock.return_value = 10.2
            view.on_state(machine_state(0.4))
            self.assertEqual(view.panel.tip_content("progress"), ("进度 40％",))
            for t, progress in ((10.20, 0.20), (10.25, 0.25), (10.30, 0.30), (10.35, 0.35), (10.40, 0.40),
                                (10.90, 0.40)):
                clock.return_value = t
                view.panel.render_progress()
                self.assertAlmostEqual(clip.call_args.args[0], 1.0 - progress)
            view.on_state(machine_state(0.6))
            self.assertAlmostEqual(clip.call_args.args[0], 0.6)  # Late sample starts at the held 40%.
            clock.return_value = 10.95
            view.on_state(machine_state(0.6, status="disabled", reasons=["redstone"]))
            clip.assert_called_with(0.4)
            clock.return_value = 12.0
            view.panel.render_progress()
            clip.assert_called_with(0.4)
            view.on_state(machine_state(1.0, status="error", reasons=["full"]))
            clip.assert_called_with(0.0)
            view.on_state(machine_state(0.15, progress_input=["minecraft:sand", 0]))
            clip.assert_called_with(0.85)
            view.on_state(machine_state(0.0, status="idle", reasons=["empty"], progress_input=[]))
            clip.assert_called_with(1.0)

    def test_arrow_finishes_and_starts_the_next_batch_without_animating_backwards(self):
        view, node, _ = self.make_view(1)
        self.open_view(view)
        clip = node.GetBaseUIControl("/panel/progress").asImage().SetSpriteClipRatio
        with patch("time.time", return_value=4.0) as clock:
            view.on_state(machine_state(0.75))
            clock.return_value = 4.1
            view.on_state(machine_state(1.0, completed=True, progress_input=[]))
            clock.return_value = 4.2
            view.on_state(machine_state(0.2))
            for t, progress in ((4.25, 0.875), (4.33, 1.0), (4.36, 0.04), (4.40, 0.2)):
                clock.return_value = t
                view.panel.render_progress()
                self.assertAlmostEqual(clip.call_args.args[0], 1.0 - progress)
            clock.return_value = 4.42
            view.on_state(machine_state(0.3, progress_input=["minecraft:gravel", 0]))
            clip.assert_called_with(0.7)
        view.on_pop({"screenDef": view.screen})
        self.assertIsNone(view.panel)

    def test_native_slots_and_screen_assets(self):
        name = "ui/enderio_sag_mill.json"
        self.assertIn(name, json.loads((RESOURCES / "ui/_ui_defs.json").read_bytes())["ui_defs"])
        ui = json.loads((RESOURCES / name).read_bytes())
        block = json.loads(BLOCK_FILES["sag_mill"].read_bytes())["minecraft:block"]
        container = block["components"]["netease:block_container"]
        self.assertEqual(container["screen_name"], ui["namespace"] + ".sag_mill_screen")
        self.assertEqual(container["container_size"], 7)
        controls = next(row["panel"]["controls"] for row in ui["layout"]["controls"] if "panel" in row)
        slots = {value["$slot"]: value["offset"] for row in controls for key, value in row.items()
                 if key.endswith("@enderio_machine.slot")}
        self.assertEqual(slots, {0: [79, 27], 1: [48, 74], 2: [69, 74], 3: [90, 74],
                                 4: [111, 74], 5: [121, 38], 6: [7, 88]})
        for row in controls:
            for value in row.values():
                path = value.get("texture", "")
                if path.startswith("textures/ui/enderio/"):
                    self.assertTrue((RESOURCES / (path + ".png")).is_file(), path)

    def test_working_sound_uses_one_loop_per_block_and_stops_after_activity(self):
        view, _, api = self.make_view()
        factory = api.GetEngineCompFactory()
        factory.CreateGame = Mock()
        factory.CreateGame.return_value.GetCurrentDimension.return_value = 0
        factory.CreateCustomAudio = Mock()
        factory.CreateParticleSystem = Mock()
        audio = factory.CreateCustomAudio.return_value
        audio.PlayCustomMusic.return_value = "sound.1"
        event = dict(pos=(1, 64, 3), dimension=0, particle=(1.5, 64.2, 3.5))
        view.on_effect(event)
        view.on_effect(event)
        audio.PlayCustomMusic.assert_called_once_with("enderio.sag_mill.tumble", (1.5, 64, 3.5), 1.0, 1.0, True)
        for _ in range(50):
            view.update()
        audio.StopCustomMusicById.assert_called_once_with("sound.1", 0)
        view.destroy()
        self.assertFalse(view.sounds)
