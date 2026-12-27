import json
import unittest

from PIL import Image

from pack_paths import RESOURCES


class ItemTextureTests(unittest.TestCase):
    def test_eio_buckets_share_the_vanilla_shell_and_show_their_own_fluid(self):
        atlas = json.loads((RESOURCES / "textures/item_texture.json").read_bytes())["texture_data"]
        # The 1.21.1 NeoForge mask covers 8, 10 and 6 pixels on consecutive rows.
        surface = {(x, y) for y, start in ((3, 4), (4, 3), (5, 5)) for x in range(start, 16 - start)}
        shells, fills = set(), set()
        for key, entry in atlas.items():
            if not key.startswith("enderio_") or not key.endswith("_bucket"):
                continue
            fluid = key[len("enderio_"):-len("_bucket")]
            with Image.open(RESOURCES / (entry["textures"] + ".png")) as icon:
                self.assertEqual(icon.size, (16, 16))
                pixels = icon.convert("RGBA")
            self.assertEqual(pixels.getchannel("A").getbbox(), (2, 1, 14, 15))
            fills.add(tuple(pixels.getpixel(p) for p in sorted(surface)))
            with Image.open(RESOURCES / ("textures/blocks/" + fluid + "_still.png")) as frame:
                r, g, b, a = frame.convert("RGBA").getpixel((8, 4))
            expected = tuple(round((c * a + 114 * (255 - a)) / 255) for c in (r, g, b))
            self.assertEqual(pixels.getpixel((8, 4)), expected + (255,), fluid)
            for point in surface:
                pixels.putpixel(point, (0, 0, 0, 0))
            shells.add(pixels.tobytes())
        self.assertEqual((len(shells), len(fills)), (1, 11))

    def test_vial_fill_under_glass_preserves_the_silhouette_and_contents(self):
        icons = RESOURCES / "textures/items"
        with Image.open(icons / "soul_vial.png") as empty, Image.open(icons / "soul_vial_filled.png") as full:
            base, layer = empty.convert("RGBA"), full.convert("RGBA")
            self.assertNotEqual(base.tobytes(), layer.tobytes())
            result = Image.alpha_composite(layer, base)
            self.assertEqual(result.getchannel("A").tobytes(), layer.getchannel("A").tobytes())
            for xy in ((x, y) for x in range(base.width) for y in range(base.height)):
                glass = base.getpixel(xy)
                if glass[3] == 0:
                    self.assertEqual(result.getpixel(xy), layer.getpixel(xy))
                elif glass[3] == 255:
                    self.assertEqual(result.getpixel(xy), glass)

    def test_soul_binding_tokens_have_no_stray_pixels(self):
        atlas = json.loads((RESOURCES / "textures/item_texture.json").read_bytes())["texture_data"]
        for token in ("animal_token", "monster_token", "player_token"):
            with self.subTest(token=token):
                icon = atlas["enderio_" + token]["textures"]
                with Image.open(RESOURCES / (icon + ".png")) as sprite:
                    self.assertEqual(sprite.size, (32, 32))
                    alpha = sprite.convert("RGBA").getchannel("A")
                    self.assertEqual(alpha.getbbox(), (4, 4, 28, 28))
                    self.assertCountEqual(alpha.getcolors(), [(448, 255), (576, 0)])

    def test_plant_twigs_have_a_fully_transparent_background_in_the_item_atlas(self):
        item = json.loads((RESOURCES / "netease_items_res/plant_matter_brown.json").read_bytes())["minecraft:item"]
        atlas = json.loads((RESOURCES / "textures/item_texture.json").read_bytes())["texture_data"]
        icon = atlas[item["components"]["minecraft:icon"]]["textures"]
        with Image.open(RESOURCES / (icon + ".png")) as sprite:
            self.assertEqual(sprite.size, (32, 32))
            # NetEase renders even the release texture's alpha=1 white pixels as solid white.
            alpha = sprite.convert("RGBA").getchannel("A")
            self.assertCountEqual(alpha.getcolors(), [(439, 255), (585, 0)])
