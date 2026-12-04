import QtQuick
import QtQuick3D

Node {
    id: root
    objectName: "Root"

    // Resources
    property url textureData: "maps/textureData.png"
    property url textureData12: "maps/textureData12.png"
    Texture {
        id: _0_texture
        generateMipmaps: true
        mipFilter: Texture.Linear
        source: root.textureData
    }
    Texture {
        id: _1_texture
        generateMipmaps: true
        mipFilter: Texture.Linear
        source: root.textureData12
    }
    PrincipledMaterial {
        id: mat_Triggers_material
        objectName: "Mat_Triggers"
        baseColor: "#fff3f5f7"
        roughness: 0.3799999952316284
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_StickCaps_material
        objectName: "Mat_StickCaps"
        baseColor: "#ff555961"
        roughness: 0.6600000262260437
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Ports_material
        objectName: "Mat_Ports"
        baseColor: "#ff61656f"
        metalness: 0.44999998807907104
        roughness: 0.36000001430511475
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ShellBack_material
        objectName: "Mat_ShellBack"
        baseColor: "#fff5f6f8"
        roughness: 0.4399999976158142
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ShellFront_material
        objectName: "Mat_ShellFront"
        baseColor: "#fff8f9fa"
        roughness: 0.4000000059604645
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_SideGrips_material
        objectName: "Mat_SideGrips"
        baseColor: "#fff1f2f5"
        roughness: 0.6200000047683716
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_StickRings_material
        objectName: "Mat_StickRings"
        baseColor: "#ffedeff2"
        roughness: 0.36000001430511475
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_TopTrim_material
        objectName: "Mat_TopTrim"
        baseColor: "#ff5d6169"
        roughness: 0.30000001192092896
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_CenterButtons_material
        objectName: "Mat_CenterButtons"
        baseColor: "#ffeff1f3"
        roughness: 0.3400000035762787
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BatteryCover_material
        objectName: "Mat_BatteryCover"
        baseColor: "#fff5f6f8"
        roughness: 0.4399999976158142
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BtnA_material
        objectName: "Mat_BtnA"
        baseColor: "#ff555961"
        baseColorMap: _0_texture
        metalness: 0.03999999910593033
        roughness: 0.2199999988079071
        emissiveMap: _1_texture
        emissiveFactor: Qt.vector3d(1, 1, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BtnB_material
        objectName: "Mat_BtnB"
        baseColor: "#ff555961"
        baseColorMap: _0_texture
        metalness: 0.03999999910593033
        roughness: 0.2199999988079071
        emissiveMap: _1_texture
        emissiveFactor: Qt.vector3d(1, 1, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_GuideDome_material
        objectName: "Mat_GuideDome"
        baseColor: "#ff555961"
        roughness: 0.18000000715255737
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_GuideGlow_material
        objectName: "Mat_GuideGlow"
        baseColor: "#fff9fcfe"
        roughness: 0.15000000596046448
        emissiveFactor: Qt.vector3d(0.95, 0.98, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BtnX_material
        objectName: "Mat_BtnX"
        baseColor: "#ff555961"
        baseColorMap: _0_texture
        metalness: 0.03999999910593033
        roughness: 0.2199999988079071
        emissiveMap: _1_texture
        emissiveFactor: Qt.vector3d(1, 1, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BtnY_material
        objectName: "Mat_BtnY"
        baseColor: "#ff555961"
        baseColorMap: _0_texture
        metalness: 0.03999999910593033
        roughness: 0.2199999988079071
        emissiveMap: _1_texture
        emissiveFactor: Qt.vector3d(1, 1, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Dpad_material
        objectName: "Mat_Dpad"
        baseColor: "#ff555961"
        metalness: 0.2199999988079071
        roughness: 0.30000001192092896
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Bumpers_material
        objectName: "Mat_Bumpers"
        baseColor: "#fff5f6f8"
        roughness: 0.3400000035762787
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }

    // Nodes:
    Node {
        id: xboxController
        objectName: "XboxController"
        Model {
            id: battery_Cover
            objectName: "Battery_Cover"
            source: "meshes/battery_Cover_Mesh_mesh.mesh"
            materials: [
                mat_BatteryCover_material
            ]
        }
        Node {
            id: pivot_Btn_A
            objectName: "Pivot_Btn_A"
            position: Qt.vector3d(0.388077, 0.174224, 0.170322)
            rotation: Qt.quaternion(0.991762, -0.117055, 0.0516672, 0.00609815)
            Model {
                id: btn_A
                objectName: "Btn_A"
                source: "meshes/btn_A_Mesh_mesh.mesh"
                materials: [
                    mat_BtnA_material
                ]
            }
        }
        Node {
            id: pivot_Btn_B
            objectName: "Pivot_Btn_B"
            position: Qt.vector3d(0.494913, 0.26278, 0.122024)
            rotation: Qt.quaternion(0.983632, -0.120789, 0.132712, 0.0162969)
            Model {
                id: btn_B
                objectName: "Btn_B"
                source: "meshes/btn_B_Mesh_mesh.mesh"
                materials: [
                    mat_BtnB_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Guide
            objectName: "Pivot_Btn_Guide"
            position: Qt.vector3d(-0.000109619, 0.425965, 0.0821199)
            rotation: Qt.quaternion(0.977198, -0.21233, 0, 0)
            Model {
                id: btn_Guide_Dome
                objectName: "Btn_Guide_Dome"
                source: "meshes/btn_Guide_Dome_Mesh_mesh.mesh"
                materials: [
                    mat_GuideDome_material
                ]
            }
            Model {
                id: btn_Guide_Glow
                objectName: "Btn_Guide_Glow"
                source: "meshes/btn_Guide_Glow_Mesh_mesh.mesh"
                materials: [
                    mat_GuideGlow_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Menu
            objectName: "Pivot_Btn_Menu"
            position: Qt.vector3d(0.109504, 0.273706, 0.147077)
            rotation: Qt.quaternion(0.991843, -0.12745, 0.00200699, 0.000257894)
            Model {
                id: btn_Menu
                objectName: "Btn_Menu"
                source: "meshes/btn_Menu_Mesh_mesh.mesh"
                materials: [
                    mat_CenterButtons_material
                ]
            }
        }
        Node {
            id: pivot_Btn_View
            objectName: "Pivot_Btn_View"
            position: Qt.vector3d(-0.109791, 0.272795, 0.144136)
            rotation: Qt.quaternion(0.991647, -0.128864, -0.00551039, -0.000716073)
            Model {
                id: btn_View
                objectName: "Btn_View"
                source: "meshes/btn_View_Mesh_mesh.mesh"
                materials: [
                    mat_CenterButtons_material
                ]
            }
        }
        Node {
            id: pivot_Btn_X
            objectName: "Pivot_Btn_X"
            position: Qt.vector3d(0.286211, 0.272201, 0.150034)
            rotation: Qt.quaternion(0.992358, -0.122435, 0.0152248, 0.0018784)
            Model {
                id: btn_X
                objectName: "Btn_X"
                source: "meshes/btn_X_Mesh_mesh.mesh"
                materials: [
                    mat_BtnX_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Y
            objectName: "Pivot_Btn_Y"
            position: Qt.vector3d(0.392037, 0.369555, 0.111213)
            rotation: Qt.quaternion(0.989, -0.135708, 0.0582954, 0.00799916)
            scale: Qt.vector3d(1, 1, 1)
            Model {
                id: btn_Y
                objectName: "Btn_Y"
                source: "meshes/btn_Y_Mesh_mesh.mesh"
                materials: [
                    mat_BtnY_material
                ]
            }
        }
        Node {
            id: pivot_Dpad
            objectName: "Pivot_Dpad"
            position: Qt.vector3d(-0.198, 0.021, 0.175)
            rotation: Qt.quaternion(0.990268, -0.139173, 0, 0)
            Model {
                id: dpad
                objectName: "Dpad"
                source: "meshes/dpad_Mesh_mesh.mesh"
                materials: [
                    mat_Dpad_material
                ]
            }
        }
        Node {
            id: pivot_LB
            objectName: "Pivot_LB"
            position: Qt.vector3d(-0.198, 0.455, -0.055)
            Model {
                id: bumper_L
                objectName: "Bumper_L"
                source: "meshes/bumper_L_Mesh_mesh.mesh"
                materials: [
                    mat_Bumpers_material
                ]
            }
        }
        Node {
            id: pivot_LT
            objectName: "Pivot_LT"
            position: Qt.vector3d(-0.435, 0.445, -0.068)
            Model {
                id: trigger_L
                objectName: "Trigger_L"
                source: "meshes/trigger_L_Mesh_mesh.mesh"
                materials: [
                    mat_Triggers_material
                ]
            }
        }
        Node {
            id: pivot_RB
            objectName: "Pivot_RB"
            position: Qt.vector3d(0.198, 0.455, -0.055)
            Model {
                id: bumper_R
                objectName: "Bumper_R"
                source: "meshes/bumper_R_Mesh_mesh.mesh"
                materials: [
                    mat_Bumpers_material
                ]
            }
        }
        Node {
            id: pivot_RT
            objectName: "Pivot_RT"
            position: Qt.vector3d(0.435, 0.445, -0.068)
            Model {
                id: trigger_R
                objectName: "Trigger_R"
                source: "meshes/trigger_R_Mesh_mesh.mesh"
                materials: [
                    mat_Triggers_material
                ]
            }
        }
        Node {
            id: pivot_StickL
            objectName: "Pivot_StickL"
            position: Qt.vector3d(-0.382, 0.262, 0.132)
            rotation: Qt.quaternion(0.990268, -0.139173, 0, 0)
            Model {
                id: stickL
                objectName: "StickL"
                source: "meshes/stickL_Mesh_mesh.mesh"
                materials: [
                    mat_StickCaps_material
                ]
            }
        }
        Node {
            id: pivot_StickR
            objectName: "Pivot_StickR"
            position: Qt.vector3d(0.196, 0.045, 0.211)
            rotation: Qt.quaternion(0.990268, -0.139173, 0, 0)
            Model {
                id: stickR
                objectName: "StickR"
                source: "meshes/stickR_Mesh_mesh.mesh"
                materials: [
                    mat_StickCaps_material
                ]
            }
        }
        Model {
            id: ports_Detail
            objectName: "Ports_Detail"
            source: "meshes/ports_Detail_Mesh_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: shell_Back
            objectName: "Shell_Back"
            source: "meshes/shell_Back_Mesh_mesh.mesh"
            materials: [
                mat_ShellBack_material
            ]
        }
        Model {
            id: shell_Front
            objectName: "Shell_Front"
            source: "meshes/shell_Front_Mesh_mesh.mesh"
            materials: [
                mat_ShellFront_material
            ]
        }
        Model {
            id: side_Grips
            objectName: "Side_Grips"
            source: "meshes/side_Grips_Mesh_mesh.mesh"
            materials: [
                mat_SideGrips_material
            ]
        }
        Model {
            id: stickRing_L
            objectName: "StickRing_L"
            source: "meshes/stickRing_L_Mesh_mesh.mesh"
            materials: [
                mat_StickRings_material
            ]
        }
        Model {
            id: stickRing_R
            objectName: "StickRing_R"
            source: "meshes/stickRing_R_Mesh_mesh.mesh"
            materials: [
                mat_StickRings_material
            ]
        }
        Model {
            id: sync_Button
            objectName: "Sync_Button"
            source: "meshes/sync_Button_Mesh_mesh.mesh"
            materials: [
                mat_CenterButtons_material
            ]
        }
        Model {
            id: top_USB_Trim
            objectName: "Top_USB_Trim"
            source: "meshes/top_USB_Trim_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
    }

    // Animations:
}
