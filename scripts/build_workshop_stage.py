#!/usr/bin/env python3
"""Build 3D Gunsmith electronics workshop bench, ESD calibration mat, and background gear."""

import math
import os

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

REPO_ROOT = "/home/loopedracer/.gemini/antigravity/scratch/xbox-antidrift-gui"
OUT_BLEND = os.path.join(REPO_ROOT, "assets", "workshop_stage.blend")
OUT_GLB = os.path.join(REPO_ROOT, "assets", "workshop_stage.glb")


def make_pbr_mat(
    name: str,
    rgba: tuple[float, float, float, float],
    roughness: float = 0.45,
    metallic: float = 0.0,
    emission_rgba: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if emission_rgba is not None and emission_strength > 0.0:
        bsdf.inputs["Emission Color"].default_value = emission_rgba
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def link_box(
    name: str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    mat: bpy.types.Material,
    bevel: float = 0.0,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    planar_top_uv: bool = False,
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= size[0]
        v.co.y *= size[1]
        v.co.z *= size[2]
    if bevel > 0.0:
        bmesh.ops.bevel(
            bm,
            geom=list(bm.edges),
            offset=min(bevel, min(size) * 0.35),
            segments=2,
            affect="EDGES",
        )
    if planar_top_uv:
        uv_lay = bm.loops.layers.uv.verify()
        hx, hy = max(1e-4, size[0] * 0.5), max(1e-4, size[1] * 0.5)
        for f in bm.faces:
            for lp in f.loops:
                u = (lp.vert.co.x + hx) / (2.0 * hx)
                v_coord = (lp.vert.co.y + hy) / (2.0 * hy)
                lp[uv_lay].uv = (u, v_coord)
    for f in bm.faces:
        f.smooth = bevel > 0.0
    me = bpy.data.meshes.new(name + "_Mesh")
    me.materials.append(mat)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.location = Vector(center)
    obj.rotation_euler = Euler(rot_euler, "XYZ")
    bpy.context.scene.collection.objects.link(obj)
    return obj


def link_cyl(
    name: str,
    center: tuple[float, float, float],
    radius: float,
    depth: float,
    mat: bpy.types.Material,
    segs: int = 32,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segs,
        radius1=radius,
        radius2=radius,
        depth=depth,
    )
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name + "_Mesh")
    me.materials.append(mat)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.location = Vector(center)
    obj.rotation_euler = Euler(rot_euler, "XYZ")
    bpy.context.scene.collection.objects.link(obj)
    return obj


def link_torus_ring(
    name: str,
    center: tuple[float, float, float],
    major_r: float,
    minor_r: float,
    mat: bpy.types.Material,
    segs: int = 64,
) -> bpy.types.Object:
    bm = bmesh.new()
    n_minor = 10
    rings = []
    for i in range(segs):
        a0 = (i / segs) * math.tau
        ca, sa = math.cos(a0), math.sin(a0)
        ring = []
        for j in range(n_minor):
            b0 = (j / n_minor) * math.tau
            r = major_r + minor_r * math.cos(b0)
            z = minor_r * math.sin(b0)
            ring.append(bm.verts.new((r * ca, r * sa, z)))
        rings.append(ring)
    for i in range(segs):
        ni = (i + 1) % segs
        for j in range(n_minor):
            nj = (j + 1) % n_minor
            bm.faces.new((rings[i][j], rings[ni][j], rings[ni][nj], rings[i][nj]))
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name + "_Mesh")
    me.materials.append(mat)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.location = Vector(center)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def main() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # Materials (linear-RGB -> moody obsidian workshop tones with satin specular so foreground controller stays hero)
    mat_bench_top = make_pbr_mat("Mat_BenchTop", (0.008, 0.010, 0.014, 1.0), roughness=0.46, metallic=0.14)
    mat_bench_metal = make_pbr_mat("Mat_BenchMetal", (0.016, 0.020, 0.027, 1.0), roughness=0.42, metallic=0.58)
    mat_esd_mat = make_pbr_mat("Mat_ESDMat", (0.007, 0.010, 0.016, 1.0), roughness=0.76, metallic=0.04)
    mat_wall = make_pbr_mat("Mat_WorkshopWall", (0.006, 0.008, 0.012, 1.0), roughness=0.84, metallic=0.04)
    mat_wall_slat = make_pbr_mat("Mat_WorkshopSlat", (0.014, 0.018, 0.024, 1.0), roughness=0.58, metallic=0.10)
    mat_prop_dark = make_pbr_mat("Mat_WorkshopProp", (0.018, 0.022, 0.030, 1.0), roughness=0.46, metallic=0.22)
    mat_accent_led = make_pbr_mat(
        "Mat_BenchAccent",
        (0.06, 0.72, 0.51, 1.0),
        roughness=0.20,
        emission_rgba=(0.06, 0.72, 0.51, 1.0),
        emission_strength=1.25,
    )
    mat_scope_screen = make_pbr_mat(
        "Mat_ScopeScreen",
        (0.04, 0.18, 0.28, 1.0),
        roughness=0.16,
        emission_rgba=(0.11, 0.52, 0.76, 1.0),
        emission_strength=0.95,
    )
    mat_shelf_led = make_pbr_mat(
        "Mat_ShelfLight",
        (0.75, 0.86, 1.0, 1.0),
        roughness=0.1,
        emission_rgba=(0.55, 0.74, 0.96, 1.0),
        emission_strength=1.20,
    )

    root = bpy.data.objects.new("WorkshopStageRoot", None)
    bpy.context.scene.collection.objects.link(root)
    created: list[bpy.types.Object] = []

    # 1. Wide machined workbench tabletop (Blender Z = -0.69 top surface)
    created.append(link_box("Bench_Top", (0.0, -0.6, -0.735), (13.6, 10.6, 0.09), mat_bench_top, bevel=0.012))
    created.append(link_box("Bench_RearRail", (0.0, 4.35, -0.678), (12.0, 0.14, 0.025), mat_bench_metal, bevel=0.004))

    # 2. Anti-static ESD calibration mat directly beneath controller (planar top UV for crisp grid/shadow Canvas)
    created.append(
        link_box(
            "ESD_Calibration_Mat",
            (0.0, 0.0, -0.684),
            (4.6, 2.8, 0.012),
            mat_esd_mat,
            bevel=0.004,
            planar_top_uv=True,
        )
    )

    # 3. Low-profile machined calibration puck & subtle accent ring directly under controller center
    created.append(link_cyl("Bench_CenterPuck", (0.0, 0.0, -0.673), 0.48, 0.014, mat_bench_metal, segs=64))
    created.append(link_torus_ring("Bench_PuckRing", (0.0, 0.0, -0.665), 0.455, 0.006, mat_accent_led, segs=64))

    # 4. Rear workshop acoustic/pegboard wall & under-shelf LED bar (Blender Y = +4.25 -> glTF Z = -4.25, outside max camera orbit 3.8)
    created.append(link_box("Workshop_BackWall", (0.0, 4.30, 0.70), (12.6, 0.08, 2.95), mat_wall))
    for i in range(-12, 13):
        created.append(
            link_box(
                f"Wall_Slat_{i + 12:02d}",
                (i * 0.44, 4.22, 0.70),
                (0.18, 0.06, 2.85),
                mat_wall_slat,
                bevel=0.008,
            )
        )
    created.append(link_box("Workshop_UpperShelf", (0.0, 3.96, 0.82), (10.8, 0.62, 0.07), mat_bench_metal, bevel=0.010))
    created.append(link_box("Workshop_ShelfLED", (0.0, 3.74, 0.78), (9.6, 0.04, 0.020), mat_shelf_led))

    # 5. Left-rear Soldering / Rework Station + Precision Screwdriver Rack (visible in left workshop depth)
    created.append(link_box("Left_ReworkBody", (-1.85, 3.82, -0.47), (0.68, 0.48, 0.42), mat_prop_dark, bevel=0.018))
    created.append(
        link_box(
            "Left_ReworkFace",
            (-1.85, 3.57, -0.44),
            (0.60, 0.03, 0.32),
            mat_bench_metal,
            bevel=0.006,
            rot_euler=(math.radians(10.0), 0.0, 0.0),
        )
    )
    created.append(link_box("Left_ReworkDisplay", (-1.94, 3.555, -0.37), (0.30, 0.02, 0.10), mat_accent_led))
    for k, kx in enumerate((-1.68, -1.58)):
        created.append(
            link_cyl(
                f"Left_ReworkDial_{k}",
                (kx, 3.54, -0.46),
                0.034,
                0.045,
                mat_bench_metal,
                segs=20,
                rot_euler=(math.radians(90.0), 0.0, 0.0),
            )
        )

    created.append(link_box("Left_DriverRack", (-1.18, 3.85, -0.60), (0.48, 0.24, 0.16), mat_bench_metal, bevel=0.010))
    for k in range(5):
        dx = -1.34 + k * 0.08
        created.append(link_cyl(f"Left_Driver_{k}", (dx, 3.85, -0.38), 0.022, 0.28, mat_prop_dark, segs=16))
        created.append(link_cyl(f"Left_DriverCap_{k}", (dx, 3.85, -0.23), 0.024, 0.032, mat_accent_led, segs=16))

    # 6. Right-rear Bench Oscilloscope / Analyzer + Parts Tray (visible in right workshop depth)
    created.append(link_box("Right_ScopeBody", (1.82, 3.84, -0.43), (0.82, 0.44, 0.50), mat_prop_dark, bevel=0.018))
    created.append(link_box("Right_ScopeBezel", (1.82, 3.61, -0.43), (0.74, 0.03, 0.42), mat_bench_metal, bevel=0.006))
    created.append(link_box("Right_ScopeScreen", (1.69, 3.59, -0.40), (0.44, 0.02, 0.26), mat_scope_screen))
    for k in range(4):
        created.append(
            link_cyl(
                f"Right_ScopeKnob_{k}",
                (2.05, 3.58, -0.30 - k * 0.08),
                0.026,
                0.038,
                mat_bench_metal,
                segs=18,
                rot_euler=(math.radians(90.0), 0.0, 0.0),
            )
        )

    created.append(link_cyl("Right_PartsTray", (1.16, 3.85, -0.66), 0.23, 0.036, mat_bench_metal, segs=32))
    created.append(link_cyl("Right_SpareCap", (1.11, 3.83, -0.63), 0.052, 0.026, mat_prop_dark, segs=20))
    created.append(link_torus_ring("Right_SpareRing", (1.22, 3.87, -0.635), 0.044, 0.009, mat_accent_led, segs=24))

    # Upper bench props on shelf
    created.append(link_box("Shelf_CaseL", (-2.1, 3.96, 1.00), (0.76, 0.38, 0.30), mat_prop_dark, bevel=0.014))
    created.append(link_box("Shelf_CaseR", (2.0, 3.96, 0.98), (0.68, 0.36, 0.26), mat_prop_dark, bevel=0.014))

    for obj in created:
        obj.parent = root
        obj.matrix_parent_inverse = Matrix.Identity(4)

    bpy.context.view_layer.objects.active = root
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    win = bpy.context.window_manager.windows[0]
    area3d = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None)
    override_kw = {"window": win, "screen": win.screen}
    if area3d is not None:
        override_kw["area"] = area3d
    with bpy.context.temp_override(**override_kw):
        bpy.ops.export_scene.gltf(
            filepath=OUT_GLB,
            export_format="GLB",
            export_yup=True,
            export_apply=True,
            export_texcoords=True,
            export_normals=True,
            export_materials="EXPORT",
        )
    tot_v = sum(len(o.data.vertices) for o in created)
    print(f"WORKSHOP_STAGE_OK verts={tot_v} objs={len(created)}")


if __name__ == "__main__":
    main()
