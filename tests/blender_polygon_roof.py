"""Regress generated roof coverage and drainage on irregular footprints."""

import sys
from collections import Counter
from math import cos
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.geometry import normal

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.geometry import generate, segments
from extension.polygon_roofs import roof_panels


L_SHAPE = [(0, 0), (9, 0), (9, 3), (4, 3), (4, 7), (0, 7)]
U_SHAPE = [(0, 0), (10, 0), (10, 8), (7, 8), (7, 3), (3, 3), (3, 8), (0, 8)]
TRAPEZOID = [(0, 0), (8, 0), (6, 6), (1, 6)]
PITCH = 0.5
SETTINGS = dict(floors=1, height=3, bay_width=2.7, window_width=1.25, pitch=PITCH,
                eave=0, foundation=0.2, floor_slabs=True, roof_cover="KAWARA_IBUSHI",
                rain_gutters=True)


for outline, style in ((L_SHAPE, "GABLE"), (L_SHAPE, "SHED"),
                       (U_SHAPE, "GABLE"), (TRAPEZOID, "HIP")):
    for overhang in (0, 0.25):
        result = generate(outline, style=style, **(SETTINGS | {"eave": overhang}))
        roof_faces = [f for f, role in zip(result.faces, result.roles) if role in ("Roof", "Trim")]
        counts = Counter(tuple(sorted(edge)) for face in roof_faces for edge in segments(face))
        assert counts and set(counts.values()) == {2}, (style, outline, overhang, Counter(counts.values()))
        assert any(slot == 11 for _, _, slot in result.anchors)
        assert any(role == "Downspout" for role in result.roles)
        assert all(entry["status"] == "AUTO" for entry in result.drain_report.values()), result.drain_report
        if style == "HIP":
            assert len(result.drain_report) == len(outline)
            upper = [normal([Vector(result.vertices[i]) for i in f]) for f in roof_faces]
            assert sum(v.z > 0.1 for v in upper) == len(outline)
            assert all(abs(v.z - cos(PITCH)) < 2e-5 for v in upper if v.z > 0.1)

facets, _, _ = roof_panels(U_SHAPE, U_SHAPE, "GABLE", PITCH, U_SHAPE[:2], False)
assert len(facets) == 3
annex = generate(L_SHAPE, style="GABLE", lower_roof_depth=1.2, **(SETTINGS | {"floors": 2, "eave": 0.3}))
assert annex.drain_report["1"]["discharge"] == "LOWER_ROOF"
assert annex.drain_report["A1"]["status"] == "AUTO"
assert sum(role == "Lower Roof" for role in annex.roles) == 2
tips = [annex.vertices[i][2] for face, role in zip(annex.faces, annex.roles) if role == "Downspout"
        for i in face]
assert min(tips) < 0.15 and any(2.8 < z < 3.1 for z in tips)
hip_concave = generate(L_SHAPE, style="HIP", **SETTINGS)
hip_roof_faces = [f for f, role in zip(hip_concave.faces, hip_concave.roles) if role in ("Roof", "Trim")]
hip_counts = Counter(tuple(sorted(edge)) for face in hip_roof_faces for edge in segments(face))
assert hip_counts and set(hip_counts.values()) == {2}, Counter(hip_counts.values())
assert "Valley Flashing" in set(hip_concave.roles)
assert sum(normal([Vector(hip_concave.vertices[i]) for i in f]).z > 0.1 for f in hip_roof_faces) == len(L_SHAPE)

extension.register()
data = bpy.data.meshes.new("L-shape test lot")
data.from_pydata([(x, y, 0) for x, y in L_SHAPE], [], [tuple(range(len(L_SHAPE)))])
source = bpy.data.objects.new("L-shape test lot", data)
bpy.context.collection.objects.link(source)
extension.select(bpy.context, source)
assert bpy.ops.builderpro.generate_district(townscape='TATSUNO', era='SHOWA', houses=1,
                                           shops=0, apartments=0) == {'FINISHED'}
building = next(obj for obj in bpy.context.scene.objects if obj.get("builderpro_batch"))
assert building["builderpro_settings"]["style"] == "GABLE"
assert building.data["builderpro_drain_report"]
assert extension.modules.placement_modifier(building) is not None
extension.select(bpy.context, building)
assert bpy.ops.builderpro.generate(floors=2, lower_roof_depth=1.2, rain_gutters=True) == {'FINISHED'}
assert bpy.ops.builderpro.move_drain(side=1, lower_roof=True, position=0.67) == {'FINISHED'}
assert building.data["builderpro_drain_report"]["A1"]["status"] == "MANUAL"
assert abs(building["builderpro_drain_overrides"]["A1"] - 0.67) < 1e-6
extension.unregister()
print("BuilderPro polygon roof checks passed")
