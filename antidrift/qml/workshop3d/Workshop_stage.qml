import QtQuick
import QtQuick3D

Node {
    id: root
    objectName: "Root"

    // Resources
    PrincipledMaterial {
        id: mat_WorkshopSlat_material
        objectName: "Mat_WorkshopSlat"
        baseColor: "#ff1f242b"
        metalness: 0.10000000149011612
        roughness: 0.5799999833106995
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ShelfLight_material
        objectName: "Mat_ShelfLight"
        baseColor: "#ffe0efff"
        roughness: 0.10000000149011612
        emissiveFactor: Qt.vector3d(0.572917, 0.770833, 1)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_WorkshopWall_material
        objectName: "Mat_WorkshopWall"
        baseColor: "#ff12161c"
        metalness: 0.03999999910593033
        roughness: 0.8399999737739563
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_WorkshopProp_material
        objectName: "Mat_WorkshopProp"
        baseColor: "#ff242930"
        metalness: 0.2199999988079071
        roughness: 0.46000000834465027
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ESDMat_material
        objectName: "Mat_ESDMat"
        baseColor: "#ff141922"
        metalness: 0.03999999910593033
        roughness: 0.7599999904632568
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BenchTop_material
        objectName: "Mat_BenchTop"
        baseColor: "#ff16191f"
        metalness: 0.14000000059604645
        roughness: 0.46000000834465027
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BenchAccent_material
        objectName: "Mat_BenchAccent"
        baseColor: "#ff45dcbd"
        roughness: 0.20000000298023224
        emissiveFactor: Qt.vector3d(0.075, 0.9, 0.6375)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_BenchMetal_material
        objectName: "Mat_BenchMetal"
        baseColor: "#ff22272e"
        metalness: 0.5799999833106995
        roughness: 0.41999998688697815
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    PrincipledMaterial {
        id: mat_ScopeScreen_material
        objectName: "Mat_ScopeScreen"
        baseColor: "#ff387690"
        roughness: 0.1599999964237213
        emissiveFactor: Qt.vector3d(0.1045, 0.494, 0.722)
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }

    // Nodes:
    Node {
        id: workshopStageRoot
        objectName: "WorkshopStageRoot"
        Model {
            id: bench_CenterPuck
            objectName: "Bench_CenterPuck"
            position: Qt.vector3d(0, -0.673, 0)
            source: "meshes/bench_CenterPuck_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: bench_PuckRing
            objectName: "Bench_PuckRing"
            position: Qt.vector3d(0, -0.665, 0)
            source: "meshes/bench_PuckRing_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: bench_RearRail
            objectName: "Bench_RearRail"
            position: Qt.vector3d(0, -0.678, -4.35)
            source: "meshes/bench_RearRail_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: bench_Top
            objectName: "Bench_Top"
            position: Qt.vector3d(0, -0.735, 0.6)
            source: "meshes/bench_Top_Mesh_mesh.mesh"
            materials: [
                mat_BenchTop_material
            ]
        }
        Model {
            id: esd_Calibration_Mat
            objectName: "ESD_Calibration_Mat"
            position: Qt.vector3d(0, -0.684, 0)
            source: "meshes/esd_Calibration_Mat_Mesh_mesh.mesh"
            materials: [
                mat_ESDMat_material
            ]
        }
        Model {
            id: left_Driver_0
            objectName: "Left_Driver_0"
            position: Qt.vector3d(-1.34, -0.38, -3.85)
            source: "meshes/left_Driver_0_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: left_Driver_1
            objectName: "Left_Driver_1"
            position: Qt.vector3d(-1.26, -0.38, -3.85)
            source: "meshes/left_Driver_1_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: left_Driver_2
            objectName: "Left_Driver_2"
            position: Qt.vector3d(-1.18, -0.38, -3.85)
            source: "meshes/left_Driver_2_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: left_Driver_3
            objectName: "Left_Driver_3"
            position: Qt.vector3d(-1.1, -0.38, -3.85)
            source: "meshes/left_Driver_3_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: left_Driver_4
            objectName: "Left_Driver_4"
            position: Qt.vector3d(-1.02, -0.38, -3.85)
            source: "meshes/left_Driver_4_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: left_DriverCap_0
            objectName: "Left_DriverCap_0"
            position: Qt.vector3d(-1.34, -0.23, -3.85)
            source: "meshes/left_DriverCap_0_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: left_DriverCap_1
            objectName: "Left_DriverCap_1"
            position: Qt.vector3d(-1.26, -0.23, -3.85)
            source: "meshes/left_DriverCap_1_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: left_DriverCap_2
            objectName: "Left_DriverCap_2"
            position: Qt.vector3d(-1.18, -0.23, -3.85)
            source: "meshes/left_DriverCap_2_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: left_DriverCap_3
            objectName: "Left_DriverCap_3"
            position: Qt.vector3d(-1.1, -0.23, -3.85)
            source: "meshes/left_DriverCap_3_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: left_DriverCap_4
            objectName: "Left_DriverCap_4"
            position: Qt.vector3d(-1.02, -0.23, -3.85)
            source: "meshes/left_DriverCap_4_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: left_DriverRack
            objectName: "Left_DriverRack"
            position: Qt.vector3d(-1.18, -0.6, -3.85)
            source: "meshes/left_DriverRack_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: left_ReworkBody
            objectName: "Left_ReworkBody"
            position: Qt.vector3d(-1.85, -0.47, -3.82)
            source: "meshes/left_ReworkBody_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: left_ReworkDial_0
            objectName: "Left_ReworkDial_0"
            position: Qt.vector3d(-1.68, -0.46, -3.54)
            rotation: Qt.quaternion(0.707107, 0.707107, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            source: "meshes/left_ReworkDial_0_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: left_ReworkDial_1
            objectName: "Left_ReworkDial_1"
            position: Qt.vector3d(-1.58, -0.46, -3.54)
            rotation: Qt.quaternion(0.707107, 0.707107, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            source: "meshes/left_ReworkDial_1_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: left_ReworkDisplay
            objectName: "Left_ReworkDisplay"
            position: Qt.vector3d(-1.94, -0.37, -3.555)
            source: "meshes/left_ReworkDisplay_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: left_ReworkFace
            objectName: "Left_ReworkFace"
            position: Qt.vector3d(-1.85, -0.44, -3.57)
            rotation: Qt.quaternion(0.996195, 0.0871558, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            source: "meshes/left_ReworkFace_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: right_PartsTray
            objectName: "Right_PartsTray"
            position: Qt.vector3d(1.16, -0.66, -3.85)
            source: "meshes/right_PartsTray_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: right_ScopeBezel
            objectName: "Right_ScopeBezel"
            position: Qt.vector3d(1.82, -0.43, -3.61)
            source: "meshes/right_ScopeBezel_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: right_ScopeBody
            objectName: "Right_ScopeBody"
            position: Qt.vector3d(1.82, -0.43, -3.84)
            source: "meshes/right_ScopeBody_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: right_ScopeKnob_0
            objectName: "Right_ScopeKnob_0"
            position: Qt.vector3d(2.05, -0.3, -3.58)
            rotation: Qt.quaternion(0.707107, 0.707107, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            source: "meshes/right_ScopeKnob_0_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: right_ScopeKnob_1
            objectName: "Right_ScopeKnob_1"
            position: Qt.vector3d(2.05, -0.38, -3.58)
            rotation: Qt.quaternion(0.707107, 0.707107, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            source: "meshes/right_ScopeKnob_1_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: right_ScopeKnob_2
            objectName: "Right_ScopeKnob_2"
            position: Qt.vector3d(2.05, -0.46, -3.58)
            rotation: Qt.quaternion(0.707107, 0.707107, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            source: "meshes/right_ScopeKnob_2_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: right_ScopeKnob_3
            objectName: "Right_ScopeKnob_3"
            position: Qt.vector3d(2.05, -0.54, -3.58)
            rotation: Qt.quaternion(0.707107, 0.707107, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            source: "meshes/right_ScopeKnob_3_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
        Model {
            id: right_ScopeScreen
            objectName: "Right_ScopeScreen"
            position: Qt.vector3d(1.69, -0.4, -3.59)
            source: "meshes/right_ScopeScreen_Mesh_mesh.mesh"
            materials: [
                mat_ScopeScreen_material
            ]
        }
        Model {
            id: right_SpareCap
            objectName: "Right_SpareCap"
            position: Qt.vector3d(1.11, -0.63, -3.83)
            source: "meshes/right_SpareCap_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: right_SpareRing
            objectName: "Right_SpareRing"
            position: Qt.vector3d(1.22, -0.635, -3.87)
            source: "meshes/right_SpareRing_Mesh_mesh.mesh"
            materials: [
                mat_BenchAccent_material
            ]
        }
        Model {
            id: shelf_CaseL
            objectName: "Shelf_CaseL"
            position: Qt.vector3d(-2.1, 1, -3.96)
            source: "meshes/shelf_CaseL_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: shelf_CaseR
            objectName: "Shelf_CaseR"
            position: Qt.vector3d(2, 0.98, -3.96)
            source: "meshes/shelf_CaseR_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopProp_material
            ]
        }
        Model {
            id: wall_Slat_00
            objectName: "Wall_Slat_00"
            position: Qt.vector3d(-5.28, 0.7, -4.22)
            source: "meshes/wall_Slat_00_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_01
            objectName: "Wall_Slat_01"
            position: Qt.vector3d(-4.84, 0.7, -4.22)
            source: "meshes/wall_Slat_01_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_02
            objectName: "Wall_Slat_02"
            position: Qt.vector3d(-4.4, 0.7, -4.22)
            source: "meshes/wall_Slat_02_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_03
            objectName: "Wall_Slat_03"
            position: Qt.vector3d(-3.96, 0.7, -4.22)
            source: "meshes/wall_Slat_03_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_04
            objectName: "Wall_Slat_04"
            position: Qt.vector3d(-3.52, 0.7, -4.22)
            source: "meshes/wall_Slat_04_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_05
            objectName: "Wall_Slat_05"
            position: Qt.vector3d(-3.08, 0.7, -4.22)
            source: "meshes/wall_Slat_05_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_06
            objectName: "Wall_Slat_06"
            position: Qt.vector3d(-2.64, 0.7, -4.22)
            source: "meshes/wall_Slat_06_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_07
            objectName: "Wall_Slat_07"
            position: Qt.vector3d(-2.2, 0.7, -4.22)
            source: "meshes/wall_Slat_07_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_08
            objectName: "Wall_Slat_08"
            position: Qt.vector3d(-1.76, 0.7, -4.22)
            source: "meshes/wall_Slat_08_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_09
            objectName: "Wall_Slat_09"
            position: Qt.vector3d(-1.32, 0.7, -4.22)
            source: "meshes/wall_Slat_09_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_10
            objectName: "Wall_Slat_10"
            position: Qt.vector3d(-0.88, 0.7, -4.22)
            source: "meshes/wall_Slat_10_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_11
            objectName: "Wall_Slat_11"
            position: Qt.vector3d(-0.44, 0.7, -4.22)
            source: "meshes/wall_Slat_11_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_12
            objectName: "Wall_Slat_12"
            position: Qt.vector3d(0, 0.7, -4.22)
            source: "meshes/wall_Slat_12_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_13
            objectName: "Wall_Slat_13"
            position: Qt.vector3d(0.44, 0.7, -4.22)
            source: "meshes/wall_Slat_13_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_14
            objectName: "Wall_Slat_14"
            position: Qt.vector3d(0.88, 0.7, -4.22)
            source: "meshes/wall_Slat_14_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_15
            objectName: "Wall_Slat_15"
            position: Qt.vector3d(1.32, 0.7, -4.22)
            source: "meshes/wall_Slat_15_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_16
            objectName: "Wall_Slat_16"
            position: Qt.vector3d(1.76, 0.7, -4.22)
            source: "meshes/wall_Slat_16_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_17
            objectName: "Wall_Slat_17"
            position: Qt.vector3d(2.2, 0.7, -4.22)
            source: "meshes/wall_Slat_17_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_18
            objectName: "Wall_Slat_18"
            position: Qt.vector3d(2.64, 0.7, -4.22)
            source: "meshes/wall_Slat_18_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_19
            objectName: "Wall_Slat_19"
            position: Qt.vector3d(3.08, 0.7, -4.22)
            source: "meshes/wall_Slat_19_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_20
            objectName: "Wall_Slat_20"
            position: Qt.vector3d(3.52, 0.7, -4.22)
            source: "meshes/wall_Slat_20_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_21
            objectName: "Wall_Slat_21"
            position: Qt.vector3d(3.96, 0.7, -4.22)
            source: "meshes/wall_Slat_21_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_22
            objectName: "Wall_Slat_22"
            position: Qt.vector3d(4.4, 0.7, -4.22)
            source: "meshes/wall_Slat_22_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_23
            objectName: "Wall_Slat_23"
            position: Qt.vector3d(4.84, 0.7, -4.22)
            source: "meshes/wall_Slat_23_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: wall_Slat_24
            objectName: "Wall_Slat_24"
            position: Qt.vector3d(5.28, 0.7, -4.22)
            source: "meshes/wall_Slat_24_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopSlat_material
            ]
        }
        Model {
            id: workshop_BackWall
            objectName: "Workshop_BackWall"
            position: Qt.vector3d(0, 0.7, -4.3)
            source: "meshes/workshop_BackWall_Mesh_mesh.mesh"
            materials: [
                mat_WorkshopWall_material
            ]
        }
        Model {
            id: workshop_ShelfLED
            objectName: "Workshop_ShelfLED"
            position: Qt.vector3d(0, 0.78, -3.74)
            source: "meshes/workshop_ShelfLED_Mesh_mesh.mesh"
            materials: [
                mat_ShelfLight_material
            ]
        }
        Model {
            id: workshop_UpperShelf
            objectName: "Workshop_UpperShelf"
            position: Qt.vector3d(0, 0.82, -3.96)
            source: "meshes/workshop_UpperShelf_Mesh_mesh.mesh"
            materials: [
                mat_BenchMetal_material
            ]
        }
    }

    // Animations:
}
