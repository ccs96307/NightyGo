import QtQuick

Rectangle {
    id: root
    signal playRequested(int x, int y)
    signal candidateRequested(string vertex)
    property var candidates: []
    property var ownership: []
    property var markup: ({})
    property bool marking: false
    onMarkupChanged: board.requestPaint()
    onMarkingChanged: board.requestPaint()
    property var touchPoint: []
    onOwnershipChanged: board.requestPaint()
    onTouchPointChanged: {
        hoverX = touchPoint.length ? touchPoint[0] : -1
        hoverY = touchPoint.length ? touchPoint[1] : -1
        board.requestPaint()
    }
    onCandidatesChanged: board.requestPaint()
    color: root.lightTheme ? "#e9eef3" : "#0b1018"
    gradient: Gradient {
        GradientStop { position: 0.0; color: uiTheme === "Mimi Mode" ? "#fff8f0" : root.lightTheme ? "#f4f7fa" : "#111c2a" }
        GradientStop { position: 1.0; color: uiTheme === "Mimi Mode" ? "#ffebda" : root.lightTheme ? "#e6ebf1" : "#090e15" }
    }
    readonly property bool lightTheme: uiTheme === "Warm light" || uiTheme === "Mimi Mode"
    property var controller: gameController
    property int boardSize: controller ? controller.boardSize : 19
    property var previewRows: []
    property var rows: previewRows.length ? previewRows : controller ? controller.boardRows : []
    onPreviewRowsChanged: board.requestPaint()
    property int hoverX: -1
    property int hoverY: -1
    property string boardTexture: boardMaterialName
    readonly property bool celestialBoard: boardTexture === "Starfield" || boardTexture === "Night sky"
    onBoardTextureChanged: board.requestPaint()
    onStoneTextureChanged: board.requestPaint()
    property string stoneTexture: stoneMaterialName
    property string motion: motionLevel
    property var ruleMarkers: []
    onRuleMarkersChanged: board.requestPaint()
    property real skyPhase: 0
    property real materialStrength: 1.0

    Timer {
        interval: root.motion === "full" ? 33 : 100
        repeat: true
        running: root.motion !== "off" && root.celestialBoard
        onTriggered: {
            root.skyPhase += root.motion === "subtle" ? 0.018 : 0.055
            board.requestPaint()
        }
    }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height) * 0.94 + 16
        height: width
        z: 1
        radius: 18
        color: root.lightTheme ? "#d3dce5" : "#202c3b"
        border.color: root.lightTheme ? "#bdc8d3" : "#34475e"
        border.width: 1
    }
    Rectangle {
        anchors.centerIn: parent
        anchors.verticalCenterOffset: 7
        width: Math.min(parent.width, parent.height) * 0.94 + 8
        height: width
        radius: 17
        color: "#000000"
        opacity: root.lightTheme ? 0.06 : 0.22
        z: 0
    }
    Canvas {
        id: board
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height) * 0.94
        height: width
        z: 2
        renderTarget: Canvas.Image
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            const side = width
            const margin = side * 0.075
            const span = side - margin * 2
            const step = span / (root.boardSize - 1)
            const wood = ctx.createLinearGradient(0, 0, side, side)
            if (root.boardTexture === "Starfield") {
                wood.addColorStop(0, "#17153b")
                wood.addColorStop(0.5, "#101c3b")
                wood.addColorStop(1, "#080d21")
            } else if (root.boardTexture === "Night sky") {
                wood.addColorStop(0, "#263a61")
                wood.addColorStop(0.5, "#172847")
                wood.addColorStop(1, "#101a34")
            } else if (root.boardTexture === "Mimi · Cream board") {
                wood.addColorStop(0, "#ffebcb")
                wood.addColorStop(.5, "#fff6e3")
                wood.addColorStop(1, "#f5d4ab")
            } else {
                wood.addColorStop(0, "#e5bd7e")
                wood.addColorStop(0.5, "#d8aa64")
                wood.addColorStop(1, "#c89550")
            }
            ctx.globalAlpha = root.materialStrength
            ctx.fillStyle = wood
            ctx.fillRect(0, 0, side, side)
            if (root.celestialBoard) {
                const glow = ctx.createRadialGradient(
                    side * (0.5 + 0.22 * Math.cos(root.skyPhase)),
                    side * (0.5 + 0.2 * Math.sin(root.skyPhase)),
                    0, side * 0.5, side * 0.5, side * 0.58
                )
                glow.addColorStop(0, root.boardTexture === "Starfield" ? "rgba(102,75,220,0.34)" : "rgba(83,177,218,0.28)")
                glow.addColorStop(1, "rgba(10,15,35,0)")
                ctx.fillStyle = glow
                ctx.fillRect(0, 0, side, side)
                for (let i = 0; i < 180; ++i) {
                    const x = ((i * 0.61803398875 + root.skyPhase * 0.006) % 1) * side
                    const y = ((i * 0.75487766625 + 0.17) % 1) * side
                    const alpha = 0.22 + 0.48 * (0.5 + 0.5 * Math.sin(root.skyPhase * 2 + i * 1.7))
                    ctx.fillStyle = `rgba(232,240,255,${alpha})`
                    ctx.beginPath(); ctx.arc(x, y, i % 13 === 0 ? 1.5 : 0.8, 0, Math.PI * 2); ctx.fill()
                }
            }
            ctx.globalAlpha = 1.0
            ctx.strokeStyle = !root.celestialBoard ? "#66422b" : "rgba(210,225,255,0.72)"
            ctx.lineWidth = Math.max(1, step * 0.025)
            for (let i = 0; i < root.boardSize; ++i) {
                const p = margin + i * step
                ctx.beginPath(); ctx.moveTo(margin, p); ctx.lineTo(side - margin, p); ctx.stroke()
                ctx.beginPath(); ctx.moveTo(p, margin); ctx.lineTo(p, side - margin); ctx.stroke()
            }
            const stars = root.boardSize === 19 ? [3, 9, 15] : root.boardSize === 13 ? [3, 6, 9] : [2, 4, 6]
            ctx.fillStyle = !root.celestialBoard ? "#66422b" : "#e5efff"
            for (const x of stars) for (const y of stars) {
                ctx.beginPath(); ctx.arc(margin + x * step, margin + y * step, step * 0.09, 0, Math.PI * 2); ctx.fill()
            }
            if (root.touchPoint.length && !root.previewRows.length) {
                const px = margin + step * root.touchPoint[0], py = margin + step * root.touchPoint[1]
                for (const width of [3.5, 1.8]) {
                    ctx.strokeStyle = width > 2 ? "#f5ffff" : "#067a82"
                    ctx.lineWidth = width
                    ctx.beginPath(); ctx.moveTo(px, margin); ctx.lineTo(px, side-margin)
                    ctx.moveTo(margin, py); ctx.lineTo(side-margin, py); ctx.stroke()
                }
            }
            for (let y = 0; y < root.boardSize; ++y) for (let x = 0; x < root.boardSize; ++x) {
                const color = root.rows.length ? root.rows[y][x] : 0
                const cx = margin + x * step, cy = margin + y * step, radius = step * 0.44
                const owner = root.ownership[y * root.boardSize + x]
                if (!root.previewRows.length && !color && Math.abs(owner) > .2) {
                    const s = step * (.13 + .22 * Math.abs(owner))
                    ctx.fillStyle = owner > 0 ? "#fff9ed" : "#202a37"
                    ctx.strokeStyle = owner > 0 ? "#202a37" : "#fff9ed"
                    ctx.lineWidth = Math.max(1, step*.04)
                    ctx.fillRect(cx-s/2,cy-s/2,s,s); ctx.strokeRect(cx-s/2,cy-s/2,s,s)
                }
                if (!color && !root.marking && !root.previewRows.length && x === root.hoverX && y === root.hoverY) {
                    ctx.globalAlpha = 0.48
                    ctx.fillStyle = root.controller && root.controller.toPlay === 1 ? "#17191d" : "#faf9f4"
                } else if (!color) continue
                else if (root.stoneTexture === "Starfield") ctx.fillStyle = color === 1 ? "#172040" : "#dce9ff"
                else if (root.stoneTexture === "Moonstone") ctx.fillStyle = color === 1 ? "#30323b" : "#e6e5ec"
                else ctx.fillStyle = color === 1 ? "#17191d" : "#faf9f4"
                const stoneFill = ctx.createRadialGradient(cx - radius * 0.32, cy - radius * 0.38, radius * 0.04, cx, cy, radius)
                if (color === 1 || (!color && root.controller.toPlay === 1)) {
                    stoneFill.addColorStop(0, root.stoneTexture === "Starfield" ? "#7180bd" : "#4a4e5a")
                    stoneFill.addColorStop(0.42, root.stoneTexture === "Starfield" ? "#252e58" : "#24262e")
                    stoneFill.addColorStop(1, root.stoneTexture === "Starfield" ? "#090f22" : "#08090d")
                } else {
                    stoneFill.addColorStop(0, "#ffffff")
                    stoneFill.addColorStop(0.62, root.stoneTexture === "Starfield" ? "#dbe7ff" : "#e6e5ed")
                    stoneFill.addColorStop(1, root.stoneTexture === "Starfield" ? "#8795b9" : "#92939c")
                }
                if (root.stoneTexture === "Mimi · Cat ears") {
                    const black = (color || root.controller.toPlay) === 1
                    for (const sign of [-1, 1]) {
                        ctx.save()
                        ctx.translate(cx, cy)
                        ctx.scale(radius * sign, radius)
                        ctx.fillStyle = black ? "#303037" : "#f5f2ec"
                        ctx.beginPath(); ctx.moveTo(.32, -.75)
                        ctx.quadraticCurveTo(.62, -1.2, .78, -1.14)
                        ctx.quadraticCurveTo(.88, -.92, .74, -.43); ctx.fill()
                        ctx.fillStyle = "#e4aaa4"
                        ctx.beginPath(); ctx.moveTo(.49, -.78)
                        ctx.lineTo(.72, -1.02); ctx.lineTo(.70, -.7); ctx.fill()
                        ctx.restore()
                    }
                }
                ctx.fillStyle = stoneFill
                ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2); ctx.fill()
                ctx.globalAlpha = 1
            }
            ctx.font = "bold " + Math.max(9, step * 0.4) + "px sans-serif"
            ctx.textAlign = "center"
            ctx.textBaseline = "middle"
            if (!root.previewRows.length) for (const candidate of root.candidates) {
                const cx = margin + candidate.x * step, cy = margin + candidate.y * step
                const radius = step * (candidate.uncertain ? .32 : .46)
                ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2)
                ctx.fillStyle = candidate.fill
                ctx.globalAlpha = candidate.uncertain ? .62 : 1
                ctx.fill()
                ctx.globalAlpha = 1
                ctx.strokeStyle = "rgba(26,31,37,.55)"
                ctx.lineWidth = Math.max(.8, step * .027)
                ctx.stroke()
                if (candidate.best) {
                    ctx.beginPath(); ctx.arc(cx, cy, radius - ctx.lineWidth, 0, Math.PI * 2)
                    ctx.lineWidth = Math.max(1.6, step * .065)
                    ctx.strokeStyle = "#0ac8fa"
                    ctx.stroke()
                }
                if (!candidate.rate) continue
                const compact = step < 27 && candidate.rank
                const label = compact ? String(candidate.rank) : candidate.rate + (step >= 40 ? "%" : "")
                ctx.fillStyle = candidate.ink
                ctx.font = "bold " + Math.max(7, Math.round(compact ? Math.min(16,step*.53) : Math.min(20,step*.35))) + "px sans-serif"
                ctx.textAlign = "center"
                ctx.textBaseline = "middle"
                ctx.save()
                ctx.translate(cx, cy)
                ctx.scale(Math.min(1, radius*1.78/Math.max(1,ctx.measureText(label).width)),1)
                ctx.fillText(label, 0, 0)
                ctx.restore()
            }
            for (const marker of root.ruleMarkers) {
                const cx = margin + (marker[0] % root.boardSize) * step
                const cy = margin + Math.floor(marker[0] / root.boardSize) * step
                ctx.fillStyle = marker[3]
                ctx.strokeStyle = marker[2]
                ctx.lineWidth = 0.8
                ctx.beginPath(); ctx.arc(cx, cy, step * 0.245, 0, Math.PI * 2); ctx.fill(); ctx.stroke()
                ctx.fillStyle = marker[2]
                ctx.fillText(marker[1], cx, cy)
            }
            if (!root.previewRows.length) {
                ctx.save()
                ctx.strokeStyle = root.celestialBoard ? "#ffd166" : "#d6422f"
                ctx.fillStyle = ctx.strokeStyle
                ctx.lineWidth = Math.max(1.5, step*.075)
                ctx.font = "bold " + Math.max(8, Math.round(step*.4)) + "px sans-serif"
                const r = step * .34
                for (const key of ["TR","SQ","CR","MA","AR","LN","LB"]) {
                    for (const entry of (root.markup[key] || [])) {
                        const x = entry.charCodeAt(0)-97, y = entry.charCodeAt(1)-97
                        if (entry.length < 2 || x<0 || y<0 || x>=root.boardSize || y>=root.boardSize) continue
                        const cx = margin+x*step, cy = margin+y*step
                        ctx.beginPath()
                        if (key==="LB") ctx.fillText(entry.slice(3),cx,cy)
                        else if (key==="CR") ctx.arc(cx,cy,r,0,Math.PI*2)
                        else if (key==="SQ") ctx.rect(cx-r,cy-r,2*r,2*r)
                        else if (key==="TR") {
                            ctx.moveTo(cx,cy-r); ctx.lineTo(cx+r,cy+r*.8)
                            ctx.lineTo(cx-r,cy+r*.8); ctx.closePath()
                        } else if (key==="MA") {
                            ctx.moveTo(cx-r,cy-r); ctx.lineTo(cx+r,cy+r)
                            ctx.moveTo(cx-r,cy+r); ctx.lineTo(cx+r,cy-r)
                        } else if (entry.length===5 && entry[2]===":") {
                            const ex = margin+(entry.charCodeAt(3)-97)*step
                            const ey = margin+(entry.charCodeAt(4)-97)*step
                            ctx.moveTo(cx,cy); ctx.lineTo(ex,ey)
                            if (key==="AR") {
                                const a = Math.atan2(ey-cy,ex-cx)
                                for (const t of [a-.48,a+.48]) {
                                    ctx.moveTo(ex,ey)
                                    ctx.lineTo(ex-step*.43*Math.cos(t),ey-step*.43*Math.sin(t))
                                }
                            }
                        }
                        ctx.stroke()
                    }
                }
                ctx.restore()
            }
        }
        Connections {
            target: root.controller
            function onStateChanged() { board.requestPaint() }
        }
        MouseArea {
            enabled: !root.previewRows.length
            anchors.fill: parent
            hoverEnabled: true
            function pointAt(mouse) {
                const margin = board.width * 0.075
                const step = (board.width - margin * 2) / (root.boardSize - 1)
                const px = Math.round((mouse.x - margin) / step)
                const py = Math.round((mouse.y - margin) / step)
                if (px < 0 || py < 0 || px >= root.boardSize || py >= root.boardSize) return [-1, -1]
                return [px, py]
            }
            onPositionChanged: function(mouse) {
                const p = pointAt(mouse)
                if (p[0] !== root.hoverX || p[1] !== root.hoverY) {
                    root.hoverX = p[0]; root.hoverY = p[1]; board.requestPaint()
                }
            }
            onExited: { root.hoverX = -1; root.hoverY = -1; board.requestPaint() }
            onClicked: function(mouse) {
                const p = pointAt(mouse)
                if (p[0] < 0 || !root.controller) return
                const candidate = root.candidates.find(c => c.x === p[0] && c.y === p[1])
                if (!root.marking && candidate) root.candidateRequested(candidate.vertex)
                else root.playRequested(p[0], p[1])
            }
        }
    }
    Text {
        anchors { left: parent.left; top: parent.top; margins: 18 }
        text: {
            const labels = {en: "NIGHTYGO  /  PLAY", zh_TW: "NIGHTYGO  /  對局", zh_CN: "NIGHTYGO  /  对局", ja: "NIGHTYGO  /  対局", ko: "NIGHTYGO  /  대국"}
            return labels[uiLanguage] || labels.en
        }
        color: root.lightTheme ? "#292d34" : "#d7e3f4"
        font.pixelSize: uiFontSize + 2
        font.letterSpacing: 2.2
        font.weight: Font.DemiBold
    }
    Text {
        anchors { right: parent.right; top: parent.top; margins: 18 }
        text: {
            if (!controller) return ""
            const suffix = {en: " moves", zh_TW: " 手", zh_CN: " 手", ja: "手", ko: "수"}
            return controller.moveCount + (suffix[uiLanguage] || suffix.en)
        }
        color: root.lightTheme ? "#68717d" : "#91a1b7"
        font.pixelSize: uiFontSize + 2
    }
}
