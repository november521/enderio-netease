"""Ender IO 8.2.14-beta alloy recipes: inputs with counts, result, yield, FE."""

ALLOYS = (
    # black_dye
    ((('#c:dusts/coal', 1), ('minecraft:egg', 1)),
     "minecraft:black_dye", 1, 1000),
    # black_dye_double
    ((('#c:dusts/coal', 2), ('#c:slimeballs', 1)),
     "minecraft:black_dye", 2, 1600),
    # brown_dye_twigs
    ((('enderio:plant_matter_brown', 6), ('minecraft:egg', 1)),
     "minecraft:brown_dye", 1, 1000),
    # brown_dye_twigs_double
    ((('enderio:plant_matter_brown', 12), ('#c:slimeballs', 1)),
     "minecraft:brown_dye", 2, 1600),
    # clear_glass
    ((('#c:glass_blocks/colorless', 1),),
     "enderio:clear_glass", 1, 3200),
    # clear_glass_d_from_base
    ((('enderio:clear_glass', 1), ('#c:gems/amethyst', 4)),
     "enderio:clear_glass_d", 1, 1600),
    # clear_glass_d_from_base_alt
    ((('enderio:clear_glass', 1), ('#c:storage_blocks/amethyst', 1)),
     "enderio:clear_glass_d", 1, 1600),
    # clear_glass_d_from_main
    ((('#c:glass_blocks/colorless', 1), ('#c:gems/amethyst', 4)),
     "enderio:clear_glass_d", 1, 3200),
    # clear_glass_d_from_main_alt
    ((('#c:glass_blocks/colorless', 1), ('#c:storage_blocks/amethyst', 1)),
     "enderio:clear_glass_d", 1, 3200),
    # clear_glass_e_from_base
    ((('enderio:clear_glass', 1), ('#c:dusts/glowstone', 4)),
     "enderio:clear_glass_e", 1, 1600),
    # clear_glass_e_from_base_alt
    ((('enderio:clear_glass', 1), ('minecraft:glowstone', 1)),
     "enderio:clear_glass_e", 1, 1600),
    # clear_glass_e_from_main
    ((('#c:glass_blocks/colorless', 1), ('#c:dusts/glowstone', 4)),
     "enderio:clear_glass_e", 1, 3200),
    # clear_glass_e_from_main_alt
    ((('#c:glass_blocks/colorless', 1), ('minecraft:glowstone', 1)),
     "enderio:clear_glass_e", 1, 3200),
    # conductive_alloy_ingot
    ((('#c:ingots/iron', 1), ('#c:ingots/copper', 1)),
     "enderio:conductive_alloy_ingot", 2, 3200),
    # dark_steel_ingot
    ((('#c:ingots/iron', 1), ('#c:dusts/coal', 1), ('#c:obsidians', 1)),
     "enderio:dark_steel_ingot", 2, 3200),
    # dead_bush
    ((('#minecraft:saplings', 1),),
     "minecraft:deadbush", 1, 500),
    # end_steel_ingot
    ((('#c:end_stones', 1), ('#c:ingots/dark_steel', 1), ('#c:obsidians', 1)),
     "enderio:end_steel_ingot", 2, 6400),
    # ender_pearl
    ((('#c:dusts/ender_pearl', 9),),
     "minecraft:ender_pearl", 1, 2000),
    # energetic_alloy_ingot
    ((('#c:dusts/redstone', 1), ('#c:ingots/conductive_alloy', 1), ('#c:ingots/gold', 1)),
     "enderio:energetic_alloy_ingot", 2, 4800),
    # fused_quartz
    ((('#c:gems/quartz', 4),),
     "enderio:fused_quartz", 1, 6400),
    # fused_quartz_alt
    ((('#c:storage_blocks/quartz', 1),),
     "enderio:fused_quartz", 1, 6400),
    # fused_quartz_d_from_base
    ((('enderio:fused_quartz', 1), ('#c:gems/amethyst', 4)),
     "enderio:fused_quartz_d", 1, 3200),
    # fused_quartz_d_from_base_alt
    ((('enderio:fused_quartz', 1), ('#c:storage_blocks/amethyst', 1)),
     "enderio:fused_quartz_d", 1, 3200),
    # fused_quartz_d_from_main
    ((('#c:gems/quartz', 4), ('#c:gems/amethyst', 4)),
     "enderio:fused_quartz_d", 1, 6400),
    # fused_quartz_d_from_main_alt
    ((('#c:gems/quartz', 4), ('#c:storage_blocks/amethyst', 1)),
     "enderio:fused_quartz_d", 1, 6400),
    # fused_quartz_d_from_storage
    ((('#c:storage_blocks/quartz', 1), ('#c:gems/amethyst', 4)),
     "enderio:fused_quartz_d", 1, 6400),
    # fused_quartz_d_from_storage_alt
    ((('#c:storage_blocks/quartz', 1), ('#c:storage_blocks/amethyst', 1)),
     "enderio:fused_quartz_d", 1, 6400),
    # fused_quartz_e_from_base
    ((('enderio:fused_quartz', 1), ('#c:dusts/glowstone', 4)),
     "enderio:fused_quartz_e", 1, 3200),
    # fused_quartz_e_from_base_alt
    ((('enderio:fused_quartz', 1), ('minecraft:glowstone', 1)),
     "enderio:fused_quartz_e", 1, 3200),
    # fused_quartz_e_from_main
    ((('#c:gems/quartz', 4), ('#c:dusts/glowstone', 4)),
     "enderio:fused_quartz_e", 1, 6400),
    # fused_quartz_e_from_main_alt
    ((('#c:gems/quartz', 4), ('minecraft:glowstone', 1)),
     "enderio:fused_quartz_e", 1, 6400),
    # fused_quartz_e_from_storage
    ((('#c:storage_blocks/quartz', 1), ('#c:dusts/glowstone', 4)),
     "enderio:fused_quartz_e", 1, 6400),
    # fused_quartz_e_from_storage_alt
    ((('#c:storage_blocks/quartz', 1), ('minecraft:glowstone', 1)),
     "enderio:fused_quartz_e", 1, 6400),
    # green_dye_clippings
    ((('enderio:plant_matter_green', 6), ('minecraft:egg', 1)),
     "minecraft:green_dye", 1, 1000),
    # green_dye_double_clippings
    ((('enderio:plant_matter_green', 12), ('#c:slimeballs', 1)),
     "minecraft:green_dye", 2, 1600),
    # industrial_insulation
    ((('#c:dusts/lapis', 1), ('#minecraft:wool', 1), ('#enderio:insulation_metals', 1)),
     "enderio:industrial_insulation", 1, 3200),
    # photovoltaic_plate
    ((('enderio:photovoltaic_composite', 2),),
     "enderio:photovoltaic_plate", 1, 5600),
    # pulsating_alloy_ingot
    ((('#c:ingots/iron', 1), ('#c:ender_pearls', 1)),
     "enderio:pulsating_alloy_ingot", 2, 4800),
    # red_dye
    ((('minecraft:beetroot', 1), ('minecraft:clay_ball', 3), ('minecraft:egg', 6)),
     "minecraft:red_dye", 12, 1600),
    # redstone_alloy_ingot
    ((('#c:dusts/redstone', 1), ('#c:ingots/copper', 1)),
     "enderio:redstone_alloy_ingot", 1, 3200),
    # soularium_ingot
    (((('minecraft:soul_sand', 'minecraft:soul_soil'), 1), ('#c:ingots/gold', 1)),
     "enderio:soularium_ingot", 1, 5600),
    # vibrant_alloy_ingot
    ((('#c:ingots/energetic_alloy', 1), ('#c:ender_pearls', 1), ('#c:dusts/glowstone', 1)),
     "enderio:vibrant_alloy_ingot", 2, 5600),
    # dark_steel_ingot_with_coal
    ((('#c:ingots/iron', 1), ('minecraft:coal', 2), ('#c:obsidians', 1)),
     "enderio:dark_steel_ingot", 2, 3200),
)
