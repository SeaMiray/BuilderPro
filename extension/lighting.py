"""Day/Evening/Night lighting, game-ready interior depth and separated emissive materials."""

from hashlib import blake2b
from random import Random

import bpy


TIME_OF_DAY_ITEMS = (
    ('DAY', "Day", "Daytime lighting with emissive materials off and shutters open"),
    ('EVENING', "Evening", "Warm evening lighting with lit storefronts and homes"),
    ('NIGHT', "Night", "Nighttime lighting with lit interiors and drawn shutters"),
    ('LATE_NIGHT', "Late Night", "Quiet late-night lighting with minimal lit rooms"),
)
TIME_OF_DAY_KEYS = tuple(item[0] for item in TIME_OF_DAY_ITEMS)

INTERIOR_DEPTH_MODES = (
    ('NONE', "None", "No interior depth geometry in daytime (auto card when lit)"),
    ('INTERIOR_CARD', "Interior Card", "Lightweight interior quad with UV_Interior & UV_LightData"),
    ('BACKDROP_ROOM', "Backdrop Room", "Low-poly recessed room box with curtain panels & UV_LightData"),
)

TIME_OCCUPANCY = {
    'DAY': (0.04, 0.12),       # (residential, shop)
    'EVENING': (0.65, 0.95),
    'NIGHT': (0.80, 0.85),
    'LATE_NIGHT': (0.18, 0.10),
}

SHUTTER_OPEN_DEFAULTS = {
    'DAY': 1.0,
    'EVENING': 0.55,
    'NIGHT': 0.15,
    'LATE_NIGHT': 0.0,
}

LIGHTING_PALETTE = {
    "Emissive Entry": ((0.96, 0.78, 0.48, 1), (1.0, 0.74, 0.36, 1), 3.8, 0.25),
    "Emissive Shop": ((0.96, 0.92, 0.82, 1), (1.0, 0.92, 0.78, 1), 3.2, 0.20),
    "Emissive Interior": ((0.92, 0.78, 0.55, 1), (1.0, 0.80, 0.46, 1), 2.5, 0.35),
    "Interior Card": ((0.06, 0.07, 0.08, 1), None, 0.0, 0.85),
    "Interior Room": ((0.12, 0.11, 0.10, 1), None, 0.0, 0.88),
    "Interior Curtain": ((0.76, 0.74, 0.69, 1), None, 0.0, 0.78),
}


def effective_shutter_open(settings):
    ratio = settings.get("shutter_open_ratio", -1.0)
    if ratio >= 0.0:
        return min(1.0, max(0.0, ratio))
    return SHUTTER_OPEN_DEFAULTS.get(settings.get("time_of_day", 'DAY'), 1.0)


def resolved_interior_mode(settings):
    mode = settings.get("interior_depth_mode", 'NONE')
    time_of_day = settings.get("time_of_day", 'DAY')
    if mode == 'NONE' and time_of_day != 'DAY':
        return 'INTERIOR_CARD'
    return mode


def room_light_sample(seed, level, bay_index, wall_index, kind, occupancy_override, time_of_day):
    """Return deterministic (threshold, color_temp_norm, is_lit) for one window bay."""
    key = f"{seed}:{level}:{wall_index}:{bay_index}".encode("ascii")
    rng = Random(int.from_bytes(blake2b(key, digest_size=8).digest(), "big"))
    threshold = rng.uniform(0.05, 0.98)
    color_temp = rng.uniform(0.15, 0.85) if kind != 'SHOP' else rng.uniform(0.65, 0.95)
    base_res, base_shop = TIME_OCCUPANCY.get(time_of_day, (0.04, 0.12))
    target = base_shop if kind == 'SHOP' else base_res
    if occupancy_override >= 0.0:
        target = occupancy_override
    is_lit = time_of_day != 'DAY' and threshold <= target
    return round(threshold, 4), round(color_temp, 4), is_lit


def configure_lighting_material(mat, role, time_of_day='DAY'):
    base, emission, strength, roughness = LIGHTING_PALETTE[role]
    mat.diffuse_color = base
    shader = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
    if shader is None:
        return
    shader.inputs["Base Color"].default_value = base
    shader.inputs["Roughness"].default_value = roughness
    if emission is not None:
        shader.inputs["Emission Color"].default_value = emission
        mult = 0.0 if time_of_day == 'DAY' else (0.35 if time_of_day == 'LATE_NIGHT' and role == "Emissive Shop" else 1.0)
        shader.inputs["Emission Strength"].default_value = strength * mult


def update_scene_lighting_materials(time_of_day):
    """Update emission strength of all BuilderPro lighting materials for the active time preset."""
    for mat in bpy.data.materials:
        role = mat.get("builderpro_role") or mat.get("builderpro_roof_kit")
        if role in ("Emissive Entry", "Emissive Shop", "Emissive Interior"):
            configure_lighting_material(mat, role, time_of_day)


def _outline_span(outline):
    if len(outline) >= 3:
        xs = [p[0] for p in outline]
        ys = [p[1] for p in outline]
        return min(max(xs) - min(xs), max(ys) - min(ys))
    return 4.0


def _clamp_room_depth(span, kind):
    desired = 2.0 if kind == 'SHOP' else 1.45
    return max(0.35, min(desired, span * 0.34))


def _record_uvs(mesh, face_index, interior_uv, light_uv):
    mesh.uv_channels.setdefault("UV_Interior", {})[face_index] = interior_uv
    mesh.uv_channels.setdefault("UV_LightData", {})[face_index] = light_uv


def build_interior_depth(mesh, outline, settings):
    """Emit game-ready interior cards or low-poly room boxes + entry lamp anchors."""
    time_of_day = settings.get("time_of_day", 'DAY')
    mode = resolved_interior_mode(settings)
    if mode == 'NONE' or not getattr(mesh, "window_openings", None):
        return

    seed = settings.get("lighting_seed", settings.get("seed", 0))
    occupancy = settings.get("occupancy_rate", -1.0)
    span = _outline_span(outline)
    base_res_depth = _clamp_room_depth(span, 'HOUSE')

    for entry_project, cx, z_pos, _ in getattr(mesh, "entry_lamps", ()):
        if len(mesh.anchors) >= mesh.anchor_limit:
            break
        pt = entry_project(cx, z_pos, -0.02)
        rot = (0.0, 0.0, mesh.entry_lamp_yaws.get(entry_project, 0.0))
        mesh.anchors.append((pt, rot, "equip.entry_lamp"))

    for spec in mesh.window_openings:
        project, left, right, sill, head, level, bay_index, wall_index, kind, setback = spec
        if right - left < 0.25 or head - sill < 0.25:
            continue
        threshold, color_temp, is_lit = room_light_sample(
            seed, level, bay_index, wall_index, kind, occupancy, time_of_day
        )
        light_uv = [(threshold, color_temp)] * 4
        emissive_role = "Emissive Shop" if kind == 'SHOP' else "Emissive Interior"

        if mode == 'INTERIOR_CARD':
            y_back = setback + 0.055
            role = emissive_role if is_lit else "Interior Card"
            f_idx = len(mesh.faces)
            pts = [
                project(left + 0.02, sill + 0.02, y_back),
                project(right - 0.02, sill + 0.02, y_back),
                project(right - 0.02, head - 0.02, y_back),
                project(left + 0.02, head - 0.02, y_back),
            ]
            mesh.face(pts, role)
            if len(mesh.faces) > f_idx:
                _record_uvs(mesh, f_idx, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], light_uv)
        else:
            depth = min(_clamp_room_depth(span, kind), base_res_depth if kind != 'SHOP' else base_res_depth * 1.15)
            y_front = setback + 0.055
            y_back = y_front + depth
            x0, x1 = left + 0.02, right - 0.02
            z0, z1 = sill + 0.02, head - 0.02
            back_role = emissive_role if is_lit else "Interior Room"
            shell_role = "Interior Room" if not is_lit else ("Emissive Shop" if kind == 'SHOP' else "Interior Room")

            # 5 inward-facing room surfaces (viewed from outside looking through the window).
            quads = (
                # Back wall (facing -Y outward toward viewer)
                ([project(x0, z0, y_back), project(x1, z0, y_back), project(x1, z1, y_back), project(x0, z1, y_back)],
                 back_role, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]),
                # Floor (facing +Z upward)
                ([project(x0, z0, y_front), project(x1, z0, y_front), project(x1, z0, y_back), project(x0, z0, y_back)],
                 shell_role, [(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (0.0, 0.5)]),
                # Ceiling (facing -Z downward)
                ([project(x0, z1, y_back), project(x1, z1, y_back), project(x1, z1, y_front), project(x0, z1, y_front)],
                 back_role, [(0.0, 0.5), (1.0, 0.5), (1.0, 1.0), (0.0, 1.0)]),
                # Left interior wall (facing +tangent)
                ([project(x0, z0, y_back), project(x0, z0, y_front), project(x0, z1, y_front), project(x0, z1, y_back)],
                 shell_role, [(0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0)]),
                # Right interior wall (facing -tangent)
                ([project(x1, z0, y_front), project(x1, z0, y_back), project(x1, z1, y_back), project(x1, z1, y_front)],
                 shell_role, [(0.5, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 1.0)]),
            )
            for pts, q_role, iuv in quads:
                f_idx = len(mesh.faces)
                mesh.face(pts, q_role)
                if len(mesh.faces) > f_idx:
                    _record_uvs(mesh, f_idx, iuv, light_uv)

            # Simple residential/apartment drawn curtain strips behind glass sides.
            if kind != 'SHOP' and x1 - x0 > 0.50:
                cw = min(0.24, (x1 - x0) * 0.22)
                cy = y_front + 0.025
                for cx0, cx1 in ((x0, x0 + cw), (x1 - cw, x1)):
                    f_idx = len(mesh.faces)
                    mesh.face([
                        project(cx0, z0, cy), project(cx1, z0, cy),
                        project(cx1, z1, cy), project(cx0, z1, cy),
                    ], "Interior Curtain")
                    if len(mesh.faces) > f_idx:
                        _record_uvs(mesh, f_idx, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], light_uv)
