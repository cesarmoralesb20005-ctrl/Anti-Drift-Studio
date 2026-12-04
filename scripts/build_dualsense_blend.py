#!/usr/bin/env python3
"""Split, optimize polycount cleanly, rig pivots, and setup customizable PBR zones for DualSense PS5."""

import json
import math
import os

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

REPO_ROOT = "/home/loopedracer/.gemini/antigravity/scratch/xbox-antidrift-gui"
SOURCE_BLEND = os.path.join(REPO_ROOT, "assets", "PS.blend")
TEX_DIR = os.path.join(REPO_ROOT, "assets", "textures_rigged")
PS5_MASK_TEX = os.path.join(TEX_DIR, "ps5_abxy_mask.png")
PS5_EMIS_TEX = os.path.join(TEX_DIR, "ps5_abxy_emissive.png")
OUT_BLEND = os.path.join(REPO_ROOT, "assets", "dualsense_rigged.blend")
OUT_GLB = os.path.join(REPO_ROOT, "assets", "dualsense.glb")


def make_abxy_atlas_mat(name, base_rgba, mask_img, emis_img):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.26
    bsdf.inputs["Metallic"].default_value = 0.04

    tex_m = nt.nodes.new("ShaderNodeTexImage")
    tex_m.image = mask_img
    tex_m.location = (-460, 280)
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.inputs["Factor"].default_value = 1.0
    mix.inputs[6].default_value = base_rgba
    mix.location = (-200, 280)
    nt.links.new(tex_m.outputs["Color"], mix.inputs[7])
    nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])

    tex_e = nt.nodes.new("ShaderNodeTexImage")
    tex_e.image = emis_img
    tex_e.location = (-460, -40)
    nt.links.new(tex_e.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 1.1
    return mat


def make_pbr_mat(name, rgba, roughness=0.38, metallic=0.0, emission_rgba=None, emission_strength=0.0, alpha=1.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if alpha < 0.99:
        bsdf.inputs["Alpha"].default_value = alpha
        mat.blend_method = "BLEND"
    if emission_rgba is not None and emission_strength > 0.0:
        bsdf.inputs["Emission Color"].default_value = emission_rgba
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def make_textured_tint_mat(name, base_rgba, tex_img, roughness=0.30, metallic=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if tex_img is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = tex_img
        tex.location = (-460, 280)
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 1.0
        mix.inputs[6].default_value = base_rgba
        mix.location = (-200, 280)
        nt.links.new(tex.outputs["Color"], mix.inputs[7])
        nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = base_rgba
    return mat


def extract_faces_as_object(src_obj, name, keep_face_indices, material_map):
    """Extract subset of faces preserving UV & material slots cleanly in world coords."""
    keep_set = set(keep_face_indices)
    if not keep_set:
        return None
    bm = bmesh.new()
    bm.from_mesh(src_obj.data)
    bm.faces.ensure_lookup_table()
    # Record old material index mapping
    del_faces = [f for f in bm.faces if f.index not in keep_set]
    if del_faces:
        bmesh.ops.delete(bm, geom=del_faces, context="FACES")

    # Remap materials compactly
    used_old = sorted({f.material_index for f in bm.faces})
    new_mats = []
    old_to_new = {}
    for oi in used_old:
        target_mat = material_map.get(oi)
        if target_mat is None:
            continue
        if target_mat not in new_mats:
            new_mats.append(target_mat)
        old_to_new[oi] = new_mats.index(target_mat)

    for f in bm.faces:
        f.material_index = old_to_new.get(f.material_index, 0)
        f.smooth = True

    me = bpy.data.meshes.new(name + "_Mesh")
    # Populate material slots BEFORE bm.to_mesh(me), otherwise Blender clamps material_index to 0!
    for m in new_mats:
        me.materials.append(m)
    bm.to_mesh(me)
    bm.free()

    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world = src_obj.matrix_world.copy()
    return obj


def decimate_preserve_uv(obj, ratio):
    if obj is None or ratio >= 0.99 or len(obj.data.vertices) < 1200:
        return
    obj.hide_set(False)
    obj.hide_viewport = False
    mod = obj.modifiers.new("Dec", "DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = ratio
    mod.use_collapse_triangulate = False
    deps = bpy.context.evaluated_depsgraph_get()
    deps.update()
    ev = obj.evaluated_get(deps)
    old_me = obj.data
    new_me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=deps)
    new_me.name = old_me.name
    obj.modifiers.remove(mod)
    obj.data = new_me
    if old_me.users == 0:
        bpy.data.meshes.remove(old_me)


def main():
    bpy.ops.wm.open_mainfile(filepath=SOURCE_BLEND)

    # Delete backdrop plane & unwanted objects cleanly
    for drop_name in ("Plane", "Camera", "Light"):
        o = bpy.data.objects.get(drop_name)
        if o:
            bpy.data.objects.remove(o, do_unlink=True)

    # Bake all modifiers & world transforms into mesh vertices via pure matrix math
    # (avoids bpy.ops poll/context bugs when PS.blend lacks an active VIEW_3D object).
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    deps.update()
    mesh_objs = [o for o in list(bpy.data.objects) if o.type == "MESH"]
    for o in mesh_objs:
        wmat = o.matrix_world.copy()
        if o.modifiers:
            ev = o.evaluated_get(deps)
            old_me = o.data
            new_me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=deps)
            new_me.name = old_me.name
            o.modifiers.clear()
            o.data = new_me
            if old_me.users == 0:
                bpy.data.meshes.remove(old_me)
        o.parent = None
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_world = Matrix.Identity(4)
        o.data.transform(wmat)
        o.data.update()

    # Remove empty Dualsense root
    for o in list(bpy.data.objects):
        if o.type == "EMPTY":
            bpy.data.objects.remove(o, do_unlink=True)

    # Uniformly rotate +90 deg X so Front (+Z -> -Y), Top (+Y -> +Z), Right (+X -> +X)
    # and center + scale uniformly to max_dim = 1.60 (identical frame to Xbox 1.54!)
    rot_mat = Matrix.Rotation(math.radians(90.0), 4, "X")
    all_pts = [rot_mat @ v.co for o in mesh_objs for v in o.data.vertices]
    mn = Vector((min(p[i] for p in all_pts) for i in range(3)))
    mx = Vector((max(p[i] for p in all_pts) for i in range(3)))
    ctr = (mn + mx) * 0.5
    dims = mx - mn
    scale_f = 1.60 / max(dims.x, dims.y, dims.z)

    for o in mesh_objs:
        o.data.transform(rot_mat)
        for v in o.data.vertices:
            v.co = (v.co - ctr) * scale_f
        o.data.update()

    # Load crisp 2x2 PlayStation glyph atlas
    mask_img = bpy.data.images.load(PS5_MASK_TEX, check_existing=False)
    emis_img = bpy.data.images.load(PS5_EMIS_TEX, check_existing=False)
    mask_img.reload()
    emis_img.reload()

    # Build customizable PBR materials
    mat_shell = make_pbr_mat("Mat_ShellFront", (0.94, 0.95, 0.97, 1.0), roughness=0.38)
    mat_bottom = make_pbr_mat("Mat_ShellBack", (0.90, 0.91, 0.94, 1.0), roughness=0.45)
    mat_trim = make_pbr_mat("Mat_PS_Trim", (0.08, 0.09, 0.11, 1.0), roughness=0.20, metallic=0.05)
    mat_touchpad = make_pbr_mat("Mat_PS_Touchpad", (0.93, 0.94, 0.96, 1.0), roughness=0.35)
    mat_lightbar = make_pbr_mat(
        "Mat_PS_Lightbar",
        (0.18, 0.52, 1.0, 1.0),
        roughness=0.12,
        emission_rgba=(0.18, 0.52, 1.0, 1.0),
        emission_strength=1.8,
    )
    mat_stick_caps = make_pbr_mat("Mat_StickCaps", (0.10, 0.11, 0.13, 1.0), roughness=0.65)
    mat_stick_stems = make_pbr_mat("Mat_StickRings", (0.14, 0.15, 0.18, 1.0), roughness=0.40)
    mat_bumpers = make_pbr_mat("Mat_Bumpers", (0.12, 0.13, 0.16, 1.0), roughness=0.35)
    mat_triggers = make_pbr_mat("Mat_Triggers", (0.11, 0.12, 0.15, 1.0), roughness=0.38)
    mat_btn_core = make_abxy_atlas_mat("Mat_ABXY_Core", (0.92, 0.94, 0.97, 1.0), mask_img, emis_img)
    mat_btn_glass = make_pbr_mat("Mat_ABXY_Glass", (0.95, 0.97, 1.0, 0.28), roughness=0.06, alpha=0.28)
    mat_dpad_core = make_pbr_mat("Mat_Dpad", (0.88, 0.90, 0.94, 1.0), roughness=0.28)
    mat_dpad_glass = make_pbr_mat("Mat_Dpad_Glass", (0.95, 0.97, 1.0, 0.30), roughness=0.06, alpha=0.30)
    mat_center_btns = make_pbr_mat("Mat_CenterButtons", (0.90, 0.92, 0.95, 1.0), roughness=0.32)
    mat_ps_logo = make_pbr_mat("Mat_GuideGlow", (0.14, 0.16, 0.20, 1.0), roughness=0.25, metallic=0.15)
    mat_mic = make_pbr_mat(
        "Mat_PS_Mic",
        (0.95, 0.42, 0.16, 1.0),
        roughness=0.25,
        emission_rgba=(0.95, 0.42, 0.16, 1.0),
        emission_strength=1.2,
    )
    mat_ports = make_pbr_mat("Mat_Ports", (0.16, 0.18, 0.22, 1.0), roughness=0.35, metallic=0.50)

    parts = {}

    # 1. Static Shells: 'main controler' + 'main controler.001' + 'headphones' + 'usb'
    mc0 = bpy.data.objects["main controler"]
    # mc0 materials: 0=main_controler, 1=emission_blue, 2=plastic white , 3=outershel_bottom
    parts["PS_Shell_White"] = extract_faces_as_object(
        mc0, "PS_Shell_White", [f.index for f in mc0.data.polygons if f.material_index in (0, 2)],
        {0: mat_shell, 2: mat_shell},
    )
    parts["PS_Shell_Bottom"] = extract_faces_as_object(
        mc0, "PS_Shell_Bottom", [f.index for f in mc0.data.polygons if f.material_index == 3],
        {3: mat_bottom},
    )
    bpy.data.objects.remove(mc0, do_unlink=True)

    mc1 = bpy.data.objects["main controler.001"]
    # mc1 materials: 0=black plastik, 1=emission_blue, 2=plastic white 
    parts["PS_Trim_Center"] = extract_faces_as_object(
        mc1, "PS_Trim_Center", [f.index for f in mc1.data.polygons if f.material_index in (0, 2)],
        {0: mat_trim, 2: mat_shell},
    )
    parts["PS_Lightbar"] = extract_faces_as_object(
        mc1, "PS_Lightbar", [f.index for f in mc1.data.polygons if f.material_index == 1],
        {1: mat_lightbar},
    )
    decimate_preserve_uv(parts["PS_Trim_Center"], 0.42)
    bpy.data.objects.remove(mc1, do_unlink=True)

    for pname in ("headphones", "usb"):
        po = bpy.data.objects[pname]
        decimate_preserve_uv(po, 0.45)
        po.data.materials.clear()
        po.data.materials.append(mat_ports)
        for p in po.data.polygons:
            p.material_index = 0
            p.use_smooth = True
        po.name = "PS_Port_" + pname
        parts[po.name] = po

    # 2. Touchpad & Mic & PS Logo
    tp = bpy.data.objects["touchpad"]
    tp.data.materials.clear()
    tp.data.materials.append(mat_touchpad)
    for p in tp.data.polygons: p.material_index = 0; p.use_smooth = True
    tp.name = "Touchpad"
    parts["Touchpad"] = tp

    mic = bpy.data.objects["button_mic"]
    mic.data.materials.clear()
    mic.data.materials.append(mat_mic)
    for p in mic.data.polygons: p.material_index = 0; p.use_smooth = True
    mic.name = "Btn_Mic"
    parts["Btn_Mic"] = mic

    psl = bpy.data.objects["ps_logo"]
    decimate_preserve_uv(psl, 0.25)
    psl.data.materials.clear()
    psl.data.materials.append(mat_ps_logo)
    for p in psl.data.polygons: p.material_index = 0; p.use_smooth = True
    psl.name = "Btn_Guide"
    parts["Btn_Guide"] = psl

    # 3. Sticks (split Left x<0, Right x>0)
    stk = bpy.data.objects["sticks"]
    for side, cond in (("StickL", lambda x: x < 0.0), ("StickR", lambda x: x >= 0.0)):
        keep = [f.index for f in stk.data.polygons if cond((stk.matrix_world @ f.center).x)]
        # materials in sticks: 0 = dome/stem, 1 = thumb cap (or vice versa)
        so = extract_faces_as_object(stk, side, keep, {0: mat_stick_caps, 1: mat_stick_stems})
        parts[side] = so
    bpy.data.objects.remove(stk, do_unlink=True)

    # 4. Options / Create (split Left x<0 -> Btn_View, Right x>0 -> Btn_Menu)
    opt = bpy.data.objects["options"]
    for bname, cond in (("Btn_View", lambda x: x < 0.0), ("Btn_Menu", lambda x: x >= 0.0)):
        keep = [f.index for f in opt.data.polygons if cond((opt.matrix_world @ f.center).x)]
        bo = extract_faces_as_object(opt, bname, keep, {0: mat_center_btns})
        parts[bname] = bo
    bpy.data.objects.remove(opt, do_unlink=True)

    # 5. Shoulder L1/R1 & Triggers L2/R2
    # In transformed Blender coords (+90 deg X + centered): original Z (height) became +Y?! Wait:
    # Original +Z -> -Y (Blender Front!), Original +Y (Top) -> +Z (Blender Top!).
    # Earlier original crease between L1 & L2 was z = 0.0155 -> NOW in rotated Blender coords:
    # y_new = (-0.0155 + ...), meaning y_new < split_y is L1 (more toward Front -Y!) and y_new > split_y is L2 (more toward Back +Y!)!!
    # Let's compute exact y_front split dynamically at original z=0.0155 transformed!
    trig_obj = bpy.data.objects["trigers"]
    trig_ys = [(trig_obj.matrix_world @ v.co).y for v in trig_obj.data.vertices]
    # L1 sits closer to front (-Y), L2 trigger sits further back (+Y); crease is at ~48% from front edge
    split_y_shoulder = min(trig_ys) + 0.48 * (max(trig_ys) - min(trig_ys))
    for side, xcond in (("L", lambda x: x < 0.0), ("R", lambda x: x >= 0.0)):
        bumper_f = []
        trig_f = []
        for f in trig_obj.data.polygons:
            fc = trig_obj.matrix_world @ f.center
            if not xcond(fc.x):
                continue
            if fc.y < split_y_shoulder:
                bumper_f.append(f.index)
            else:
                trig_f.append(f.index)
        bo = extract_faces_as_object(trig_obj, "Bumper_" + side, bumper_f, {0: mat_bumpers})
        to = extract_faces_as_object(trig_obj, "Trigger_" + side, trig_f, {0: mat_triggers})
        decimate_preserve_uv(bo, 0.45)
        decimate_preserve_uv(to, 0.45)
        parts["Bumper_" + side] = bo
        parts["Trigger_" + side] = to
    bpy.data.objects.remove(trig_obj, do_unlink=True)

    # 6. Face Buttons (Cross=Btn_A, Circle=Btn_B, Square=Btn_X, Triangle=Btn_Y) & D-Pad (U/D/L/R)
    btns_obj = bpy.data.objects["buttons"]
    # Classify every loose island inside buttons_obj by its center in rotated coords (Right=+X, Top=+Z, Front=-Y)
    bm_b = bmesh.new()
    bm_b.from_mesh(btns_obj.data)
    visited = set()
    face_groups = {
        "Btn_A": [], "Btn_B": [], "Btn_X": [], "Btn_Y": [],
        "Dpad_Up": [], "Dpad_Down": [], "Dpad_Left": [], "Dpad_Right": [],
    }
    for v in bm_b.verts:
        if v.index in visited: continue
        st = [v]
        comp = []
        visited.add(v.index)
        while st:
            cur = st.pop()
            comp.append(cur)
            for e in cur.link_edges:
                oth = e.other_vert(cur)
                if oth.index not in visited:
                    visited.add(oth.index)
                    st.append(oth)
        faces = list({f for c in comp for f in c.link_faces})
        pts = [btns_obj.matrix_world @ c.co for c in comp]
        cx = sum(p.x for p in pts) / len(pts)
        cz = sum(p.z for p in pts) / len(pts)
        if cx > 0.0:
            # Right side ABXY cluster around cx ~ +0.52, cz ~ +0.11
            # Y (top), A (bottom), X (left), B (right)
            dx = cx - 0.52
            dz = cz - 0.11
            # Compute local cluster offset properly after loop or relative to 4 neighbors!
            face_groups.setdefault("_R_ISLANDS", []).append((cx, cz, [f.index for f in faces]))
        else:
            face_groups.setdefault("_L_ISLANDS", []).append((cx, cz, [f.index for f in faces]))
    bm_b.free()

    # Exact diamond classification using actual cluster centroids
    for side_key, names in (("_R_ISLANDS", ("Btn_Y", "Btn_A", "Btn_X", "Btn_B")), ("_L_ISLANDS", ("Dpad_Up", "Dpad_Down", "Dpad_Left", "Dpad_Right"))):
        items = face_groups.pop(side_key, [])
        if not items:
            continue
        mid_x = sum(t[0] for t in items) / len(items)
        mid_z = sum(t[1] for t in items) / len(items)
        for cx, cz, flist in items:
            dx = cx - mid_x
            dz = cz - mid_z
            if abs(dz) >= abs(dx):
                key = names[0] if dz > 0 else names[1]  # Top vs Bottom
            else:
                key = names[2] if dx < 0 else names[3]  # Left vs Right
            face_groups[key].extend(flist)

    quadrant_uv = {
        "Btn_Y": (0.0, 0.5),
        "Btn_B": (0.5, 0.5),
        "Btn_X": (0.0, 0.0),
        "Btn_A": (0.5, 0.0),
    }

    for key, flist in face_groups.items():
        if key.startswith("Btn_"):
            obj_p = extract_faces_as_object(btns_obj, key, flist, {0: mat_btn_core, 1: mat_btn_glass})
        else:
            obj_p = extract_faces_as_object(btns_obj, key, flist, {0: mat_dpad_core, 1: mat_dpad_glass})
        if obj_p:
            # Planar-project crisp PlayStation glyph quadrant onto each ABXY button before decimating
            if key in quadrant_uv:
                bm_uv = bmesh.new()
                bm_uv.from_mesh(obj_p.data)
                uv_lay = bm_uv.loops.layers.uv.verify()
                pts_uv = [v.co for v in bm_uv.verts]
                cx_b = sum(p.x for p in pts_uv) / len(pts_uv)
                cz_b = sum(p.z for p in pts_uv) / len(pts_uv)
                r_b = max(
                    max(abs(p.x - cx_b) for p in pts_uv),
                    max(abs(p.z - cz_b) for p in pts_uv),
                    1e-4,
                )
                u0, v0 = quadrant_uv[key]
                for f in bm_uv.faces:
                    for lp in f.loops:
                        nx_u = (lp.vert.co.x - cx_b) / r_b
                        nz_v = (lp.vert.co.z - cz_b) / r_b
                        lp[uv_lay].uv = (u0 + 0.25 + nx_u * 0.22, v0 + 0.25 + nz_v * 0.22)
                bm_uv.to_mesh(obj_p.data)
                bm_uv.free()
            decimate_preserve_uv(obj_p, 0.35)
            parts[key] = obj_p
    bpy.data.objects.remove(btns_obj, do_unlink=True)

    # 6b. Recess PS_Trim_Center behind every faceplate button so depressing buttons never clips the inner backing shell
    trim_obj = parts.get("PS_Trim_Center")
    if trim_obj is not None:
        shell_hidden_btns = (
            "Btn_A", "Btn_B", "Btn_X", "Btn_Y",
            "Dpad_Up", "Dpad_Down", "Dpad_Left", "Dpad_Right",
            "Btn_View", "Btn_Menu",
        )
        exposed_trim_btns = ("Btn_Guide", "Btn_Mic")

        btn_cyls = []
        for bname in shell_hidden_btns:
            bo = parts.get(bname)
            if bo is None:
                continue
            pts = [bo.matrix_world @ v.co for v in bo.data.vertices]
            cx = sum(p.x for p in pts) / len(pts)
            cz = sum(p.z for p in pts) / len(pts)
            r_btn = max(((p.x - cx) ** 2 + (p.z - cz) ** 2) ** 0.5 for p in pts)
            target_y = max(max(p.y for p in pts) + 0.008, min(p.y for p in pts) + 0.042)
            btn_cyls.append((cx, cz, (r_btn + 0.015) ** 2, target_y))

        exposed_data = []
        for bname in exposed_trim_btns:
            bo = parts.get(bname)
            if bo is None:
                continue
            pts = [bo.matrix_world @ v.co for v in bo.data.vertices]
            cx = sum(p.x for p in pts) / len(pts)
            cz = sum(p.z for p in pts) / len(pts)
            r_btn = max(((p.x - cx) ** 2 + (p.z - cz) ** 2) ** 0.5 for p in pts)
            target_y = max(max(p.y for p in pts) + 0.008, min(p.y for p in pts) + 0.036)
            bo_inv = bo.matrix_world.inverted()
            ray_dir = (bo_inv.to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized()
            exposed_data.append((bo, bo_inv, ray_dir, cx, cz, (r_btn + 0.004) ** 2, target_y))

        t_wmat = trim_obj.matrix_world
        t_inv = t_wmat.inverted()
        for v in trim_obj.data.vertices:
            wp = t_wmat @ v.co
            if wp.y >= -0.02:
                continue
            new_y = wp.y
            for cx, cz, r2, target_y in btn_cyls:
                if (wp.x - cx) ** 2 + (wp.z - cz) ** 2 <= r2 and new_y < target_y:
                    new_y = target_y
            for bo, bo_inv, ray_dir, cx, cz, r2, target_y in exposed_data:
                if (wp.x - cx) ** 2 + (wp.z - cz) ** 2 <= r2 and new_y < target_y:
                    ok, _, _, _ = bo.ray_cast(bo_inv @ Vector((wp.x, -1.0, wp.z)), ray_dir)
                    if ok:
                        new_y = target_y
            if new_y > wp.y:
                wp.y = new_y
                v.co = t_inv @ wp
        trim_obj.data.update()

    # Create hierarchy & Pivot Empties
    col = bpy.context.scene.collection
    root_empty = bpy.data.objects.new("DualSenseController", None)
    col.objects.link(root_empty)

    for sname in ("PS_Shell_White", "PS_Shell_Bottom", "PS_Trim_Center", "PS_Lightbar", "PS_Port_headphones", "PS_Port_usb"):
        so = parts.get(sname)
        if so:
            so.parent = root_empty
            so.matrix_parent_inverse = Matrix.Identity(4)

    def make_pivot(pivot_name, world_pos, rot_euler, child_names):
        piv = bpy.data.objects.new(pivot_name, None)
        piv.empty_display_size = 0.08
        piv.empty_display_type = "ARROWS"
        piv.location = Vector(world_pos)
        piv.rotation_euler = rot_euler
        col.objects.link(piv)
        piv.parent = root_empty
        piv.matrix_parent_inverse = Matrix.Identity(4)
        piv_mat = Matrix.Translation(Vector(world_pos)) @ piv.rotation_euler.to_matrix().to_4x4()
        inv_piv = piv_mat.inverted()
        for cname in child_names:
            co = parts.get(cname)
            if co is None:
                continue
            co.data.transform(inv_piv)
            co.data.update()
            co.location = (0.0, 0.0, 0.0)
            co.rotation_euler = (0.0, 0.0, 0.0)
            co.scale = (1.0, 1.0, 1.0)
            co.parent = piv
            co.matrix_parent_inverse = Matrix.Identity(4)
        bpy.context.view_layer.update()
        return piv

    # Thumbstick ball centers (base of stem: ~0.075 inside controller along +Y from cap top)
    for stk_name, piv_name in (("StickL", "Pivot_StickL"), ("StickR", "Pivot_StickR")):
        so = parts[stk_name]
        pts = [v.co for v in so.data.vertices]
        cx = sum(p.x for p in pts) / len(pts)
        cz = sum(p.z for p in pts) / len(pts)
        y_top = min(p.y for p in pts)  # front-most cap surface (-Y)
        ball_pos = Vector((cx, y_top + 0.095, cz))
        make_pivot(piv_name, ball_pos, (0.0, 0.0, 0.0), [stk_name])

    # Bumpers L1/R1 & Triggers L2/R2
    for side in ("L", "R"):
        bo = parts["Bumper_" + side]
        bpts = [v.co for v in bo.data.vertices]
        bx = sum(p.x for p in bpts) / len(bpts)
        by = sum(p.y for p in bpts) / len(bpts)
        bz = min(p.z for p in bpts)
        make_pivot("Pivot_" + side + "B", (bx, by, bz), (0.0, 0.0, 0.0), ["Bumper_" + side])

        to = parts["Trigger_" + side]
        tpts = [v.co for v in to.data.vertices]
        tx = sum(p.x for p in tpts) / len(tpts)
        ty = min(p.y for p in tpts) + 0.01  # upper-front hinge!
        tz = max(p.z for p in tpts) - 0.01
        make_pivot("Pivot_" + side + "T", (tx, ty, tz), (0.0, 0.0, 0.0), ["Trigger_" + side])

    # Faceplate Buttons (Front = -Y, plunge inward along +Y_bl / -Z_qt!)
    for bname in ("Btn_A", "Btn_B", "Btn_X", "Btn_Y", "Dpad_Up", "Dpad_Down", "Dpad_Left", "Dpad_Right", "Btn_View", "Btn_Menu", "Btn_Guide", "Btn_Mic", "Touchpad"):
        bo = parts.get(bname)
        if bo is None:
            continue
        pts = [v.co for v in bo.data.vertices]
        ctr_b = sum(pts, Vector((0, 0, 0))) / len(pts)
        nrm = Vector((0, 0, 0))
        for p in bo.data.polygons:
            if p.normal.y < -0.5:
                nrm += p.normal * p.area
        if nrm.length < 1e-5:
            nrm = Vector((0.0, -1.0, 0.0))
        else:
            nrm.normalize()
        # Local -Y tracks nrm -> glTF +Z outward
        rot_b = (-nrm).to_track_quat("Y", "Z").to_euler()
        piv_n = "Pivot_" + bname
        make_pivot(piv_n, ctr_b, rot_b, [bname])

    # Save & Export GLB (use a VIEW_3D area override in case source .blend opened without 3D active context)
    bpy.context.view_layer.objects.active = root_empty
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
            export_apply=False,
            export_texcoords=True,
            export_normals=True,
            export_materials="EXPORT",
        )
    tot_v = sum(len(o.data.vertices) for o in bpy.data.objects if o.type == "MESH")
    print("DUALSENSE_OK:", json.dumps({"verts": tot_v, "parts": sorted(parts.keys())}))


if __name__ == "__main__":
    main()
