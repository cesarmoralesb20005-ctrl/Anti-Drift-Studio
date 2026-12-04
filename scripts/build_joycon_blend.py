#!/usr/bin/env python3
"""Combine, align, preserve proportions, rig pivots, and setup customizable materials for Left + Right Joy-Cons."""

import json
import math
import os

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

REPO_ROOT = "/home/loopedracer/.gemini/antigravity/scratch/xbox-antidrift-gui"
JCL_BLEND = os.path.join(REPO_ROOT, "assets", "JOYCON_LEFT", "source", "joycon_left_final.blend")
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


def extract_faces(src_obj, name, keep_indices, mat):
    keep = set(keep_indices)
    if not keep:
        return None
    bm = bmesh.new()
    bm.from_mesh(src_obj.data)
    bm.faces.ensure_lookup_table()
    dels = [f for f in bm.faces if f.index not in keep]
    if dels:
        bmesh.ops.delete(bm, geom=dels, context="FACES")
    me = bpy.data.meshes.new(name + "_Mesh")
    me.materials.append(mat)
    for f in bm.faces:
        f.material_index = 0
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def set_single_mat(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.material_index = 0
        p.use_smooth = True


def main():
    # --- 1. Load & prepare Left Joy-Con ---
    bpy.ops.wm.open_mainfile(filepath=JCL_BLEND)
    for drop in ("Camera", "Light", "camera_rotation", "Plane.001", "stick.001"):
        o = bpy.data.objects.get(drop)
        if o:
            bpy.data.objects.remove(o, do_unlink=True)

    jcl_raw_objs = [o for o in list(bpy.data.objects) if o.type == "MESH" and len(o.data.vertices) > 0]
    bake_world_and_clear_parents(jcl_raw_objs)
    # Remove remaining unused empties
    for o in list(bpy.data.objects):
        if o.type == "EMPTY":
            bpy.data.objects.remove(o, do_unlink=True)

    # Disable autopack and clear all leftover/missing external images (pure customizable PBR materials)
    bpy.data.use_autopack = False
    for img in list(bpy.data.images):
        if img.name not in ("Render Result", "Viewer Node"):
            bpy.data.images.remove(img)

    # Clear all old Joy-Con L materials and build crisp PBR slots
    for m in list(bpy.data.materials):
        bpy.data.materials.remove(m)

    TARGET_HEIGHT = 1.06
    normalize_group(jcl_raw_objs, Matrix.Identity(4), TARGET_HEIGHT, x_offset=-0.34)

    # --- 2. Import & prepare Right Joy-Con directly into same scene ---
    before_set = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=JCR_FBX)
    jcr_imported = [o for o in list(bpy.data.objects) if o not in before_set]
    jcr_raw_objs = [o for o in jcr_imported if o.type == "MESH" and len(o.data.vertices) > 0]
    bake_world_and_clear_parents(jcr_raw_objs)
    for o in jcr_imported:
        if o.type != "MESH" or len(o.data.vertices) == 0:
            bpy.data.objects.remove(o, do_unlink=True)

    # Map Right Joy-Con rigid basis: (x', y', z') = (+y, -z, -x) so Top=-X -> +Z, Rail=-Y -> -X, Front=+Z -> -Y
    jcr_rot = Matrix((
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, -1.0, 0.0),
        (-1.0, 0.0, 0.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    ))
    normalize_group(jcr_raw_objs, jcr_rot, TARGET_HEIGHT, x_offset=+0.34)
    for img in list(bpy.data.images):
        if img.name not in ("Render Result", "Viewer Node"):
            bpy.data.images.remove(img)

    # --- 3. Build customizable PBR materials (Neon Blue Left + Neon Red Right by default!) ---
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

    # --- 4. Split Left Joy-Con geometry ---
    # Check main_body islands: largest = JL_Body, second (600 verts, upper back) = Trigger_L (ZL), third (50 verts) = capture rim
    mb = bpy.data.objects["main_body"]
    bm = bmesh.new()
    bm.from_mesh(mb.data)
    visited = set()
    mb_islands = []
    for v in bm.verts:
        if v.index in visited: continue
        st = [v]; comp = []; visited.add(v.index)
        while st:
            c = st.pop(); comp.append(c)
            for e in c.link_edges:
                o = e.other_vert(c)
                if o.index not in visited:
                    visited.add(o.index); st.append(o)
        faces = list({f for c in comp for f in c.link_faces})
        pts = [c.co for c in comp]
        cz = sum(p.z for p in pts)/len(pts)
        cy = sum(p.y for p in pts)/len(pts)
        mb_islands.append((len(comp), cz, cy, [f.index for f in faces]))
    bm.free()
    mb_islands.sort(key=lambda t: -t[0])

    body_faces = mb_islands[0][3]
    zl_faces = []
    rim_faces = []
    for nv, cz, cy, fl in mb_islands[1:]:
        if nv >= 200 and cz > 0.25 and cy > 0.0:
            zl_faces.extend(fl)
        else:
            rim_faces.extend(fl)

    parts["JL_Shell"] = extract_faces(mb, "JL_Shell", body_faces, mat_jc_left)
    if zl_faces:
        parts["Trigger_L"] = extract_faces(mb, "Trigger_L", zl_faces, mat_triggers)
    if rim_faces:
        parts["JL_CaptureTrim"] = extract_faces(mb, "JL_CaptureTrim", rim_faces, mat_rails)
    bpy.data.objects.remove(mb, do_unlink=True)

    # Split Left D-Pad 4 buttons
    jlb = bpy.data.objects["buttons"]
    bm_d = bmesh.new()
    bm_d.from_mesh(jlb.data)
    visited = set()
    d_islands = []
    for v in bm_d.verts:
        if v.index in visited: continue
        st = [v]; comp = []; visited.add(v.index)
        while st:
            c = st.pop(); comp.append(c)
            for e in c.link_edges:
                o = e.other_vert(c)
                if o.index not in visited:
                    visited.add(o.index); st.append(o)
        pts = [c.co for c in comp]
        d_islands.append((sum(p.x for p in pts)/len(pts), sum(p.z for p in pts)/len(pts), [f.index for f in {f for c in comp for f in c.link_faces}]))
    bm_d.free()
    mid_x = sum(t[0] for t in d_islands) / len(d_islands)
    mid_z = sum(t[1] for t in d_islands) / len(d_islands)
    for cx, cz, fl in d_islands:
        dx, dz = cx - mid_x, cz - mid_z
        if abs(dz) >= abs(dx):
            k = "Dpad_Up" if dz > 0 else "Dpad_Down"
        else:
            k = "Dpad_Left" if dx < 0 else "Dpad_Right"
        parts[k] = extract_faces(jlb, k, fl, mat_dpad)
    bpy.data.objects.remove(jlb, do_unlink=True)

    # Map remaining Left Joy-Con meshes
    for name_src, name_dst, m in (
        ("stick", "StickL", mat_stick_caps),
        ("minus", "Btn_View", mat_center_btns),
        ("screenshot_button", "Btn_Share", mat_center_btns),
        ("SL", "JL_SL", mat_rails),
        ("SR", "JL_SR", mat_rails),
        ("connect_thingie", "JL_Rail", mat_rails),
        ("connect", "JL_RailLed", mat_home_led),
        ("dpad_void", "JL_DpadVoid", mat_rails),
        ("top_void", "JL_TopVoid", mat_rails),
        ("bottom_void", "JL_BotVoid", mat_rails),
        ("screw1", "JL_Screw1", mat_ports),
        ("screw2", "JL_Screw2", mat_ports),
        ("screw3", "JL_Screw3", mat_ports),
    ):
        o = bpy.data.objects.get(name_src)
        if o:
            o.name = name_dst
            set_single_mat(o, m)
            parts[name_dst] = o

    # --- 5. Map Right Joy-Con meshes ---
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

    # Combine Joystick_top + Joystick_Body cleanly into single StickR object
    jt = bpy.data.objects.get("Joystick_top")
    jb = bpy.data.objects.get("Joystick_Body")
    if jt and jb:
        bm_r = bmesh.new()
        bm_r.from_mesh(jt.data)
        for f in bm_r.faces: f.material_index = 0
        bm_b = bmesh.new()
        bm_b.from_mesh(jb.data)
        v_map = {}
        for v in bm_b.verts:
            v_map[v.index] = bm_r.verts.new(v.co)
        for f in bm_b.faces:
            try:
                nf = bm_r.faces.new([v_map[v.index] for v in f.verts])
                nf.material_index = 1
                nf.smooth = True
            except ValueError:
                pass
        bm_b.free()
        me_sr = bpy.data.meshes.new("StickR_Mesh")
        me_sr.materials.append(mat_stick_caps)
        me_sr.materials.append(mat_stick_rings)
        bm_r.to_mesh(me_sr)
        bm_r.free()
        sr = bpy.data.objects.new("StickR", me_sr)
        bpy.context.scene.collection.objects.link(sr)
        parts["StickR"] = sr
        bpy.data.objects.remove(jt, do_unlink=True)
        bpy.data.objects.remove(jb, do_unlink=True)

    # --- 6. Build Pivot hierarchy & Export GLB ---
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
            if co is None: continue
            pivoted.add(cname)
            co.data.transform(inv_p)
            co.data.update()
            co.location = (0.0, 0.0, 0.0)
            co.rotation_euler = (0.0, 0.0, 0.0)
            co.parent = piv
            co.matrix_parent_inverse = Matrix.Identity(4)
        bpy.context.view_layer.update()

    # Thumbsticks ball centers (~0.065 behind front cap -Y)
    for skey, pkey in (("StickL", "Pivot_StickL"), ("StickR", "Pivot_StickR")):
        so = parts[skey]
        pts = [v.co for v in so.data.vertices]
        cx = sum(p.x for p in pts)/len(pts)
        cz = sum(p.z for p in pts)/len(pts)
        cy = max(p.y for p in pts)  # back socket inside shell
        make_pivot(pkey, (cx, cy + 0.025, cz), (0.0, 0.0, 0.0), [skey])

    # Triggers ZL / ZR & Bumper R
    for tkey, pkey in (("Trigger_L", "Pivot_LT"), ("Trigger_R", "Pivot_RT"), ("Bumper_R", "Pivot_RB")):
        to = parts.get(tkey)
        if to:
            pts = [v.co for v in to.data.vertices]
            tx = sum(p.x for p in pts)/len(pts)
            ty = min(p.y for p in pts) + 0.015
            tz = max(p.z for p in pts) - 0.015
            make_pivot(pkey, (tx, ty, tz), (0.0, 0.0, 0.0), [tkey])

    # Faceplate Buttons (Front = -Y, plunge inward along -Z_qt)
    for bkey in ("Dpad_Up", "Dpad_Down", "Dpad_Left", "Dpad_Right", "Btn_A", "Btn_B", "Btn_X", "Btn_Y", "Btn_View", "Btn_Menu", "Btn_Share", "Btn_Guide"):
        bo = parts.get(bkey)
        if not bo: continue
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
    if area3d: kw["area"] = area3d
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
    print("JOYCON_PAIR_OK:", json.dumps({"parts": sorted(parts.keys())}))


if __name__ == "__main__":
    main()
