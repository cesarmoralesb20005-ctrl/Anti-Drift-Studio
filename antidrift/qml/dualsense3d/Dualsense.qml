import QtQuick
import QtQuick3D

Node {
    id: root
    objectName: "Root"

    // Resources
    property url textureData: "maps/textureData.png"
    property url textureData8: "maps/textureData8.png"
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
        source: root.textureData8
    }
    PrincipledMaterial {
        id: mat_Triggers_material
        objectName: "Mat_Triggers"
        baseColor: "#ff5d616c"
        roughness: 0.3799999952316284
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_StickCaps_material
        objectName: "Mat_StickCaps"
        baseColor: "#ff595d65"
        roughness: 0.6499999761581421
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_StickRings_material
        objectName: "Mat_StickRings"
        baseColor: "#ff696c76"
        roughness: 0.4000000059604645
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_PS_Touchpad_material
        objectName: "Mat_PS_Touchpad"
        baseColor: "#fff7f8fa"
        roughness: 0.3499999940395355
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_PS_Lightbar_material
        objectName: "Mat_PS_Lightbar"
        baseColor: "#ff76bfff"
        roughness: 0.11999999731779099
        emissiveFactor: Qt.vector3d(0.18, 0.52, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Ports_material
        objectName: "Mat_Ports"
        baseColor: "#ff6f7681"
        metalness: 0.5
        roughness: 0.3499999940395355
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ShellBack_material
        objectName: "Mat_ShellBack"
        baseColor: "#fff3f5f8"
        roughness: 0.44999998807907104
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ShellFront_material
        objectName: "Mat_ShellFront"
        baseColor: "#fff8f9fc"
        roughness: 0.3799999952316284
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_PS_Trim_material
        objectName: "Mat_PS_Trim"
        baseColor: "#ff50555d"
        metalness: 0.05000000074505806
        roughness: 0.20000000298023224
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ABXY_Core_material
        objectName: "Mat_ABXY_Core"
        baseColor: "#fff6f8fc"
        baseColorMap: _0_texture
        metalness: 0.03999999910593033
        roughness: 0.25999999046325684
        emissiveMap: _1_texture
        emissiveFactor: Qt.vector3d(1, 1, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ABXY_Glass_material
        objectName: "Mat_ABXY_Glass"
        baseColor: "#47f9fcff"
        roughness: 0.05999999865889549
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Blend
        opacity: 0.2800000011920929
    }
    PrincipledMaterial {
        id: mat_GuideGlow_material
        objectName: "Mat_GuideGlow"
        baseColor: "#ff696f7b"
        metalness: 0.15000000596046448
        roughness: 0.25
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_CenterButtons_material
        objectName: "Mat_CenterButtons"
        baseColor: "#fff3f6f9"
        roughness: 0.3199999928474426
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_PS_Mic_material
        objectName: "Mat_PS_Mic"
        baseColor: "#fff9ad6f"
        roughness: 0.25
        emissiveFactor: Qt.vector3d(1, 0.442105, 0.168421)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Dpad_material
        objectName: "Mat_Dpad"
        baseColor: "#fff1f3f8"
        roughness: 0.2800000011920929
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_Dpad_Glass_material
        objectName: "Mat_Dpad_Glass"
        baseColor: "#4df9fcff"
        roughness: 0.05999999865889549
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Blend
        opacity: 0.30000001192092896
    }
    PrincipledMaterial {
        id: mat_Bumpers_material
        objectName: "Mat_Bumpers"
        baseColor: "#ff61656f"
        roughness: 0.3499999940395355
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }

    // Nodes:
    Node {
        id: dualSenseController
        objectName: "DualSenseController"
        Node {
            id: pivot_Btn_A
            objectName: "Pivot_Btn_A"
            position: Qt.vector3d(0.48778, 0.157427, 0.165471)
            rotation: Qt.quaternion(0.998683, -0.0513135, -0.000221807, -1.13967e-05)
            scale: Qt.vector3d(1, 1, 1)
            Model {
                id: btn_A
                objectName: "Btn_A"
                source: "meshes/btn_A_mesh.mesh"
                materials: [
                    mat_ABXY_Core_material,
                    mat_ABXY_Glass_material
                ]
            }
        }
        Node {
            id: pivot_Btn_B
            objectName: "Pivot_Btn_B"
            position: Qt.vector3d(0.599139, 0.266626, 0.137785)
            rotation: Qt.quaternion(0.988314, -0.107994, 0.106942, 0.0116856)
            scale: Qt.vector3d(1, 1, 1)
            Model {
                id: btn_B
                objectName: "Btn_B"
                source: "meshes/btn_B_mesh.mesh"
                materials: [
                    mat_ABXY_Core_material,
                    mat_ABXY_Glass_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Guide
            objectName: "Pivot_Btn_Guide"
            position: Qt.vector3d(-0.000827322, 0.0459522, 0.173541)
            rotation: Qt.quaternion(0.999569, 0.0293452, -0.00048308, 1.41822e-05)
            Model {
                id: btn_Guide
                objectName: "Btn_Guide"
                source: "meshes/mesh_001_mesh.mesh"
                materials: [
                    mat_GuideGlow_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Menu
            objectName: "Pivot_Btn_Menu"
            position: Qt.vector3d(0.370375, 0.426465, 0.0934998)
            rotation: Qt.quaternion(0.98803, -0.154262, 0.000851636, 0.000132966)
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
            id: pivot_Btn_Mic
            objectName: "Pivot_Btn_Mic"
            position: Qt.vector3d(0, -0.0283941, 0.146143)
            rotation: Qt.quaternion(0.998878, 0.0473621, 0, 0)
            Model {
                id: btn_Mic
                objectName: "Btn_Mic"
                source: "meshes/cube_004_mesh.mesh"
                materials: [
                    mat_PS_Mic_material
                ]
            }
        }
        Node {
            id: pivot_Btn_View
            objectName: "Pivot_Btn_View"
            position: Qt.vector3d(-0.370375, 0.426465, 0.0934998)
            rotation: Qt.quaternion(0.98803, -0.154261, -0.000852131, -0.000133044)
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
            position: Qt.vector3d(0.371096, 0.270586, 0.145645)
            rotation: Qt.quaternion(0.995257, -0.097283, -0.000365552, -3.57314e-05)
            scale: Qt.vector3d(1, 1, 1)
            Model {
                id: btn_X
                objectName: "Btn_X"
                source: "meshes/btn_X_mesh.mesh"
                materials: [
                    mat_ABXY_Core_material,
                    mat_ABXY_Glass_material
                ]
            }
        }
        Node {
            id: pivot_Btn_Y
            objectName: "Pivot_Btn_Y"
            position: Qt.vector3d(0.488536, 0.38303, 0.11897)
            rotation: Qt.quaternion(0.992169, -0.1249, 0.000235069, 2.95919e-05)
            Model {
                id: btn_Y
                objectName: "Btn_Y"
                source: "meshes/btn_Y_mesh.mesh"
                materials: [
                    mat_ABXY_Core_material,
                    mat_ABXY_Glass_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Down
            objectName: "Pivot_Dpad_Down"
            position: Qt.vector3d(-0.496975, 0.19899, 0.151356)
            rotation: Qt.quaternion(0.992501, -0.122038, -0.00694572, -0.000854044)
            Model {
                id: dpad_Down
                objectName: "Dpad_Down"
                source: "meshes/dpad_Down_mesh.mesh"
                materials: [
                    mat_Dpad_material,
                    mat_Dpad_Glass_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Left
            objectName: "Pivot_Dpad_Left"
            position: Qt.vector3d(-0.569312, 0.269523, 0.13536)
            rotation: Qt.quaternion(0.994766, -0.101244, 0.0137573, 0.00140017)
            Model {
                id: dpad_Left
                objectName: "Dpad_Left"
                source: "meshes/dpad_Left_mesh.mesh"
                materials: [
                    mat_Dpad_material,
                    mat_Dpad_Glass_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Right
            objectName: "Pivot_Dpad_Right"
            position: Qt.vector3d(-0.424647, 0.269954, 0.137313)
            rotation: Qt.quaternion(0.994483, -0.101041, -0.0280226, -0.00284714)
            Model {
                id: dpad_Right
                objectName: "Dpad_Right"
                source: "meshes/dpad_Right_mesh.mesh"
                materials: [
                    mat_Dpad_material,
                    mat_Dpad_Glass_material
                ]
            }
        }
        Node {
            id: pivot_Dpad_Up
            objectName: "Pivot_Dpad_Up"
            position: Qt.vector3d(-0.496862, 0.340425, 0.121284)
            rotation: Qt.quaternion(0.996634, -0.0816699, -0.00702895, -0.000575992)
            Model {
                id: dpad_Up
                objectName: "Dpad_Up"
                source: "meshes/dpad_Up_mesh.mesh"
                materials: [
                    mat_Dpad_material,
                    mat_Dpad_Glass_material
                ]
            }
        }
        Node {
            id: pivot_LB
            objectName: "Pivot_LB"
            position: Qt.vector3d(-0.474007, 0.227534, 0.0308678)
            Model {
                id: bumper_L
                objectName: "Bumper_L"
                source: "meshes/bumper_L_Mesh_001_mesh.mesh"
                materials: [
                    mat_Bumpers_material
                ]
            }
        }
        Node {
            id: pivot_LT
            objectName: "Pivot_LT"
            position: Qt.vector3d(-0.475357, 0.496242, -0.0829593)
            Model {
                id: trigger_L
                objectName: "Trigger_L"
                source: "meshes/trigger_L_Mesh_001_mesh.mesh"
                materials: [
                    mat_Triggers_material
                ]
            }
        }
        Node {
            id: pivot_RB
            objectName: "Pivot_RB"
            position: Qt.vector3d(0.476234, 0.227534, 0.030824)
            Model {
                id: bumper_R
                objectName: "Bumper_R"
                source: "meshes/bumper_R_Mesh_001_mesh.mesh"
                materials: [
                    mat_Bumpers_material
                ]
            }
        }
        Node {
            id: pivot_RT
            objectName: "Pivot_RT"
            position: Qt.vector3d(0.477702, 0.496186, -0.0829594)
            Model {
                id: trigger_R
                objectName: "Trigger_R"
                source: "meshes/trigger_R_Mesh_001_mesh.mesh"
                materials: [
                    mat_Triggers_material
                ]
            }
        }
        Node {
            id: pivot_StickL
            objectName: "Pivot_StickL"
            position: Qt.vector3d(-0.253155, 0.0593397, 0.20397)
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
            position: Qt.vector3d(0.253155, 0.0593398, 0.20397)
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
        Node {
            id: pivot_Touchpad
            objectName: "Pivot_Touchpad"
            position: Qt.vector3d(0, 0.37875, 0.0965174)
            rotation: Qt.quaternion(0.98829, -0.152588, 0, 0)
            Model {
                id: touchpad
                objectName: "Touchpad"
                source: "meshes/cube_009_mesh.mesh"
                materials: [
                    mat_PS_Touchpad_material
                ]
            }
        }
        Model {
            id: ps_Lightbar
            objectName: "PS_Lightbar"
            source: "meshes/ps_Lightbar_Mesh_mesh.mesh"
            materials: [
                mat_PS_Lightbar_material
            ]
        }
        Model {
            id: ps_Port_headphones
            objectName: "PS_Port_headphones"
            source: "meshes/cube_002_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: ps_Port_usb
            objectName: "PS_Port_usb"
            source: "meshes/main_controler_001_mesh.mesh"
            materials: [
                mat_Ports_material
            ]
        }
        Model {
            id: ps_Shell_Bottom
            objectName: "PS_Shell_Bottom"
            source: "meshes/ps_Shell_Bottom_Mesh_mesh.mesh"
            materials: [
                mat_ShellBack_material
            ]
        }
        Model {
            id: ps_Shell_White
            objectName: "PS_Shell_White"
            source: "meshes/ps_Shell_White_Mesh_mesh.mesh"
            materials: [
                mat_ShellFront_material
            ]
        }
        Model {
            id: ps_Trim_Center
            objectName: "PS_Trim_Center"
            source: "meshes/ps_Trim_Center_mesh.mesh"
            materials: [
                mat_PS_Trim_material,
                mat_ShellFront_material
            ]
        }
    }

    // Animations:
}
