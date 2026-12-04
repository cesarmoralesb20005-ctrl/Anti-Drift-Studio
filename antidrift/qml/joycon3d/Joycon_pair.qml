import QtQuick
import QtQuick3D

Node {
    id: root
    objectName: "Root"

    // Resources
    PrincipledMaterial {
        id: mat_ShellBack_material
        objectName: "Mat_ShellBack"
        baseColor: "#fff88681"
        roughness: 0.41999998688697815
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ABXY_Base_material
        objectName: "Mat_ABXY_Base"
        baseColor: "#ff6f7681"
        roughness: 0.3199999928474426
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_CenterButtons_material
        objectName: "Mat_CenterButtons"
        baseColor: "#ff767b86"
        roughness: 0.3400000035762787
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Dpad_material
        objectName: "Mat_Dpad"
        baseColor: "#ff6f7681"
        roughness: 0.3400000035762787
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Bumpers_material
        objectName: "Mat_Bumpers"
        baseColor: "#ff6c737e"
        roughness: 0.36000001430511475
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Triggers_material
        objectName: "Mat_Triggers"
        baseColor: "#ff656c79"
        roughness: 0.3799999952316284
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_StickCaps_material
        objectName: "Mat_StickCaps"
        baseColor: "#ff656973"
        roughness: 0.6399999856948853
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_StickRings_material
        objectName: "Mat_StickRings"
        baseColor: "#ff767b86"
        roughness: 0.3799999952316284
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ShellFront_material
        objectName: "Mat_ShellFront"
        baseColor: "#ff38cef8"
        roughness: 0.41999998688697815
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_TopTrim_material
        objectName: "Mat_TopTrim"
        baseColor: "#ff5d616c"
        roughness: 0.46000000834465027
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_GuideGlow_material
        objectName: "Mat_GuideGlow"
        baseColor: "#ff86edc3"
        roughness: 0.20000000298023224
        emissiveFactor: Qt.vector3d(0.176471, 1, 0.529412)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Ports_material
        objectName: "Mat_Ports"
        baseColor: "#ffa2a6ad"
        metalness: 0.6499999761581421
        roughness: 0.3199999928474426
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }

    // Nodes:
    Node {
        id: joyConPair
        objectName: "JoyConPair"
        Model {
            id: jl_L_Collar
            objectName: "JL_L_Collar"
            source: "meshes/jl_L_Collar_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_Led1
            objectName: "JL_Led1"
            source: "meshes/jl_Led1_Mesh_mesh.mesh"
            materials: [
                mat_GuideGlow_material
            ]
        }
        Model {
            id: jl_Led2
            objectName: "JL_Led2"
            source: "meshes/jl_Led2_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_Led3
            objectName: "JL_Led3"
            source: "meshes/jl_Led3_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_Led4
            objectName: "JL_Led4"
            source: "meshes/jl_Led4_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_Rail
            objectName: "JL_Rail"
            source: "meshes/jl_Rail_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_Release
            objectName: "JL_Release"
            source: "meshes/jl_Release_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_Screw0
            objectName: "JL_Screw0"
            source: "meshes/jl_Screw0_Mesh_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jl_Screw1
            objectName: "JL_Screw1"
            source: "meshes/jl_Screw1_Mesh_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jl_Screw2
            objectName: "JL_Screw2"
            source: "meshes/jl_Screw2_Mesh_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jl_Screw3
            objectName: "JL_Screw3"
            source: "meshes/jl_Screw3_Mesh_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jl_Shell
            objectName: "JL_Shell"
            source: "meshes/jl_Shell_Mesh_mesh.mesh"
            materials: [
                mat_ShellFront_material
            ]
        }
        Model {
            id: jl_SL
            objectName: "JL_SL"
            source: "meshes/jl_SL_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_SR
            objectName: "JL_SR"
            source: "meshes/jl_SR_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jl_SyncBtn
            objectName: "JL_SyncBtn"
            source: "meshes/jl_SyncBtn_Mesh_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_Led1
            objectName: "JR_Led1"
            source: "meshes/mesh_018_mesh.mesh"
            materials: [
                mat_GuideGlow_material
            ]
        }
        Model {
            id: jr_Led2
            objectName: "JR_Led2"
            source: "meshes/mesh_017_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_Led3
            objectName: "JR_Led3"
            source: "meshes/mesh_016_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_Led4
            objectName: "JR_Led4"
            source: "meshes/mesh_015_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_R_Collar
            objectName: "JR_R_Collar"
            source: "meshes/mesh_003_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_Rail
            objectName: "JR_Rail"
            source: "meshes/mesh_019_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_Release
            objectName: "JR_Release"
            source: "meshes/mesh_011_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_Screw0
            objectName: "JR_Screw0"
            source: "meshes/mesh_024_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jr_Screw1
            objectName: "JR_Screw1"
            source: "meshes/mesh_023_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jr_Screw2
            objectName: "JR_Screw2"
            source: "meshes/mesh_022_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jr_Screw3
            objectName: "JR_Screw3"
            source: "meshes/mesh_021_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: jr_Shell
            objectName: "JR_Shell"
            source: "meshes/mesh_020_mesh.mesh"
            materials: [
                mat_ShellBack_material
            ]
        }
        Model {
            id: jr_SL
            objectName: "JR_SL"
            source: "meshes/mesh_013_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_SR
            objectName: "JR_SR"
            source: "meshes/mesh_012_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Model {
            id: jr_SyncBtn
            objectName: "JR_SyncBtn"
            source: "meshes/mesh_014_mesh.mesh"
            materials: [
                mat_TopTrim_material
            ]
        }
        Node {
            id: pivot_Btn_A
            objectName: "Pivot_Btn_A"
            position: Qt.vector3d(0.340848, 0.180251, 0.103801)
            Model {
                id: btn_A
                objectName: "Btn_A"
                source: "meshes/mesh_007_mesh.mesh"
                materials: [
                    mat_ABXY_Base_material
                ]
            }
        }
        Node {
            id: pivot_Btn_B
            objectName: "Pivot_Btn_B"
            position: Qt.vector3d(0.420003, 0.259864, 0.103801)
            Model {
                id: btn_B
                objectName: "Btn_B"
                source: "meshes/mesh_008_mesh.mesh"
                materials: [
                    mat_ABXY_Base_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Guide
            objectName: "Pivot_Btn_Guide"
            position: Qt.vector3d(0.27268, -0.212243, 0.0979002)
            Model {
                id: btn_Guide
                objectName: "Btn_Guide"
                source: "meshes/mesh_010_mesh.mesh"
                materials: [
                    mat_GuideGlow_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Menu
            objectName: "Pivot_Btn_Menu"
            position: Qt.vector3d(0.224819, 0.429909, 0.0993174)
            Model {
                id: btn_Menu
                objectName: "Btn_Menu"
                source: "meshes/mesh_005_mesh.mesh"
                materials: [
                    mat_CenterButtons_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Share
            objectName: "Pivot_Btn_Share"
            position: Qt.vector3d(-0.275, -0.214, 0.0972779)
            Model {
                id: btn_Share
                objectName: "Btn_Share"
                source: "meshes/btn_Share_Mesh_mesh.mesh"
                materials: [
                    mat_CenterButtons_material
                ]
            }
        }
        Node {
            id: pivot_Btn_View
            objectName: "Pivot_Btn_View"
            position: Qt.vector3d(-0.228, 0.428, 0.0955)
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
            position: Qt.vector3d(0.262238, 0.259864, 0.103801)
            Model {
                id: btn_X
                objectName: "Btn_X"
                source: "meshes/mesh_009_mesh.mesh"
                materials: [
                    mat_ABXY_Base_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Y
            objectName: "Pivot_Btn_Y"
            position: Qt.vector3d(0.340848, 0.338018, 0.103801)
            Model {
                id: btn_Y
                objectName: "Btn_Y"
                source: "meshes/mesh_006_mesh.mesh"
                materials: [
                    mat_ABXY_Base_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Down
            objectName: "Pivot_Dpad_Down"
            position: Qt.vector3d(-0.3473, -0.122972, 0.10397)
            Model {
                id: dpad_Down
                objectName: "Dpad_Down"
                source: "meshes/dpad_Down_Mesh_mesh.mesh"
                materials: [
                    mat_Dpad_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Left
            objectName: "Pivot_Dpad_Left"
            position: Qt.vector3d(-0.423328, -0.047, 0.10397)
            Model {
                id: dpad_Left
                objectName: "Dpad_Left"
                source: "meshes/dpad_Left_Mesh_mesh.mesh"
                materials: [
                    mat_Dpad_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Right
            objectName: "Pivot_Dpad_Right"
            position: Qt.vector3d(-0.271272, -0.047, 0.10397)
            Model {
                id: dpad_Right
                objectName: "Dpad_Right"
                source: "meshes/dpad_Right_Mesh_mesh.mesh"
                materials: [
                    mat_Dpad_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Up
            objectName: "Pivot_Dpad_Up"
            position: Qt.vector3d(-0.3473, 0.0289723, 0.10397)
            Model {
                id: dpad_Up
                objectName: "Dpad_Up"
                source: "meshes/dpad_Up_Mesh_mesh.mesh"
                materials: [
                    mat_Dpad_material
                ]
            }
        }
        Node {
            id: pivot_LB
            objectName: "Pivot_LB"
            position: Qt.vector3d(-0.388683, 0.515, 0.0582065)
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
            position: Qt.vector3d(-0.360765, 0.508158, -0.0150047)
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
            position: Qt.vector3d(0.388683, 0.515, 0.0582065)
            Model {
                id: bumper_R
                objectName: "Bumper_R"
                source: "meshes/mesh_002_mesh.mesh"
                materials: [
                    mat_Bumpers_material
                ]
            }
        }
        Node {
            id: pivot_RT
            objectName: "Pivot_RT"
            position: Qt.vector3d(0.360765, 0.508158, -0.0150047)
            Model {
                id: trigger_R
                objectName: "Trigger_R"
                source: "meshes/mesh_004_mesh.mesh"
                materials: [
                    mat_Triggers_material
                ]
            }
        }
        Node {
            id: pivot_StickL
            objectName: "Pivot_StickL"
            position: Qt.vector3d(-0.347517, 0.246578, 0.0527645)
            Model {
                id: stickL
                objectName: "StickL"
                source: "meshes/stickL_mesh.mesh"
                materials: [
                    mat_StickCaps_material,
                    mat_StickRings_material
                ]
            }
        }
        Node {
            id: pivot_StickR
            objectName: "Pivot_StickR"
            position: Qt.vector3d(0.351717, -0.00562187, 0.0527645)
            Model {
                id: stickR
                objectName: "StickR"
                source: "meshes/stickR_mesh.mesh"
                materials: [
                    mat_StickCaps_material,
                    mat_StickRings_material
                ]
            }
        }
    }

    // Animations:
}
