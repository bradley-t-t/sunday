// Reads the FindMy window on the Mac mini, which stays locked: a locked Mac draws its windows but
// gives no app their contents, so the window is pictured and read. PresenceService.py on the Pi sends
// this over SSH, has it compiled once, and does the working out. Prints one JSON line and leaves no
// picture behind.
//
//   read                       the People and Devices lists and their maps, and both maps again zoomed out
//                              their WIDE steps, whose town names measure them when the close ones have too few
//   places <lat> <lon> <town>  where each town is, by Apple's geocoder, nearest that point
//   address <lat> <lon> <text> where each street address is, the same way

import AppKit
import CoreLocation
import Vision

let app = "com.apple.findmy"
/// The People map opens on a few streets round the phone. Sixteen steps out it names some twenty towns; at
/// twelve to fourteen it names so few that the distance comes out most of a mile wrong.
let WIDE = ["Devices": 4, "People": 16]

/// Set once this run has opened FindMy, so a read that fails part way still closes it: left open, its window
/// stays on the Mac mini's screen until the next read.
var opened = false

func fail(_ why: String) -> Never {
    if opened { close() }
    say(["error": why])
    exit(1)
}

func say(_ out: [String: Any]) {
    print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
}

func run(_ path: String, _ args: [String]) -> Int32 {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: path)
    p.arguments = args
    p.standardOutput = FileHandle.nullDevice
    p.standardError = FileHandle.nullDevice
    do { try p.run() } catch { return -1 }
    p.waitUntilExit()
    return p.terminationStatus
}

/// The app's main window. A welcome sheet is a second, smaller one. Only windows on screen count: the app
/// also keeps hidden ones, as wide as the display, that cover nothing.
func windows() -> [(id: Int, width: Double)] {
    let all = CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as? [[String: Any]] ?? []
    return all.compactMap { w in
        guard w["kCGWindowIsOnscreen"] as? Bool == true, let pid = w["kCGWindowOwnerPID"] as? Int32,
              NSRunningApplication(processIdentifier: pid)?.bundleIdentifier == app,
              let id = w["kCGWindowNumber"] as? Int,
              let b = w["kCGWindowBounds"] as? [String: Any], let width = b["Width"] as? Double,
              width > 300 else { return nil }
        return (id, width)
    }.sorted { $0.width > $1.width }
}

func show(_ tab: String, times: Int = 1) -> Bool {
    (0..<times).allSatisfy { _ in run("/usr/bin/osascript", ["-e", """
        with timeout of 10 seconds
        tell application "System Events" to tell process "FindMy" to click menu item "\(tab)" of menu 1 \
        of menu bar item "View" of menu bar 1
        end timeout
        """]) == 0 }
}

func picture(_ window: Int) -> CGImage? {
    let file = NSTemporaryDirectory() + "find-my-\(getpid()).png"
    defer { try? FileManager.default.removeItem(atPath: file) }
    guard run("/usr/sbin/screencapture", ["-x", "-o", "-l\(window)", file]) == 0,
          let data = try? Data(contentsOf: URL(fileURLWithPath: file)) else { return nil }
    return NSBitmapImageRep(data: data)?.cgImage
}

func texts(_ image: CGImage) -> [[String: Any]] {
    let ask = VNRecognizeTextRequest()
    ask.recognitionLevel = .accurate
    ask.usesLanguageCorrection = false
    try? VNImageRequestHandler(cgImage: image).perform([ask])
    let w = Double(image.width), h = Double(image.height)
    return (ask.results ?? []).compactMap { r in
        guard let t = r.topCandidates(1).first else { return nil }
        let b = r.boundingBox
        return ["text": t.string, "x": b.minX * w, "y": (1 - b.maxY) * h, "w": b.width * w, "h": b.height * h]
    }
}

/// The map's round markers: the blue house at home, and the dark bubbles devices sit in.
func marks(_ image: CGImage) -> [[String: Any]] {
    let w = image.width, h = image.height
    var px = [UInt8](repeating: 0, count: w * h * 4)
    let ctx = CGContext(data: &px, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                        space: CGColorSpace(name: CGColorSpace.sRGB)!,
                        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    var kind = [UInt8](repeating: 0, count: w * h)
    for y in 52..<h { for x in 321..<w {
        let i = (y * w + x) * 4, r = Int(px[i]), g = Int(px[i + 1]), b = Int(px[i + 2])
        if b > 225 && r < 60 && g > 110 && g < 190 { kind[y * w + x] = 1 }
        else if max(r, g, b) - min(r, g, b) < 14 && r > 40 && r < 100 { kind[y * w + x] = 2 }
    } }
    var out: [[String: Any]] = []
    for start in 0..<(w * h) where kind[start] != 0 {
        let k = kind[start]
        var stack = [start], n = 0, x0 = w, x1 = 0, y0 = h, y1 = 0
        kind[start] = 0
        while let p = stack.popLast() {
            let x = p % w, y = p / w
            n += 1; x0 = min(x0, x); x1 = max(x1, x); y0 = min(y0, y); y1 = max(y1, y)
            for q in [p - 1, p + 1, p - w, p + w] where q >= 0 && q < w * h && kind[q] == k { kind[q] = 0; stack.append(q) }
        }
        if n > 60 { out.append(["kind": k == 1 ? "house" : "bubble", "x": x0, "y": y0, "w": x1 - x0 + 1, "h": y1 - y0 + 1, "n": n]) }
    }
    return out
}

/// Someone using the Mac mini, whose screen a window coming forward would interrupt: a key, a click or a scroll
/// in the last five minutes. Its mouse reports movement with nobody near it, so movement alone is not use.
func inUse() -> Bool {
    let session = CGSessionCopyCurrentDictionary() as? [String: Any] ?? [:]
    if session["CGSSessionScreenIsLocked"] as? Bool == true { return false }
    let used: [CGEventType] = [.keyDown, .flagsChanged, .leftMouseDown, .rightMouseDown, .otherMouseDown, .scrollWheel]
    return used.contains { CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: $0) < 300 }
}

func close() {
    for a in NSRunningApplication.runningApplications(withBundleIdentifier: app) {
        a.forceTerminate()
        let end = Date() + 5
        while !a.isTerminated && Date() < end { usleep(100_000) }
    }
}

/// One tab's list and map, once two pictures in a row read the same (the map's names too when `map`) and
/// the list says how old it is.
func settled(_ tab: String, map: Bool = false) -> [String: Any] {
    guard show(tab) else { fail("Find My's menu doesn't answer") }
    let end = Date() + 25
    var last = "", image: CGImage?, seen: [[String: Any]] = []
    while Date() < end {
        sleep(2)
        let open = windows()
        guard let window = open.first else { continue }
        guard open.count == 1 else { fail("a sheet covers Find My's window") }
        image = picture(window.id)
        guard let image else { continue }
        seen = texts(image)
        let list = seen.filter { map || ($0["x"] as! Double) < 300 }.map { $0["text"] as! String }.joined(separator: "|")
        let dated = list.range(of: "Now|ago|Live", options: .regularExpression) != nil
        if dated && list == last { break }
        last = list
    }
    guard let image else { fail("the Find My window can't be pictured") }
    return ["width": image.width, "height": image.height, "texts": seen, "marks": marks(image)]
}

/// FindMy is opened for each read and closed after it: left open, it stops updating and says "Paused".
func read() {
    if inUse() { fail("the Mac mini is in use") }
    close()
    // The welcome sheets would cover the lists, and nobody is there to press Continue.
    for key in ["onboarding_v4.2", "notificationAuthPromptDismissed"] {
        _ = run("/usr/bin/defaults", ["write", app, key, "-bool", "true"])
    }
    opened = true
    guard run("/usr/bin/open", ["-b", app]) == 0 else { fail("Find My won't open") }
    let end = Date() + 30
    while windows().isEmpty && Date() < end { usleep(200_000) }
    var out: [String: Any] = [:]
    for tab in ["Devices", "People"] {
        out[tab.lowercased()] = settled(tab)
        // Zoomed back in after, since the app keeps the map where it was left.
        if let steps = WIDE[tab], show("Zoom Out", times: steps) {
            out[tab.lowercased() + "_wide"] = settled(tab, map: true)
            _ = show("Zoom In", times: steps)
        }
    }
    close()
    say(out)
}

func places(_ args: [String], streets: Bool = false) {
    let home = CLLocation(latitude: Double(args[0])!, longitude: Double(args[1])!)
    let near = CLCircularRegion(center: home.coordinate, radius: 400_000, identifier: "home")
    var out: [String: Any] = [:]
    for town in args.dropFirst(2) {
        var done = false
        CLGeocoder().geocodeAddressString(town, in: near) { found, _ in
            let towns = (found ?? []).filter { (streets || $0.thoroughfare == nil) && $0.location != nil }
            if let best = towns.min(by: { $0.location!.distance(from: home) < $1.location!.distance(from: home) }) {
                out[town] = [best.location!.coordinate.latitude, best.location!.coordinate.longitude]
            }
            done = true
        }
        let end = Date() + 6
        while !done && Date() < end { RunLoop.current.run(mode: .default, before: Date() + 0.05) }
    }
    say(out)
}

let args = Array(CommandLine.arguments.dropFirst())
if args.first == "read" { read() }
else if args.first == "places", args.count > 3 { places(Array(args.dropFirst())) }
else if args.first == "address", args.count > 3 { places(Array(args.dropFirst()), streets: true) }
else { fail("read, places or address") }
