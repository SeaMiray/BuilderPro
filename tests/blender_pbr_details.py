"""Verify Item 16 (PBR shaders & edge bevel) & Item 17 (Solar, Storefront, Apartment, Traditional, Site kit, Irimoya roof)."""

import importlib
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
from extension import inspector, materials

addon.register()
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# 1. Verify upgraded PBR shaders (NAMAKO_KABE, CAST_CONCRETE, TILE, Glass, Solar Panel)
mat_namako = materials.material("Wall", "NAMAKO_KABE")
assert any(n.type == 'TEX_BRICK' for n in mat_namako.node_tree.nodes), "NAMAKO_KABE needs Brick shader node"
assert any(n.type == 'MAPPING' for n in mat_namako.node_tree.nodes), "NAMAKO_KABE needs 45 deg Mapping node"

mat_conc = materials.material("Wall", "CAST_CONCRETE")
assert any(n.type == 'MAP_RANGE' for n in mat_conc.node_tree.nodes), "CAST_CONCRETE needs roughness MapRange"

mat_tile = materials.material("Wall", "TILE")
assert any(n.type == 'MAP_RANGE' for n in mat_tile.node_tree.nodes), "TILE needs tile/mortar roughness MapRange"

mat_glass = materials.material("Glass")
glass_bsdf = mat_glass.node_tree.nodes.get("Principled BSDF")
assert glass_bsdf.inputs["IOR"].default_value > 1.45

mat_solar = materials.material("Solar Panel")
assert any(n.type == 'TEX_BRICK' for n in mat_solar.node_tree.nodes), "Solar Panel needs cell grid"

# 2. Irimoya house + solar panels + traditional details + site kit + edge bevel modifiers
fp_house = addon.create_footprint(scene.collection, Vector((0, 0, 0)), 10.0, 8.0, 1.0, name="IrimoyaFP")
addon.select(bpy.context, fp_house)
assert bpy.ops.builderpro.generate(
    floors=2,
    height=2.8,
    style='IRIMOYA',
    frontage='HOUSE',
    street_finish='NAMAKO_KABE',
    solar_panels=True,
    traditional_details=True,
    site_kit=True,
    edge_bevel_normals=True,
) == {'FINISHED'}
house = bpy.context.object
assert "BuilderPro Bevel" in house.modifiers
assert "BuilderPro WeightedNormal" in house.modifiers
roles = {m.get("builderpro_role") for m in house.data.materials if m is not None}
for expected in ("Solar Panel", "Solar Frame", "Concrete Block", "Fence", "Mailbox", "Deck Board", "Porch Concrete"):
    assert expected in roles, f"Missing role '{expected}' in {roles}"
house_errs = [i for i in inspector.inspect_building(bpy.context, house).issues if i.severity == 'ERROR']
assert not house_errs, f"House Inspector errors: {house_errs}"

# 3. Storefront details
fp_shop = addon.create_footprint(scene.collection, Vector((20, 0, 0)), 8.0, 6.0, 1.0, name="ShopDetFP")
addon.select(bpy.context, fp_shop)
assert bpy.ops.builderpro.generate(
    floors=2,
    frontage='SHOP',
    style='GABLE',
    storefront_details=True,
) == {'FINISHED'}
shop = bpy.context.object
shop_roles = {m.get("builderpro_role") for m in shop.data.materials if m is not None}
assert "Signage" in shop_roles and "Awning Fabric" in shop_roles
shop_errs = [i for i in inspector.inspect_building(bpy.context, shop).issues if i.severity == 'ERROR']
assert not shop_errs, f"Shop Inspector errors: {shop_errs}"

# 4. Apartment details (corridor, steel stairs, mailbox)
fp_apt = addon.create_footprint(scene.collection, Vector((40, 0, 0)), 11.0, 7.0, 1.0, name="AptDetFP")
addon.select(bpy.context, fp_apt)
assert bpy.ops.builderpro.generate(
    floors=3,
    frontage='APARTMENT',
    style='FLAT',
    parapet=0.5,
    apartment_details=True,
) == {'FINISHED'}
apt = bpy.context.object
apt_roles = {m.get("builderpro_role") for m in apt.data.materials if m is not None}
assert "Steel Stairs" in apt_roles and "Mailbox" in apt_roles
apt_errs = [i for i in inspector.inspect_building(bpy.context, apt).issues if i.severity == 'ERROR']
assert not apt_errs, f"Apartment Inspector errors: {apt_errs}"

print("PBR & JAPANESE DETAILS TEST PASSED")
