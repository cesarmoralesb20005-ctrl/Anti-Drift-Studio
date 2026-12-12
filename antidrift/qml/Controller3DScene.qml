import QtQuick
import QtQuick3D

Item {
    id: sceneRoot

    // Active hardware model: "xbox" | "playstation" | "joycon"
    property string controllerFamily: "xbox"
    property bool gunsmithMode: false
    property string selectedSlot: ""
    property bool edgeTestActive: false
    property var edgeSectorsL: []
    property var edgeSectorsR: []

    // --- Live Controller Input State (driven at 60Hz from Python) ---
    property real lx: 0.0
    property real ly: 0.0
    property real rx: 0.0
    property real ry: 0.0
    property real rawLx: 0.0
    property real rawLy: 0.0
    property real rawRx: 0.0
    property real rawRy: 0.0
    property real centerLx: 0.0
    property real centerLy: 0.0
    property real centerRx: 0.0
    property real centerRy: 0.0
    property real dzL: 0.08
    property real dzR: 0.08
    property string dzMode: "radial"
    property real outerCompL: 0.0
    property real outerCompR: 0.0
    property real lt: 0.0
    property real rt: 0.0
    property real outLt: 0.0
    property real outRt: 0.0
    property real ltDz: 0.0
    property real rtDz: 0.0
    property real ltMax: 1.0
    property real rtMax: 1.0

    property bool btnA: false
    property bool btnB: false
    property bool btnX: false
    property bool btnY: false
    property bool btnLB: false
    property bool btnRB: false
    property bool btnView: false
    property bool btnMenu: false
    property bool btnShare: false
    property bool btnGuide: false
    property bool btnLS: false
    property bool btnRS: false

    property bool dpadUp: false
    property bool dpadDown: false
    property bool dpadLeft: false
    property bool dpadRight: false
    property bool connected: false
    property int batteryLevel: -1
    property bool batteryCharging: false

    property string bgHex: "#080B0F"
    property string accentHex: "#10B981"
    property string accentBrightHex: "#34D399"
    property string okHex: "#10B981"
    property string warnHex: "#F59E0B"
    property string errHex: "#F43F5E"
    property string textHex: "#F8FAFC"
    property string mutedHex: "#94A3B8"
    property string panelHex: "#0C1117"
    property string borderHex: "#1E293B"

    function _rgba(hexStr, alpha) {
        var c = Qt.color(hexStr)
        return "rgba(" + Math.round(c.r * 255) + "," + Math.round(c.g * 255) + "," + Math.round(c.b * 255) + "," + alpha + ")"
    }

    function _repaintThemeCanvases() {
        if (typeof studioBackdropCanvas !== "undefined") studioBackdropCanvas.requestPaint()
        if (typeof esdMatCanvas !== "undefined") esdMatCanvas.requestPaint()
        if (typeof leaderCanvas !== "undefined" && gunsmithMode) leaderCanvas.requestPaint()
        if (typeof b7IntroGridCanvas !== "undefined") b7IntroGridCanvas.requestPaint()
        if (typeof b7LogoCanvas !== "undefined") b7LogoCanvas.requestPaint()
        _requestHoloRepaint()
    }

    onBgHexChanged: _repaintThemeCanvases()
    onAccentHexChanged: {
        _syncWorkshopAccent()
        _repaintThemeCanvases()
    }
    onAccentBrightHexChanged: _repaintThemeCanvases()
    onOkHexChanged: _repaintThemeCanvases()
    onWarnHexChanged: _repaintThemeCanvases()
    onErrHexChanged: _repaintThemeCanvases()
    onTextHexChanged: _repaintThemeCanvases()
    onMutedHexChanged: _repaintThemeCanvases()
    onPanelHexChanged: _repaintThemeCanvases()
    onBorderHexChanged: _repaintThemeCanvases()

    // Orbit camera state (drag to rotate 360, wheel to zoom, double-click to reset)
    // True perpendicular Frontal default (-11 deg elevation matches controller faceplate angle so underside stays hidden).
    property real orbitYaw: 0.0
    property real orbitPitch: -11.0
    property real orbitDist: 2.28
    property real focusOffsetX: 0.0
    property real focusOffsetY: -0.02

    Behavior on orbitYaw { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    Behavior on orbitPitch { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    Behavior on orbitDist { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    Behavior on focusOffsetX { NumberAnimation { duration: 380; easing.type: Easing.OutCubic } }
    Behavior on focusOffsetY { NumberAnimation { duration: 380; easing.type: Easing.OutCubic } }

    onOrbitYawChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onOrbitPitchChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onOrbitDistChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onFocusOffsetXChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onFocusOffsetYChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onWidthChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onHeightChanged: if (gunsmithMode) leaderCanvas.requestPaint()

    // Dynamic non-crossing HUD card positions driven by real 3D projection
    signal slotTargetsUpdated(string targetsJson)
    property real hudSafeMinX: 0.27
    property real hudSafeMaxX: 0.90
    property real hudSafeTopY: 0.14
    property real hudSafeBotY: 0.81
    property real hudPinWidth: 164.0
    property var _liveSlotTargets: ({})
    property string _lastSlotTargetsJson: ""

    function setHudSafeBounds(minRx, maxRx, topRy, botRy, pinW) {
        hudSafeMinX = minRx
        hudSafeMaxX = maxRx
        hudSafeTopY = topRy
        hudSafeBotY = botRy
        hudPinWidth = pinW
        if (gunsmithMode) leaderCanvas.requestPaint()
    }

    function _calloutOffset3D(sid) {
        if (sid === "trigger_l") return Qt.vector3d(-0.60, 0.36, -0.05)
        if (sid === "core_lat")  return Qt.vector3d(0.0, 0.56, 0.08)
        if (sid === "trigger_r") return Qt.vector3d(0.60, 0.36, -0.05)
        if (sid === "stick_l")   return Qt.vector3d(-0.74, -0.14, 0.14)
        if (sid === "stick_r")   return Qt.vector3d(0.05, -0.58, 0.14)
        if (sid === "colors")    return Qt.vector3d(0.72, -0.10, 0.10)
        return Qt.vector3d(0.0, 0.40, 0.0)
    }

    function _recomputeDynamicSlotTargets(w, h) {
        if (!gunsmithMode || w < 100 || h < 100 || !_activeModel || !view3d.camera) return

        var halfPinW = hudPinWidth * 0.5
        var halfPinH = 26.0
        var minC = Math.max(halfPinW + 10, hudSafeMinX * w)
        var maxC = Math.min(w - halfPinW - 10, hudSafeMaxX * w)
        if (maxC < minC + 40) {
            minC = halfPinW + 8
            maxC = w - halfPinW - 8
        }
        var minY = Math.max(halfPinH + 6, hudSafeTopY * h)
        var maxY = Math.min(h - halfPinH - 6, hudSafeBotY * h)
        if (maxY < minY + 60) {
            minY = halfPinH + 6
            maxY = h - halfPinH - 6
        }

        // Measure live screen silhouette of controller at current camera angle & zoom
        var center2d = view3d.mapFrom3DScene(Qt.vector3d(0.0, 0.0, 0.0))
        var cx0 = (center2d && !isNaN(center2d.x)) ? center2d.x : w * 0.5
        var cy0 = (center2d && !isNaN(center2d.y)) ? center2d.y : h * 0.5
        var hullPts = [
            Qt.vector3d(-0.92, -0.15, 0.08),
            Qt.vector3d(0.92, -0.15, 0.08),
            Qt.vector3d(0.0, 0.50, 0.0),
            Qt.vector3d(0.0, -0.55, 0.0)
        ]
        var hullRx = 210.0
        var hullRy = 145.0
        for (var hi = 0; hi < hullPts.length; hi++) {
            var hp = view3d.mapFrom3DScene(hullPts[hi])
            if (hp && !isNaN(hp.x)) {
                hullRx = Math.max(hullRx, Math.abs(hp.x - cx0))
                hullRy = Math.max(hullRy, Math.abs(hp.y - cy0))
            }
        }
        var clearRx = hullRx + halfPinW * 1.18
        var clearRy = hullRy + halfPinH * 1.24

        var slots = ["trigger_l", "core_lat", "trigger_r", "stick_l", "stick_r", "colors"]
        var nodes = []
        for (var i = 0; i < slots.length; i++) {
            var sid = slots[i]
            var worldPt = _anchor3DScenePos(sid)
            var ptTarget3D = Qt.vector3d(
                worldPt.x + _calloutOffset3D(sid).x,
                worldPt.y + _calloutOffset3D(sid).y,
                worldPt.z + _calloutOffset3D(sid).z
            )
            var pOut = view3d.mapFrom3DScene(ptTarget3D)
            var tx = (pOut && !isNaN(pOut.x)) ? pOut.x : (_slotCardNormalized[sid].rx * w)
            var ty = (pOut && !isNaN(pOut.y)) ? pOut.y : (_slotCardNormalized[sid].ry * h)

            // Keep spatial card outside controller silhouette halo so it floats cleanly around the pad
            var dx = tx - cx0
            var dy = ty - cy0
            var norm = Math.sqrt((dx * dx) / (clearRx * clearRx) + (dy * dy) / (clearRy * clearRy))
            if (norm > 0.001 && norm < 1.0) {
                tx = cx0 + (dx / norm) * 1.02
                ty = cy0 + (dy / norm) * 1.02
            }
            tx = Math.max(minC, Math.min(maxC, tx))
            ty = Math.max(minY, Math.min(maxY, ty))
            nodes.push({ "sid": sid, "x": tx, "y": ty })
        }

        // Gentle 2D box-overlap relaxation + bounds clamping so floating cards stay crisp & readable
        var minGapX = hudPinWidth + 14.0
        var minGapY = 64.0
        for (var iter = 0; iter < 8; iter++) {
            for (var a = 0; a < nodes.length; a++) {
                for (var b = a + 1; b < nodes.length; b++) {
                    var ox = nodes[b].x - nodes[a].x
                    var oy = nodes[b].y - nodes[a].y
                    var ax = Math.abs(ox)
                    var ay = Math.abs(oy)
                    if (ax < minGapX && ay < minGapY) {
                        var penX = minGapX - ax
                        var penY = minGapY - ay
                        if (penY < penX * 0.7) {
                            var sy = oy >= 0 ? 0.5 : -0.5
                            nodes[a].y -= sy * penY
                            nodes[b].y += sy * penY
                        } else {
                            var sx = ox >= 0 ? 0.5 : -0.5
                            nodes[a].x -= sx * penX
                            nodes[b].x += sx * penX
                        }
                    }
                }
            }
            for (var c = 0; c < nodes.length; c++) {
                nodes[c].x = Math.max(minC, Math.min(maxC, nodes[c].x))
                nodes[c].y = Math.max(minY, Math.min(maxY, nodes[c].y))
            }
        }

        var merged = {}
        for (var r = 0; r < nodes.length; r++) {
            merged[nodes[r].sid] = {
                "x": Math.round(nodes[r].x),
                "y": Math.round(nodes[r].y),
                "rx": nodes[r].x / Math.max(1, w)
            }
        }
        _liveSlotTargets = merged

        var serialized = JSON.stringify(merged)
        if (serialized !== _lastSlotTargetsJson) {
            _lastSlotTargetsJson = serialized
            slotTargetsUpdated(serialized)
        }
    }

    // Fallback defaults before first 3D frame completes (symmetric centered arena)
    readonly property var _slotCardNormalized: ({
        "trigger_l": { "rx": 0.22, "ry": 0.19 },
        "core_lat":  { "rx": 0.50, "ry": 0.17 },
        "trigger_r": { "rx": 0.78, "ry": 0.19 },
        "stick_l":   { "rx": 0.22, "ry": 0.80 },
        "stick_r":   { "rx": 0.50, "ry": 0.82 },
        "colors":    { "rx": 0.78, "ry": 0.80 }
    })

    // Intro splash animation state (triggered when activating 3D Gunsmith mode)
    property real introOpacity: 0.0
    property real introLogoScale: 0.72
    property real introScanProgress: 0.0

    function playB7Intro() {
        introAnim.stop()
        // Swoop camera from dramatic wide angle as logo clears
        orbitYaw = controllerFamily === "joycon" ? -26.0 : -34.0
        orbitPitch = -24.0
        orbitDist = 3.55
        introAnim.start()
    }

    function setCameraPreset(preset) {
        focusOffsetX = 0.0
        focusOffsetY = gunsmithMode ? -0.02 : -0.02
        if (preset === "triggers") {
            orbitYaw = 152.0
            orbitPitch = -28.0
            orbitDist = gunsmithMode ? 3.12 : 2.32
        } else if (preset === "rear") {
            orbitYaw = 176.0
            orbitPitch = -6.0
            orbitDist = gunsmithMode ? 3.18 : 2.36
        } else if (preset === "iso") {
            orbitYaw = -32.0
            orbitPitch = -24.0
            orbitDist = gunsmithMode ? 3.16 : 2.40
        } else {
            orbitYaw = 0.0
            orbitPitch = -11.0
            orbitDist = gunsmithMode ? (controllerFamily === "joycon" ? 2.95 : 3.08) : (controllerFamily === "joycon" ? 2.08 : 2.28)
        }
    }

    function focusSlot(slotId) {
        selectedSlot = slotId || ""
        if (!slotId || slotId === "") {
            setCameraPreset("front")
            return
        }
        // Subtle Gunsmith camera framing centering controller in open left arena beside right inspector card
        if (slotId === "edge_test") {
            orbitYaw = 0.0
            orbitPitch = -11.0
            orbitDist = 2.95
            focusOffsetX = 0.36
            focusOffsetY = -0.02
        } else if (slotId === "stick_l") {
            orbitYaw = -5.0
            orbitPitch = -11.0
            orbitDist = 2.92
            focusOffsetX = 0.34
            focusOffsetY = -0.02
        } else if (slotId === "stick_r") {
            orbitYaw = 5.0
            orbitPitch = -11.0
            orbitDist = 2.92
            focusOffsetX = 0.42
            focusOffsetY = -0.02
        } else if (slotId === "trigger_l") {
            orbitYaw = -26.0
            orbitPitch = -42.0
            orbitDist = 3.06
            focusOffsetX = 0.34
            focusOffsetY = 0.04
        } else if (slotId === "trigger_r") {
            orbitYaw = 26.0
            orbitPitch = -42.0
            orbitDist = 3.06
            focusOffsetX = 0.40
            focusOffsetY = 0.04
        } else if (slotId === "core_lat") {
            orbitYaw = 0.0
            orbitPitch = -8.0
            orbitDist = 3.04
            focusOffsetX = 0.36
            focusOffsetY = 0.01
        } else if (slotId === "colors") {
            orbitYaw = -26.0
            orbitPitch = -20.0
            orbitDist = 3.10
            focusOffsetX = 0.38
            focusOffsetY = -0.01
        }
    }

    // --- Indexed node & material maps for active loaded model ---
    property var _activeModel: null
    property var _workshopModel: null
    property var _nodes: ({})
    property var _mats: ({})
    property var _currentPalette: ({})

    function _loadWorkshopStage() {
        if (typeof workshopContainer === "undefined" || !workshopContainer || _workshopModel) return
        var comp = Qt.createComponent("workshop3d/Workshop_stage.qml")
        if (comp.status === Component.Ready) {
            _workshopModel = comp.createObject(workshopContainer)
            _syncWorkshopAccent()
        } else if (comp.status === Component.Error) {
            console.warn("3D workshop load error:", comp.errorString())
        } else {
            comp.statusChanged.connect(function() {
                if (comp.status === Component.Ready && !_workshopModel) {
                    _workshopModel = comp.createObject(workshopContainer)
                    _syncWorkshopAccent()
                }
            })
        }
    }

    function _loadFamilyModel() {
        if (typeof modelContainer === "undefined" || !modelContainer) return
        if (_activeModel) {
            var oldModel = _activeModel
            _activeModel = null
            oldModel.visible = false
            oldModel.parent = null
            oldModel.destroy()
        }
        var rel = controllerFamily === "playstation"
            ? "dualsense3d/Dualsense.qml"
            : (controllerFamily === "joycon"
                ? "joycon3d/Joycon_pair.qml"
                : "xbox3d/Xbox_series.qml")
        var comp = Qt.createComponent(rel)
        if (comp.status === Component.Ready) {
            _activeModel = comp.createObject(modelContainer)
            _indexScene(_activeModel)
            _syncTransforms()
            if (_currentPalette) {
                applyPalette(_currentPalette)
            }
            _updateHolo3DAnchors()
            _requestHoloRepaint()
            if (gunsmithMode) leaderCanvas.requestPaint()
        } else if (comp.status === Component.Error) {
            console.warn("3D model load error:", comp.errorString())
        } else {
            comp.statusChanged.connect(function() {
                if (comp.status === Component.Ready && !_activeModel) {
                    _activeModel = comp.createObject(modelContainer)
                    _indexScene(_activeModel)
                    _syncTransforms()
                    if (_currentPalette) {
                        applyPalette(_currentPalette)
                    }
                    _updateHolo3DAnchors()
                    _requestHoloRepaint()
                    if (gunsmithMode) leaderCanvas.requestPaint()
                }
            })
        }
    }

    readonly property var _zoneToMatNames: ({
        "shell_front": ["Mat_ShellFront"],
        "shell_back": ["Mat_ShellBack"],
        "side_grips": ["Mat_SideGrips"],
        "battery_cover": ["Mat_BatteryCover", "Mat_PS_Touchpad"],
        "bumpers": ["Mat_Bumpers"],
        "triggers": ["Mat_Triggers"],
        "top_trim": ["Mat_TopTrim", "Mat_PS_Trim"],
        "stick_caps": ["Mat_StickCaps"],
        "stick_rings": ["Mat_StickRings"],
        "dpad": ["Mat_Dpad"],
        "abxy_base": ["Mat_BtnA", "Mat_BtnB", "Mat_BtnX", "Mat_BtnY", "Mat_ABXY_Core", "Mat_ABXY_Base"],
        "center_btns": ["Mat_CenterButtons"],
        "guide_bezel": ["Mat_GuideDome"],
        "guide_led": ["Mat_GuideGlow", "Mat_PS_Lightbar"],
        "accents": ["Mat_Ports", "Mat_PS_Mic"]
    })

    function _indexScene(rootItem) {
        _nodes = {}
        _mats = {}
        if (!rootItem) return

        function walk(obj) {
            if (!obj) return
            if (obj.objectName && obj.objectName.length > 0) {
                _nodes[obj.objectName] = obj
            }
            if (obj.materials !== undefined && obj.materials.length !== undefined) {
                for (var mi = 0; mi < obj.materials.length; mi++) {
                    var m = obj.materials[mi]
                    if (m && m.objectName) {
                        _mats[m.objectName] = m
                        if (m.specularAmount !== undefined) {
                            m.specularAmount = Math.max(m.specularAmount, 0.65)
                        }
                    }
                }
            }
            if (obj.children !== undefined && obj.children.length !== undefined) {
                for (var i = 0; i < obj.children.length; i++) {
                    walk(obj.children[i])
                }
            }
            if (obj.resources !== undefined && obj.resources.length !== undefined) {
                for (var r = 0; r < obj.resources.length; r++) {
                    var res = obj.resources[r]
                    if (res && res.objectName) {
                        _mats[res.objectName] = res
                        if (res.specularAmount !== undefined) {
                            res.specularAmount = Math.max(res.specularAmount, 0.65)
                        }
                    }
                }
            }
        }
        walk(rootItem)
    }

    function applyPalette(paletteObj) {
        if (!paletteObj) return
        _currentPalette = paletteObj
        for (var zone in paletteObj) {
            var matList = _zoneToMatNames[zone]
            if (!matList) continue
            var hex = paletteObj[zone]
            if (!hex) continue
            var c = Qt.color(hex)
            for (var i = 0; i < matList.length; i++) {
                var mat = _mats[matList[i]]
                if (mat) {
                    mat.baseColor = c
                }
            }
            if (zone === "guide_led") {
                _updateGuideGlow()
            } else if (zone === "accents") {
                var mic = _mats["Mat_PS_Mic"]
                if (mic) {
                    mic.emissiveFactor = Qt.vector3d(c.r * 0.9, c.g * 0.9, c.b * 0.9)
                }
            }
        }
    }

    function applyPaletteJson(jsonStr) {
        try {
            var obj = JSON.parse(jsonStr)
            applyPalette(obj)
        } catch (e) {
            console.warn("Invalid 3D palette JSON:", e)
        }
    }

    function _updateGuideGlow() {
        var gain = btnGuide ? 2.5 : (connected ? 1.35 : 0.55)
        var gMat = _mats["Mat_GuideGlow"]
        if (gMat) {
            var c = gMat.baseColor
            gMat.emissiveFactor = Qt.vector3d(c.r * gain, c.g * gain, c.b * gain)
        }
        var lbMat = _mats["Mat_PS_Lightbar"]
        if (lbMat) {
            var lc = lbMat.baseColor
            lbMat.emissiveFactor = Qt.vector3d(lc.r * gain, lc.g * gain, lc.b * gain)
        }
    }

    function _plungeChild(nodeName, pressed, depth) {
        var n = _nodes[nodeName]
        if (!n) return
        n.position = Qt.vector3d(0.0, 0.0, pressed ? -depth : 0.0)
    }

    function _updateAbxyGlow(matName, pressed) {
        var m = _mats[matName]
        if (!m) return
        var f = pressed ? 1.85 : 1.0
        m.emissiveFactor = Qt.vector3d(f, f, f)
    }

    function _syncTransforms() {
        // 1. Left & Right Analog Thumbsticks (+Z = shaft axis, +Y = faceplate Up, +X = Right)
        var sL = _nodes["StickL"]
        if (sL) {
            sL.eulerRotation = Qt.vector3d(ly * 24.0, lx * 24.0, 0.0)
            sL.position = Qt.vector3d(0.0, 0.0, btnLS ? -0.014 : 0.0)
        }
        var sR = _nodes["StickR"]
        if (sR) {
            sR.eulerRotation = Qt.vector3d(ry * 24.0, rx * 24.0, 0.0)
            sR.position = Qt.vector3d(0.0, 0.0, btnRS ? -0.014 : 0.0)
        }

        // 2. D-Pad: Xbox uses rocker cross "Dpad"; DualSense & Joy-Con use 4 separate caps
        var dpad = _nodes["Dpad"]
        if (dpad) {
            var dx = (dpadDown ? 9.0 : 0.0) - (dpadUp ? 9.0 : 0.0)
            var dy = (dpadRight ? 9.0 : 0.0) - (dpadLeft ? 9.0 : 0.0)
            var pressedAny = (dpadUp || dpadDown || dpadLeft || dpadRight)
            dpad.eulerRotation = Qt.vector3d(dx, dy, 0.0)
            dpad.position = Qt.vector3d(0.0, 0.0, pressedAny ? -0.005 : 0.0)
        }
        var dpadDepth = controllerFamily === "joycon" ? 0.005 : 0.012
        _plungeChild("Dpad_Up", dpadUp, dpadDepth)
        _plungeChild("Dpad_Down", dpadDown, dpadDepth)
        _plungeChild("Dpad_Left", dpadLeft, dpadDepth)
        _plungeChild("Dpad_Right", dpadRight, dpadDepth)

        // 3. Analog Triggers LT/L2/ZL & RT/R2/ZR (smooth 1..100% inward pull)
        var trigL = _nodes["Trigger_L"]
        if (trigL) trigL.eulerRotation = Qt.vector3d(-lt * 22.0, 0.0, 0.0)
        var trigR = _nodes["Trigger_R"]
        if (trigR) trigR.eulerRotation = Qt.vector3d(-rt * 22.0, 0.0, 0.0)

        // 4. Shoulder Bumpers LB/L1 & RB/R1/R
        var isXbox = (controllerFamily !== "playstation" && controllerFamily !== "joycon")
        var bmpL = _nodes["Bumper_L"]
        if (bmpL) {
            if (isXbox) {
                bmpL.eulerRotation = Qt.vector3d(0.0, 0.0, btnLB ? 5.5 : 0.0)
                bmpL.position = Qt.vector3d(0.0, btnLB ? -0.004 : 0.0, 0.0)
            } else {
                bmpL.eulerRotation = Qt.vector3d(btnLB ? 6.5 : 0.0, 0.0, 0.0)
                bmpL.position = Qt.vector3d(0.0, btnLB ? -0.009 : 0.0, btnLB ? -0.004 : 0.0)
            }
        }
        var bmpR = _nodes["Bumper_R"]
        if (bmpR) {
            if (isXbox) {
                bmpR.eulerRotation = Qt.vector3d(0.0, 0.0, btnRB ? -5.5 : 0.0)
                bmpR.position = Qt.vector3d(0.0, btnRB ? -0.004 : 0.0, 0.0)
            } else {
                bmpR.eulerRotation = Qt.vector3d(btnRB ? 6.5 : 0.0, 0.0, 0.0)
                bmpR.position = Qt.vector3d(0.0, btnRB ? -0.009 : 0.0, btnRB ? -0.004 : 0.0)
            }
        }

        // 5. Face, Center, Share & Guide Buttons (plunge along local -Z perpendicular to faceplate)
        var faceDepth = controllerFamily === "joycon" ? 0.0045 : (controllerFamily === "playstation" ? 0.009 : 0.014)
        var centerDepth = controllerFamily === "joycon" ? 0.004 : 0.010
        _plungeChild("Btn_A", btnA, faceDepth)
        _plungeChild("Btn_B", btnB, faceDepth)
        _plungeChild("Btn_X", btnX, faceDepth)
        _plungeChild("Btn_Y", btnY, faceDepth)
        _plungeChild("Btn_View", btnView, centerDepth)
        _plungeChild("Btn_Menu", btnMenu, centerDepth)
        _plungeChild("Btn_Share", btnShare, centerDepth)
        _plungeChild("Btn_Guide", btnGuide, centerDepth)
        _plungeChild("Btn_Guide_Dome", btnGuide, centerDepth)
        _plungeChild("Btn_Guide_Glow", btnGuide, centerDepth)

        _updateAbxyGlow("Mat_BtnA", btnA)
        _updateAbxyGlow("Mat_BtnB", btnB)
        _updateAbxyGlow("Mat_BtnX", btnX)
        _updateAbxyGlow("Mat_BtnY", btnY)
        var core = _mats["Mat_ABXY_Core"]
        if (core) {
            var anyFace = (btnA || btnB || btnX || btnY) ? 1.65 : 1.05
            core.emissiveFactor = Qt.vector3d(anyFace, anyFace, anyFace)
        }
        _updateGuideGlow()
    }

    function _requestHoloRepaint() {
        if (typeof holoCanvasBattery !== "undefined") holoCanvasBattery.requestPaint()
        if (!gunsmithMode) return
        holoCanvasL.requestPaint()
        holoCanvasR.requestPaint()
        holoCanvasLT.requestPaint()
        holoCanvasRT.requestPaint()
    }

    function _updateHolo3DAnchors() {
        if (typeof holoPlaneL === "undefined") return
        var pL = _nodes["Pivot_StickL"]
        if (pL) {
            holoPlaneL.position = pL.mapPositionToScene(Qt.vector3d(0.0, 0.0, 0.138))
            holoPlaneL.rotation = pL.sceneRotation
        }
        var pR = _nodes["Pivot_StickR"]
        if (pR) {
            holoPlaneR.position = pR.mapPositionToScene(Qt.vector3d(0.0, 0.0, 0.138))
            holoPlaneR.rotation = pR.sceneRotation
        }
        var pLT = _nodes["Pivot_LT"]
        if (pLT) {
            holoPlaneLT.position = pLT.mapPositionToScene(Qt.vector3d(-0.02, 0.09, -0.04))
        }
        var pRT = _nodes["Pivot_RT"]
        if (pRT) {
            holoPlaneRT.position = pRT.mapPositionToScene(Qt.vector3d(0.02, 0.09, -0.04))
        }
    }

    function _isPinFacingCamera(slotId) {
        if (!view3d.camera) return true
        var camPos = mainCamera.scenePosition
        var anchor = _anchor3DScenePos(slotId)
        var dx = camPos.x - anchor.x
        var dy = camPos.y - anchor.y
        var dz = camPos.z - anchor.z
        var len = Math.sqrt(dx * dx + dy * dy + dz * dz)
        if (len < 0.001) return true
        dx /= len; dy /= len; dz /= len

        if (slotId === "trigger_l" || slotId === "trigger_r") {
            // Visible from top, front-above, and rear; hidden only when looking steeply up from underneath grips
            return dy > -0.32
        }
        // Front faceplate features (sticks, Guide/Menu core, face buttons)
        var dotFront = dy * 0.22 + dz * 0.975
        return dotFront > 0.14
    }

    function _paintStickHoloCanvas(ctx, w, h, rawX, rawY, cleanX, cleanY, cX, cY, dzVal, outerComp, mode, isSel, edgeActive, edgeSectors) {
        ctx.clearRect(0, 0, w, h)
        if (!sceneRoot.gunsmithMode) return
        var sx = w * 0.5
        var sy = h * 0.5
        if (edgeActive) {
            sceneRoot._drawEdgeTestHologram(ctx, sx, sy, w * 0.41, edgeSectors, rawX, rawY)
        } else {
            sceneRoot._drawStickHologram(ctx, sx, sy, w * 0.40, rawX, rawY, cleanX, cleanY, cX, cY, dzVal, outerComp, mode, isSel)
        }
    }

    function _paintTriggerHoloCanvas(ctx, w, h, rawFrac, outFrac, dzVal, maxCap, isSel) {
        ctx.clearRect(0, 0, w, h)
        if (!sceneRoot.gunsmithMode) return
        sceneRoot._drawTriggerHologram(ctx, w * 0.5, h * 0.5, w * 0.36, rawFrac, outFrac, dzVal, maxCap, isSel)
    }

    function _paintBatteryHoloCanvas(ctx, w, h, lvl, charging) {
        ctx.clearRect(0, 0, w, h)
        if (!sceneRoot.connected || (lvl < 0 && !charging)) return
        sceneRoot._drawBatteryHologram(ctx, w, h, lvl, charging)
    }

    function _drawBatteryHologram(ctx, w, h, lvl, charging) {
        ctx.save()
        var pct = lvl >= 0 ? Math.max(0, Math.min(100, lvl)) : -1
        var sx = w * 0.5
        var sy = h * 0.5

        var accent = sceneRoot.okHex
        var bright = Qt.lighter(Qt.color(sceneRoot.okHex), 1.22).toString()
        var glowSoft = sceneRoot._rgba(sceneRoot.okHex, 0.28)
        if (charging) {
            accent = "#38BDF8"
            bright = "#BAE6FD"
            glowSoft = "rgba(56, 189, 248, 0.30)"
        } else if (pct >= 0 && pct < 20) {
            accent = sceneRoot.errHex
            bright = Qt.lighter(Qt.color(sceneRoot.errHex), 1.28).toString()
            glowSoft = sceneRoot._rgba(sceneRoot.errHex, 0.30)
        } else if (pct >= 0 && pct < 50) {
            accent = sceneRoot.warnHex
            bright = Qt.lighter(Qt.color(sceneRoot.warnHex), 1.28).toString()
            glowSoft = sceneRoot._rgba(sceneRoot.warnHex, 0.28)
        }

        var fillPct = pct >= 0 ? pct : 60

        // Soft holographic halo behind the horizontal AA cylinder
        var aura = ctx.createRadialGradient(sx, sy, 14, sx, sy, w * 0.46)
        aura.addColorStop(0.0, glowSoft)
        aura.addColorStop(0.65, sceneRoot._rgba(sceneRoot.panelHex, 0.18))
        aura.addColorStop(1.0, "rgba(0, 0, 0, 0.0)")
        ctx.fillStyle = aura
        ctx.beginPath()
        ctx.ellipse(sx - w * 0.46, sy - h * 0.44, w * 0.92, h * 0.88)
        ctx.fill()

        // Horizontal AA Battery geometry (positive terminal nub on right end)
        var bw = 176
        var bh = 86
        var bx = sx - bw * 0.5 - 4
        var by = sy - bh * 0.5 - 4

        // Positive AA nub (+ terminal) on right side
        var nw = 13
        var nh = 34
        var nx = bx + bw - 2
        var ny = sy - 4 - nh * 0.5
        ctx.fillStyle = sceneRoot._rgba(sceneRoot.panelHex, 0.85)
        ctx.strokeStyle = bright
        ctx.lineWidth = 2.2
        ctx.beginPath()
        ctx.roundedRect(nx, ny, nw, nh, 5, 5)
        ctx.fill()
        ctx.stroke()

        // Positive cap rim collar
        ctx.fillStyle = bright
        ctx.fillRect(nx + nw - 6, ny + 7, 3, nh - 14)

        // Outer glowing horizontal AA glass body
        ctx.fillStyle = sceneRoot._rgba(sceneRoot.bgHex, 0.72)
        ctx.strokeStyle = accent
        ctx.lineWidth = 2.6
        ctx.beginPath()
        ctx.roundedRect(bx, by, bw, bh, 14, 14)
        ctx.fill()
        ctx.stroke()

        // Left (-) & Right (+) metallic/holographic AA end shoulder bands
        ctx.fillStyle = sceneRoot._rgba(sceneRoot.mutedHex, 0.14)
        ctx.fillRect(bx + 6, by + 3, 18, bh - 6)
        ctx.fillRect(bx + bw - 24, by + 3, 18, bh - 6)

        // 5 horizontal rising energy cells inside the AA cylinder (left -> right)
        var innerLeft = bx + 28
        var innerRight = bx + bw - 28
        var innerW = innerRight - innerLeft
        var innerY = by + 11
        var innerH = bh - 22
        var segs = 5
        var segGap = 5
        var segW = (innerW - segGap * (segs - 1)) / segs
        var activeSegs = Math.max(pct > 0 ? 1 : 0, Math.round((fillPct / 100.0) * segs))

        for (var i = 0; i < segs; i++) {
            var segX = innerLeft + i * (segW + segGap)
            var isOn = (i < activeSegs)
            if (isOn) {
                var cGrad = ctx.createLinearGradient(segX, innerY, segX, innerY + innerH)
                cGrad.addColorStop(0.0, accent)
                cGrad.addColorStop(0.5, bright)
                cGrad.addColorStop(1.0, accent)
                ctx.fillStyle = cGrad
            } else {
                ctx.fillStyle = sceneRoot._rgba(sceneRoot.mutedHex, 0.14)
            }
            ctx.beginPath()
            ctx.roundedRect(segX, innerY, segW, innerH, 4, 4)
            ctx.fill()
        }

        // Subtle holographic scanlines across the AA cylinder
        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.textHex, 0.05)
        ctx.lineWidth = 1.0
        for (var ly = by + 9; ly < by + bh - 7; ly += 6) {
            ctx.beginPath()
            ctx.moveTo(bx + 5, ly)
            ctx.lineTo(bx + bw - 5, ly)
            ctx.stroke()
        }

        // Specular horizontal highlight along top edge of AA glass cylinder
        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.textHex, 0.20)
        ctx.lineWidth = 2.0
        ctx.beginPath()
        ctx.moveTo(bx + 18, by + 6)
        ctx.lineTo(bx + bw - 18, by + 6)
        ctx.stroke()

        // Dark translucent badge pill centered over cells so % readout pops with crystal contrast
        var cxMid = bx + bw * 0.5
        var cyMid = by + bh * 0.5
        ctx.fillStyle = sceneRoot._rgba(sceneRoot.bgHex, 0.84)
        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.textHex, 0.24)
        ctx.lineWidth = 1.2
        ctx.beginPath()
        ctx.roundedRect(cxMid - 34, cyMid - 16, 68, 32, 8, 8)
        ctx.fill()
        ctx.stroke()

        // Percentage readout inside AA battery
        ctx.fillStyle = sceneRoot.textHex
        ctx.font = "bold 21px 'JetBrains Mono', monospace"
        ctx.textAlign = "center"
        ctx.textBaseline = "middle"
        ctx.fillText(pct >= 0 ? (pct + "%") : "USB", cxMid, cyMid + 1)

        // Charging bolt on right shoulder (or '+' polarity mark) & '-' on left shoulder
        ctx.fillStyle = bright
        ctx.font = "bold 13px 'JetBrains Mono', monospace"
        ctx.fillText("-", bx + 15, cyMid)
        if (charging) {
            var lx = bx + bw - 15
            var lyc = cyMid
            ctx.fillStyle = "#FACC15"
            ctx.strokeStyle = sceneRoot.bgHex
            ctx.lineWidth = 1.4
            ctx.beginPath()
            ctx.moveTo(lx + 2, lyc - 8)
            ctx.lineTo(lx - 6, lyc + 1)
            ctx.lineTo(lx - 1, lyc + 1)
            ctx.lineTo(lx - 3, lyc + 8)
            ctx.lineTo(lx + 6, lyc - 1)
            ctx.lineTo(lx + 1, lyc - 1)
            ctx.closePath()
            ctx.fill()
            ctx.stroke()
        } else {
            ctx.fillStyle = bright
            ctx.fillText("+", bx + bw - 15, cyMid)
        }

        // Micro telemetry status label subtly tucked right below the AA cylinder
        ctx.fillStyle = bright
        ctx.font = "bold 10px 'JetBrains Mono', monospace"
        ctx.fillText(charging ? "CARGANDO" : (pct >= 0 && pct < 20 ? "BATERÍA BAJA" : "AA · BATERÍA"), cxMid, by + bh + 12)

        ctx.restore()
    }

    function _drawStickHologram(ctx, sx, sy, radius, rawX, rawY, cleanX, cleanY, cX, cY, dzVal, outerComp, mode, isSel) {
        ctx.save()

        ctx.fillStyle = isSel ? sceneRoot._rgba(sceneRoot.accentHex, 0.16) : sceneRoot._rgba(sceneRoot.accentHex, 0.08)
        ctx.beginPath()
        ctx.arc(sx, sy, radius + 12, 0, Math.PI * 2)
        ctx.fill()

        ctx.fillStyle = isSel ? sceneRoot._rgba(sceneRoot.panelHex, 0.68) : sceneRoot._rgba(sceneRoot.panelHex, 0.45)
        ctx.strokeStyle = isSel ? sceneRoot._rgba(sceneRoot.accentBrightHex, 0.95) : sceneRoot._rgba(sceneRoot.mutedHex, 0.55)
        ctx.lineWidth = isSel ? 3.2 : 2.0
        ctx.beginPath()
        ctx.arc(sx, sy, radius, 0, Math.PI * 2)
        ctx.fill()
        ctx.stroke()

        ctx.strokeStyle = isSel ? sceneRoot._rgba(sceneRoot.mutedHex, 0.38) : sceneRoot._rgba(sceneRoot.mutedHex, 0.22)
        ctx.lineWidth = 1.4
        ctx.beginPath()
        ctx.moveTo(sx - radius, sy)
        ctx.lineTo(sx + radius, sy)
        ctx.moveTo(sx, sy - radius)
        ctx.lineTo(sx, sy + radius)
        ctx.stroke()

        ctx.strokeStyle = isSel ? sceneRoot.accentBrightHex : sceneRoot._rgba(sceneRoot.textHex, 0.62)
        ctx.lineWidth = 2.6
        var tLen = isSel ? 10.0 : 6.0
        ctx.beginPath()
        ctx.moveTo(sx, sy - radius - tLen); ctx.lineTo(sx, sy - radius + 2)
        ctx.moveTo(sx, sy + radius - 2); ctx.lineTo(sx, sy + radius + tLen)
        ctx.moveTo(sx - radius - tLen, sy); ctx.lineTo(sx - radius + 2, sy)
        ctx.moveTo(sx + radius - 2, sy); ctx.lineTo(sx + radius + tLen, sy)
        ctx.stroke()

        var dzC = Math.max(0.0, Math.min(0.45, dzVal))
        var dzPx = dzC * radius
        var oxPx = sx + Math.max(-0.6, Math.min(0.6, cX)) * radius
        var oyPx = sy + Math.max(-0.6, Math.min(0.6, cY)) * radius

        if (dzPx > 2.0) {
            ctx.fillStyle = isSel ? sceneRoot._rgba(sceneRoot.accentHex, 0.24) : sceneRoot._rgba(sceneRoot.accentHex, 0.16)
            ctx.strokeStyle = isSel ? sceneRoot._rgba(sceneRoot.accentBrightHex, 0.88) : sceneRoot._rgba(sceneRoot.accentBrightHex, 0.52)
            ctx.lineWidth = 1.8
            if (mode === "axial") {
                ctx.beginPath()
                ctx.rect(oxPx - dzPx, sy - radius, dzPx * 2, radius * 2)
                ctx.fill()
                ctx.beginPath()
                ctx.rect(sx - radius, oyPx - dzPx, radius * 2, dzPx * 2)
                ctx.fill()
                ctx.beginPath()
                ctx.moveTo(oxPx - dzPx, sy - radius); ctx.lineTo(oxPx - dzPx, sy + radius)
                ctx.moveTo(oxPx + dzPx, sy - radius); ctx.lineTo(oxPx + dzPx, sy + radius)
                ctx.moveTo(sx - radius, oyPx - dzPx); ctx.lineTo(sx + radius, oyPx - dzPx)
                ctx.moveTo(sx - radius, oyPx + dzPx); ctx.lineTo(sx + radius, oyPx + dzPx)
                ctx.stroke()
            } else {
                var rDraw = mode === "hybrid" ? dzPx * 0.92 : dzPx
                ctx.beginPath()
                ctx.arc(oxPx, oyPx, rDraw, 0, Math.PI * 2)
                ctx.fill()
                ctx.stroke()
            }
        }

        if (outerComp > 0.005) {
            var outRad = Math.max(8, radius * (1.0 - Math.min(0.35, outerComp)))
            ctx.strokeStyle = "rgba(56, 189, 248, 0.65)"
            ctx.lineWidth = 2.0
            ctx.beginPath()
            ctx.arc(sx, sy, outRad, 0, Math.PI * 2)
            ctx.stroke()
        }

        if (Math.abs(cX) > 0.004 || Math.abs(cY) > 0.004 || isSel) {
            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.textHex, 0.72)
            ctx.lineWidth = 1.8
            ctx.beginPath()
            ctx.moveTo(oxPx - 7, oyPx); ctx.lineTo(oxPx + 7, oyPx)
            ctx.moveTo(oxPx, oyPx - 7); ctx.lineTo(oxPx, oyPx + 7)
            ctx.stroke()
        }

        var rxPx = sx + Math.max(-1.0, Math.min(1.0, rawX)) * (radius - 6)
        var ryPx = sy + Math.max(-1.0, Math.min(1.0, rawY)) * (radius - 6)
        var cxPx = sx + Math.max(-1.0, Math.min(1.0, cleanX)) * (radius - 6)
        var cyPx = sy + Math.max(-1.0, Math.min(1.0, cleanY)) * (radius - 6)

        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.errHex, 0.60)
        ctx.lineWidth = 2.0
        ctx.beginPath()
        ctx.moveTo(rxPx, ryPx)
        ctx.lineTo(cxPx, cyPx)
        ctx.stroke()

        ctx.fillStyle = sceneRoot._rgba(sceneRoot.errHex, 0.36)
        ctx.beginPath()
        ctx.arc(rxPx, ryPx, isSel ? 13 : 10, 0, Math.PI * 2)
        ctx.fill()
        ctx.fillStyle = sceneRoot.errHex
        ctx.beginPath()
        ctx.arc(rxPx, ryPx, isSel ? 8.0 : 6.0, 0, Math.PI * 2)
        ctx.fill()

        ctx.fillStyle = sceneRoot._rgba(sceneRoot.okHex, 0.38)
        ctx.beginPath()
        ctx.arc(cxPx, cyPx, isSel ? 14 : 11, 0, Math.PI * 2)
        ctx.fill()
        ctx.fillStyle = sceneRoot.okHex
        ctx.beginPath()
        ctx.arc(cxPx, cyPx, isSel ? 8.8 : 6.6, 0, Math.PI * 2)
        ctx.fill()
        ctx.fillStyle = sceneRoot.textHex
        ctx.beginPath()
        ctx.arc(cxPx, cyPx, isSel ? 3.5 : 2.6, 0, Math.PI * 2)
        ctx.fill()

        ctx.restore()
    }

    function _drawTriggerHologram(ctx, tx, ty, radius, rawFrac, outFrac, dzVal, maxCap, isSel) {
        ctx.save()
        var startA = Math.PI * 0.78
        var sweep = Math.PI * 1.44

        ctx.fillStyle = isSel ? sceneRoot._rgba(sceneRoot.panelHex, 0.68) : sceneRoot._rgba(sceneRoot.panelHex, 0.38)
        ctx.beginPath()
        ctx.arc(tx, ty, radius + 10, 0, Math.PI * 2)
        ctx.fill()

        if (isSel) {
            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.accentBrightHex, 0.72)
            ctx.lineWidth = 2.2
            ctx.beginPath()
            ctx.arc(tx, ty, radius + 9, 0, Math.PI * 2)
            ctx.stroke()
        }

        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.mutedHex, 0.40)
        ctx.lineWidth = isSel ? 8.0 : 5.0
        ctx.beginPath()
        ctx.arc(tx, ty, radius, startA, startA + sweep)
        ctx.stroke()

        if (rawFrac > 0.01) {
            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.errHex, 0.85)
            ctx.lineWidth = isSel ? 9.0 : 5.5
            ctx.beginPath()
            ctx.arc(tx, ty, radius - (isSel ? 10.0 : 7.0), startA, startA + sweep * Math.min(1.0, rawFrac))
            ctx.stroke()
        }

        if (outFrac > 0.01) {
            ctx.strokeStyle = sceneRoot.okHex
            ctx.lineWidth = isSel ? 8.0 : 5.0
            ctx.beginPath()
            ctx.arc(tx, ty, radius, startA, startA + sweep * Math.min(1.0, outFrac))
            ctx.stroke()
        }

        var capA = startA + sweep * Math.max(0.10, Math.min(1.0, maxCap))
        ctx.strokeStyle = "#38BDF8"
        ctx.lineWidth = 3.2
        ctx.beginPath()
        ctx.moveTo(tx + Math.cos(capA) * (radius - 10), ty + Math.sin(capA) * (radius - 10))
        ctx.lineTo(tx + Math.cos(capA) * (radius + 10), ty + Math.sin(capA) * (radius + 10))
        ctx.stroke()

        ctx.fillStyle = isSel ? sceneRoot.accentBrightHex : sceneRoot.textHex
        ctx.beginPath()
        ctx.arc(tx, ty, isSel ? 7.5 : 5.5, 0, Math.PI * 2)
        ctx.fill()

        ctx.restore()
    }

    function _drawEdgeTestHologram(ctx, sx, sy, radius, sectors, rawX, rawY) {
        ctx.save()

        ctx.fillStyle = sceneRoot._rgba(sceneRoot.accentHex, 0.14)
        ctx.beginPath()
        ctx.arc(sx, sy, radius * 1.15, 0, Math.PI * 2)
        ctx.fill()

        ctx.fillStyle = sceneRoot._rgba(sceneRoot.bgHex, 0.74)
        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.accentBrightHex, 0.78)
        ctx.lineWidth = 2.8
        ctx.beginPath()
        ctx.arc(sx, sy, radius, 0, Math.PI * 2)
        ctx.fill()
        ctx.stroke()

        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.mutedHex, 0.28)
        ctx.lineWidth = 1.6
        ctx.beginPath()
        ctx.arc(sx, sy, radius * 0.5, 0, Math.PI * 2)
        ctx.moveTo(sx - radius * 1.08, sy); ctx.lineTo(sx + radius * 1.08, sy)
        ctx.moveTo(sx, sy - radius * 1.08); ctx.lineTo(sx, sy + radius * 1.08)
        ctx.stroke()

        var nSec = (sectors && sectors.length) ? sectors.length : 0
        if (nSec > 0) {
            var started = false
            ctx.fillStyle = sceneRoot._rgba(sceneRoot.okHex, 0.18)
            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.okHex, 0.78)
            ctx.lineWidth = 2.4
            ctx.beginPath()
            for (var i = 0; i < nSec; i++) {
                var rVal = sectors[i]
                if (rVal <= 0.0) continue
                var ang = (i + 0.5) * ((Math.PI * 2) / nSec)
                var px = sx + Math.cos(ang) * rVal * radius
                var py = sy + Math.sin(ang) * rVal * radius
                if (!started) {
                    ctx.moveTo(px, py)
                    started = true
                } else {
                    ctx.lineTo(px, py)
                }
            }
            if (started) {
                ctx.closePath()
                ctx.fill()
                ctx.stroke()
            }

            for (var j = 0; j < nSec; j++) {
                var val = sectors[j]
                if (val <= 0.0) continue
                var angDot = (j + 0.5) * ((Math.PI * 2) / nSec)
                var dx = sx + Math.cos(angDot) * val * radius
                var dy = sy + Math.sin(angDot) * val * radius
                var healthy = (val >= 0.90 && val <= 1.12)
                ctx.fillStyle = healthy ? sceneRoot.okHex : sceneRoot.warnHex
                ctx.beginPath()
                ctx.arc(dx, dy, 5.5, 0, Math.PI * 2)
                ctx.fill()
            }
        }

        var beamX = sx + Math.max(-1.25, Math.min(1.25, rawX)) * radius
        var beamY = sy + Math.max(-1.25, Math.min(1.25, rawY)) * radius
        ctx.strokeStyle = sceneRoot._rgba(sceneRoot.accentBrightHex, 0.85)
        ctx.lineWidth = 2.8
        ctx.beginPath()
        ctx.moveTo(sx, sy)
        ctx.lineTo(beamX, beamY)
        ctx.stroke()

        ctx.fillStyle = sceneRoot.accentBrightHex
        ctx.beginPath()
        ctx.arc(beamX, beamY, 8.8, 0, Math.PI * 2)
        ctx.fill()
        ctx.fillStyle = sceneRoot.textHex
        ctx.beginPath()
        ctx.arc(beamX, beamY, 3.8, 0, Math.PI * 2)
        ctx.fill()

        ctx.restore()
    }

    onOutLtChanged: _requestHoloRepaint()
    onOutRtChanged: _requestHoloRepaint()
    onLtDzChanged: _requestHoloRepaint()
    onRtDzChanged: _requestHoloRepaint()
    onLtMaxChanged: { _requestHoloRepaint(); if (gunsmithMode) leaderCanvas.requestPaint() }
    onRtMaxChanged: { _requestHoloRepaint(); if (gunsmithMode) leaderCanvas.requestPaint() }
    onEdgeTestActiveChanged: { _updateHolo3DAnchors(); _requestHoloRepaint(); if (gunsmithMode) leaderCanvas.requestPaint() }
    onEdgeSectorsLChanged: { if (edgeTestActive) holoCanvasL.requestPaint() }
    onEdgeSectorsRChanged: { if (edgeTestActive) holoCanvasR.requestPaint() }
    onSelectedSlotChanged: { _updateHolo3DAnchors(); _requestHoloRepaint(); if (gunsmithMode) leaderCanvas.requestPaint() }
    onControllerFamilyChanged: {
        setCameraPreset("front")
        _loadFamilyModel()
    }

    onGunsmithModeChanged: {
        setCameraPreset("front")
        _updateHolo3DAnchors()
        _requestHoloRepaint()
        leaderCanvas.requestPaint()
    }

    Component.onCompleted: {
        _loadWorkshopStage()
        _loadFamilyModel()
    }

    onLxChanged: { _syncTransforms(); holoCanvasL.requestPaint() }
    onLyChanged: { _syncTransforms(); holoCanvasL.requestPaint() }
    onRxChanged: { _syncTransforms(); holoCanvasR.requestPaint() }
    onRyChanged: { _syncTransforms(); holoCanvasR.requestPaint() }
    onRawLxChanged: holoCanvasL.requestPaint()
    onRawLyChanged: holoCanvasL.requestPaint()
    onRawRxChanged: holoCanvasR.requestPaint()
    onRawRyChanged: holoCanvasR.requestPaint()
    onDzLChanged: holoCanvasL.requestPaint()
    onDzRChanged: holoCanvasR.requestPaint()
    onDzModeChanged: { holoCanvasL.requestPaint(); holoCanvasR.requestPaint() }
    onOuterCompLChanged: holoCanvasL.requestPaint()
    onOuterCompRChanged: holoCanvasR.requestPaint()
    onCenterLxChanged: holoCanvasL.requestPaint()
    onCenterLyChanged: holoCanvasL.requestPaint()
    onCenterRxChanged: holoCanvasR.requestPaint()
    onCenterRyChanged: holoCanvasR.requestPaint()
    onLtChanged: { _syncTransforms(); holoCanvasLT.requestPaint() }
    onRtChanged: { _syncTransforms(); holoCanvasRT.requestPaint() }
    onBtnAChanged: _syncTransforms()
    onBtnBChanged: _syncTransforms()
    onBtnXChanged: _syncTransforms()
    onBtnYChanged: _syncTransforms()
    onBtnLBChanged: _syncTransforms()
    onBtnRBChanged: _syncTransforms()
    onBtnViewChanged: _syncTransforms()
    onBtnMenuChanged: _syncTransforms()
    onBtnShareChanged: _syncTransforms()
    onBtnGuideChanged: _syncTransforms()
    onBtnLSChanged: _syncTransforms()
    onBtnRSChanged: _syncTransforms()
    onDpadUpChanged: _syncTransforms()
    onDpadDownChanged: _syncTransforms()
    onDpadLeftChanged: _syncTransforms()
    onDpadRightChanged: _syncTransforms()
    onConnectedChanged: { _updateGuideGlow(); if (typeof holoCanvasBattery !== "undefined") holoCanvasBattery.requestPaint() }
    onBatteryLevelChanged: { if (typeof holoCanvasBattery !== "undefined") holoCanvasBattery.requestPaint() }
    onBatteryChargingChanged: { if (typeof holoCanvasBattery !== "undefined") holoCanvasBattery.requestPaint() }

    // Compute 2D projected coordinates for Gunsmith attachment leader lines
    function _anchor3DScenePos(slotId) {
        if (slotId === "stick_l" && _nodes["Pivot_StickL"]) {
            return _nodes["Pivot_StickL"].mapPositionToScene(Qt.vector3d(0.0, 0.0, 0.08))
        }
        if (slotId === "stick_r" && _nodes["Pivot_StickR"]) {
            return _nodes["Pivot_StickR"].mapPositionToScene(Qt.vector3d(0.0, 0.0, 0.08))
        }
        if (slotId === "trigger_l" && _nodes["Pivot_LT"]) {
            return _nodes["Pivot_LT"].mapPositionToScene(Qt.vector3d(-0.02, -0.02, -0.04))
        }
        if (slotId === "trigger_r" && _nodes["Pivot_RT"]) {
            return _nodes["Pivot_RT"].mapPositionToScene(Qt.vector3d(0.02, -0.02, -0.04))
        }
        if (slotId === "core_lat") {
            if (controllerFamily === "joycon") return Qt.vector3d(0.0, 0.34, 0.05)
            if (_nodes["Pivot_Btn_Guide"]) return _nodes["Pivot_Btn_Guide"].scenePosition
            if (_nodes["Pivot_Btn_Menu"]) return _nodes["Pivot_Btn_Menu"].scenePosition
        }
        if (slotId === "colors" && _nodes["Pivot_Btn_B"]) {
            return _nodes["Pivot_Btn_B"].mapPositionToScene(Qt.vector3d(0.08, -0.08, 0.0))
        }
        return Qt.vector3d(0, 0, 0)
    }

    function _syncWorkshopAccent() {
        if (!_workshopModel) return
        var c = Qt.color(sceneRoot.accentHex)
        function walkMat(obj) {
            if (!obj) return
            if (obj.materials !== undefined && obj.materials.length !== undefined) {
                for (var mi = 0; mi < obj.materials.length; mi++) {
                    var m = obj.materials[mi]
                    if (m && m.objectName === "Mat_BenchAccent") {
                        m.baseColor = c
                        m.emissiveFactor = Qt.vector3d(c.r * 1.15, c.g * 1.15, c.b * 1.15)
                    }
                }
            }
            if (obj.children !== undefined && obj.children.length !== undefined) {
                for (var i = 0; i < obj.children.length; i++) walkMat(obj.children[i])
            }
        }
        walkMat(_workshopModel)
    }

    // Softbox Studio Radial Halo Backdrop (blends theme bgHex edges into subtle workshop studio glow)
    Canvas {
        id: studioBackdropCanvas
        anchors.fill: parent
        z: -1
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            if (width < 10 || height < 10) return

            var bg = Qt.color(sceneRoot.bgHex)
            var ac = Qt.color(sceneRoot.accentHex)
            var rBg = Math.round(bg.r * 255)
            var gBg = Math.round(bg.g * 255)
            var bBg = Math.round(bg.b * 255)
            var rAc = Math.round(ac.r * 255)
            var gAc = Math.round(ac.g * 255)
            var bAc = Math.round(ac.b * 255)

            // Base vertical gradient (subtle lifted slate ceiling -> dark theme floor)
            var vGrad = ctx.createLinearGradient(0, 0, 0, height)
            vGrad.addColorStop(0.0, "rgb(" + Math.min(255, rBg + 14) + "," + Math.min(255, gBg + 18) + "," + Math.min(255, bBg + 24) + ")")
            vGrad.addColorStop(0.55, "rgb(" + Math.min(255, rBg + 7) + "," + Math.min(255, gBg + 9) + "," + Math.min(255, bBg + 13) + ")")
            vGrad.addColorStop(1.0, "rgb(" + rBg + "," + gBg + "," + bBg + ")")
            ctx.fillStyle = vGrad
            ctx.fillRect(0, 0, width, height)

            // Softbox radial studio bloom centered slightly behind/above the controller
            var cx = width * 0.50
            var cy = height * 0.42
            var maxR = Math.max(width, height) * 0.62
            var rGrad = ctx.createRadialGradient(cx, cy, maxR * 0.04, cx, cy, maxR)
            rGrad.addColorStop(0.0, "rgba(" + Math.min(255, Math.round(rBg + 24 + rAc * 0.08)) + "," + Math.min(255, Math.round(gBg + 30 + gAc * 0.08)) + "," + Math.min(255, Math.round(bBg + 38 + bAc * 0.08)) + ", 0.85)")
            rGrad.addColorStop(0.45, "rgba(" + Math.min(255, rBg + 10) + "," + Math.min(255, gBg + 13) + "," + Math.min(255, bBg + 18) + ", 0.42)")
            rGrad.addColorStop(1.0, "rgba(" + rBg + "," + gBg + "," + bBg + ", 0.0)")
            ctx.fillStyle = rGrad
            ctx.fillRect(0, 0, width, height)
        }
    }

    View3D {
        id: view3d
        anchors.fill: parent
        camera: mainCamera

        environment: SceneEnvironment {
            backgroundMode: SceneEnvironment.Transparent
            fog: Fog {
                enabled: true
                color: Qt.color(sceneRoot.bgHex)
                depthEnabled: true
                depthNear: 3.6
                depthFar: 9.8
            }
            lightProbe: Texture {
                source: "studio_softbox.hdr"
            }
            probeExposure: 1.05
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
            tonemapMode: SceneEnvironment.TonemapModeFilmic
        }

        // Subtle workshop under-shelf LED fill lights illuminating rear instruments & wall slats
        PointLight {
            position: Qt.vector3d(-1.4, 0.70, -3.25)
            brightness: 1.45
            color: "#cce2ff"
            constantFade: 1.0
            linearFade: 0.34
            quadraticFade: 0.18
        }
        PointLight {
            position: Qt.vector3d(1.4, 0.70, -3.25)
            brightness: 1.45
            color: "#cce2ff"
            constantFade: 1.0
            linearFade: 0.34
            quadraticFade: 0.18
        }

        // 4-point Studio Lighting (key + front detail fill + dual rim separation for dark shells)
        DirectionalLight {
            eulerRotation.x: -34
            eulerRotation.y: -26
            brightness: 1.45
            color: "#ffffff"
            ambientColor: "#2d3748"
        }
        DirectionalLight {
            eulerRotation.x: -6
            eulerRotation.y: 12
            brightness: 0.68
            color: "#dce8ff"
        }
        DirectionalLight {
            eulerRotation.x: -32
            eulerRotation.y: 148
            brightness: 1.25
            color: "#cae2ff"
        }
        DirectionalLight {
            eulerRotation.x: 22
            eulerRotation.y: -138
            brightness: 0.92
            color: "#b7f0da"
        }

        // Orbit Camera Rig with adaptive Horizontal/Vertical FOV so tall narrow fullscreen panels never crop grips
        Node {
            id: cameraRig
            position: Qt.vector3d(sceneRoot.focusOffsetX, sceneRoot.focusOffsetY, 0.0)
            eulerRotation: Qt.vector3d(sceneRoot.orbitPitch, sceneRoot.orbitYaw, 0.0)

            PerspectiveCamera {
                id: mainCamera
                readonly property real _aspect: view3d.height > 0 ? (view3d.width / view3d.height) : 1.35
                position: Qt.vector3d(0.0, 0.0, sceneRoot.orbitDist)
                fieldOfViewOrientation: _aspect < 1.38 ? PerspectiveCamera.Horizontal : PerspectiveCamera.Vertical
                fieldOfView: _aspect < 1.38 ? 44.0 : 34.0
                clipNear: 0.05
                clipFar: 20.0
            }
        }

        Node {
            id: modelContainer
        }

        // Real 3D Gunsmith Workshop Bench, ESD Calibration Mat & Atmospheric Rear Instruments
        Node {
            id: workshopContainer
            visible: sceneRoot.orbitPitch <= 10.0
        }

        Model {
            id: esdMatOverlay
            source: "#Rectangle"
            visible: sceneRoot.orbitPitch <= 10.0
            position: Qt.vector3d(0.0, -0.677, 0.0)
            eulerRotation: Qt.vector3d(-90.0, 0.0, 0.0)
            scale: Qt.vector3d(4.52 / 100.0, 2.74 / 100.0, 1.0)
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                cullMode: PrincipledMaterial.BackFaceCulling
                alphaMode: PrincipledMaterial.Blend
                baseColorMap: Texture {
                    sourceItem: Canvas {
                        id: esdMatCanvas
                        width: 1024; height: 620
                        Component.onCompleted: requestPaint()
                        onPaint: {
                            var ctx = getContext("2d")
                            ctx.clearRect(0, 0, width, height)
                            var ac = Qt.color(sceneRoot.accentHex)
                            var acRgb = Math.round(ac.r * 255) + "," + Math.round(ac.g * 255) + "," + Math.round(ac.b * 255)

                            // Subtle ESD cutting-mat calibration grid
                            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.mutedHex, 0.085)
                            ctx.lineWidth = 1.0
                            var step = 32
                            for (var gx = 32; gx < width - 16; gx += step) {
                                ctx.beginPath(); ctx.moveTo(gx, 24); ctx.lineTo(gx, height - 24); ctx.stroke()
                            }
                            for (var gy = 24; gy < height - 12; gy += step) {
                                ctx.beginPath(); ctx.moveTo(32, gy); ctx.lineTo(width - 32, gy); ctx.stroke()
                            }

                            // Major perimeter border & ruler ticks
                            ctx.strokeStyle = "rgba(" + acRgb + ", 0.24)"
                            ctx.lineWidth = 2.0
                            ctx.strokeRect(24, 18, width - 48, height - 36)

                            // Concentric calibration rings & crosshair directly under controller
                            var cx = width * 0.5
                            var cy = height * 0.5
                            ctx.strokeStyle = "rgba(" + acRgb + ", 0.18)"
                            ctx.lineWidth = 1.5
                            ctx.beginPath(); ctx.arc(cx, cy, 145, 0, Math.PI * 2); ctx.stroke()
                            ctx.beginPath(); ctx.arc(cx, cy, 225, 0, Math.PI * 2); ctx.stroke()

                            // Diffused radial contact shadow directly beneath the controller
                            var sh = ctx.createRadialGradient(cx, cy, 30, cx, cy, 220)
                            sh.addColorStop(0.0, "rgba(2, 4, 8, 0.72)")
                            sh.addColorStop(0.55, "rgba(2, 4, 8, 0.34)")
                            sh.addColorStop(1.0, "rgba(2, 4, 8, 0.0)")
                            ctx.fillStyle = sh
                            ctx.beginPath()
                            ctx.ellipse(cx - 220, cy - 120, 440, 240)
                            ctx.fill()
                        }
                    }
                }
            }
        }

        // Real 3D Hologram Planes inside View3D -> true perspective tilt + depth occlusion behind controller
        Model {
            id: holoPlaneL
            source: "#Rectangle"
            visible: sceneRoot.gunsmithMode && sceneRoot._activeModel !== null
            readonly property real _sz: sceneRoot.edgeTestActive
                ? (sceneRoot.controllerFamily === "joycon" ? 0.34 : 0.42)
                : (sceneRoot.selectedSlot === "stick_l"
                    ? (sceneRoot.controllerFamily === "joycon" ? 0.27 : 0.32)
                    : (sceneRoot.controllerFamily === "joycon" ? 0.24 : 0.29))
            scale: Qt.vector3d(_sz / 100.0, _sz / 100.0, 1.0)
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                cullMode: PrincipledMaterial.BackFaceCulling
                alphaMode: PrincipledMaterial.Blend
                baseColorMap: Texture {
                    sourceItem: Canvas {
                        id: holoCanvasL
                        width: 256; height: 256
                        Component.onCompleted: requestPaint()
                        onPaint: sceneRoot._paintStickHoloCanvas(
                            getContext("2d"), width, height,
                            sceneRoot.rawLx, sceneRoot.rawLy,
                            sceneRoot.lx, sceneRoot.ly,
                            sceneRoot.centerLx, sceneRoot.centerLy,
                            sceneRoot.dzL, sceneRoot.outerCompL, sceneRoot.dzMode,
                            sceneRoot.selectedSlot === "stick_l",
                            sceneRoot.edgeTestActive, sceneRoot.edgeSectorsL
                        )
                    }
                }
            }
        }

        Model {
            id: holoPlaneR
            source: "#Rectangle"
            visible: sceneRoot.gunsmithMode && sceneRoot._activeModel !== null
            readonly property real _sz: sceneRoot.edgeTestActive
                ? (sceneRoot.controllerFamily === "joycon" ? 0.34 : 0.42)
                : (sceneRoot.selectedSlot === "stick_r"
                    ? (sceneRoot.controllerFamily === "joycon" ? 0.27 : 0.32)
                    : (sceneRoot.controllerFamily === "joycon" ? 0.24 : 0.29))
            scale: Qt.vector3d(_sz / 100.0, _sz / 100.0, 1.0)
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                cullMode: PrincipledMaterial.BackFaceCulling
                alphaMode: PrincipledMaterial.Blend
                baseColorMap: Texture {
                    sourceItem: Canvas {
                        id: holoCanvasR
                        width: 256; height: 256
                        Component.onCompleted: requestPaint()
                        onPaint: sceneRoot._paintStickHoloCanvas(
                            getContext("2d"), width, height,
                            sceneRoot.rawRx, sceneRoot.rawRy,
                            sceneRoot.rx, sceneRoot.ry,
                            sceneRoot.centerRx, sceneRoot.centerRy,
                            sceneRoot.dzR, sceneRoot.outerCompR, sceneRoot.dzMode,
                            sceneRoot.selectedSlot === "stick_r",
                            sceneRoot.edgeTestActive, sceneRoot.edgeSectorsR
                        )
                    }
                }
            }
        }

        Model {
            id: holoPlaneLT
            source: "#Rectangle"
            visible: sceneRoot.gunsmithMode && sceneRoot._activeModel !== null
            eulerRotation: Qt.vector3d(-55.0, 0.0, 0.0)
            readonly property real _sz: sceneRoot.selectedSlot === "trigger_l" ? 0.32 : 0.18
            scale: Qt.vector3d(_sz / 100.0, _sz / 100.0, 1.0)
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                cullMode: PrincipledMaterial.NoCulling
                alphaMode: PrincipledMaterial.Blend
                baseColorMap: Texture {
                    sourceItem: Canvas {
                        id: holoCanvasLT
                        width: 192; height: 192
                        Component.onCompleted: requestPaint()
                        onPaint: sceneRoot._paintTriggerHoloCanvas(
                            getContext("2d"), width, height,
                            sceneRoot.lt, sceneRoot.outLt, sceneRoot.ltDz, sceneRoot.ltMax,
                            sceneRoot.selectedSlot === "trigger_l"
                        )
                    }
                }
            }
        }

        Model {
            id: holoPlaneRT
            source: "#Rectangle"
            visible: sceneRoot.gunsmithMode && sceneRoot._activeModel !== null
            eulerRotation: Qt.vector3d(-55.0, 0.0, 0.0)
            readonly property real _sz: sceneRoot.selectedSlot === "trigger_r" ? 0.32 : 0.18
            scale: Qt.vector3d(_sz / 100.0, _sz / 100.0, 1.0)
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                cullMode: PrincipledMaterial.NoCulling
                alphaMode: PrincipledMaterial.Blend
                baseColorMap: Texture {
                    sourceItem: Canvas {
                        id: holoCanvasRT
                        width: 192; height: 192
                        Component.onCompleted: requestPaint()
                        onPaint: sceneRoot._paintTriggerHoloCanvas(
                            getContext("2d"), width, height,
                            sceneRoot.rt, sceneRoot.outRt, sceneRoot.rtDz, sceneRoot.rtMax,
                            sceneRoot.selectedSlot === "trigger_r"
                        )
                    }
                }
            }
        }

        // 3D AA-Battery Telemetry Hologram (always visible when battery/charging telemetry is present)
        Model {
            id: holoPlaneBattery
            source: "#Rectangle"
            visible: sceneRoot.connected && (sceneRoot.batteryLevel >= 0 || sceneRoot.batteryCharging) && sceneRoot._activeModel !== null
            position: sceneRoot.controllerFamily === "joycon"
                ? Qt.vector3d(0.0, -0.04, 0.02)
                : Qt.vector3d(0.0, -0.35, 0.06)
            rotation: cameraRig.sceneRotation
            readonly property real _sz: sceneRoot.controllerFamily === "joycon" ? 0.27 : 0.37
            scale: Qt.vector3d(_sz / 100.0, (_sz * 0.60) / 100.0, 1.0)
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                cullMode: PrincipledMaterial.BackFaceCulling
                alphaMode: PrincipledMaterial.Blend
                baseColorMap: Texture {
                    sourceItem: Canvas {
                        id: holoCanvasBattery
                        width: 240; height: 144
                        Component.onCompleted: requestPaint()
                        onPaint: sceneRoot._paintBatteryHoloCanvas(
                            getContext("2d"), width, height,
                            sceneRoot.batteryLevel, sceneRoot.batteryCharging
                        )
                    }
                }
            }
        }
    }

    // Gunsmith Tactical Backdrop Grid + Depth-Aware 3D-Projected Leader Lines & Reticles
    Canvas {
        id: leaderCanvas
        anchors.fill: parent
        visible: sceneRoot.gunsmithMode

        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            if (!sceneRoot.gunsmithMode || width < 40 || height < 40) return

            // Subtle architectural engineering radar ring behind controller
            var cx = width * 0.50
            var cy = height * 0.48
            var rad = Math.min(width, height) * 0.31
            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.accentHex, 0.12)
            ctx.lineWidth = 1.0
            ctx.beginPath()
            ctx.arc(cx, cy, rad, 0, Math.PI * 2)
            ctx.stroke()
            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.textHex, 0.05)
            ctx.beginPath()
            ctx.arc(cx, cy, rad * 1.24, 0, Math.PI * 2)
            ctx.stroke()

            if (!sceneRoot._activeModel || !view3d.camera) return

            sceneRoot._recomputeDynamicSlotTargets(width, height)

            var slots = ["trigger_l", "core_lat", "trigger_r", "stick_l", "stick_r", "colors"]
            for (var i = 0; i < slots.length; i++) {
                var sid = slots[i]
                if (!sceneRoot._isPinFacingCamera(sid)) continue

                var worldPt = sceneRoot._anchor3DScenePos(sid)
                var pt2d = view3d.mapFrom3DScene(worldPt)
                if (isNaN(pt2d.x) || isNaN(pt2d.y) || pt2d.z < 0) continue

                var liveT = sceneRoot._liveSlotTargets[sid]
                var tx = liveT ? liveT.x : (sceneRoot._slotCardNormalized[sid].rx * width)
                var ty = liveT ? liveT.y : (sceneRoot._slotCardNormalized[sid].ry * height)
                var isSel = (sceneRoot.selectedSlot === sid)

                var ex = pt2d.x + (tx - pt2d.x) * 0.55
                var ey = ty

                ctx.strokeStyle = isSel ? sceneRoot._rgba(sceneRoot.accentBrightHex, 0.94) : sceneRoot._rgba(sceneRoot.mutedHex, 0.55)
                ctx.lineWidth = isSel ? 1.9 : 1.15
                ctx.beginPath()
                ctx.moveTo(pt2d.x, pt2d.y)
                ctx.lineTo(ex, ey)
                ctx.lineTo(tx, ty)
                ctx.stroke()

                // Crisp anchor reticle pin on 3D mesh (3D hologram planes render inside View3D)
                ctx.strokeStyle = isSel ? sceneRoot._rgba(sceneRoot.accentBrightHex, 0.65) : sceneRoot._rgba(sceneRoot.textHex, 0.30)
                ctx.lineWidth = 1.0
                ctx.fillStyle = isSel ? sceneRoot._rgba(sceneRoot.accentHex, 0.28) : sceneRoot._rgba(sceneRoot.textHex, 0.12)
                ctx.beginPath()
                ctx.arc(pt2d.x, pt2d.y, isSel ? 8.5 : 5.5, 0, Math.PI * 2)
                ctx.fill()
                ctx.stroke()

                ctx.fillStyle = isSel ? sceneRoot.accentBrightHex : sceneRoot.textHex
                ctx.beginPath()
                ctx.arc(pt2d.x, pt2d.y, isSel ? 3.8 : 2.6, 0, Math.PI * 2)
                ctx.fill()
            }
        }
    }

    // Repaint leader lines continuously while camera animates smoothly
    Timer {
        interval: 33
        running: sceneRoot.gunsmithMode && sceneRoot.visible
        repeat: true
        onTriggered: leaderCanvas.requestPaint()
    }

    // Orbit Drag + Zoom + Double-click Reset
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        property real prevX: 0
        property real prevY: 0
        onPressed: function(mouse) {
            prevX = mouse.x
            prevY = mouse.y
        }
        onPositionChanged: function(mouse) {
            if (pressed) {
                var dx = mouse.x - prevX
                var dy = mouse.y - prevY
                prevX = mouse.x
                prevY = mouse.y
                sceneRoot.orbitYaw -= dx * 0.48
                sceneRoot.orbitPitch = Math.max(-85, Math.min(85, sceneRoot.orbitPitch - dy * 0.45))
                if (sceneRoot.gunsmithMode) leaderCanvas.requestPaint()
            }
        }
        onDoubleClicked: sceneRoot.focusSlot("")
        onWheel: function(wheel) {
            var step = wheel.angleDelta.y > 0 ? -0.16 : 0.16
            sceneRoot.orbitDist = Math.max(1.35, Math.min(3.8, sceneRoot.orbitDist + step))
            if (sceneRoot.gunsmithMode) leaderCanvas.requestPaint()
        }
    }

    // --- b7software Kinetic Gunsmith Intro Overlay ---
    Rectangle {
        id: b7IntroOverlay
        anchors.fill: parent
        color: sceneRoot.bgHex
        opacity: sceneRoot.introOpacity
        visible: opacity > 0.01
        z: 50

        // Blueprint grid & themed tactical glow backdrop
        Canvas {
            id: b7IntroGridCanvas
            anchors.fill: parent
            property real scan: sceneRoot.introScanProgress
            onScanChanged: requestPaint()
            onPaint: {
                var ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                if (width < 20 || height < 20) return

                // Subtle 36px tactical grid
                ctx.strokeStyle = sceneRoot._rgba(sceneRoot.textHex, 0.04)
                ctx.lineWidth = 1
                for (var gx = 0; gx < width; gx += 36) {
                    ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, height); ctx.stroke()
                }
                for (var gy = 0; gy < height; gy += 36) {
                    ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(width, gy); ctx.stroke()
                }

                // Horizon scan beam
                var beamY = height * (0.15 + scan * 0.70)
                var grad = ctx.createLinearGradient(0, beamY - 28, 0, beamY + 2)
                grad.addColorStop(0.0, sceneRoot._rgba(sceneRoot.accentHex, 0.0))
                grad.addColorStop(1.0, sceneRoot._rgba(sceneRoot.accentHex, 0.20))
                ctx.fillStyle = grad
                ctx.fillRect(0, beamY - 28, width, 30)
                ctx.strokeStyle = sceneRoot._rgba(sceneRoot.accentBrightHex, 0.78)
                ctx.lineWidth = 1.5
                ctx.beginPath(); ctx.moveTo(0, beamY); ctx.lineTo(width, beamY); ctx.stroke()
            }
        }

        Column {
            anchors.centerIn: parent
            spacing: 14
            scale: sceneRoot.introLogoScale

            // Official b7. geometric badge (rendered crisply from B7_MARK_SVG proportions)
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 96
                height: 96
                radius: 18
                color: sceneRoot.panelHex
                border.color: sceneRoot.borderHex
                border.width: 2

                Canvas {
                    id: b7LogoCanvas
                    anchors.centerIn: parent
                    width: 66
                    height: 66
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.clearRect(0, 0, width, height)
                        ctx.save()
                        ctx.scale(width / 800.0, height / 800.0)
                        // Geometric 'b'
                        ctx.fillStyle = sceneRoot.textHex
                        ctx.beginPath()
                        ctx.fillRect(28, 175, 114, 440)
                        ctx.arc(215, 445, 145, 0, Math.PI * 2)
                        ctx.fill()
                        // Inner cutout of 'b'
                        ctx.fillStyle = sceneRoot.panelHex
                        ctx.beginPath()
                        ctx.ellipse(152, 365, 92, 160)
                        ctx.fill()
                        // Geometric '7'
                        ctx.fillStyle = sceneRoot.textHex
                        ctx.beginPath()
                        ctx.moveTo(352, 180)
                        ctx.lineTo(668, 180)
                        ctx.lineTo(668, 272)
                        ctx.lineTo(548, 615)
                        ctx.lineTo(426, 615)
                        ctx.lineTo(546, 278)
                        ctx.lineTo(352, 278)
                        ctx.closePath()
                        ctx.fill()
                        // Signature b7software Accent Square Dot
                        ctx.fillStyle = sceneRoot.accentHex
                        ctx.fillRect(672, 492, 122, 122)
                        ctx.restore()
                    }
                }
            }

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "b7software"
                color: sceneRoot.textHex
                font.family: "JetBrains Mono"
                font.pixelSize: 22
                font.bold: true
                font.letterSpacing: 3.5
            }

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "ANTI-DRIFT STUDIO  ·  MODO CALIBRACIÓN 3D"
                color: sceneRoot.accentBrightHex
                font.family: "JetBrains Mono"
                font.pixelSize: 11
                font.bold: true
                font.letterSpacing: 2.2
            }

            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 220
                height: 3
                radius: 2
                color: sceneRoot.borderHex
                Rectangle {
                    height: parent.height
                    radius: 2
                    width: parent.width * sceneRoot.introScanProgress
                    color: sceneRoot.accentHex
                }
            }
        }
    }

    SequentialAnimation {
        id: introAnim
        ScriptAction {
            script: {
                sceneRoot.introOpacity = 1.0
                sceneRoot.introLogoScale = 0.78
                sceneRoot.introScanProgress = 0.0
            }
        }
        ParallelAnimation {
            NumberAnimation { target: sceneRoot; property: "introLogoScale"; to: 1.0; duration: 480; easing.type: Easing.OutBack }
            NumberAnimation { target: sceneRoot; property: "introScanProgress"; to: 1.0; duration: 720; easing.type: Easing.InOutQuad }
        }
        PauseAnimation { duration: 160 }
        ParallelAnimation {
            NumberAnimation { target: sceneRoot; property: "introOpacity"; to: 0.0; duration: 360; easing.type: Easing.OutCubic }
            NumberAnimation { target: sceneRoot; property: "introLogoScale"; to: 1.08; duration: 360; easing.type: Easing.OutCubic }
            ScriptAction { script: sceneRoot.setCameraPreset("front") }
        }
    }
}
