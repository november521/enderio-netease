"""Ender IO 8.2.14-beta power generation and storage."""
BANK_TIERS = ("enderio:basic_capacitor_bank", "enderio:advanced_capacitor_bank", "enderio:vibrant_capacitor_bank")
BANKS = dict(zip(BANK_TIERS, (500000, 2000000, 4000000)))
BANK_SCREEN = "enderio_capacitor_bank.capacitor_bank_screen"
ENGINE = "enderio:soul_engine"
VAT = "enderio:vat"
ENGINE_SCREEN = "enderio_soul_engine.soul_engine_screen"
VAT_SCREEN = "enderio_vat.vat_screen"
PANELS = {"enderio:energetic_photovoltaic_module": 4,
          "enderio:pulsating_photovoltaic_module": 16,
          "enderio:vibrant_photovoltaic_module": 64}
CONFIG = "modconfigs/enderio_power.json"


def meter_level(energy, capacity, height=1):
    # Each continuous bar has a three-pixel cap at each end.
    return int((energy * (16 * height - 6) + capacity // 2) // capacity)
