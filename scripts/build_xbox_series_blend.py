#!/usr/bin/env python3
"""Split, rig, and material-zone the user's Xbox controller GLB without altering proportions."""

import json
import math
import os
import sys

import bpy
import bmesh
from mathutils import Matrix, Vector

REPO_ROOT = "/home/loopedracer/.gemini/antigravity/scratch/xbox-antidrift-gui"
SOURCE_GLB = os.path.join(REPO_ROOT, "assets", "XBOX CONTROLLER", "source", "xbox controller.glb")
ABXY_MASK_TEX = os.path.join(REPO_ROOT, "assets", "textures_rigged", "abxy_base_mask.png")
ABXY_EMIS_TEX = os.path.join(REPO_ROOT, "assets", "textures_rigged", "abxy_letters_emissive.png")
OUT_BLEND = os.path.join(REPO_ROOT, "assets", "xseires.blend")
OUT_GLB = os.path.join(REPO_ROOT, "assets", "xbox_series.glb")


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablock in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights, bpy.data.images):
        for item in list(datablock):
            if item.users == 0:
                datablock.remove(item)
    # Remove any leftover imported data cleanly
    for img in list(bpy.data.images):
        if img.name not in ("Render Result", "Viewer Node"):
            bpy.data.images.remove(img)
    for m in list(bpy.data.materials):
        bpy.data.materials.remove(m)
    for me in list(bpy.data.meshes):
        bpy.data.meshes.remove(me)


def make_pbr_mat(name, rgba, roughness=0.42, metallic=0.0, specular=0.5, emission_rgba=None, emission_strength=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = specular
    if emission_rgba is not None and emission_strength > 0.0:
        bsdf.inputs["Emission Color"].default_value = emission_rgba
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def make_abxy_mat(name, base_rgba, mask_img, emis_img, emission_strength=0.9):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.22
    bsdf.inputs["Metallic"].default_value = 0.04

    tex_mask = nt.nodes.new("ShaderNodeTexImage")
    tex_mask.image = mask_img
    tex_mask.location = (-500, 320)

    mix_base = nt.nodes.new("ShaderNodeMix")
    mix_base.data_type = "RGBA"
    mix_base.blend_type = "MULTIPLY"
    mix_base.inputs["Factor"].default_value = 1.0
    mix_base.inputs[6].default_value = base_rgba
    mix_base.location = (-220, 320)
    nt.links.new(tex_mask.outputs["Color"], mix_base.inputs[7])
    nt.links.new(mix_base.outputs[2], bsdf.inputs["Base Color"])

    tex_emis = nt.nodes.new("ShaderNodeTexImage")
    tex_emis.image = emis_img
    tex_emis.location = (-500, -40)
    nt.links.new(tex_emis.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def classify_island(verts, faces, world_mat):
    coords = [world_mat @ v.co for v in verts]
    nv = len(verts)
    ctr = [sum(p[i] for p in coords) / nv for i in range(3)]
    mn = [min(p[i] for p in coords) for i in range(3)]
    mx = [max(p[i] for p in coords) for i in range(3)]
    x, y, z = ctr

    # Major shells
    if nv == 6302:
        return "Shell_Front"
    if nv == 1807:
        return "Shell_Back"
    if nv == 64 and abs(x) < 0.06 and z < -0.05:
        # Rear lower center trim slot on back shell
        return "Shell_Back"

    # Left & Right Thumbsticks + static bezel rings
    if y < -0.04 and ((abs(x - (-0.382)) < 0.095 and abs(z - 0.270) < 0.095) or (abs(x - 0.197) < 0.095 and abs(z - 0.060) < 0.095)):
        is_left = x < 0.0
        if nv == 490 or nv < 12:
            return "StickRing_L" if is_left else "StickRing_R"
        return "StickL" if is_left else "StickR"

    # D-Pad (cross + recessed wall skirt move together)
    if y < -0.10 and -0.32 < x < -0.07 and -0.10 < z < 0.16:
        return "Dpad"

    # Face buttons ABXY
    if y < -0.05:
        if 0.43 < x < 0.56 and 0.19 < z < 0.33:
            return "Btn_B"
        if 0.32 < x < 0.45 and 0.10 < z < 0.23:
            return "Btn_A"
        if 0.22 < x < 0.35 and 0.20 < z < 0.34:
            return "Btn_X"
        if 0.32 < x < 0.46 and 0.30 < z < 0.43:
            return "Btn_Y"

    # View / Menu
    if y < -0.05 and abs(z - 0.27) < 0.05:
        if -0.15 < x < -0.07:
            return "Btn_View"
        if 0.07 < x < 0.15:
            return "Btn_Menu"

    # Guide (Xbox orb): 485 = surrounding dome, 241 = illuminated Xbox X + halo ring, <100 = outer shell trim segments
    if abs(x) < 0.075 and 0.34 < z < 0.48 and y < -0.02:
        if nv == 485:
            return "Btn_Guide_Dome"
        if nv == 241:
            return "Btn_Guide_Glow"
        return "Shell_Front"

    # Bumpers LB / RB (440 main cap; 38-48 inner edge seam stays with Top_USB_Trim slot)
    if abs(x) > 0.19 and z > 0.35 and y < 0.14:
        if nv == 440:
            return "Bumper_L" if x < 0 else "Bumper_R"
        return "Top_USB_Trim"

    # Triggers LT / RT (including 6-vert seam piece at RT edge)
    if abs(x) > 0.30 and 0.27 < z < 0.47 and y > 0.04:
        return "Trigger_L" if x < 0 else "Trigger_R"

    # Top bezel / Sync button / USB port metal
    if z > 0.40 and abs(x) < 0.29 and y > -0.06:
        # Wireless Sync push-button on top front-left (101, 40 verts + icon? Sync icon is around x=-0.16..?)
        if -0.145 < x < -0.088 and z > 0.48:
            return "Sync_Button"
        # Inner USB connector housing (center x in [-0.046, 0.046], z in [0.42, 0.487])
        if abs(x) < 0.048 and 0.035 < y < 0.090 and 0.420 < z < 0.490:
            return "Ports_Detail"
        # Wide strip above battery cover spans [-0.275, +0.275] at y~0.10 -> keep Battery_Cover / Top_USB_Trim clean
        if mn[0] < -0.24 and mx[0] > 0.24:
            return "Battery_Cover"
        return "Top_USB_Trim"

    # Back Battery Cover panel & embossed XBOX mark
    if -0.32 < x < 0.32 and 0.0 < z < 0.44 and y > 0.03:
        return "Battery_Cover"

    # Side Grips (including small top grip clip at [0.575, 0.053, 0.351])
    if abs(x) > 0.38 and y > -0.02 and z < 0.39:
        return "Side_Grips"

    # Bottom 3.5mm audio jack + expansion port
    if z < -0.10 and abs(x) < 0.16:
        return "Ports_Detail"

    return "Shell_Front"


def main():
    clear_scene()

    bpy.ops.import_scene.gltf(filepath=SOURCE_GLB)
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    assert len(meshes) == 1, f"Expected 1 imported mesh, found {len(meshes)}: {[m.name for m in meshes]}"
    src_obj = meshes[0]

    # Remove empty parent 'root' keeping exact world transform of src_obj
    bpy.ops.object.select_all(action="DESELECT")
    src_obj.select_set(True)
    bpy.context.view_layer.objects.active = src_obj
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    for o in list(bpy.context.scene.objects):
        if o != src_obj:
            bpy.data.objects.remove(o, do_unlink=True)

    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Center bounding box at origin and uniformly normalize max dimension to 1.54 (exact original proportions)
    coords_all = [src_obj.matrix_world @ v.co for v in src_obj.data.vertices]
    orig_verts = len(coords_all)
    mn = Vector((min(p[i] for p in coords_all) for i in range(3)))
    mx = Vector((max(p[i] for p in coords_all) for i in range(3)))
    center = (mn + mx) * 0.5
    dims = mx - mn
    scale_factor = 1.54 / max(dims.x, dims.y, dims.z)

    for v in src_obj.data.vertices:
        v.co = (v.co - center) * scale_factor
    src_obj.data.update()

    # Load crisp ABXY mask/emissive maps (always reload from disk)
    mask_img = bpy.data.images.load(ABXY_MASK_TEX, check_existing=False)
    emis_img = bpy.data.images.load(ABXY_EMIS_TEX, check_existing=False)
    mask_img.reload()
    emis_img.reload()

    # Create customizable materials (defaulting to Robot White edition matching reference aesthetic)
    mats = {
        "Shell_Front": make_pbr_mat("Mat_ShellFront", (0.94, 0.95, 0.96, 1.0), roughness=0.40),
        "Shell_Back": make_pbr_mat("Mat_ShellBack", (0.91, 0.92, 0.94, 1.0), roughness=0.44),
        "Battery_Cover": make_pbr_mat("Mat_BatteryCover", (0.91, 0.92, 0.94, 1.0), roughness=0.44),
        "Side_Grips": make_pbr_mat("Mat_SideGrips", (0.88, 0.89, 0.91, 1.0), roughness=0.62),
        "Top_USB_Trim": make_pbr_mat("Mat_TopTrim", (0.11, 0.12, 0.14, 1.0), roughness=0.30),
        "Bumpers": make_pbr_mat("Mat_Bumpers", (0.91, 0.92, 0.94, 1.0), roughness=0.34),
        "Triggers": make_pbr_mat("Mat_Triggers", (0.90, 0.91, 0.93, 1.0), roughness=0.38),
        "Dpad": make_pbr_mat("Mat_Dpad", (0.09, 0.10, 0.12, 1.0), roughness=0.30, metallic=0.22),
        "StickCaps": make_pbr_mat("Mat_StickCaps", (0.09, 0.10, 0.12, 1.0), roughness=0.66),
        "StickRings": make_pbr_mat("Mat_StickRings", (0.85, 0.86, 0.89, 1.0), roughness=0.36),
        "CenterButtons": make_pbr_mat("Mat_CenterButtons", (0.86, 0.88, 0.90, 1.0), roughness=0.34),
        "Btn_A": make_abxy_mat("Mat_BtnA", (0.09, 0.10, 0.12, 1.0), mask_img, emis_img, 1.0),
        "Btn_B": make_abxy_mat("Mat_BtnB", (0.09, 0.10, 0.12, 1.0), mask_img, emis_img, 1.0),
        "Btn_X": make_abxy_mat("Mat_BtnX", (0.09, 0.10, 0.12, 1.0), mask_img, emis_img, 1.0),
        "Btn_Y": make_abxy_mat("Mat_BtnY", (0.09, 0.10, 0.12, 1.0), mask_img, emis_img, 1.0),
        "GuideDome": make_pbr_mat("Mat_GuideDome", (0.09, 0.10, 0.12, 1.0), roughness=0.18),
        "GuideGlow": make_pbr_mat(
            "Mat_GuideGlow",
            (0.95, 0.97, 0.99, 1.0),
            roughness=0.15,
            emission_rgba=(0.95, 0.98, 1.0, 1.0),
            emission_strength=1.2,
        ),
        "Ports": make_pbr_mat("Mat_Ports", (0.12, 0.13, 0.16, 1.0), roughness=0.36, metallic=0.45),
    }

    part_to_mat = {
        "Shell_Front": mats["Shell_Front"],
        "Shell_Back": mats["Shell_Back"],
        "Battery_Cover": mats["Battery_Cover"],
        "Side_Grips": mats["Side_Grips"],
        "Top_USB_Trim": mats["Top_USB_Trim"],
        "Sync_Button": mats["CenterButtons"],
        "Ports_Detail": mats["Ports"],
        "StickRing_L": mats["StickRings"],
        "StickRing_R": mats["StickRings"],
        "StickL": mats["StickCaps"],
        "StickR": mats["StickCaps"],
        "Dpad": mats["Dpad"],
        "Bumper_L": mats["Bumpers"],
        "Bumper_R": mats["Bumpers"],
        "Trigger_L": mats["Triggers"],
        "Trigger_R": mats["Triggers"],
        "Btn_A": mats["Btn_A"],
        "Btn_B": mats["Btn_B"],
        "Btn_X": mats["Btn_X"],
        "Btn_Y": mats["Btn_Y"],
        "Btn_View": mats["CenterButtons"],
        "Btn_Menu": mats["CenterButtons"],
        "Btn_Guide_Dome": mats["GuideDome"],
        "Btn_Guide_Glow": mats["GuideGlow"],
    }

    # Build vertex/face groups via connected components on original bmesh
    bm_src = bmesh.new()
    bm_src.from_mesh(src_obj.data)
    bm_src.verts.ensure_lookup_table()
    bm_src.faces.ensure_lookup_table()

    visited = set()
    groups = {k: [] for k in part_to_mat}  # part_name -> list of face indices
    world_mat = src_obj.matrix_world.copy()

    for v in bm_src.verts:
        if v.index in visited:
            continue
        stack = [v]
        comp = []
        visited.add(v.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.link_edges:
                other = e.other_vert(cur)
                if other.index not in visited:
                    visited.add(other.index)
                    stack.append(other)
        faces = list({f for c in comp for f in c.link_faces})
        part_name = classify_island(comp, faces, world_mat)
        groups[part_name].extend(f.index for f in faces)

    bm_src.free()

    # Extract each logical part into its own mesh preserving exact UVs, normals, and vertex coordinates
    col = bpy.context.scene.collection
    root_empty = bpy.data.objects.new("XboxController", None)
    root_empty.empty_display_size = 0.2
    col.objects.link(root_empty)

    created_objs = {}
    split_verts_total = 0

    def extract_part(part_name, face_indices, combine_slots=None):
        nonlocal split_verts_total
        bm = bmesh.new()
        bm.from_mesh(src_obj.data)
        bm.faces.ensure_lookup_table()
        keep = set(face_indices)
        del_faces = [f for f in bm.faces if f.index not in keep]
        if del_faces:
            bmesh.ops.delete(bm, geom=del_faces, context="FACES")
        # Assign material index cleanly
        me_part = bpy.data.meshes.new(part_name + "_Mesh")
        bm.to_mesh(me_part)
        bm.free()

        me_part.materials.clear()
        me_part.materials.append(part_to_mat[part_name])
        for p in me_part.polygons:
            p.material_index = 0
            p.use_smooth = True

        obj_part = bpy.data.objects.new(part_name, me_part)
        col.objects.link(obj_part)
        split_verts_total += len(me_part.vertices)
        created_objs[part_name] = obj_part
        return obj_part

    # Merge tiny sibling static shells cleanly where desired? Wait: keeping separate meshes with clean material slots
    # OR keeping Guide_Dome + Guide_Glow on ONE mesh with 2 material slots parented under Btn_Guide!
    # Also keeping Sync_Button inside Top_USB_Trim mesh (2 slots) or separate parented under XboxController: separate parented under XboxController is ultra clean!
    for part_name, face_indices in groups.items():
        if face_indices:
            extract_part(part_name, face_indices)

    # Remove original unsplit mesh
    bpy.data.objects.remove(src_obj, do_unlink=True)

    assert split_verts_total == orig_verts, f"Vertex mismatch: split={split_verts_total} vs orig={orig_verts}"

    # Helper to create pivot Empty at world_pos with given rotation_euler and transform child vertices directly into pivot-local space!
    def make_pivot(pivot_name, world_pos, rot_euler, children_names):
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

        for cname in children_names:
            cobj = created_objs.get(cname)
            if cobj is None:
                continue
            # Vertices are currently in world space with Identity object transform; move them cleanly into pivot-local coords
            cobj.data.transform(inv_piv)
            cobj.data.update()
            cobj.location = (0.0, 0.0, 0.0)
            cobj.rotation_euler = (0.0, 0.0, 0.0)
            cobj.scale = (1.0, 1.0, 1.0)
            cobj.parent = piv
            cobj.matrix_parent_inverse = Matrix.Identity(4)
        bpy.context.view_layer.update()
        return piv

    # Parent static parts directly under XboxController root
    static_parts = [
        "Shell_Front",
        "Shell_Back",
        "Battery_Cover",
        "Side_Grips",
        "Top_USB_Trim",
        "Sync_Button",
        "Ports_Detail",
        "StickRing_L",
        "StickRing_R",
    ]
    for sname in static_parts:
        sobj = created_objs.get(sname)
        if sobj:
            sobj.parent = root_empty
            sobj.matrix_parent_inverse = root_empty.matrix_world.inverted()

    # Orientation helpers:
    # Faceplate tilt: -16 deg around X makes local -Y point straight out along faceplate / stick shafts (0, -0.961, +0.276)!
    # In glTF Y-up export (X, Z, -Y), Blender local -Y becomes glTF local +Z, Blender +Z becomes glTF +Y!
    tilt_16 = (-math.radians(16.0), 0.0, 0.0)
    make_pivot("Pivot_StickL", (-0.382, -0.132, 0.262), tilt_16, ["StickL"])
    make_pivot("Pivot_StickR", (0.196, -0.211, 0.045), tilt_16, ["StickR"])
    make_pivot("Pivot_Dpad", (-0.198, -0.175, 0.021), tilt_16, ["Dpad"])

    # Bumpers pivot at their inner USB-side hinge (x = +-0.198 = inner edge)
    make_pivot("Pivot_LB", (-0.198, 0.055, 0.455), (0.0, 0.0, 0.0), ["Bumper_L"])
    make_pivot("Pivot_RB", (0.198, 0.055, 0.455), (0.0, 0.0, 0.0), ["Bumper_R"])

    # Triggers pivot at their upper-front hinge inside rear shell
    make_pivot("Pivot_LT", (-0.435, 0.068, 0.445), (0.0, 0.0, 0.0), ["Trigger_L"])
    make_pivot("Pivot_RT", (0.435, 0.068, 0.445), (0.0, 0.0, 0.0), ["Trigger_R"])

    # Compute true outward surface normal & centroid for face buttons (so each plunges cleanly into shell along local -Y -> glTF +Z)
    def orient_to_outward_y(out_dir):
        d = out_dir.normalized()
        # Local +Y aligns to -d so local -Y points along d
        return (-d).to_track_quat("Y", "Z").to_euler()

    def button_center_and_normal(mesh_obj):
        me = mesh_obj.data
        pts = [v.co for v in me.vertices]
        ctr = sum(pts, Vector((0, 0, 0))) / len(pts)
        # Filter strictly front-cap faces (normal.y < -0.65) so vertical barrel sides don't skew angle
        nrm = Vector((0, 0, 0))
        for p in me.polygons:
            if p.normal.y < -0.65:
                nrm += p.normal * p.area
        if nrm.length < 1e-5:
            nrm = Vector((0.0, -math.cos(math.radians(16.0)), math.sin(math.radians(16.0))))
        return ctr, nrm.normalized()

    for bname in ("Btn_A", "Btn_B", "Btn_X", "Btn_Y", "Btn_View", "Btn_Menu"):
        bobj = created_objs[bname]
        ctr, nrm = button_center_and_normal(bobj)
        make_pivot("Pivot_" + bname, ctr, orient_to_outward_y(nrm), [bname])

    # Guide button: parent BOTH Guide Dome + Guide Glow under one Pivot_Btn_Guide
    gdome = created_objs["Btn_Guide_Dome"]
    ctr_g, nrm_g = button_center_and_normal(gdome)
    make_pivot("Pivot_Btn_Guide", ctr_g, orient_to_outward_y(nrm_g), ["Btn_Guide_Dome", "Btn_Guide_Glow"])

    # Studio 3-point lighting & camera for Blender preview checks
    def add_light(name, kind, loc, rot_deg, energy, size=2.0, color=(1, 1, 1)):
        ldata = bpy.data.lights.new(name, type=kind)
        ldata.energy = energy
        ldata.color = color
        if hasattr(ldata, "size"):
            ldata.size = size
        lobj = bpy.data.objects.new(name, ldata)
        lobj.location = loc
        lobj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        col.objects.link(lobj)

    add_light("KeyLight", "AREA", (-1.5, -2.2, 1.6), (55, 0, -32), 110, size=2.8, color=(1.0, 0.99, 0.97))
    add_light("FillLight", "AREA", (1.9, -1.8, 1.1), (62, 0, 42), 55, size=3.0, color=(0.88, 0.93, 1.0))
    add_light("RimLight", "AREA", (0.0, 2.0, 1.8), (-48, 0, 0), 80, size=2.5, color=(0.85, 0.95, 1.0))

    cam_data = bpy.data.cameras.new("PreviewCam")
    cam_data.lens = 50
    cam = bpy.data.objects.new("PreviewCam", cam_data)
    col.objects.link(cam)
    bpy.context.scene.camera = cam

    # Save blend & export rigged GLB (with external textures copied/packed cleanly)
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    bpy.ops.export_scene.gltf(
        filepath=OUT_GLB,
        export_format="GLB",
        export_yup=True,
        export_apply=False,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
    )

    report = {
        "orig_verts": orig_verts,
        "split_verts_total": split_verts_total,
        "objects": sorted(created_objs.keys()),
        "pivots": sorted(o.name for o in bpy.data.objects if o.type == "EMPTY"),
    }
    print("RIG_BUILD_OK:", json.dumps(report))


if __name__ == "__main__":
    main()
