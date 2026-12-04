#!/usr/bin/env python3
"""Build a high-poly Left Joy-Con directly from the high-poly Right Joy-Con
using exact Nintendo Switch Left Joy-Con proportions & button coordinates,
rig both halves into Joycon_pair GLB, and preserve all customizable PBR materials."""

import json
import math
import os

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

REPO_ROOT = "/home/loopedracer/.gemini/antigravity/scratch/xbox-antidrift-gui"
JCR_FBX = os.path.join(REPO_ROOT, "assets", "JOYCON_RIGHT", "source", "Joycon - Final Modelv2.fbx")
OUT_BLEND = os.path.join(REPO_ROOT, "assets", "joycon_pair_rigged.blend")
OUT_GLB = os.path.join(REPO_ROOT, "assets", "joycon_pair.glb")


def make_pbr_mat(name, rgba, roughness=0.40, metallic=0.0, emission_rgba=None, emission_strength=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if emission_rgba is not None and emission_strength > 0.0:
        bsdf.inputs["Emission Color"].default_value = emission_rgba
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def bake_world_and_clear_parents(objs):
    bpy.context.view_layer.update()
    for o in objs:
        wmat = o.matrix_world.copy()
        o.parent = None
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_world = Matrix.Identity(4)
        o.data.transform(wmat)
        o.data.update()


def normalize_group(objs, rot_mat, target_height, x_offset):
    """Apply uniform rotation + scale + center offset preserving exact aspect ratio."""
    for o in objs:
        o.data.transform(rot_mat)
        o.data.update()
    pts = [v.co for o in objs for v in o.data.vertices]
    mn = Vector((min(p[i] for p in pts) for i in range(3)))
    mx = Vector((max(p[i] for p in pts) for i in range(3)))
    ctr = (mn + mx) * 0.5
    h = max(1e-5, mx.z - mn.z)
    sf = target_height / h
    shift = Vector((x_offset, 0.0, 0.0))
    for o in objs:
        for v in o.data.vertices:
            v.co = (v.co - ctr) * sf + shift
        o.data.update()


def set_single_mat(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.material_index = 0
        p.use_smooth = True


def clone_mirrored_x(src_obj, new_name, materials_list):
    """Clone src_obj mirrored across X=0, fixing winding/normals & keeping clean smooth topology."""
    bm = bmesh.new()
    bm.from_mesh(src_obj.data)
    for v in bm.verts:
        v.co.x = -v.co.x
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(new_name + "_Mesh")
    for m in materials_list:
        me.materials.append(m)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(new_name, me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def build_clean_left_shell(src_right_shell, mat_jc_left):
    """Mirror Right Joy-Con shell across X=0, clear Maya split normals on flattened pockets, and level front face."""
    jl_shell = clone_mirrored_x(src_right_shell, "JL_Shell", [mat_jc_left])
    bpy.context.view_layer.objects.active = jl_shell
    try:
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    except Exception:
        pass
    bm = bmesh.new()
    bm.from_mesh(jl_shell.data)
    # Level indented front pockets cleanly onto the planar front face y = -0.0957
    # while leaving outer rounded edge bevels, rail grooves, triggers, and back completely intact.
    for v in bm.verts:
        if -0.455 < v.co.x < -0.195 and -0.285 < v.co.z < 0.475:
            if -0.0956 < v.co.y < -0.068:
                v.co.y = -0.0957
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    for f in bm.faces:
        ctr = f.calc_center_median()
        in_flat_face = (-0.455 < ctr.x < -0.195 and -0.285 < ctr.z < 0.475 and ctr.y < -0.092)
        f.smooth = not (in_flat_face and f.normal.y < -0.94)
    bm.to_mesh(jl_shell.data)
    bm.free()
    jl_shell.data.update()
    return jl_shell


def build_highpoly_dpad_button(src_btn_mesh, new_name, target_xz, arrow_angle_rad, mat_dpad):
    """Clone high-poly ABXY cylinder cap, position at D-pad diamond, and sculpt directional chevron pip."""
    bm = bmesh.new()
    bm.from_mesh(src_btn_mesh)
    bm.verts.ensure_lookup_table()

    # Center source button in X/Z while keeping exact faceplate Y height (-0.1011)
    xs = [v.co.x for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    src_cx = (min(xs) + max(xs)) * 0.5
    src_cz = (min(zs) + max(zs)) * 0.5
    front_y = min(ys)

    for v in bm.verts:
        v.co.x = -(v.co.x - src_cx)
        v.co.z = v.co.z - src_cz

    # Add crisp bevelled triangular directional pip slightly proud on the front face
    bm_pip = bmesh.new()
    pip_r = 0.0155
    rot2d = Matrix.Rotation(arrow_angle_rad, 3, "Y")
    base_pts = [
        Vector((0.0, front_y + 0.002, pip_r * 1.15)),
        Vector((-pip_r * 0.92, front_y + 0.002, -pip_r * 0.72)),
        Vector((pip_r * 0.92, front_y + 0.002, -pip_r * 0.72)),
    ]
    top_pts = [
        Vector((0.0, front_y - 0.0032, pip_r * 0.78)),
        Vector((-pip_r * 0.65, front_y - 0.0032, -pip_r * 0.48)),
        Vector((pip_r * 0.65, front_y - 0.0032, -pip_r * 0.48)),
    ]
    bv = [bm_pip.verts.new(rot2d @ p) for p in base_pts]
    tv = [bm_pip.verts.new(rot2d @ p) for p in top_pts]
    bm_pip.faces.new(tv)
    bm_pip.faces.new(list(reversed(bv)))
    for i in range(3):
        ni = (i + 1) % 3
        bm_pip.faces.new([bv[i], bv[ni], tv[ni], tv[i]])
    bmesh.ops.recalc_face_normals(bm_pip, faces=bm_pip.faces)

    # Merge pip into button bmesh
    vmap = {v.index: bm.verts.new(v.co) for v in bm_pip.verts}
    for f in bm_pip.faces:
        nf = bm.faces.new([vmap[v.index] for v in f.verts])
        nf.smooth = True
    bm_pip.free()

    tx, tz = target_xz
    for v in bm.verts:
        v.co.x += tx
        v.co.z += tz
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        f.smooth = True

    me = bpy.data.meshes.new(new_name + "_Mesh")
    me.materials.append(mat_dpad)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(new_name, me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def build_bevelled_box_part(name, center, size_xyz, bevel_width, mat, circle_dimple=False):
    """Create a smooth high-poly bevelled pill or rounded-square hardware button."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    sx, sy, sz = size_xyz
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    bmesh.ops.bevel(
        bm,
        geom=list(bm.edges),
        offset=bevel_width,
        segments=4,
        profile=0.5,
        affect="EDGES",
        clamp_overlap=True,
    )
    if circle_dimple:
        # Subtle proud circular ring detail inside Capture button matching Home button fidelity
        bm_c = bmesh.new()
        bmesh.ops.create_cone(
            bm_c,
            cap_ends=True,
            cap_tris=False,
            segments=32,
            radius1=min(sx, sz) * 0.31,
            radius2=min(sx, sz) * 0.27,
            depth=0.004,
        )
        bm_c.transform(Matrix.Rotation(math.radians(90.0), 4, "X"))
        bm_c.transform(Matrix.Translation(Vector((0.0, -sy * 0.50, 0.0))))
        vmap = {v.index: bm.verts.new(v.co) for v in bm_c.verts}
        for f in bm_c.faces:
            bm.faces.new([vmap[v.index] for v in f.verts])
        bm_c.free()

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        f.smooth = True
    cx, cy, cz = center
    for v in bm.verts:
        v.co.x += cx
        v.co.y += cy
        v.co.z += cz

    me = bpy.data.meshes.new(name + "_Mesh")
    me.materials.append(mat)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=JCR_FBX)
    jcr_raw_objs = [o for o in list(bpy.data.objects) if o.type == "MESH" and len(o.data.vertices) > 0]
    bake_world_and_clear_parents(jcr_raw_objs)
    for o in list(bpy.data.objects):
        if o.type != "MESH" or len(o.data.vertices) == 0:
            bpy.data.objects.remove(o, do_unlink=True)

    # Clear leftover textures/materials from FBX
    bpy.data.use_autopack = False
    for img in list(bpy.data.images):
        if img.name not in ("Render Result", "Viewer Node"):
            bpy.data.images.remove(img)
    for m in list(bpy.data.materials):
        bpy.data.materials.remove(m)

    TARGET_HEIGHT = 1.06
    # Map Right Joy-Con rigid basis: (x', y', z') = (+y, -z, -x) -> Front=-Y, Top=+Z, Rail=-X
    jcr_rot = Matrix((
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, -1.0, 0.0),
        (-1.0, 0.0, 0.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    ))
    normalize_group(jcr_raw_objs, jcr_rot, TARGET_HEIGHT, x_offset=+0.34)

    # --- 1. Build customizable PBR materials (Neon Blue Left + Neon Red Right by default!) ---
    mat_jc_left = make_pbr_mat("Mat_ShellFront", (0.04, 0.62, 0.94, 1.0), roughness=0.42)
    mat_jc_right = make_pbr_mat("Mat_ShellBack", (0.94, 0.24, 0.22, 1.0), roughness=0.42)
    mat_rails = make_pbr_mat("Mat_TopTrim", (0.11, 0.12, 0.15, 1.0), roughness=0.46)
    mat_stick_caps = make_pbr_mat("Mat_StickCaps", (0.13, 0.14, 0.17, 1.0), roughness=0.64)
    mat_stick_rings = make_pbr_mat("Mat_StickRings", (0.18, 0.20, 0.24, 1.0), roughness=0.38)
    mat_dpad = make_pbr_mat("Mat_Dpad", (0.16, 0.18, 0.22, 1.0), roughness=0.34)
    mat_abxy = make_pbr_mat("Mat_ABXY_Base", (0.16, 0.18, 0.22, 1.0), roughness=0.32)
    mat_bumpers = make_pbr_mat("Mat_Bumpers", (0.15, 0.17, 0.21, 1.0), roughness=0.36)
    mat_triggers = make_pbr_mat("Mat_Triggers", (0.13, 0.15, 0.19, 1.0), roughness=0.38)
    mat_center_btns = make_pbr_mat("Mat_CenterButtons", (0.18, 0.20, 0.24, 1.0), roughness=0.34)
    mat_home_led = make_pbr_mat(
        "Mat_GuideGlow",
        (0.24, 0.85, 0.55, 1.0),
        roughness=0.20,
        emission_rgba=(0.15, 0.85, 0.45, 1.0),
        emission_strength=1.4,
    )
    mat_ports = make_pbr_mat("Mat_Ports", (0.36, 0.38, 0.42, 1.0), roughness=0.32, metallic=0.65)

    parts = {}

    # --- 2. Build High-Poly Left Joy-Con derived symmetrically from Right Joy-Con ---
    src_base = bpy.data.objects["Base_Combined"]
    parts["JL_Shell"] = build_clean_left_shell(src_base, mat_jc_left)

    for src_name, dst_name, mat in (
        ("Button_R", "Bumper_L", mat_bumpers),
        ("Button_ZR", "Trigger_L", mat_triggers),
        ("Button_Rmiddle", "JL_L_Collar", mat_rails),
        ("Side_Part_Main", "JL_Rail", mat_rails),
        ("Button_SL", "JL_SL", mat_rails),
        ("Button_SR", "JL_SR", mat_rails),
        ("Button", "JL_SyncBtn", mat_rails),
        ("Release_button", "JL_Release", mat_rails),
        ("Light1", "JL_Led1", mat_home_led),
        ("Light2", "JL_Led2", mat_rails),
        ("Light3", "JL_Led3", mat_rails),
        ("Light4", "JL_Led4", mat_rails),
        ("Screw", "JL_Screw0", mat_ports),
        ("Screw1", "JL_Screw1", mat_ports),
        ("Screw2", "JL_Screw2", mat_ports),
        ("Screw3", "JL_Screw3", mat_ports),
    ):
        src_o = bpy.data.objects.get(src_name)
        if src_o:
            parts[dst_name] = clone_mirrored_x(src_o, dst_name, [mat])

    # D-Pad 4 Buttons positioned from exact joycon_left_final.blend diamond (-0.3473, -0.0470, r=0.076)
    src_btn_ref = bpy.data.objects["Button_Y"]
    dpad_cx, dpad_cz, dpad_r = -0.3473, -0.0470, 0.0760
    for dkey, dx, dz, ang in (
        ("Dpad_Up", 0.0, dpad_r, 0.0),
        ("Dpad_Down", 0.0, -dpad_r, math.pi),
        ("Dpad_Left", -dpad_r, 0.0, math.pi * 0.5),
        ("Dpad_Right", dpad_r, 0.0, -math.pi * 0.5),
    ):
        parts[dkey] = build_highpoly_dpad_button(
            src_btn_ref.data, dkey, (dpad_cx + dx, dpad_cz + dz), ang, mat_dpad
        )

    # Minus (-) button & rounded-square Capture button aligned to Left Joy-Con ergonomics
    parts["Btn_View"] = build_bevelled_box_part(
        "Btn_View",
        center=(-0.228, -0.0955, 0.428),
        size_xyz=(0.052, 0.012, 0.017),
        bevel_width=0.0045,
        mat=mat_center_btns,
    )
    parts["Btn_Share"] = build_bevelled_box_part(
        "Btn_Share",
        center=(-0.275, -0.0955, -0.214),
        size_xyz=(0.061, 0.012, 0.061),
        bevel_width=0.0085,
        mat=mat_center_btns,
        circle_dimple=True,
    )

    # --- 3. Combine Joystick_top + Joystick_Body cleanly into StickR AND mirrored StickL ---
    jt = bpy.data.objects.get("Joystick_top")
    jb = bpy.data.objects.get("Joystick_Body")
    if jt and jb:
        def build_stick_mesh(obj_name, mirror_x=False, shift_xz=(0.0, 0.0)):
            bm_s = bmesh.new()
            bm_s.from_mesh(jt.data)
            for f in bm_s.faces:
                f.material_index = 0
            bm_b = bmesh.new()
            bm_b.from_mesh(jb.data)
            v_map = {v.index: bm_s.verts.new(v.co) for v in bm_b.verts}
            for f in bm_b.faces:
                try:
                    nf = bm_s.faces.new([v_map[v.index] for v in f.verts])
                    nf.material_index = 1
                    nf.smooth = True
                except ValueError:
                    pass
            bm_b.free()
            if mirror_x:
                for v in bm_s.verts:
                    v.co.x = -v.co.x
                bmesh.ops.recalc_face_normals(bm_s, faces=bm_s.faces)
            sx, sz = shift_xz
            for v in bm_s.verts:
                v.co.x += sx
                v.co.z += sz
            for f in bm_s.faces:
                f.smooth = True
            me_s = bpy.data.meshes.new(obj_name + "_Mesh")
            me_s.materials.append(mat_stick_caps)
            me_s.materials.append(mat_stick_rings)
            bm_s.to_mesh(me_s)
            bm_s.free()
            so = bpy.data.objects.new(obj_name, me_s)
            bpy.context.scene.collection.objects.link(so)
            return so

        parts["StickR"] = build_stick_mesh("StickR", mirror_x=False)
        # Move mirrored StickR from (-0.3518, -0.0056) -> exact joycon_left_final.blend StickL (-0.3476, +0.2466)
        parts["StickL"] = build_stick_mesh(
            "StickL",
            mirror_x=True,
            shift_xz=(-0.3476 - (-0.3518), 0.2466 - (-0.0056)),
        )
        bpy.data.objects.remove(jt, do_unlink=True)
        bpy.data.objects.remove(jb, do_unlink=True)

    # --- 4. Rename & material-map Right Joy-Con meshes ---
    for name_src, name_dst, m in (
        ("Base_Combined", "JR_Shell", mat_jc_right),
        ("Button_Y", "Btn_Y", mat_abxy),
        ("Button_A", "Btn_B", mat_abxy),  # Physical right position -> East (B)
        ("Button_B", "Btn_A", mat_abxy),  # Physical bottom position -> South (A)
        ("Button_X", "Btn_X", mat_abxy),  # Physical left position -> West (X)
        ("Button_Plus", "Btn_Menu", mat_center_btns),
        ("Home_Button", "Btn_Guide", mat_home_led),
        ("Button_R", "Bumper_R", mat_bumpers),
        ("Button_ZR", "Trigger_R", mat_triggers),
        ("Button_Rmiddle", "JR_R_Collar", mat_rails),
        ("Side_Part_Main", "JR_Rail", mat_rails),
        ("Button_SL", "JR_SL", mat_rails),
        ("Button_SR", "JR_SR", mat_rails),
        ("Button", "JR_SyncBtn", mat_rails),
        ("Release_button", "JR_Release", mat_rails),
        ("Light1", "JR_Led1", mat_home_led),
        ("Light2", "JR_Led2", mat_rails),
        ("Light3", "JR_Led3", mat_rails),
        ("Light4", "JR_Led4", mat_rails),
        ("Screw", "JR_Screw0", mat_ports),
        ("Screw1", "JR_Screw1", mat_ports),
        ("Screw2", "JR_Screw2", mat_ports),
        ("Screw3", "JR_Screw3", mat_ports),
    ):
        o = bpy.data.objects.get(name_src)
        if o:
            o.name = name_dst
            set_single_mat(o, m)
            parts[name_dst] = o

    # --- 5. Build Pivot hierarchy & Export GLB ---
    col = bpy.context.scene.collection
    root_empty = bpy.data.objects.new("JoyConPair", None)
    col.objects.link(root_empty)

    pivoted = set()

    def make_pivot(pivot_name, world_pos, rot_euler, child_names):
        piv = bpy.data.objects.new(pivot_name, None)
        piv.location = Vector(world_pos)
        piv.rotation_euler = rot_euler
        col.objects.link(piv)
        piv.parent = root_empty
        piv.matrix_parent_inverse = Matrix.Identity(4)
        pmat = Matrix.Translation(Vector(world_pos)) @ piv.rotation_euler.to_matrix().to_4x4()
        inv_p = pmat.inverted()
        for cname in child_names:
            co = parts.get(cname)
            if co is None:
                continue
            pivoted.add(cname)
            co.data.transform(inv_p)
            co.data.update()
            co.location = (0.0, 0.0, 0.0)
            co.rotation_euler = (0.0, 0.0, 0.0)
            co.parent = piv
            co.matrix_parent_inverse = Matrix.Identity(4)
        bpy.context.view_layer.update()

    # Thumbstick pivots (matched ball centers behind front cap)
    for skey, pkey in (("StickL", "Pivot_StickL"), ("StickR", "Pivot_StickR")):
        so = parts[skey]
        pts = [v.co for v in so.data.vertices]
        cx = sum(p.x for p in pts) / len(pts)
        cz = sum(p.z for p in pts) / len(pts)
        cy = max(p.y for p in pts)
        make_pivot(pkey, (cx, cy + 0.025, cz), (0.0, 0.0, 0.0), [skey])

    # Shoulder Triggers ZL / ZR & Bumpers L / R
    for tkey, pkey in (
        ("Trigger_L", "Pivot_LT"),
        ("Trigger_R", "Pivot_RT"),
        ("Bumper_L", "Pivot_LB"),
        ("Bumper_R", "Pivot_RB"),
    ):
        to = parts.get(tkey)
        if to:
            pts = [v.co for v in to.data.vertices]
            tx = sum(p.x for p in pts) / len(pts)
            ty = min(p.y for p in pts) + 0.015
            tz = max(p.z for p in pts) - 0.015
            make_pivot(pkey, (tx, ty, tz), (0.0, 0.0, 0.0), [tkey])

    # Faceplate Buttons
    for bkey in (
        "Dpad_Up", "Dpad_Down", "Dpad_Left", "Dpad_Right",
        "Btn_A", "Btn_B", "Btn_X", "Btn_Y",
        "Btn_View", "Btn_Menu", "Btn_Share", "Btn_Guide",
    ):
        bo = parts.get(bkey)
        if not bo:
            continue
        pts = [v.co for v in bo.data.vertices]
        ctr_b = sum(pts, Vector((0, 0, 0))) / len(pts)
        make_pivot("Pivot_" + bkey, ctr_b, (0.0, 0.0, 0.0), [bkey])

    for k, o in parts.items():
        if k not in pivoted and o is not None:
            o.parent = root_empty
            o.matrix_parent_inverse = Matrix.Identity(4)

    bpy.context.view_layer.objects.active = root_empty
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    win = bpy.context.window_manager.windows[0]
    area3d = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None)
    kw = {"window": win, "screen": win.screen}
    if area3d:
        kw["area"] = area3d
    with bpy.context.temp_override(**kw):
        bpy.ops.export_scene.gltf(
            filepath=OUT_GLB,
            export_format="GLB",
            export_yup=True,
            export_apply=False,
            export_texcoords=True,
            export_normals=True,
            export_materials="EXPORT",
        )
    print("JOYCON_PAIR_HQ_OK:", json.dumps({"parts": sorted(parts.keys())}))


if __name__ == "__main__":
    main()
