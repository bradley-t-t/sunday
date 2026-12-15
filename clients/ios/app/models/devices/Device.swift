import Foundation

/// A TV or computer in the house, as the Core lists it (`/car/devices`).
struct Device: Identifiable, Hashable, Codable {
    enum Kind: String, Codable { case roku, webos, mac, windows }

    let id: String
    let name: String
    let kind: Kind
    let room: String?

    var isTV: Bool { kind == .roku || kind == .webos }

    init?(json: [String: Any]) {
        guard let id = Loose.string(json["device"]), let name = Loose.string(json["name"]),
              let kind = Loose.string(json["kind"]).flatMap(Kind.init) else { return nil }
        self.id = id
        self.name = name
        self.kind = kind
        room = Loose.string(json["room"])
    }
}

/// What a device said about itself, or why it couldn't. Kept between launches, and changed at once by
/// a press before the device says so.
struct DeviceStatus: Equatable, Codable {
    var ok: Bool
    /// The sentence for the owner.
    var say: String
    var power: String?
    /// A TV's app or input.
    var app: String?
    var volume: Int?
    var muted: Bool?
    /// The battery's level and whether it's charging, as "18%" and "discharging".
    var battery: String?
    var charging: Bool?
    var locked: Bool?
    var signedIn: Bool?
    var frontApp: String?
    var uptime: String?

    init(json: [String: Any]) {
        ok = Loose.bool(json["ok"]) ?? true
        say = Loose.string(json["say"]) ?? ""
        power = Loose.string(json["power"])
        app = Loose.string(json["app"])
        volume = Loose.double(json["volume"]).map { Int($0) }
        muted = Loose.bool(json["muted"])
        let battery = Loose.string(json["battery"])?.components(separatedBy: ";")
        self.battery = battery?.first
        charging = battery.map { $0.count > 1 && !$0[1].contains("discharging") }
        locked = Loose.bool(json["locked"])
        signedIn = Loose.bool(json["signed_in"])
        frontApp = Loose.string(json["front_app"])
        uptime = Loose.string(json["uptime"]) ?? Loose.double(json["uptime_hours"]).map { "\(Int($0.rounded())) hours" }
    }

    var isOn: Bool { ok && power == "on" }

    /// The battery's level, 0 to 100.
    var batteryLevel: Int? { battery.flatMap { Int($0.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "%", with: "")) } }

    /// How it is, in a word or two.
    var line: String {
        if !ok { return "Not answering" }
        if power == "off" { return "Off" }
        if let power, power != "on" { return "Asleep" }
        if signedIn == false { return "At the sign-in screen" }
        if locked == true { return "Locked" }
        let said = app ?? frontApp ?? "On"
        return said.prefix(1).uppercased() + said.dropFirst()
    }
}

/// An app or an input a TV can open.
struct DeviceApp: Identifiable, Hashable {
    let id: String
    let name: String
    let isInput: Bool

    init?(json: [String: Any]) {
        guard let id = Loose.string(json["id"]), let name = Loose.string(json["name"]) else { return nil }
        self.id = id
        self.name = name.replacingOccurrences(of: "\u{00A0}", with: " ")
        let type = Loose.string(json["type"])
        isInput = type == "tvin" || type == "input"
    }
}
