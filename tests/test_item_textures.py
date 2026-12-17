import json
import unittest

from PIL import Image

from pack_paths import RESOURCES


class ItemTextureTests(unittest.TestCase):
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
