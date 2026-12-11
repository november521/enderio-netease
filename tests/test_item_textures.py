import json
import unittest

from PIL import Image

from pack_paths import RESOURCES


class ItemTextureTests(unittest.TestCase):
    def test_plant_twigs_have_a_fully_transparent_background_in_the_item_atlas(self):
        item = json.loads((RESOURCES / "netease_items_res/plant_matter_brown.json").read_bytes())["minecraft:item"]
        atlas = json.loads((RESOURCES / "textures/item_texture.json").read_bytes())["texture_data"]
        icon = atlas[item["components"]["minecraft:icon"]]["textures"]
        with Image.open(RESOURCES / (icon + ".png")) as sprite:
            self.assertEqual(sprite.size, (32, 32))
            # NetEase renders even the release texture's alpha=1 white pixels as solid white.
            alpha = sprite.convert("RGBA").getchannel("A")
            self.assertCountEqual(alpha.getcolors(), [(439, 255), (585, 0)])
