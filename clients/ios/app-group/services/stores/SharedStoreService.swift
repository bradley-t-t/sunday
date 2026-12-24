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

    /// A request to the Pi's car gateway (phone/CarGateway.py) carrying the phone key, or nil when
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

    static private(set) var snapshot: StatusSnapshot? {
        get {
            guard let data = defaults.data(forKey: "snapshot") else { return nil }
            return try? JSONDecoder().decode(StatusSnapshot.self, from: data)
        }
        set {
            if let newValue, let data = try? JSONEncoder().encode(newValue) { defaults.set(data, forKey: "snapshot") }
        }
    }

    /// Changes the snapshot in one step, with the app and its widgets, which are two processes, kept
    /// out of each other's way. True when it changed.
    @discardableResult
    static func change(_ edit: (inout StatusSnapshot) -> Void) -> Bool {
        let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup)
            ?? FileManager.default.temporaryDirectory
        let lock = open(folder.appendingPathComponent("snapshot.lock").path, O_CREAT | O_RDWR, 0o600)
        if lock >= 0 { flock(lock, LOCK_EX) }
        defer {
            defaults.synchronize()
            if lock >= 0 {
                flock(lock, LOCK_UN)
                close(lock)
            }
        }
        let old = snapshot
        var new = old ?? StatusSnapshot()
        edit(&new)
        guard new != old else { return false }
        snapshot = new
        return true
    }

    /// Keeps the app's own last answer, which can be newer than the Pi's copy.
    static func rememberAnswer(said: String) {
        change {
            $0.lastAnswer = said
            $0.lastAnswerAt = Date()
        }
    }

    static func requestListen() { defaults.set(Date().timeIntervalSince1970, forKey: "listen-request") }

    /// True once for a request made in the last 20 seconds.
    static func takeListenRequest() -> Bool {
        let at = defaults.double(forKey: "listen-request")
        defaults.removeObject(forKey: "listen-request")
        return at > 0 && Date().timeIntervalSince1970 - at < 20
    }
}

/// Saved as JSON: a new field must be optional or use decodeIfPresent in init(from:), or old
/// saved snapshots won't decode.
struct StatusSnapshot: Codable, Equatable {
    var piOnline = false
    var lastAnswer: String?
    var lastAnswerAt: Date?
    /// From the app: how many things need the owner, how many are being worked on, and how many
    /// routines failed their last run.
    var needsYou: Int = 0
    var working: Int = 0
    var failingRoutines: Int = 0
    /// Up to four lines for the medium widget: needs first, then working, failed, next.
    var rows: [WidgetRow] = []
    /// The routine that runs next with when ("Speech audit in 7m"), "" when none.
    var nextRoutine: String = ""

    static let sample = StatusSnapshot(piOnline: true,
                                       lastAnswer: "The truck was locked at 7:40 PM, from your last command.",
                                       lastAnswerAt: Date().addingTimeInterval(-600))

    /// Reads the Pi's /car/status JSON.
    static func parse(_ data: Data, keeping old: StatusSnapshot?) -> StatusSnapshot {
        var s = old ?? StatusSnapshot()
        guard let json = Loose.object(data) else { return s }
        s.piOnline = Loose.bool(json["ok"]) ?? false
        if let last = json["last_answer"] as? [String: Any], let said = Loose.string(last["said"]),
           let when = Loose.date(last["at"]), s.lastAnswerAt == nil || when > s.lastAnswerAt! {
            s.lastAnswer = said
            s.lastAnswerAt = when
        }
        return s
    }
}

extension StatusSnapshot {
    /// A snapshot saved before a field existed still decodes, with that field at its default.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        piOnline = try c.decodeIfPresent(Bool.self, forKey: .piOnline) ?? false
        lastAnswer = try c.decodeIfPresent(String.self, forKey: .lastAnswer)
        lastAnswerAt = try c.decodeIfPresent(Date.self, forKey: .lastAnswerAt)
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

    static func list(_ v: Any?) -> [[String: Any]] {
        (v as? [Any])?.compactMap { $0 as? [String: Any] } ?? []
    }
}

/// The Pi's read-only status door.
enum StatusFetch {
    @discardableResult
    static func fetch(timeout: TimeInterval = 10) async -> StatusSnapshot {
        guard let request = SharedStore.request("/car/status", timeout: timeout) else { return offline() }
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return offline() }
            SharedStore.change { $0 = StatusSnapshot.parse(data, keeping: $0) }
            return SharedStore.snapshot ?? StatusSnapshot()
        } catch {
            Log.failed("reading the status", error)
            return offline()
        }
    }

    private static func offline() -> StatusSnapshot {
        SharedStore.change { $0.piOnline = false }
        return SharedStore.snapshot ?? StatusSnapshot()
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
