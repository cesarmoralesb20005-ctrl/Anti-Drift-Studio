import QtQuick
import QtQuick3D

Item {
    id: sceneRoot

    // Active mouse 3D QML relative path inside antidrift/qml/mouse/
    property string mouseModelQml: "x8se3d/X8_se.qml"
    property string modelDisplayName: "Attack Shark X8 SE"
    property bool gunsmithMode: true
    property string selectedSlot: ""

    // --- Live Mouse State Properties (driven from Python) ---
    property bool connected: false
    property bool compatibleVerified: false
    property int activeDpiStage: 2
    property int activeDpiValue: 1600
    property int pollingRateHz: 1000
    property int debounceMs: 8
    property int lightMode: 1
    property int batteryLevel: -1
    property string dpiLedHex: "#00FF66"
    property string lightColorHex: "#00AA7F"

    // Interactive animation states
    property real wheelAngleDeg: 0.0
    property bool pulseClickL: false
    property bool pulseClickR: false
    property bool pulseSideFwd: false
    property bool pulseSideBack: false

    // Theme palette (neutral dark/light studio surfaces + active accent — zero generic blue wash)
    property string bgHex: "#0B0C0E"
    property string accentHex: "#10B981"
    property string accentBrightHex: "#34D399"
    property string okHex: "#10B981"
    property string warnHex: "#F59E0B"
    property string errHex: "#F43F5E"
    property string textHex: "#F5F5F7"
    property string mutedHex: "#9CA3AF"
    property string panelHex: "#141619"
    property string borderHex: "#27272A"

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
    }

    onBgHexChanged: _repaintThemeCanvases()
    onAccentHexChanged: { _syncWorkshopAccent(); _repaintThemeCanvases() }
    onAccentBrightHexChanged: _repaintThemeCanvases()
    onTextHexChanged: _repaintThemeCanvases()
    onMutedHexChanged: _repaintThemeCanvases()
    onPanelHexChanged: _repaintThemeCanvases()
    onBorderHexChanged: _repaintThemeCanvases()
    onDpiLedHexChanged: _syncDynamicLed()
    onLightColorHexChanged: _syncDynamicLed()
    onLightModeChanged: _syncDynamicLed()
    onConnectedChanged: _syncDynamicLed()
    onActiveDpiValueChanged: if (typeof esdMatCanvas !== "undefined") esdMatCanvas.requestPaint()
    onPollingRateHzChanged: if (typeof esdMatCanvas !== "undefined") esdMatCanvas.requestPaint()

    // Orbit Camera State (defaults to clean 3/4 hero angle displaying entire sculpted silhouette)
    property real orbitYaw: -42.0
    property real orbitPitch: -26.0
    property real orbitDist: 3.55
    property real focusOffsetX: 0.0
    property real focusOffsetY: 0.02

    Behavior on orbitYaw { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    Behavior on orbitPitch { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    Behavior on orbitDist { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    Behavior on focusOffsetX { NumberAnimation { duration: 380; easing.type: Easing.OutCubic } }
    Behavior on focusOffsetY { NumberAnimation { duration: 380; easing.type: Easing.OutCubic } }
    Behavior on wheelAngleDeg { NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }

    onOrbitYawChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onOrbitPitchChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onOrbitDistChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onFocusOffsetXChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onFocusOffsetYChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onWidthChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onHeightChanged: if (gunsmithMode) leaderCanvas.requestPaint()
    onWheelAngleDegChanged: _syncTransforms()
    onPulseClickLChanged: _syncTransforms()
    onPulseClickRChanged: _syncTransforms()
    onPulseSideFwdChanged: _syncTransforms()
    onPulseSideBackChanged: _syncTransforms()
    onMouseModelQmlChanged: _loadMouseModel()

    signal slotTargetsUpdated(string targetsJson)
    property real hudSafeMinX: 0.14
    property real hudSafeMaxX: 0.86
    property real hudSafeTopY: 0.18
    property real hudSafeBotY: 0.82
    property real hudPinWidth: 168.0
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
        if (sid === "dpi")       return Qt.vector3d(-0.08, 0.56, 0.28)
        if (sid === "buttons")   return Qt.vector3d(-0.76, 0.16, 0.06)
        if (sid === "polling")   return Qt.vector3d(0.68, 0.34, 0.22)
        if (sid === "sensor")    return Qt.vector3d(-0.72, -0.28, -0.10)
        if (sid === "power_led") return Qt.vector3d(0.68, 0.28, -0.34)
        if (sid === "colors")    return Qt.vector3d(0.74, -0.16, 0.14)
        return Qt.vector3d(0.0, 0.45, 0.0)
    }

    readonly property var _slotCardNormalized: ({
        "dpi":       { "rx": 0.48, "ry": 0.20 },
        "polling":   { "rx": 0.78, "ry": 0.22 },
        "buttons":   { "rx": 0.20, "ry": 0.42 },
        "sensor":    { "rx": 0.22, "ry": 0.76 },
        "power_led": { "rx": 0.78, "ry": 0.74 },
        "colors":    { "rx": 0.52, "ry": 0.80 }
    })

    function _anchor3DScenePos(slotId) {
        if (slotId === "dpi" && _nodes["Pivot_Wheel"]) {
            return _nodes["Pivot_Wheel"].mapPositionToScene(Qt.vector3d(0.0, 0.09, 0.0))
        }
        if (slotId === "buttons" && _nodes["Pivot_SideFwd"]) {
            return _nodes["Pivot_SideFwd"].mapPositionToScene(Qt.vector3d(-0.02, 0.01, -0.04))
        }
        if (slotId === "polling" && _nodes["Pivot_ClickR"]) {
            return _nodes["Pivot_ClickR"].mapPositionToScene(Qt.vector3d(-0.02, -0.04, 0.22))
        }
        if (slotId === "sensor" && _nodes["Pivot_Sensor"]) {
            return _nodes["Pivot_Sensor"].mapPositionToScene(Qt.vector3d(0.0, 0.0, 0.0))
        }
        if (slotId === "power_led" && _nodes["Pivot_TailBadge"]) {
            return _nodes["Pivot_TailBadge"].mapPositionToScene(Qt.vector3d(0.0, 0.03, -0.02))
        }
        if (slotId === "colors" && _nodes["Mouse_UpperShell"]) {
            return _nodes["Mouse_UpperShell"].mapPositionToScene(Qt.vector3d(0.06, 0.36, -0.14))
        }
        return Qt.vector3d(0.0, -0.35, 0.0)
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

        var center2d = view3d.mapFrom3DScene(Qt.vector3d(0.0, -0.35, 0.0))
        var cx0 = (center2d && !isNaN(center2d.x)) ? center2d.x : w * 0.5
        var cy0 = (center2d && !isNaN(center2d.y)) ? center2d.y : h * 0.5
        var hullPts = [
            Qt.vector3d(-0.56, -0.35, 0.78),
            Qt.vector3d(0.56, -0.35, 0.78),
            Qt.vector3d(-0.56, -0.35, -0.78),
            Qt.vector3d(0.56, -0.35, -0.78),
            Qt.vector3d(0.0, 0.16, 0.0)
        ]
        var hullRx = 185.0
        var hullRy = 135.0
        for (var hi = 0; hi < hullPts.length; hi++) {
            var hp = view3d.mapFrom3DScene(hullPts[hi])
            if (hp && !isNaN(hp.x)) {
                hullRx = Math.max(hullRx, Math.abs(hp.x - cx0))
                hullRy = Math.max(hullRy, Math.abs(hp.y - cy0))
            }
        }
        var clearRx = hullRx + halfPinW * 1.15
        var clearRy = hullRy + halfPinH * 1.25

        var slots = ["dpi", "buttons", "polling", "sensor", "power_led", "colors"]
        var nodes = []
        for (var i = 0; i < slots.length; i++) {
            var sid = slots[i]
            var worldPt = _anchor3DScenePos(sid)
            var off = _calloutOffset3D(sid)
            var pOut = view3d.mapFrom3DScene(Qt.vector3d(worldPt.x + off.x, worldPt.y + off.y, worldPt.z + off.z))
            var tx = (pOut && !isNaN(pOut.x)) ? pOut.x : (_slotCardNormalized[sid].rx * w)
            var ty = (pOut && !isNaN(pOut.y)) ? pOut.y : (_slotCardNormalized[sid].ry * h)

            var dx = tx - cx0
            var dy = ty - cy0
            var norm = Math.sqrt((dx * dx) / (clearRx * clearRx) + (dy * dy) / (clearRy * clearRy))
            if (norm > 0.001 && norm < 1.0) {
                tx = cx0 + (dx / norm) * 1.03
                ty = cy0 + (dy / norm) * 1.03
            }
            tx = Math.max(minC, Math.min(maxC, tx))
            ty = Math.max(minY, Math.min(maxY, ty))
            nodes.push({ "sid": sid, "x": tx, "y": ty })
        }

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

    // Intro splash animation state
    property real introOpacity: 0.0
    property real introLogoScale: 0.76
    property real introScanProgress: 0.0

    function playB7Intro() {
        introAnim.stop()
        orbitYaw = -72.0
        orbitPitch = -36.0
        orbitDist = 3.15
        introAnim.start()
    }

    function setCameraPreset(preset) {
        focusOffsetX = 0.0
        focusOffsetY = 0.02
        if (preset === "top") {
            orbitYaw = 0.0
            orbitPitch = -74.0
            orbitDist = 3.40
        } else if (preset === "side") {
            orbitYaw = -88.0
            orbitPitch = -14.0
            orbitDist = 3.36
        } else if (preset === "bottom") {
            orbitYaw = 165.0
            orbitPitch = 68.0
            orbitDist = 3.32
        } else if (preset === "front") {
            orbitYaw = 0.0
            orbitPitch = -16.0
            orbitDist = 3.24
        } else {
            // "iso" 3/4 hero default
            orbitYaw = -42.0
            orbitPitch = -26.0
            orbitDist = 3.55
        }
    }

    function focusSlot(slotId) {
        selectedSlot = slotId || ""
        if (!slotId || slotId === "") {
            setCameraPreset("iso")
            return
        }
        if (slotId === "dpi") {
            orbitYaw = -22.0
            orbitPitch = -48.0
            orbitDist = 3.16
            focusOffsetX = 0.24
            focusOffsetY = 0.03
            wheelAngleDeg = (wheelAngleDeg + 120.0) % 3600.0
        } else if (slotId === "buttons") {
            orbitYaw = -78.0
            orbitPitch = -18.0
            orbitDist = 3.20
            focusOffsetX = 0.24
            focusOffsetY = 0.02
        } else if (slotId === "polling") {
            orbitYaw = 34.0
            orbitPitch = -32.0
            orbitDist = 3.18
            focusOffsetX = 0.24
            focusOffsetY = 0.03
        } else if (slotId === "sensor") {
            orbitYaw = 158.0
            orbitPitch = 68.0
            orbitDist = 3.24
            focusOffsetX = 0.22
            focusOffsetY = 0.02
        } else if (slotId === "power_led") {
            orbitYaw = 142.0
            orbitPitch = -24.0
            orbitDist = 3.28
            focusOffsetX = 0.24
            focusOffsetY = 0.02
        } else if (slotId === "colors") {
            orbitYaw = -42.0
            orbitPitch = -26.0
            orbitDist = 3.38
            focusOffsetX = 0.24
            focusOffsetY = 0.02
        }
    }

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
            console.warn("Mouse 3D workshop load error:", comp.errorString())
        } else {
            comp.statusChanged.connect(function() {
                if (comp.status === Component.Ready && !_workshopModel) {
                    _workshopModel = comp.createObject(workshopContainer)
                    _syncWorkshopAccent()
                }
            })
        }
    }

    function _loadMouseModel() {
        if (typeof modelContainer === "undefined" || !modelContainer) return
        if (_activeModel) {
            var oldModel = _activeModel
            _activeModel = null
            oldModel.visible = false
            oldModel.parent = null
            oldModel.destroy()
        }
        var rel = "mouse/" + (mouseModelQml || "x8se3d/X8_se.qml")
        var comp = Qt.createComponent(rel)
        if (comp.status === Component.Ready) {
            _activeModel = comp.createObject(modelContainer)
            _indexScene(_activeModel)
            _syncTransforms()
            if (_currentPalette) applyPalette(_currentPalette)
            _syncDynamicLed()
            if (gunsmithMode) leaderCanvas.requestPaint()
        } else if (comp.status === Component.Error) {
            console.warn("Mouse 3D model load error:", comp.errorString())
        } else {
            comp.statusChanged.connect(function() {
                if (comp.status === Component.Ready && !_activeModel) {
                    _activeModel = comp.createObject(modelContainer)
                    _indexScene(_activeModel)
                    _syncTransforms()
                    if (_currentPalette) applyPalette(_currentPalette)
                    _syncDynamicLed()
                    if (gunsmithMode) leaderCanvas.requestPaint()
                }
            })
        }
    }

    readonly property var _zoneToMatNames: ({
        "shell_top": ["Mat_MouseShell"],
        "triggers": ["Mat_MouseTriggers"],
        "base_shell": ["Mat_MouseBase"],
        "side_btns": ["Mat_MouseSideBtns"],
        "wheel_core": ["Mat_MouseWheelCore"],
        "wheel_rubber": ["Mat_MouseWheelRubber"],
        "skates": ["Mat_MouseSkates"],
        "accents": ["Mat_MouseAccents"],
        "led_glow": ["Mat_MouseLed"]
    })

    function _indexScene(rootItem) {
        _nodes = {}
        _mats = {}
        if (!rootItem) return
        function walk(obj) {
            if (!obj) return
            if (obj.objectName && obj.objectName.length > 0) _nodes[obj.objectName] = obj
            if (obj.materials !== undefined && obj.materials.length !== undefined) {
                for (var mi = 0; mi < obj.materials.length; mi++) {
                    var m = obj.materials[mi]
                    if (m && m.objectName) {
                        _mats[m.objectName] = m
                        if (m.specularAmount !== undefined) m.specularAmount = (m.objectName === "Mat_MouseSideBtns") ? 0.36 : Math.max(m.specularAmount, 0.50)
                        if (m.objectName === "Mat_MouseSideBtns" && m.roughness !== undefined) m.roughness = Math.max(m.roughness, 0.42)
                    }
                }
            }
            if (obj.children !== undefined && obj.children.length !== undefined) {
                for (var i = 0; i < obj.children.length; i++) walk(obj.children[i])
            }
            if (obj.resources !== undefined && obj.resources.length !== undefined) {
                for (var r = 0; r < obj.resources.length; r++) {
                    var res = obj.resources[r]
                    if (res && res.objectName) {
                        _mats[res.objectName] = res
                        if (res.specularAmount !== undefined) res.specularAmount = (res.objectName === "Mat_MouseSideBtns") ? 0.36 : Math.max(res.specularAmount, 0.50)
                        if (res.objectName === "Mat_MouseSideBtns" && res.roughness !== undefined) res.roughness = Math.max(res.roughness, 0.42)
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
                if (mat) mat.baseColor = c
            }
        }
        _syncDynamicLed()
    }

    function applyPaletteJson(jsonStr) {
        try {
            applyPalette(JSON.parse(jsonStr))
        } catch (e) {
            console.warn("Invalid Mouse 3D palette JSON:", e)
        }
    }

    function _syncDynamicLed() {
        var mLed = _mats["Mat_MouseLed"]
        if (!mLed) return
        // Show active DPI color on wheel/indicator or configured LED color if custom palette overrides
        var colHex = dpiLedHex || lightColorHex || accentHex
        var c = Qt.color(colHex)
        var gain = (lightMode === 0) ? (connected ? 0.55 : 0.35) : (connected ? 1.85 : 1.05)
        mLed.baseColor = c
        mLed.emissiveFactor = Qt.vector3d(c.r * gain, c.g * gain, c.b * gain)
    }

    function _syncTransforms() {
        var w = _nodes["Pivot_Wheel"]
        if (w) {
            w.eulerRotation = Qt.vector3d(wheelAngleDeg, 0.0, 0.0)
        }
        var cl = _nodes["Pivot_ClickL"]
        if (cl) {
            cl.eulerRotation = Qt.vector3d(pulseClickL ? -3.5 : 0.0, 0.0, 0.0)
        }
        var cr = _nodes["Pivot_ClickR"]
        if (cr) {
            cr.eulerRotation = Qt.vector3d(pulseClickR ? -3.5 : 0.0, 0.0, 0.0)
        }
        var sf = _nodes["Pivot_SideFwd"]
        if (sf) {
            sf.position = Qt.vector3d(pulseSideFwd ? -0.354 : -0.368, 0.232, 0.0)
        }
        var sb = _nodes["Pivot_SideBack"]
        if (sb) {
            sb.position = Qt.vector3d(pulseSideBack ? -0.378 : -0.392, 0.236, -0.21)
        }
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
                        m.emissiveFactor = Qt.vector3d(c.r * 1.05, c.g * 1.05, c.b * 1.05)
                    } else if (m && m.objectName === "Mat_ShelfLight") {
                        // Neutral studio white ceiling LEDs instead of generic blue wash
                        m.baseColor = Qt.color("#F3F4F6")
                        m.emissiveFactor = Qt.vector3d(0.75, 0.76, 0.78)
                    } else if (m && m.objectName === "Mat_ScopeScreen") {
                        m.baseColor = c
                        m.emissiveFactor = Qt.vector3d(c.r * 0.55, c.g * 0.55, c.b * 0.55)
                    }
                }
            }
            if (obj.children !== undefined && obj.children.length !== undefined) {
                for (var i = 0; i < obj.children.length; i++) walkMat(obj.children[i])
            }
        }
        walkMat(_workshopModel)
    }

    // Neutral Carbon Studio Backdrop (strictly matches app theme with zero generic blue tint)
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

            var vGrad = ctx.createLinearGradient(0, 0, 0, height)
            vGrad.addColorStop(0.0, "rgb(" + Math.min(255, rBg + 14) + "," + Math.min(255, gBg + 14) + "," + Math.min(255, bBg + 16) + ")")
            vGrad.addColorStop(0.55, "rgb(" + Math.min(255, rBg + 6) + "," + Math.min(255, gBg + 6) + "," + Math.min(255, bBg + 7) + ")")
            vGrad.addColorStop(1.0, "rgb(" + rBg + "," + gBg + "," + bBg + ")")
            ctx.fillStyle = vGrad
            ctx.fillRect(0, 0, width, height)

            var cx = width * 0.50
            var cy = height * 0.44
            var maxR = Math.max(width, height) * 0.60
            var rGrad = ctx.createRadialGradient(cx, cy, maxR * 0.04, cx, cy, maxR)
            rGrad.addColorStop(0.0, "rgba(" + Math.min(255, Math.round(rBg + 22 + rAc * 0.07)) + "," + Math.min(255, Math.round(gBg + 22 + gAc * 0.07)) + "," + Math.min(255, Math.round(bBg + 24 + bAc * 0.07)) + ", 0.85)")
            rGrad.addColorStop(0.5, "rgba(" + Math.min(255, rBg + 10) + "," + Math.min(255, gBg + 10) + "," + Math.min(255, bBg + 11) + ", 0.40)")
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
            lightProbe: Texture { source: "studio_softbox.hdr" }
            probeExposure: 1.08
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
            tonemapMode: SceneEnvironment.TonemapModeFilmic
        }

        // Neutral Studio Lighting (clean white + subtle theme-accent rim, no blue cast)
        PointLight {
            position: Qt.vector3d(-1.4, 0.70, -3.25)
            brightness: 1.25
            color: "#F3F4F6"
            constantFade: 1.0; linearFade: 0.34; quadraticFade: 0.18
        }
        PointLight {
            position: Qt.vector3d(1.4, 0.70, -3.25)
            brightness: 1.25
            color: "#F3F4F6"
            constantFade: 1.0; linearFade: 0.34; quadraticFade: 0.18
        }
        DirectionalLight {
            eulerRotation.x: -34; eulerRotation.y: -26
            brightness: 1.48; color: "#FFFFFF"; ambientColor: "#2C2E33"
        }
        DirectionalLight {
            eulerRotation.x: -8; eulerRotation.y: 16
            brightness: 0.72; color: "#F5F5F4"
        }
        DirectionalLight {
            eulerRotation.x: -30; eulerRotation.y: 146
            brightness: 1.15; color: "#F4F4F5"
        }
        DirectionalLight {
            eulerRotation.x: 24; eulerRotation.y: -140
            brightness: 0.86; color: "#E5E7EB"
        }

        Node {
            id: cameraRig
            position: Qt.vector3d(sceneRoot.focusOffsetX, -0.36 + sceneRoot.focusOffsetY, 0.0)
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
            // Skates rest flush on the ESD mat (-0.677): -0.45 + (-0.182 * 1.24) = -0.6757
            position: Qt.vector3d(0.0, -0.45, 0.0)
            scale: Qt.vector3d(1.24, 1.24, 1.24)
        }

        Node {
            id: workshopContainer
            visible: sceneRoot.orbitPitch <= 10.0
        }

        Model {
            id: esdMatOverlay
            source: "#Rectangle"
            visible: sceneRoot.orbitPitch <= 10.0
            position: Qt.vector3d(0.0, -0.676, 0.0)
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

                            ctx.strokeStyle = sceneRoot._rgba(sceneRoot.mutedHex, 0.085)
                            ctx.lineWidth = 1.0
                            for (var gx = 32; gx < width - 16; gx += 32) {
                                ctx.beginPath(); ctx.moveTo(gx, 24); ctx.lineTo(gx, height - 24); ctx.stroke()
                            }
                            for (var gy = 24; gy < height - 12; gy += 32) {
                                ctx.beginPath(); ctx.moveTo(32, gy); ctx.lineTo(width - 32, gy); ctx.stroke()
                            }

                            ctx.strokeStyle = "rgba(" + acRgb + ", 0.24)"
                            ctx.lineWidth = 2.0
                            ctx.strokeRect(24, 18, width - 48, height - 36)

                            var cx = width * 0.5
                            var cy = height * 0.5
                            ctx.strokeStyle = "rgba(" + acRgb + ", 0.20)"
                            ctx.lineWidth = 1.5
                            ctx.beginPath(); ctx.arc(cx, cy, 130, 0, Math.PI * 2); ctx.stroke()
                            ctx.beginPath(); ctx.arc(cx, cy, 205, 0, Math.PI * 2); ctx.stroke()

                            ctx.fillStyle = "rgba(" + acRgb + ", 0.52)"
                            ctx.font = "bold 18px 'JetBrains Mono', monospace"
                            ctx.textAlign = "right"
                            ctx.fillText(sceneRoot.activeDpiValue + " DPI · " + sceneRoot.pollingRateHz + " Hz", width - 44, height - 34)

                            var sh = ctx.createRadialGradient(cx, cy, 24, cx, cy, 180)
                            sh.addColorStop(0.0, "rgba(2, 2, 4, 0.72)")
                            sh.addColorStop(0.55, "rgba(2, 2, 4, 0.34)")
                            sh.addColorStop(1.0, "rgba(2, 2, 4, 0.0)")
                            ctx.fillStyle = sh
                            ctx.beginPath()
                            ctx.ellipse(cx - 140, cy - 170, 280, 340)
                            ctx.fill()
                        }
                    }
                }
            }
        }

        Component.onCompleted: {
            sceneRoot._loadWorkshopStage()
            sceneRoot._loadMouseModel()
        }
    }

    // Gunsmith 3D Callout Leader Lines
    Canvas {
        id: leaderCanvas
        anchors.fill: parent
        z: 20
        visible: sceneRoot.gunsmithMode
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            if (!sceneRoot.gunsmithMode || width < 100 || height < 100 || !sceneRoot._activeModel || !view3d.camera) return
            sceneRoot._recomputeDynamicSlotTargets(width, height)

            var slots = ["dpi", "buttons", "polling", "sensor", "power_led", "colors"]
            for (var i = 0; i < slots.length; i++) {
                var sid = slots[i]
                var worldPt = sceneRoot._anchor3DScenePos(sid)
                var pt2d = view3d.mapFrom3DScene(worldPt)
                if (!pt2d || isNaN(pt2d.x) || isNaN(pt2d.y)) continue

                var tgt = sceneRoot._liveSlotTargets[sid]
                var cardX = tgt ? tgt.x : (sceneRoot._slotCardNormalized[sid].rx * width)
                var cardY = tgt ? tgt.y : (sceneRoot._slotCardNormalized[sid].ry * height)

                var isSel = (sceneRoot.selectedSlot === sid)
                var edgeY = cardY + (pt2d.y > cardY ? 26 : -26)
                var midX = pt2d.x + (cardX - pt2d.x) * 0.42

                ctx.strokeStyle = isSel ? sceneRoot._rgba(sceneRoot.accentHex, 0.36) : sceneRoot._rgba(sceneRoot.mutedHex, 0.22)
                ctx.lineWidth = isSel ? 4.5 : 2.6
                ctx.beginPath(); ctx.moveTo(pt2d.x, pt2d.y); ctx.lineTo(midX, edgeY); ctx.lineTo(cardX, edgeY); ctx.stroke()

                ctx.strokeStyle = isSel ? sceneRoot.accentBrightHex : sceneRoot._rgba(sceneRoot.textHex, 0.46)
                ctx.lineWidth = isSel ? 1.8 : 1.15
                ctx.beginPath(); ctx.moveTo(pt2d.x, pt2d.y); ctx.lineTo(midX, edgeY); ctx.lineTo(cardX, edgeY); ctx.stroke()

                ctx.strokeStyle = isSel ? sceneRoot.accentBrightHex : sceneRoot._rgba(sceneRoot.textHex, 0.60)
                ctx.lineWidth = 1.0
                ctx.fillStyle = isSel ? sceneRoot._rgba(sceneRoot.accentHex, 0.28) : sceneRoot._rgba(sceneRoot.textHex, 0.12)
                ctx.beginPath(); ctx.arc(pt2d.x, pt2d.y, isSel ? 8.5 : 5.5, 0, Math.PI * 2); ctx.fill(); ctx.stroke()

                ctx.fillStyle = isSel ? sceneRoot.accentBrightHex : sceneRoot.textHex
                ctx.beginPath(); ctx.arc(pt2d.x, pt2d.y, isSel ? 3.8 : 2.6, 0, Math.PI * 2); ctx.fill()
            }
        }
    }

    Timer {
        interval: 33
        running: sceneRoot.gunsmithMode && sceneRoot.visible
        repeat: true
        onTriggered: leaderCanvas.requestPaint()
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        property real prevX: 0
        property real prevY: 0
        onPressed: function(mouse) { prevX = mouse.x; prevY = mouse.y }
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
            var step = wheel.angleDelta.y > 0 ? -0.18 : 0.18
            sceneRoot.orbitDist = Math.max(1.55, Math.min(4.6, sceneRoot.orbitDist + step))
            if (sceneRoot.gunsmithMode) leaderCanvas.requestPaint()
        }
    }

    Rectangle {
        id: b7IntroOverlay
        anchors.fill: parent
        color: sceneRoot.bgHex
        opacity: sceneRoot.introOpacity
        visible: opacity > 0.01
        z: 50

        Canvas {
            id: b7IntroGridCanvas
            anchors.fill: parent
            property real scan: sceneRoot.introScanProgress
            onScanChanged: requestPaint()
            onPaint: {
                var ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                if (width < 20 || height < 20) return
                ctx.strokeStyle = sceneRoot._rgba(sceneRoot.textHex, 0.04)
                ctx.lineWidth = 1
                for (var gx = 0; gx < width; gx += 36) { ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, height); ctx.stroke() }
                for (var gy = 0; gy < height; gy += 36) { ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(width, gy); ctx.stroke() }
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

            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 96; height: 96; radius: 18
                color: sceneRoot.panelHex; border.color: sceneRoot.borderHex; border.width: 2

                Canvas {
                    id: b7LogoCanvas
                    anchors.centerIn: parent
                    width: 66; height: 66
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.clearRect(0, 0, width, height)
                        ctx.save()
                        ctx.scale(width / 800.0, height / 800.0)
                        ctx.fillStyle = sceneRoot.textHex
                        ctx.beginPath(); ctx.fillRect(28, 175, 114, 440); ctx.arc(215, 445, 145, 0, Math.PI * 2); ctx.fill()
                        ctx.fillStyle = sceneRoot.panelHex
                        ctx.beginPath(); ctx.ellipse(152, 365, 92, 160); ctx.fill()
                        ctx.fillStyle = sceneRoot.textHex
                        ctx.beginPath()
                        ctx.moveTo(352, 180); ctx.lineTo(668, 180); ctx.lineTo(668, 272); ctx.lineTo(548, 615)
                        ctx.lineTo(426, 615); ctx.lineTo(546, 278); ctx.lineTo(352, 278); ctx.closePath(); ctx.fill()
                        ctx.fillStyle = sceneRoot.accentHex
                        ctx.fillRect(672, 492, 122, 122)
                        ctx.restore()
                    }
                }
            }

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "b7software"
                color: sceneRoot.textHex; font.family: "JetBrains Mono"; font.pixelSize: 22; font.bold: true; font.letterSpacing: 3.5
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "ANTI-DRIFT STUDIO  ·  MOUSE GUNSMITH 3D"
                color: sceneRoot.accentBrightHex; font.family: "JetBrains Mono"; font.pixelSize: 11; font.bold: true; font.letterSpacing: 2.2
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 220; height: 3; radius: 2; color: sceneRoot.borderHex
                Rectangle {
                    height: parent.height; radius: 2
                    width: parent.width * sceneRoot.introScanProgress
                    color: sceneRoot.accentHex
                }
            }
        }
    }

    SequentialAnimation {
        id: introAnim
        ScriptAction { script: { sceneRoot.introOpacity = 1.0; sceneRoot.introLogoScale = 0.78; sceneRoot.introScanProgress = 0.0 } }
        ParallelAnimation {
            NumberAnimation { target: sceneRoot; property: "introLogoScale"; to: 1.0; duration: 420; easing.type: Easing.OutBack }
            NumberAnimation { target: sceneRoot; property: "introScanProgress"; to: 1.0; duration: 640; easing.type: Easing.InOutQuad }
        }
        PauseAnimation { duration: 120 }
        ParallelAnimation {
            NumberAnimation { target: sceneRoot; property: "introOpacity"; to: 0.0; duration: 320; easing.type: Easing.OutCubic }
            NumberAnimation { target: sceneRoot; property: "introLogoScale"; to: 1.08; duration: 320; easing.type: Easing.OutCubic }
            ScriptAction { script: sceneRoot.setCameraPreset("iso") }
        }
    }
}
