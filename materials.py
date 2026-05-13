"""materials.py – Material registry definition.

Defines all tracked raw materials organized by category,
with their trading symbols, Chinese names, and units.
"""

from dataclasses import dataclass
from enum import Enum


class MaterialCategory(str, Enum):
    ENERGY = "energy"
    METALS = "metals"
    AGRICULTURE = "agriculture"
    RARE_EARTH = "rare_earth"


@dataclass(frozen=True)
class MaterialItem:
    symbol: str
    name_en: str
    name_tc: str
    unit: str
    category: MaterialCategory


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

ENERGY_MATERIALS: list[MaterialItem] = [
    MaterialItem(
        symbol="BRENT",
        name_en="Brent Crude Oil",
        name_tc="布蘭特原油",
        unit="USD/barrel",
        category=MaterialCategory.ENERGY,
    ),
    MaterialItem(
        symbol="WTI",
        name_en="WTI Crude Oil",
        name_tc="WTI 原油",
        unit="USD/barrel",
        category=MaterialCategory.ENERGY,
    ),
]

METAL_MATERIALS: list[MaterialItem] = [
    MaterialItem(
        symbol="CU",
        name_en="Copper",
        name_tc="銅",
        unit="USD/tonne",
        category=MaterialCategory.METALS,
    ),
    MaterialItem(
        symbol="ALU",
        name_en="Aluminium",
        name_tc="鋁",
        unit="USD/tonne",
        category=MaterialCategory.METALS,
    ),
    MaterialItem(
        symbol="NI",
        name_en="Nickel",
        name_tc="鎳",
        unit="USD/tonne",
        category=MaterialCategory.METALS,
    ),
    MaterialItem(
        symbol="ZNC",
        name_en="Zinc",
        name_tc="鋅",
        unit="USD/tonne",
        category=MaterialCategory.METALS,
    ),
]

AGRICULTURE_MATERIALS: list[MaterialItem] = [
    MaterialItem(
        symbol="SOYBEAN",
        name_en="Soybean",
        name_tc="黃豆",
        unit="cents/bushel",
        category=MaterialCategory.AGRICULTURE,
    ),
    MaterialItem(
        symbol="WHEAT",
        name_en="Wheat",
        name_tc="小麥",
        unit="cents/bushel",
        category=MaterialCategory.AGRICULTURE,
    ),
    MaterialItem(
        symbol="CORN",
        name_en="Corn",
        name_tc="玉米",
        unit="cents/bushel",
        category=MaterialCategory.AGRICULTURE,
    ),
]

RARE_EARTH_MATERIALS: list[MaterialItem] = [
    MaterialItem(
        symbol="LITHIUM",
        name_en="Lithium Carbonate",
        name_tc="碳酸鋰",
        unit="USD/tonne",
        category=MaterialCategory.RARE_EARTH,
    ),
    MaterialItem(
        symbol="COBALT",
        name_en="Cobalt",
        name_tc="鈷",
        unit="USD/tonne",
        category=MaterialCategory.RARE_EARTH,
    ),
]

MATERIAL_REGISTRY: dict[MaterialCategory, list[MaterialItem]] = {
    MaterialCategory.ENERGY: ENERGY_MATERIALS,
    MaterialCategory.METALS: METAL_MATERIALS,
    MaterialCategory.AGRICULTURE: AGRICULTURE_MATERIALS,
    MaterialCategory.RARE_EARTH: RARE_EARTH_MATERIALS,
}

ALL_MATERIALS: list[MaterialItem] = (
    ENERGY_MATERIALS + METAL_MATERIALS + AGRICULTURE_MATERIALS + RARE_EARTH_MATERIALS
)

SYMBOL_LOOKUP: dict[str, MaterialItem] = {m.symbol: m for m in ALL_MATERIALS}
