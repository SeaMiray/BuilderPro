"""Deterministic building recipes for mixed residential streets."""

from hashlib import blake2b
from math import radians
from random import Random

from .polygon_roofs import is_convex


KINDS = ("HOUSE", "SHOP", "APARTMENT")
TOWNSCAPES = (
    ('STANDARD', "Mixed street", "Use a mix of roof types and finishes"),
    ('MASUDA', "Masuda-inspired", "Gable-fronted houses and shop houses with front awnings"),
    ('TATSUNO', "Tatsuno-inspired", "Eaves-fronted houses and shop houses with timber lattice"),
)
ROOF_KEYS = frozenset(("style", "parapet", "rain_gutters", "flat_roof_drains",
                       "pitch", "eave", "roof_cover", "gable_end_first"))
LOT_SETTING_KEYS = frozenset(("floors", "street_finish", "style", "roof_cover", "lower_roof_depth",
                              "lower_roof_side", "window_width", "rafter_spacing", "purlin_spacing", "gutter_fall",
                              "gutter_span", "roof_bearings", "drain_supports"))
LOT_IDENTITY_KEYS = frozenset(("kind", "period", "renovated"))
LOT_EDIT_KEYS = LOT_SETTING_KEYS | LOT_IDENTITY_KEYS | {"drainage"}


def street_row(count, width, depth, gap, seed, varied):
    """Return centers, dimensions and setbacks in meters for a centered street row."""
    random = Random(seed)
    widths = [max(4, width * random.uniform(0.75, 1.25)) for _ in range(count)] if varied else [width] * count
    gaps = [gap + random.uniform(0, min(width * 0.18, 1.5)) for _ in range(count - 1)] if varied else [gap] * (count - 1)
    left = -(sum(widths) + sum(gaps)) / 2
    for lot_width, following_gap in zip(widths, [*gaps, 0]):
        lot_depth = max(4, depth * random.uniform(0.84, 1.18)) if varied else depth
        setback = random.choice((0.0, 0.0, 0.4, 0.8, 1.4)) if varied else 0.0
        yield left + lot_width / 2, lot_width, lot_depth, setback
        left += lot_width + following_gap


def recipe(outline, lot_key, seed, era, weights, default, identity=None, street_style="STANDARD",
           lot_edits=None):
    edits = lot_edits or {}
    digest = blake2b(f"{seed}:{lot_key}".encode("utf-8"), digest_size=8).digest()
    random = Random(int.from_bytes(digest, "big"))
    kind, = random.choices(KINDS, weights=weights)
    period = random.choice(("SHOWA", "HEISEI")) if era == "MIXED" else era
    kind = edits.get("kind", kind)
    period = edits.get("period", period)
    renovated = period == "SHOWA" and random.random() < 0.32
    renovated = edits.get("renovated", renovated)
    if identity:
        kind, period, renovated = identity
    if kind == "HOUSE":
        roofs = ("GABLE", "GABLE", "HIP", "SHED") if period == "SHOWA" and not renovated else (
            "GABLE", "HIP", "SHED", "SHED")
        settings = dict(floors=random.choice((1, 2, 2)), height=2.75, bay_width=2.55,
                        window_width=random.choice((1.20, 1.45, 1.60)), frontage="HOUSE",
                        street_finish=random.choice(("PLASTER", "TIMBER")) if period == "SHOWA" and not renovated
                        else random.choice(("PLASTER", "METAL")))
    elif kind == "SHOP":
        roofs = ("GABLE", "SHED", "FLAT")
        settings = dict(floors=random.choice((2, 2, 3)), height=3.1, bay_width=2.8,
                        window_width=1.42, frontage="SHOP", trim=0.13,
                        street_finish="METAL" if renovated else random.choice(("PLASTER", "METAL")))
    else:
        roofs = ("FLAT", "FLAT", "HIP")
        settings = dict(floors=random.choice((2, 3, 3, 4)), height=2.85, bay_width=3.0,
                        window_width=1.72, frontage="APARTMENT", trim=0.16,
                        street_finish="TILE" if period == "HEISEI" or renovated else "PLASTER")
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1]))
    oriented = outline if area >= 0 else outline[::-1]
    options = roofs if "HIP" not in roofs or is_convex(oriented) else tuple(r for r in roofs if r != "HIP")
    style = random.choice(options)
    regional_house = kind != "APARTMENT" and street_style != "STANDARD"
    if regional_house:
        style = "GABLE"
        settings["street_finish"] = "TIMBER" if street_style == "TATSUNO" and period == "SHOWA" else "PLASTER"
        if street_style == "MASUDA":
            settings["lower_roof_depth"] = 0.90
    if style == "FLAT":
        cover = "DEFAULT"
    elif style == "SHED" or renovated or (regional_house and street_style == "MASUDA"):
        cover = "METAL"
    elif period == "SHOWA" or kind == "HOUSE" or regional_house:
        cover = random.choice(("KAWARA_IBUSHI", "KAWARA_GLAZE"))
    else:
        cover = "METAL"
    return (default | settings | {
        "style": style, "parapet": 0.48 if style == "FLAT" else 0.0, "rain_gutters": style != "FLAT",
        "flat_roof_drains": style == "FLAT",
        "pitch": radians(random.choice((23, 27, 30, 33))), "eave": random.choice((0.30, 0.38, 0.44)),
        "roof_cover": cover,
        "rafter_spacing": 0.455 if kind != "APARTMENT" and period == "SHOWA" and not renovated else 0,
        "street_style": street_style if regional_house else "STANDARD",
        "gable_end_first": regional_house and street_style == "MASUDA",
        "era_details": "HEISEI" if period == "HEISEI" or renovated else "SHOWA",
        "seed": random.randrange(2**31),
    }), kind, period, renovated


def apply_lot_edits(settings, edits):
    desired_roof = edits.get("style", settings["style"])
    result = settings.copy()
    if desired_roof != settings["style"]:
        result["parapet"] = 0.48 if desired_roof == "FLAT" else 0
        if desired_roof == "FLAT":
            result["roof_cover"] = "DEFAULT"
        elif settings["style"] == "FLAT":
            result["roof_cover"] = "METAL"
    result.update((key, value) for key, value in edits.items() if key in LOT_SETTING_KEYS)
    if desired_roof != settings["style"] or "drainage" in edits or "lower_roof_depth" in edits:
        enabled = edits.get("drainage", settings["rain_gutters"] or settings["flat_roof_drains"])
        result["rain_gutters"] = enabled and (desired_roof != "FLAT" or result["lower_roof_depth"] > 0)
        result["flat_roof_drains"] = enabled and desired_roof == "FLAT"
    return result
