import importlib
from itertools import combinations
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from PIL import Image

from client_fixture import client_modules, make_client_screen
from pack_paths import BEHAVIOR, BLOCK_FILES, RESOURCES


def children(control):
    return {k.split("@")[0]: v for row in control["controls"] for k, v in row.items()}


class MachineLayoutTests(unittest.TestCase):
    def test_bank_bar_exactly_fills_the_screen_track(self):
        ui = json.loads((RESOURCES / "ui/enderio_capacitor_bank.json").read_bytes())
        panel = children(children(ui["layout"])["panel"])
        bar = panel["energy"]
        x, y = bar["offset"]
        width, height = bar["size"]
        self.assertEqual((x, y, width, height), (8, 9, 9, 68))
        self.assertEqual((bar["tiled"], bar["clip_direction"]), ("y", "down"))
        with Image.open(RESOURCES / (panel["background"]["texture"] + ".png")) as bg:
            image = bg.convert("RGB")
            # Opposite bevel corners share the grey track colour. Check each straight edge.
            for j in range(y, y + height):
                self.assertEqual([image.getpixel((i, j)) for i in range(x - 1, x + width + 1)],
                                 [(55, 55, 55)] + [(139, 139, 139)] * width + [(255, 255, 255)])
            for i in range(x, x + width):
                self.assertEqual(image.getpixel((i, y - 1)), (55, 55, 55))
                self.assertEqual(image.getpixel((i, y + height)), (255, 255, 255))

    def test_recipe_images_cover_their_grey_tracks_and_match_hit_areas(self):
        for machine in ("soul_binder", "slice_and_splice", "sag_mill", "alloy"):
            ui = json.loads((RESOURCES / "ui" / ("enderio_%s.json" % machine)).read_bytes())
            panel = children(children(ui["layout"])["panel"])
            textures = RESOURCES / "textures/ui/enderio" / machine
            with Image.open(textures / "progress.png") as progress, Image.open(textures / "background.png") as bg:
                pixels = progress.convert("RGB")
                base = bg.convert("RGB")
                for suffix in (("_left", "_right") if machine == "alloy" else ("",)):
                    x, y = panel["progress" + suffix]["offset"]
                    hit = panel["progress_hit" + suffix]
                    self.assertEqual(hit["offset"], [x, y])
                    self.assertEqual(hit["size"], list(pixels.size))
                    track = {(i, j) for i in range(pixels.width) for j in range(pixels.height)
                             if base.getpixel((x+i, y+j)) == (139, 139, 139)}
                    self.assertEqual(len(track), 71 if machine == "alloy" else 106)
                    self.assertTrue(all(pixels.getpixel(point)[0] > 200 for point in track), machine)

    def test_registered_slots_and_hit_areas_do_not_overlap(self):
        ui = RESOURCES / "ui"
        shared = json.loads((ui / "enderio_machine.json").read_bytes())
        screens = set()
        machines = 0
        for name, path in BLOCK_FILES.items():
            block = json.loads(path.read_bytes())["minecraft:block"]
            container = block["components"].get("netease:block_container")
            if not container:
                continue
            with self.subTest(machine=name):
                machines += 1
                namespace, screen = container["screen_name"].split(".")
                screens.add(namespace)
                doc = json.loads((ui / (namespace + ".json")).read_bytes())
                self.assertIn(screen + "@common.inventory_screen_common", doc)
                self.assertIn("pocket_layout@" + namespace + ".layout", doc)
                layout = children(doc["layout"])
                panel = children(layout["panel"])
                slots = sorted(p["$slot"] for p in panel.values() if "$slot" in p)
                if name.endswith("_capacitor_bank"):
                    self.assertEqual((container["container_size"], slots), (1, []))
                    self.assertEqual(container["hopper"], {"input": False, "output": False})
                else:
                    self.assertEqual(slots, list(range(container["container_size"])))
                self.assertFalse(panel["close_tab"]["visible"])
                self.assertFalse(panel["close_tab_join"]["visible"])
                compact = dict(shared["compact_close_area"], **layout["compact_close_area"])
                self.assertEqual(compact.get("max_size", compact["size"]), layout["panel"]["size"])
                width, height = layout["panel"]["size"]
                close = children(compact)["close"]
                offset = close["offset"]
                if offset == "$compact_offset":
                    offset = compact.get(offset, compact[offset + "|default"])
                x, y = offset
                w, h = close["size"]
                areas = {"close": (width + x - w, y, width + x, y + h)}
                for key, entry in panel.items():
                    slot = "$slot" in entry
                    label = key in ("generation", "efficiency", "soul", "amount", "fluid_name")
                    if not slot and not label and "_hit" not in key and key not in ("status", "redstone", "mode", "io"):
                        continue
                    x, y = entry["offset"]
                    w, h = entry.get("size", shared["slot"]["size"] if slot else (16, 16))
                    areas[key] = (x, y, x + w, y + h)
                for key, (x, y, right, bottom) in areas.items():
                    self.assertTrue(0 <= x < right <= width and 0 <= y < bottom <= panel["inventory"]["offset"][1], key)
                for (left, a), (right, b) in combinations(areas.items(), 2):
                    self.assertTrue(a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (left, right))
        self.assertEqual((machines, len(screens)), (12, 9))

    def test_short_screens_share_the_native_close_button_on_both_platforms(self):
        recipes = json.loads((BEHAVIOR / "modconfigs/enderio_soul_binding.json").read_bytes())
        for platform in (0, 1):
            node, client, api = make_client_screen(platform)
            api.GetTopUINode = Mock(return_value=node)
            client.display = SimpleNamespace(preview_conduit=Mock(return_value=None))
            with client_modules(api):
                for module, name in (("power", "CapacitorBankView"), ("power", "VatView"),
                                     ("power", "SoulEngineView"), ("fluids", "TankView"),
                                     ("stirling", "StirlingView"), ("soul_binder", "SoulBinderView")):
                    with self.subTest(platform=platform, view=name):
                        view_type = getattr(importlib.import_module("EnderIOScripts." + module + ".client"), name)
                        view = view_type(client, "")
                        node.controls["/panel/close_tab"].reset_mock()
                        view.on_state(dict(session=1, open=True, recipes=recipes))
                        view.on_push({"screenDef": view.screen})
                        for size, external in (((320, 204), True), ((320, 180), False), ((320, 240), True)):
                            node.controls["/tooltip_layer"].GetSize.return_value = size
                            view.update()
                            view.panel.get("/close_tab").SetVisible.assert_called_with(external)
                            view.panel.get("/close_tab_join").SetVisible.assert_called_with(external)
                            node.controls["/compact_close_area"].SetVisible.assert_called_with(not external)
