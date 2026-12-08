"""Procedural PBR material library and facade finish shaders for BuilderPro."""

import bpy

from . import lighting


PALETTE = {
    "Wall": (0.54, 0.45, 0.35, 1),
    "Reveal": (0.42, 0.35, 0.29, 1),
    "Vent Recess": (0.036, 0.035, 0.033, 1),
    "Soffit": (0.67, 0.63, 0.56, 1),
    "Rake Soffit": (0.67, 0.63, 0.56, 1),
    "Soffit Fascia": (0.25, 0.23, 0.20, 1),
    "Soffit Vent Recess": (0.037, 0.039, 0.04, 1),
    "Frame": (0.095, 0.078, 0.065, 1),
    "Glass": (0.27, 0.38, 0.42, 1),
    "Roof": (0.15, 0.16, 0.17, 1),
    "Slate Course": (0.22, 0.24, 0.25, 1),
    "Rake Board": (0.23, 0.14, 0.08, 1),
    "Verge Flashing": (0.24, 0.27, 0.28, 1),
    "Parapet Coping": (0.28, 0.30, 0.31, 1),
    "Foundation": (0.37, 0.36, 0.34, 1),
    "Foundation Joint": (0.034, 0.032, 0.03, 1),
    "Foundation Flashing": (0.16, 0.151, 0.14, 1),
    "Floor": (0.31, 0.26, 0.21, 1),
    "Trim": (0.22, 0.20, 0.18, 1),
    "Edge Trim": (0.26, 0.21, 0.16, 1),
    "Facade Band": (0.24, 0.18, 0.135, 1),
    "Band Flashing": (0.19, 0.166, 0.147, 1),
    "Porch Concrete": (0.36, 0.345, 0.32, 1),
    "Porch Tile": (0.48, 0.435, 0.375, 1),
    "Deck Board": (0.30, 0.177, 0.097, 1),
    "Deck Frame": (0.15, 0.106, 0.072, 1),
    "Deck Footing": (0.43, 0.419, 0.394, 1),
    "Deck Fascia": (0.23, 0.138, 0.083, 1),
    "Support": (0.42, 0.37, 0.31, 1),
    "Support Footing": (0.42, 0.41, 0.38, 1),
    "Partition": (0.65, 0.60, 0.51, 1),
    "Gutter": (0.17, 0.155, 0.14, 1),
    "Downspout": (0.22, 0.20, 0.17, 1),
    "Gutter Fitting": (0.16, 0.145, 0.13, 1),
    "Entry Door": (0.16, 0.105, 0.073, 1),
    "Service Door": (0.26, 0.27, 0.23, 1),
    "Service Door Canopy": (0.23, 0.25, 0.25, 1),
    "House Shutter": (0.35, 0.38, 0.37, 1),
    "Window Sill Flashing": (0.32, 0.35, 0.34, 1),
    "Balcony Slab": (0.38, 0.38, 0.35, 1),
    "Balcony Waterproofing": (0.34, 0.35, 0.36, 1),
    "Balcony Parapet": (0.48, 0.43, 0.36, 1),
    "Balcony Coping": (0.27, 0.31, 0.32, 1),
    "Balcony Rail": (0.22, 0.26, 0.27, 1),
    "Balcony Glass": (0.42, 0.56, 0.61, 1),
    "Balcony Drain": (0.11, 0.12, 0.12, 1),
    "Canopy": (0.22, 0.29, 0.23, 1),
    "Roof Seam": (0.115, 0.134, 0.139, 1),
    "Valley Flashing": (0.13, 0.15, 0.152, 1),
    "Shutter Guide": (0.15, 0.085, 0.045, 1),
    "Metal Awning": (0.18, 0.20, 0.20, 1),
    "Lower Roof": (0.16, 0.17, 0.18, 1),
    "Dormer Wall": (.63, .57, .46, 1),
    "Dormer Casing": (.79, .76, .68, 1),
    "Dormer Roof": (.18, .19, .21, 1),
    "Rooftop Penthouse": (.52, .53, .52, 1),
    "Rooftop Vent Chase": (.62, .61, .57, 1),
    "Concrete Canopy": (.56, .55, .51, 1),
    "Garage Slab": (.40, .39, .35, 1),
    "Garage Guide": (.46, .48, .47, 1),
    "Garage Shutter": (.33, .36, .35, 1),
    "Garage Interior": (.17, .17, .15, 1),
    "Interior Wall": (.78, .75, .69, 1),
    "Stairs": (.34, .23, .14, 1),
    "Solar Panel": (0.04, 0.07, 0.16, 1),
    "Solar Frame": (0.58, 0.60, 0.62, 1),
    "Signage": (0.86, 0.84, 0.78, 1),
    "Awning Fabric": (0.56, 0.16, 0.13, 1),
    "Steel Stairs": (0.20, 0.22, 0.24, 1),
    "Concrete Block": (0.44, 0.43, 0.41, 1),
    "Fence": (0.18, 0.19, 0.20, 1),
    "Carport Roof": (0.24, 0.34, 0.42, 1),
    "Mailbox": (0.22, 0.24, 0.25, 1),
    "Namako Plaster": (0.86, 0.85, 0.82, 1),
    "Namako Tile": (0.10, 0.11, 0.12, 1),
    **{role: vals[0] for role, vals in lighting.LIGHTING_PALETTE.items()},
}

CONSTRUCTION_FINISHES = (
    ('SHIKKUI', 'Shikkui plaster', (.70, .64, .54, 1), (.82, .77, .65, 1), .78),
    ('FIBER_CEMENT', 'Fiber cement siding', (.50, .53, .50, 1), (.62, .64, .59, 1), .63),
    ('LAP_PAINT', 'Painted lap siding', (.47, .54, .57, 1), (.61, .67, .68, 1), .61),
    ('PREFAB_PANEL', 'Prefab panel', (.63, .62, .59, 1), (.75, .74, .70, 1), .50),
    ('ALC_BOARD', 'ALC panel', (.63, .59, .51, 1), (.73, .68, .59, 1), .72),
    ('CAST_CONCRETE', 'Exposed concrete', (.47, .46, .43, 1), (.61, .60, .56, 1), .70),
)

FINISHES = {
    "PLASTER": ((0.62, 0.52, 0.38, 1), (0.77, 0.68, 0.55, 1), 0.72),
    "TIMBER": ((0.24, 0.13, 0.077, 1), (0.44, 0.28, 0.17, 1), 0.58),
    "METAL": ((0.34, 0.37, 0.35, 1), (0.48, 0.52, 0.49, 1), 0.43),
    "TILE": ((0.44, 0.32, 0.25, 1), (0.62, 0.49, 0.39, 1), 0.62),
    "PORCH_TILE": ((0.42, 0.38, 0.33, 1), (0.54, 0.49, 0.42, 1), 0.76),
    "NAMAKO_KABE": ((0.10, 0.11, 0.12, 1), (0.86, 0.85, 0.82, 1), 0.55),
    **{key: (dark, light, rough) for key, _, dark, light, rough in CONSTRUCTION_FINISHES},
}

METAL_ROLES = (
    "Roof Seam", "Valley Flashing", "Band Flashing", "Foundation Flashing", "Parapet Coping",
    "Verge Flashing", "Balcony Coping", "Balcony Rail", "Window Sill Flashing", "House Shutter",
    "Solar Frame", "Steel Stairs", "Fence",
)


def _socket(node, *names):
    for name in names:
        sock = node.inputs.get(name)
        if sock is not None:
            return sock
    return None


def _roughness_map(nodes, links, fac_out, lo, hi):
    rng = nodes.new('ShaderNodeMapRange')
    rng.inputs['To Min'].default_value = lo
    rng.inputs['To Max'].default_value = hi
    links.new(fac_out, rng.inputs['Value'])
    return rng.outputs['Result']


def wall_finish(mat, shader, finish):
    dark, light, roughness = FINISHES[finish]
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    uv = nodes.new('ShaderNodeTexCoord').outputs['UV']
    rough_out = None
    bump_invert = False
    bump_strength = 0.25

    if finish in ("TILE", "PORCH_TILE"):
        pattern = nodes.new('ShaderNodeTexBrick')
        pattern.inputs['Scale'].default_value = 1
        pattern.inputs['Brick Width'].default_value = 0.30 if finish == "PORCH_TILE" else 0.22
        pattern.inputs['Row Height'].default_value = 0.30 if finish == "PORCH_TILE" else 0.065
        if finish == "PORCH_TILE":
            pattern.offset = 0
        pattern.inputs['Mortar Size'].default_value = 0.003
        pattern.inputs['Color1'].default_value = dark
        pattern.inputs['Color2'].default_value = light
        pattern.inputs['Mortar'].default_value = (0.23, 0.21, 0.18, 1)
        color, relief = pattern.outputs["Color"], pattern.outputs["Fac"]
        links.new(uv, pattern.inputs["Vector"])
        rough_out = _roughness_map(nodes, links, relief, 0.36, 0.88)
        bump_invert = True
    elif finish == "NAMAKO_KABE":
        mapping = nodes.new('ShaderNodeMapping')
        mapping.inputs['Rotation'].default_value = (0.0, 0.0, 0.78539816)
        links.new(uv, mapping.inputs['Vector'])
        pattern = nodes.new('ShaderNodeTexBrick')
        pattern.inputs['Scale'].default_value = 3.2
        pattern.inputs['Brick Width'].default_value = 0.35
        pattern.inputs['Row Height'].default_value = 0.35
        pattern.inputs['Mortar Size'].default_value = 0.06
        pattern.inputs['Color1'].default_value = dark
        pattern.inputs['Color2'].default_value = dark
        pattern.inputs['Mortar'].default_value = light
        links.new(mapping.outputs['Vector'], pattern.inputs['Vector'])
        color, relief = pattern.outputs['Color'], pattern.outputs['Fac']
        rough_out = _roughness_map(nodes, links, relief, 0.28, 0.82)
        bump_strength = 0.45
    elif finish in ("CAST_CONCRETE", "PREFAB_PANEL", "ALC_BOARD"):
        pattern = nodes.new('ShaderNodeTexBrick')
        pattern.inputs['Scale'].default_value = 1.0
        pattern.inputs['Brick Width'].default_value = 1.8 if finish == "CAST_CONCRETE" else 0.91
        pattern.inputs['Row Height'].default_value = 0.9 if finish == "CAST_CONCRETE" else 2.7
        pattern.offset = 0.0
        pattern.inputs['Mortar Size'].default_value = 0.004
        pattern.inputs['Color1'].default_value = dark
        pattern.inputs['Color2'].default_value = light
        pattern.inputs['Mortar'].default_value = (0.24, 0.24, 0.22, 1)
        links.new(uv, pattern.inputs["Vector"])
        grain = nodes.new('ShaderNodeTexNoise')
        grain.inputs['Scale'].default_value = 28.0
        grain.inputs['Detail'].default_value = 6.0
        links.new(uv, grain.inputs['Vector'])
        mix = nodes.new('ShaderNodeMix')
        mix.data_type = 'RGBA'
        mix.inputs['Factor'].default_value = 0.22
        links.new(pattern.outputs['Color'], mix.inputs[6])
        links.new(grain.outputs['Fac'], mix.inputs[7])
        color = mix.outputs[2]
        relief = pattern.outputs['Fac']
        rough_out = _roughness_map(nodes, links, grain.outputs['Fac'], max(0.35, roughness - 0.14), min(0.95, roughness + 0.12))
    elif finish in ("SHIKKUI", "PLASTER", "FIBER_CEMENT", "LAP_PAINT"):
        pattern = nodes.new('ShaderNodeTexNoise')
        pattern.inputs['Scale'].default_value = 42.0 if finish in ("SHIKKUI", "PLASTER") else 14.0
        pattern.inputs['Detail'].default_value = 8.0
        links.new(uv, pattern.inputs["Vector"])
        relief = pattern.outputs['Fac']
        ramp = nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].color = dark
        ramp.color_ramp.elements[1].color = light
        links.new(relief, ramp.inputs['Fac'])
        color = ramp.outputs['Color']
        rough_out = _roughness_map(nodes, links, relief, max(0.30, roughness - 0.10), min(0.95, roughness + 0.10))
        bump_strength = 0.30 if finish in ("SHIKKUI", "PLASTER") else 0.22
    else:
        pattern = nodes.new('ShaderNodeTexWave')
        pattern.bands_direction = 'Y' if finish == "TIMBER" else 'X'
        pattern.inputs['Scale'].default_value = 2.8 if finish == "TIMBER" else 1.7
        links.new(uv, pattern.inputs["Vector"])
        relief = pattern.outputs['Fac']
        ramp = nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].color = dark
        ramp.color_ramp.elements[1].color = light
        links.new(relief, ramp.inputs['Fac'])
        color = ramp.outputs['Color']
        rough_out = _roughness_map(nodes, links, relief, max(0.20, roughness - 0.12), min(0.85, roughness + 0.12))
        if finish == "METAL":
            shader.inputs['Metallic'].default_value = 0.78

    links.new(color, shader.inputs["Base Color"])
    bump = nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = bump_strength
    bump.inputs['Distance'].default_value = 0.002
    bump.invert = bump_invert
    links.new(relief, bump.inputs['Height'])
    links.new(bump.outputs['Normal'], shader.inputs['Normal'])
    if rough_out is not None:
        links.new(rough_out, shader.inputs['Roughness'])
    else:
        shader.inputs['Roughness'].default_value = roughness
    mat.diffuse_color = light


def material(role, finish="DEFAULT"):
    if role == "Wall" and finish == "NAMAKO_KABE":
        name = "BuilderPro · Wall · Namako_Kabe"
    else:
        finish = finish if role == "Wall" else "PORCH_TILE" if role == "Porch Tile" else "DEFAULT"
        name = f"BuilderPro · {role}"
        if role == "Wall" and finish != "DEFAULT":
            name = f"{name} · {finish.title()}"
    existing = bpy.data.materials.get(name)
    if existing and existing.get("builderpro_role") == role:
        return existing
    mat = bpy.data.materials.new(name)
    mat["builderpro_role"] = role
    mat.diffuse_color = PALETTE[role]
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = PALETTE[role]
    if role in ("Glass", "Balcony Glass", "Carport Roof"):
        if sock := _socket(shader, "Transmission Weight", "Transmission"):
            sock.default_value = 0.88 if role != "Carport Roof" else 0.70
        shader.inputs["Roughness"].default_value = 0.08 if role != "Carport Roof" else 0.22
        if sock := _socket(shader, "IOR"):
            sock.default_value = 1.52
        if sock := _socket(shader, "Coat Weight", "Clearcoat"):
            sock.default_value = 0.40
        if sock := _socket(shader, "Coat Roughness", "Clearcoat Roughness"):
            sock.default_value = 0.05
    if role in METAL_ROLES:
        shader.inputs["Metallic"].default_value = 0.68
        shader.inputs["Roughness"].default_value = 0.42
    if role == "Solar Panel":
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        uv = nodes.new('ShaderNodeTexCoord').outputs['UV']
        brick = nodes.new('ShaderNodeTexBrick')
        brick.inputs['Scale'].default_value = 4.0
        brick.inputs['Brick Width'].default_value = 0.25
        brick.inputs['Row Height'].default_value = 0.25
        brick.inputs['Mortar Size'].default_value = 0.015
        brick.inputs['Color1'].default_value = (0.04, 0.08, 0.18, 1)
        brick.inputs['Color2'].default_value = (0.05, 0.09, 0.21, 1)
        brick.inputs['Mortar'].default_value = (0.55, 0.58, 0.62, 1)
        links.new(uv, brick.inputs['Vector'])
        links.new(brick.outputs['Color'], shader.inputs['Base Color'])
        shader.inputs['Metallic'].default_value = 0.15
        shader.inputs['Roughness'].default_value = 0.14
        if sock := _socket(shader, "Coat Weight", "Clearcoat"):
            sock.default_value = 0.80
        if sock := _socket(shader, "Coat Roughness", "Clearcoat Roughness"):
            sock.default_value = 0.06
    if finish in FINISHES:
        wall_finish(mat, shader, finish)
    if role in lighting.LIGHTING_PALETTE:
        lighting.configure_lighting_material(mat, role, 'DAY')
    return mat
