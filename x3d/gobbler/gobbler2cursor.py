"""Blender headless: PolyXandria gobbler (X3D) -> a single cursor mesh for Ratty.

    Blender -b --python gobbler2cursor.py -- gobbler.x3d out_dir

Keeps only meshes that have faces (head, wattle, eye lids); drops the data-network
lines, point clouds, sparks and lights. Joins them and writes gobbler.obj (for
Ratty's [cursor.model]) and gobbler.glb (for previewing in X_ITE).
"""
import sys
from pathlib import Path

import bpy

src, out = sys.argv[sys.argv.index("--") + 1:][:2]
out = Path(out)
out.mkdir(parents=True, exist_ok=True)

for ob in list(bpy.data.objects):  # empty the startup scene, keep user add-ons
    bpy.data.objects.remove(ob)
bpy.ops.import_scene.x3d(filepath=src)

keep = [ob for ob in bpy.data.objects if ob.type == "MESH" and len(ob.data.polygons) >= 8]  # drops one-quad glow cards
for ob in list(bpy.data.objects):
    if ob not in keep:
        bpy.data.objects.remove(ob)
print("gobbler2cursor: kept", [(ob.name, len(ob.data.polygons)) for ob in keep])

# ---- faceted colour: every polygon gets one swatch of a small gold/orange/red palette ----
import colorsys
import random

rng = random.Random(1975)  # fixed seed: the same gobbler every build
GRID = 8                   # 8 x 8 swatches; each swatch is a flat 4 x 4 pixel block
CELL = 4
# (hue lo, hue hi, sat lo, sat hi, val lo, val hi) per palette row band
BANDS = {
    "gold":   (0.09, 0.14, 0.65, 0.95, 0.75, 1.00),  # head
    "orange": (0.04, 0.09, 0.75, 1.00, 0.70, 1.00),  # head, eye lid
    "red":    (0.96, 1.02, 0.70, 0.95, 0.55, 0.90),  # wattle / snood
}
rows = ["gold"] * 3 + ["orange"] * 3 + ["red"] * 2
px = [0.0] * (GRID * CELL) ** 2 * 4
for gy, band in enumerate(rows):
    h0, h1, s0, s1, v0, v1 = BANDS[band]
    for gx in range(GRID):
        r, g, b = colorsys.hsv_to_rgb(rng.uniform(h0, h1) % 1.0, rng.uniform(s0, s1), rng.uniform(v0, v1))
        for y in range(gy * CELL, gy * CELL + CELL):
            for x in range(gx * CELL, gx * CELL + CELL):
                i = (y * GRID * CELL + x) * 4
                px[i:i + 4] = [r, g, b, 1.0]
img = bpy.data.images.new("gobbler_palette", GRID * CELL, GRID * CELL)
img.pixels = px
img.filepath_raw = str(out / "gobbler_palette.png")
img.file_format = "PNG"
img.save()

# Blender image pixels and UVs both start at the bottom, so palette row gy sits at v = (gy + 0.5) / GRID.
band_rows = {band: [gy for gy, b in enumerate(rows) if b == band] for band in BANDS}
which = {"Gobble.001": ["red"], "Lid": ["orange"]}  # anything else is the head
for ob in keep:
    bands = which.get(ob.name, ["gold", "orange"])
    while ob.data.color_attributes:  # X3D Color nodes come in as vertex colours; Bevy would multiply them in
        ob.data.color_attributes.remove(ob.data.color_attributes[0])
    while ob.data.uv_layers:  # only the palette UVs, so the joined mesh exports one clean map
        ob.data.uv_layers.remove(ob.data.uv_layers[0])
    uv = ob.data.uv_layers.new(name="palette")
    for poly in ob.data.polygons:
        gy = rng.choice(band_rows[rng.choice(bands)])
        u, v = (rng.randrange(GRID) + 0.5) / GRID, (gy + 0.5) / GRID
        for li in poly.loop_indices:
            uv.data[li].uv = (u, v)
    ob.data.uv_layers.active = uv

# GLB material. Ratty keeps a glTF cursor's own material (it only scales it by `brightness`), whereas
# its OBJ cursor material adds a flat grey emissive that washes the palette out. So the GLB carries:
#   - the palette as base colour AND as emission, so every facet glows in its own hue even in shadow;
#   - doubleSided, so both sides are coloured and lit (the relief is an open shell).
EMISSION = 0.55  # glow strength: 0 = lighting only, 1 = flat, unlit-looking colour
mat = bpy.data.materials.new("gobbler_faceted")
mat.use_nodes = True
mat.use_backface_culling = False  # -> glTF doubleSided
bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
tex.image, tex.interpolation = img, "Closest"
mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
emit_in = next(i for i in bsdf.inputs if i.name in ("Emission Color", "Emission"))
mat.node_tree.links.new(tex.outputs["Color"], emit_in)
bsdf.inputs["Emission Strength"].default_value = EMISSION
bsdf.inputs["Roughness"].default_value = 0.45
for ob in keep:
    ob.data.materials.clear()
    ob.data.materials.append(mat)

bpy.ops.object.select_all(action="DESELECT")
for ob in keep:
    ob.select_set(True)
bpy.context.view_layer.objects.active = keep[0]
if len(keep) > 1:
    bpy.ops.object.join()
bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

# Unit size, centred: Ratty normalizes OBJ cursors itself but uses a GLB's raw coordinates.
from mathutils import Matrix, Vector
ob = bpy.context.view_layer.objects.active
lo = Vector([min(v.co[i] for v in ob.data.vertices) for i in range(3)])
hi = Vector([max(v.co[i] for v in ob.data.vertices) for i in range(3)])
ob.data.transform(Matrix.Scale(1.0 / max(hi - lo), 4) @ Matrix.Translation(-(lo + hi) / 2))

# Outward-facing normals and flat shading: each facet catches the light at its own angle.
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.object.shade_flat()

bpy.ops.wm.obj_export(filepath=str(out / "gobbler.obj"), export_selected_objects=True, export_uv=True,
                      export_materials=False, forward_axis="Y", up_axis="Z")  # importer keeps X3D axes; export them unchanged
bpy.ops.export_scene.gltf(filepath=str(out / "gobbler.glb"), export_format="GLB", use_selection=True, export_yup=False)
print("gobbler2cursor: wrote", out / "gobbler.obj", out / "gobbler.glb")
