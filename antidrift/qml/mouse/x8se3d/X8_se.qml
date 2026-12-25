import QtQuick
import QtQuick3D

Node {
    id: root
    objectName: "Root"

    // Resources
    PrincipledMaterial {
        id: mat_MouseSkates_material
        objectName: "Mat_MouseSkates"
        baseColor: "#fff5f7fa"
        roughness: 0.1599999964237213
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseAccents_material
        objectName: "Mat_MouseAccents"
        baseColor: "#ff8b92a0"
        metalness: 0.6800000071525574
        roughness: 0.25999999046325684
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseBase_material
        objectName: "Mat_MouseBase"
        baseColor: "#ff42454b"
        metalness: 0.07999999821186066
        roughness: 0.5799999833106995
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseShell_material
        objectName: "Mat_MouseShell"
        baseColor: "#ff61656c"
        metalness: 0.05000000074505806
        roughness: 0.3799999952316284
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseTriggers_material
        objectName: "Mat_MouseTriggers"
        baseColor: "#ff6c6f79"
        metalness: 0.05999999865889549
        roughness: 0.3199999928474426
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseSideBtns_material
        objectName: "Mat_MouseSideBtns"
        baseColor: "#ff7b8189"
        metalness: 0.14000000059604645
        roughness: 0.25999999046325684
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseLed_material
        objectName: "Mat_MouseLed"
        baseColor: "#ff50f6c5"
        metalness: 0.05000000074505806
        roughness: 0.15000000596046448
        emissiveFactor: Qt.vector3d(0.0842105, 1, 0.610526)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseWheelRubber_material
        objectName: "Mat_MouseWheelRubber"
        baseColor: "#ff383c3f"
        metalness: 0.019999999552965164
        roughness: 0.7599999904632568
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_MouseWheelCore_material
        objectName: "Mat_MouseWheelCore"
        baseColor: "#ff898e97"
        metalness: 0.5
        roughness: 0.2199999988079071
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }

    // Nodes:
    Node {
        id: attackShark_X8SE
        objectName: "AttackShark_X8SE"
        position: Qt.vector3d(0, -0.18, 0)
        Model {
            id: mouse_LowerBase
            objectName: "Mouse_LowerBase"
            source: "meshes/mouse_LowerBase_Mesh_mesh.mesh"
            materials: [
                mat_MouseBase_material
            ]
        }
        Model {
            id: mouse_UpperShell
            objectName: "Mouse_UpperShell"
            source: "meshes/mouse_UpperShell_Mesh_mesh.mesh"
            materials: [
                mat_MouseShell_material
            ]
        }
        Model {
            id: mouse_WheelBridge
            objectName: "Mouse_WheelBridge"
            source: "meshes/mouse_WheelBridge_Mesh_mesh.mesh"
            materials: [
                mat_MouseBase_material
            ]
        }
        Node {
            id: pivot_ClickL
            objectName: "Pivot_ClickL"
            position: Qt.vector3d(-0.22, 0.34, 0.17)
            Model {
                id: btn_ClickLeft
                objectName: "Btn_ClickLeft"
                source: "meshes/btn_ClickLeft_Mesh_mesh.mesh"
                materials: [
                    mat_MouseTriggers_material
                ]
            }
        }
        Node {
            id: pivot_ClickR
            objectName: "Pivot_ClickR"
            position: Qt.vector3d(0.22, 0.34, 0.17)
            Model {
                id: btn_ClickRight
                objectName: "Btn_ClickRight"
                source: "meshes/btn_ClickRight_Mesh_mesh.mesh"
                materials: [
                    mat_MouseTriggers_material
                ]
            }
        }
        Node {
            id: pivot_DpiBottom
            objectName: "Pivot_DpiBottom"
            position: Qt.vector3d(-0.165, -0.00399999, -0.15)
            Model {
                id: btn_DpiBottom
                objectName: "Btn_DpiBottom"
                source: "meshes/btn_DpiBottom_Mesh_mesh.mesh"
                materials: [
                    mat_MouseSideBtns_material
                ]
            }
            Model {
                id: dpi_LedDot
                objectName: "Dpi_LedDot"
                position: Qt.vector3d(0, 0.002, 0.09)
                source: "meshes/dpi_LedDot_Mesh_mesh.mesh"
                materials: [
                    mat_MouseLed_material
                ]
            }
        }
        Node {
            id: pivot_Port
            objectName: "Pivot_Port"
            position: Qt.vector3d(0, 0.078, 0.735)
            Model {
                id: usbC_Housing
                objectName: "UsbC_Housing"
                source: "meshes/usbC_Housing_Mesh_mesh.mesh"
                materials: [
                    mat_MouseAccents_material
                ]
            }
            Model {
                id: usbC_Tongue
                objectName: "UsbC_Tongue"
                position: Qt.vector3d(0, 0, 0.00599998)
                source: "meshes/usbC_Tongue_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
        }
        Node {
            id: pivot_Sensor
            objectName: "Pivot_Sensor"
            position: Qt.vector3d(0, -0.00399999, 0.04)
            Model {
                id: sensor_Housing
                objectName: "Sensor_Housing"
                position: Qt.vector3d(0, 0.00300001, 0)
                source: "meshes/sensor_Housing_Mesh_mesh.mesh"
                materials: [
                    mat_MouseBase_material
                ]
            }
            Model {
                id: sensor_OpticLed
                objectName: "Sensor_OpticLed"
                position: Qt.vector3d(0, -0.00300001, 0)
                source: "meshes/sensor_OpticLed_Mesh_mesh.mesh"
                materials: [
                    mat_MouseLed_material
                ]
            }
            Model {
                id: sensor_Window
                objectName: "Sensor_Window"
                position: Qt.vector3d(0, -0.001, 0)
                source: "meshes/sensor_Window_Mesh_mesh.mesh"
                materials: [
                    mat_MouseAccents_material
                ]
            }
        }
        Node {
            id: pivot_SideBack
            objectName: "Pivot_SideBack"
            position: Qt.vector3d(-0.392, 0.236, -0.185)
            Model {
                id: btn_SideBack
                objectName: "Btn_SideBack"
                rotation: Qt.quaternion(0.994829, 0.00456138, 0.0521368, 0.0870363)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/btn_SideBack_Mesh_mesh.mesh"
                materials: [
                    mat_MouseSideBtns_material
                ]
            }
        }
        Node {
            id: pivot_SideFwd
            objectName: "Pivot_SideFwd"
            position: Qt.vector3d(-0.368, 0.232, 0.04)
            Model {
                id: btn_SideFwd
                objectName: "Btn_SideFwd"
                rotation: Qt.quaternion(0.995588, -0.00304169, -0.0347667, 0.0871027)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/btn_SideFwd_Mesh_mesh.mesh"
                materials: [
                    mat_MouseSideBtns_material
                ]
            }
        }
        Node {
            id: pivot_TailBadge
            objectName: "Pivot_TailBadge"
            position: Qt.vector3d(0, 0.305, -0.56)
            Model {
                id: tail_LedBadge
                objectName: "Tail_LedBadge"
                rotation: Qt.quaternion(0.978148, 0.207912, 0, 0)
                source: "meshes/tail_LedBadge_Mesh_mesh.mesh"
                materials: [
                    mat_MouseLed_material
                ]
            }
        }
        Node {
            id: pivot_Wheel
            objectName: "Pivot_Wheel"
            position: Qt.vector3d(0, 0.305, 0.39)
            Model {
                id: wheel_Core
                objectName: "Wheel_Core"
                rotation: Qt.quaternion(0.707107, 0, 0, -0.707107)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Core_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelCore_material
                ]
            }
            Model {
                id: wheel_LedRing
                objectName: "Wheel_LedRing"
                rotation: Qt.quaternion(0.707107, 0, 0, -0.707107)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_LedRing_Mesh_mesh.mesh"
                materials: [
                    mat_MouseLed_material
                ]
            }
            Model {
                id: wheel_Rib_0
                objectName: "Wheel_Rib_0"
                position: Qt.vector3d(0, 0, -0.116)
                source: "meshes/wheel_Rib_0_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_1
                objectName: "Wheel_Rib_1"
                position: Qt.vector3d(0, 0.0396743, -0.109004)
                rotation: Qt.quaternion(0.984808, 0.173648, 0, 0)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Rib_1_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_2
                objectName: "Wheel_Rib_2"
                position: Qt.vector3d(0, 0.0745634, -0.0888612)
                rotation: Qt.quaternion(0.939693, 0.34202, 0, 0)
                source: "meshes/wheel_Rib_2_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_3
                objectName: "Wheel_Rib_3"
                position: Qt.vector3d(0, 0.100459, -0.058)
                rotation: Qt.quaternion(0.866025, 0.5, 0, 0)
                source: "meshes/wheel_Rib_3_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_4
                objectName: "Wheel_Rib_4"
                position: Qt.vector3d(0, 0.114238, -0.0201432)
                rotation: Qt.quaternion(0.766044, 0.642788, 0, 0)
                source: "meshes/wheel_Rib_4_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_5
                objectName: "Wheel_Rib_5"
                position: Qt.vector3d(0, 0.114238, 0.0201432)
                rotation: Qt.quaternion(0.642788, 0.766044, 0, 0)
                source: "meshes/wheel_Rib_5_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_6
                objectName: "Wheel_Rib_6"
                position: Qt.vector3d(0, 0.100459, 0.058)
                rotation: Qt.quaternion(0.5, 0.866025, 0, 0)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Rib_6_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_7
                objectName: "Wheel_Rib_7"
                position: Qt.vector3d(0, 0.0745634, 0.0888612)
                rotation: Qt.quaternion(0.34202, 0.939693, 0, 0)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Rib_7_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_8
                objectName: "Wheel_Rib_8"
                position: Qt.vector3d(0, 0.0396743, 0.109004)
                rotation: Qt.quaternion(0.173648, 0.984808, 0, 0)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Rib_8_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_9
                objectName: "Wheel_Rib_9"
                position: Qt.vector3d(0, 0, 0.116)
                rotation: Qt.quaternion(-4.37114e-08, 1, 0, 0)
                source: "meshes/wheel_Rib_9_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_10
                objectName: "Wheel_Rib_10"
                position: Qt.vector3d(0, -0.0396743, 0.109004)
                rotation: Qt.quaternion(-0.173648, 0.984808, 0, 0)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Rib_10_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_11
                objectName: "Wheel_Rib_11"
                position: Qt.vector3d(0, -0.0745634, 0.0888612)
                rotation: Qt.quaternion(-0.34202, 0.939693, 0, 0)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Rib_11_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_12
                objectName: "Wheel_Rib_12"
                position: Qt.vector3d(0, -0.100459, 0.058)
                rotation: Qt.quaternion(-0.5, 0.866025, 0, 0)
                source: "meshes/wheel_Rib_12_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_13
                objectName: "Wheel_Rib_13"
                position: Qt.vector3d(0, -0.114238, 0.0201432)
                rotation: Qt.quaternion(0.642788, -0.766044, 0, 0)
                source: "meshes/wheel_Rib_13_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_14
                objectName: "Wheel_Rib_14"
                position: Qt.vector3d(0, -0.114238, -0.0201432)
                rotation: Qt.quaternion(0.766044, -0.642788, 0, 0)
                source: "meshes/wheel_Rib_14_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_15
                objectName: "Wheel_Rib_15"
                position: Qt.vector3d(0, -0.100459, -0.058)
                rotation: Qt.quaternion(0.866025, -0.5, 0, 0)
                source: "meshes/wheel_Rib_15_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_16
                objectName: "Wheel_Rib_16"
                position: Qt.vector3d(0, -0.0745634, -0.0888612)
                rotation: Qt.quaternion(0.939693, -0.34202, 0, 0)
                source: "meshes/wheel_Rib_16_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Rib_17
                objectName: "Wheel_Rib_17"
                position: Qt.vector3d(0, -0.0396743, -0.109004)
                rotation: Qt.quaternion(0.984808, -0.173648, 0, 0)
                source: "meshes/wheel_Rib_17_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
            Model {
                id: wheel_Tire
                objectName: "Wheel_Tire"
                rotation: Qt.quaternion(0.707107, 0, 0, -0.707107)
                scale: Qt.vector3d(1, 1, 1)
                source: "meshes/wheel_Tire_Mesh_mesh.mesh"
                materials: [
                    mat_MouseWheelRubber_material
                ]
            }
        }
        Model {
            id: skate_Front
            objectName: "Skate_Front"
            position: Qt.vector3d(0, -0.002, 0.5)
            source: "meshes/skate_Front_Mesh_mesh.mesh"
            materials: [
                mat_MouseSkates_material
            ]
        }
        Model {
            id: skate_Rear
            objectName: "Skate_Rear"
            position: Qt.vector3d(0, -0.002, -0.53)
            source: "meshes/skate_Rear_Mesh_mesh.mesh"
            materials: [
                mat_MouseSkates_material
            ]
        }
        Model {
            id: skate_SensorRing
            objectName: "Skate_SensorRing"
            position: Qt.vector3d(0, -0.001, 0.04)
            source: "meshes/skate_SensorRing_Mesh_mesh.mesh"
            materials: [
                mat_MouseSkates_material
            ]
        }
        Model {
            id: switch_Housing
            objectName: "Switch_Housing"
            position: Qt.vector3d(0.165, 0.002, -0.15)
            source: "meshes/switch_Housing_Mesh_mesh.mesh"
            materials: [
                mat_MouseBase_material
            ]
        }
        Model {
            id: switch_Slider
            objectName: "Switch_Slider"
            position: Qt.vector3d(0.165, -0.00300001, -0.13)
            source: "meshes/switch_Slider_Mesh_mesh.mesh"
            materials: [
                mat_MouseAccents_material
            ]
        }
    }

    // Animations:
}
