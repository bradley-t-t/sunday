import Foundation
import Security

/// What the app and its widgets share: the Pi's address and key, the last-known status,
/// and a "start listening" request from a control or widget.
enum SharedStore {
    static let appGroup = "group.com.trentontaylor.sunday"
    private static let defaultEndpoint = "https://sunday.tail1f78d7.ts.net"
    static var defaults: UserDefaults { UserDefaults(suiteName: appGroup) ?? .standard }

    static var endpoint: String {
        defaults.string(forKey: "endpoint") ?? UserDefaults.standard.string(forKey: "endpoint") ?? defaultEndpoint
    }

    /// The phone key, in the Keychain group the widgets can read too.
    static var key: String {
        get {
            if let shared = Keychain.read("phone-key", group: Keychain.sharedGroup), !shared.isEmpty { return shared }
            // A key in the app's own item (written when the shared group isn't available) moves over.
            if let own = Keychain.read("phone-key", group: nil), !own.isEmpty {
                Keychain.write("phone-key", own, group: Keychain.sharedGroup)
                return own
            }
            return ""
        }
        set { Keychain.write("phone-key", newValue, group: Keychain.sharedGroup) }
    }

    /// A request to the Pi's car gateway (car/CarGateway.py) carrying the phone key, or nil when
    /// the address isn't a URL.
    static func request(_ path: String, _ items: [URLQueryItem] = [], key: String = SharedStore.key,
                        timeout: TimeInterval? = nil) -> URLRequest? {
        guard var parts = URLComponents(string: endpoint.trimmingCharacters(in: .whitespaces)) else { return nil }
        parts.path = path
        parts.queryItems = items.isEmpty ? nil : items
        guard let url = parts.url else { return nil }
        var request = URLRequest(url: url)
        if let timeout { request.timeoutInterval = timeout }
        request.setValue(key, forHTTPHeaderField: "X-Sunday-Key")
        return request
    }

    // MARK: Status the widgets show

    static var snapshot: StatusSnapshot? {
        get {
            guard let data = defaults.data(forKey: "snapshot") else { return nil }
            return try? JSONDecoder().decode(StatusSnapshot.self, from: data)
        }
        set {
            if let newValue, let data = try? JSONEncoder().encode(newValue) { defaults.set(data, forKey: "snapshot") }
        }
    }

    /// Keeps the app's own last answer, which can be newer than the Pi's copy.
    static func rememberAnswer(said: String) {
        var s = snapshot ?? StatusSnapshot()
        s.lastAnswer = said
        s.lastAnswerAt = Date()
        snapshot = s
    }

    // MARK: Listen requests from the Control Center control and widgets

    static func requestListen() { defaults.set(Date().timeIntervalSince1970, forKey: "listen-request") }

    /// True once for a request made in the last 20 seconds.
    static func takeListenRequest() -> Bool {
        let at = defaults.double(forKey: "listen-request")
        defaults.removeObject(forKey: "listen-request")
        return at > 0 && Date().timeIntervalSince1970 - at < 20
    }
}

/// Last-known status. Nothing here ever comes from asking the truck: the Pi's /car/status
/// reads only what it already has on file. It's saved as JSON, so a new field must be optional
/// or read with decodeIfPresent in init(from:), for a saved snapshot to still decode.
struct StatusSnapshot: Codable, Equatable {
    var piOnline = false
    var truckState: String?        // "Locked", "Unlocked", "Running", "Off"
    var truckAt: Date?
    var truckFromCommand = false
    var rangeMiles: Int?
    var lastAnswer: String?
    var lastAnswerAt: Date?
    /// The truck's last report as one sentence (truck.say).
    var truckSay: String?
    /// Tires reading low in that report ("front left"), empty when all are fine.
    var lowTires: [String]?
    /// From the app: how many Home items need the owner, how many are being worked on, and how
    /// many routines failed their last run.
    var needsYou: Int = 0
    var working: Int = 0
    var failingRoutines: Int = 0
    /// Up to four lines for the medium widget: needs first, then working, failed, next.
    var rows: [WidgetRow] = []
    /// The routine that runs next with when ("Speech audit in 7m"), "" when none.
    var nextRoutine: String = ""

    static let sample = StatusSnapshot(piOnline: true, truckState: "Locked",
                                       truckAt: Date().addingTimeInterval(-3600 * 2), truckFromCommand: true,
                                       rangeMiles: 290,
                                       lastAnswer: "The truck was locked at 7:40 PM, from your last command.",
                                       lastAnswerAt: Date().addingTimeInterval(-600),
                                       truckSay: "The truck is locked and off, with about 290 miles of range.",
                                       lowTires: [])

    /// Reads the Pi's /car/status JSON.
    static func parse(_ data: Data, keeping old: StatusSnapshot?) -> StatusSnapshot {
        parse(json: Loose.object(data), keeping: old)
    }

    /// Reads the same JSON already decoded (it also comes inside /car/truck's answer).
    static func parse(json: [String: Any]?, keeping old: StatusSnapshot?) -> StatusSnapshot {
        var s = old ?? StatusSnapshot()
        guard let json else { return s }
        s.piOnline = Loose.bool(json["ok"]) ?? false
        let truck = json["truck"] as? [String: Any]
        let readAt = Loose.date(truck?["at"])
        var state: String?
        if let locked = Loose.bool(truck?["locked"]) { state = locked ? "Locked" : "Unlocked" }
        if Loose.bool(truck?["ignition_on"]) == true { state = "Running" }
        s.truckState = state
        s.truckAt = state == nil ? nil : readAt
        s.truckFromCommand = false
        s.rangeMiles = Loose.double(truck?["range_miles"]).map { Int($0.rounded()) }
        s.truckSay = Loose.string(truck?["say"])
        s.lowTires = (truck?["low_tires"] as? [Any])?.compactMap { Loose.string($0) }
        if s.truckState == nil, s.truckAt == nil { s.truckAt = readAt }
        if let cmd = json["last_command"] as? [String: Any], Loose.bool(cmd["ok"]) == true,
           let action = Loose.string(cmd["action"]), let when = Loose.date(cmd["at"]),
           let after = ["lock": "Locked", "unlock": "Unlocked", "start": "Running", "stop": "Off"][action] {
            // The horn changes nothing, so only a lock, unlock, start or stop newer than the report counts.
            if state == nil || s.truckAt == nil || when > s.truckAt! {
                s.truckState = after
                s.truckAt = when
                s.truckFromCommand = true
            }
        }
        if let last = json["last_answer"] as? [String: Any], let said = Loose.string(last["said"]),
           let when = Loose.date(last["at"]) {
            if s.lastAnswerAt == nil || when > s.lastAnswerAt! {
                s.lastAnswer = said
                s.lastAnswerAt = when
            }
        }
        return s
    }
}

extension StatusSnapshot {
    /// A snapshot saved before a field existed still decodes, with that field at its default.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        piOnline = try c.decodeIfPresent(Bool.self, forKey: .piOnline) ?? false
        truckState = try c.decodeIfPresent(String.self, forKey: .truckState)
        truckAt = try c.decodeIfPresent(Date.self, forKey: .truckAt)
        truckFromCommand = try c.decodeIfPresent(Bool.self, forKey: .truckFromCommand) ?? false
        rangeMiles = try c.decodeIfPresent(Int.self, forKey: .rangeMiles)
        lastAnswer = try c.decodeIfPresent(String.self, forKey: .lastAnswer)
        lastAnswerAt = try c.decodeIfPresent(Date.self, forKey: .lastAnswerAt)
        truckSay = try c.decodeIfPresent(String.self, forKey: .truckSay)
        lowTires = try c.decodeIfPresent([String].self, forKey: .lowTires)
        needsYou = try c.decodeIfPresent(Int.self, forKey: .needsYou) ?? 0
        working = try c.decodeIfPresent(Int.self, forKey: .working) ?? 0
        failingRoutines = try c.decodeIfPresent(Int.self, forKey: .failingRoutines) ?? 0
        rows = try c.decodeIfPresent([WidgetRow].self, forKey: .rows) ?? []
        nextRoutine = try c.decodeIfPresent(String.self, forKey: .nextRoutine) ?? ""
    }
}

/// One line of the medium widget. `kind` is "needs", "working", "failed" or "next".
struct WidgetRow: Codable, Hashable {
    var title: String
    var side: String
    var kind: String
}

/// Forgiving reads of the gateway's JSON: a field that's missing, null or of another type than
/// expected comes back nil instead of failing the whole answer.
enum Loose {
    static func object(_ data: Data) -> [String: Any]? {
        (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    /// Text, or a number written as text; nil when empty.
    static func string(_ v: Any?) -> String? {
        switch v {
        case let s as String:
            let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
            return t.isEmpty ? nil : t
        case let n as NSNumber where CFGetTypeID(n) != CFBooleanGetTypeID():
            return n.stringValue
        default:
            return nil
        }
    }

    static func double(_ v: Any?) -> Double? {
        switch v {
        case let n as NSNumber where CFGetTypeID(n) != CFBooleanGetTypeID(): return n.doubleValue
        case let s as String: return Double(s.trimmingCharacters(in: .whitespaces))
        default: return nil
        }
    }

    static func bool(_ v: Any?) -> Bool? {
        switch v {
        case let n as NSNumber: return n.boolValue
        case let s as String:
            switch s.lowercased() {
            case "true", "1", "yes": return true
            case "false", "0", "no": return false
            default: return nil
            }
        default: return nil
        }
    }

    /// Seconds since 1970 (milliseconds are recognized too); 0 and missing are nil.
    static func date(_ v: Any?) -> Date? {
        guard var t = double(v), t > 0 else {
            if let s = v as? String { return ISO8601DateFormatter().date(from: s) }
            return nil
        }
        if t > 100_000_000_000 { t /= 1000 }
        return Date(timeIntervalSince1970: t)
    }

    /// A "YYYY-MM-DD" day, as that day's start here.
    static func day(_ v: Any?) -> Date? {
        guard let s = string(v) else { return nil }
        let parts = s.prefix(10).split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return Calendar.current.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    static func list(_ v: Any?) -> [[String: Any]] {
        (v as? [Any])?.compactMap { $0 as? [String: Any] } ?? []
    }
}

/// The Pi's read-only status door.
enum StatusFetch {
    static func fetch(timeout: TimeInterval = 10) async -> StatusSnapshot {
        let old = SharedStore.snapshot
        guard let request = SharedStore.request("/car/status", timeout: timeout) else { return offline(old) }
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return offline(old) }
            let s = StatusSnapshot.parse(data, keeping: old)
            SharedStore.snapshot = s
            return s
        } catch {
            Log.failed("reading the status", error)
            return offline(old)
        }
    }

    private static func offline(_ old: StatusSnapshot?) -> StatusSnapshot {
        var s = old ?? StatusSnapshot()
        s.piOnline = false
        SharedStore.snapshot = s
        return s
    }
}

enum Keychain {
    private static let service = "com.trentontaylor.sunday"
    /// "<team>.com.trentontaylor.sunday.shared", from the build's AppIdentifierPrefix.
    static var sharedGroup: String? {
        guard let prefix = Bundle.main.object(forInfoDictionaryKey: "AppIdentifierPrefix") as? String,
              !prefix.isEmpty, !prefix.contains("$") else { return nil }
        return prefix + "com.trentontaylor.sunday.shared"
    }

    private static func base(_ account: String, _ group: String?) -> [String: Any] {
        var q: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        if let group { q[kSecAttrAccessGroup as String] = group }
        return q
    }

    static func read(_ account: String, group: String?) -> String? {
        var q = base(account, group)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func write(_ account: String, _ value: String, group: String?) {
        SecItemDelete(base(account, group) as CFDictionary)
        guard !value.isEmpty else { return }
        var add = base(account, group)
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(add as CFDictionary, nil)
        if status != errSecSuccess, group != nil {
            // No shared group on this build: keep it in the app's own item.
            write(account, value, group: nil)
        } else if status != errSecSuccess {
            Log.failed("saving to the keychain", "status \(status)")
        }
    }
}
