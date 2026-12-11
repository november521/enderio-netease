"""Build the native creative slot layout from the ported Java tab entries."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "resource_pack_enderio/ui"


def write(name, data):
    (UI / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def visibility(selected):
    predicate = "((#tab_label_text = '末影接口') or (#tab_label_text = 'itemCategory.name.enderio'))"
    return [{"binding_name": "#tab_label_text"},
            {"binding_type": "view", "source_property_name": predicate if selected else "(not " + predicate + ")",
             "target_property_name": "#visible"}]


def build():
    entries = json.loads((ROOT / "docs/java-creative-order.json").read_text(encoding="utf8"))
    pack = ROOT / "behavior_pack_enderio"
    ids = []
    for folder, kind in (("netease_blocks", "block"), ("netease_items_beh", "item")):
        for file in (pack / folder).glob("*.json"):
            desc = json.loads(file.read_bytes())["minecraft:" + kind]["description"]
            if desc.get("category") == "enderio":
                ids.append(desc["identifier"])
    if sorted(entries) != sorted(set(ids)) or len(ids) != len(entries):
        raise ValueError("Update java-creative-order.json to cover every creative entry exactly once")
    indices = {name: index for index, name in enumerate(sorted(ids))}
    layout = {"namespace": "enderio_creative"}
    for mode, cell, namespace, scroll, parent in (
        ("classic", 18, "crafting", "recipe_book_scroll_panel", "crafting.scroll_panel"),
        ("pocket", 28, "crafting_pocket", "recipe_book_scroll_panel_pocket", "crafting_pocket.scroll_panel_pocket"),
    ):
        # Seed a usable layout before the native screen reports its first measured size.
        initial_columns = 17 if mode == "classic" else 6
        slots = []
        for index, name in enumerate(entries):
            slots.append({"cell_" + str(index) + "@crafting.grid_item_for_recipe_book": {
                "collection_index": indices[name],
                "anchor_from": "top_left", "anchor_to": "top_left",
                "offset": [(index % initial_columns) * cell, (index // initial_columns) * cell]
            }})
        layout[mode] = {"type": "stack_panel", "size": ["100%", "100%c"], "controls": [
            {"native@crafting.scroll_grid_panel": {"bindings": visibility(False)}},
            {"enderio_ordered_slots": {"type": "collection_panel", "collection_name": "recipe_book", "size": ["100%", ((len(entries) + initial_columns - 1) // initial_columns) * cell], "bindings": visibility(True),
                                      "controls": slots}}]}
        # Merge at the vanilla file path. Separate ui_defs in the crafting namespace
        # leave two files defining the same control when the inventory is prebuilt.
        screen_file = "inventory_screen" if mode == "classic" else "inventory_screen_pocket"
        write(screen_file, {"namespace": namespace, scroll + "@" + parent: {
            "$scrolling_content": "enderio_creative." + mode, "$collection_name": "recipe_book"}})
    write("enderio_creative", layout)


if __name__ == "__main__":
    build()
