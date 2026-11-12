import Foundation
import Security

/// What the app and its widgets share: the Pi's address and key, the last-known status,
/// and a "start listening" request from a control or widget.
enum SharedStore {
    static let appGroup = "group.com.trentontaylor.sunday"
    static let defaultEndpoint = "https://sunday.tail1f78d7.ts.net"
    static var defaults: UserDefaults { UserDefaults(suiteName: appGroup) ?? .standard }

    static var endpoint: String {
        get { defaults.string(forKey: "endpoint") ?? UserDefaults.standard.string(forKey: "endpoint") ?? defaultEndpoint }
        set { defaults.set(newValue, forKey: "endpoint") }
    }

    /// The phone key, in the Keychain group the widgets can read too.
    static var key: String {
        get {
            if let shared = Keychain.read("phone-key", group: Keychain.sharedGroup), !shared.isEmpty { return shared }
            // Older builds kept it in the app's own Keychain item.
            if let own = Keychain.read("phone-key", group: nil), !own.isEmpty {
                Keychain.write("phone-key", own, group: Keychain.sharedGroup)
                return own
            }
            return ""
        }
        set { Keychain.write("phone-key", newValue, group: Keychain.sharedGroup) }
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
    static func rememberAnswer(asked: String, said: String) {
        var s = snapshot ?? StatusSnapshot()
        s.lastAsked = asked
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
/// reads only what it already has on file.
struct StatusSnapshot: Codable, Equatable {
    var fetchedAt: Date?
    var piOnline = false
    var claudeOut: Bool?
    var truckState: String?        // "Locked", "Unlocked", "Running", "Off"
    var truckAt: Date?
    var truckFromCommand = false
    var rangeMiles: Int?
    var lastAsked: String?
    var lastAnswer: String?
    var lastAnswerAt: Date?

    static let sample = StatusSnapshot(fetchedAt: Date(), piOnline: true, claudeOut: false, truckState: "Locked",
                                       truckAt: Date().addingTimeInterval(-3600 * 2), truckFromCommand: true,
                                       rangeMiles: 290, lastAsked: "Is the truck locked?",
                                       lastAnswer: "The truck was locked at 7:40 PM, from your last command.",
                                       lastAnswerAt: Date().addingTimeInterval(-600))

    /// Reads the Pi's /car/status JSON.
    static func parse(_ data: Data, keeping old: StatusSnapshot?) -> StatusSnapshot {
        var s = old ?? StatusSnapshot()
        s.fetchedAt = Date()
        guard let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return s }
        s.piOnline = (json["ok"] as? Bool) ?? false
        s.claudeOut = json["claude_out"] as? Bool
        let truck = json["truck"] as? [String: Any]
        let readAt = (truck?["at"] as? Double).map { Date(timeIntervalSince1970: $0) }
        var state: String?
        if let locked = truck?["locked"] as? Bool { state = locked ? "Locked" : "Unlocked" }
        if let on = truck?["ignition_on"] as? Bool, on { state = "Running" }
        s.truckState = state
        s.truckAt = state == nil ? nil : readAt
        s.truckFromCommand = false
        s.rangeMiles = truck?["range_miles"] as? Int
        if let cmd = json["last_command"] as? [String: Any], (cmd["ok"] as? Bool) == true,
           let action = cmd["action"] as? String, let at = cmd["at"] as? Double {
            let when = Date(timeIntervalSince1970: at)
            if s.truckAt == nil || when > s.truckAt! {
                s.truckState = ["lock": "Locked", "unlock": "Unlocked", "start": "Running", "stop": "Off"][action]
                s.truckAt = when
                s.truckFromCommand = true
            }
        }
        if let last = json["last_answer"] as? [String: Any], let said = last["said"] as? String,
           let at = last["at"] as? Double {
            let when = Date(timeIntervalSince1970: at)
            if s.lastAnswerAt == nil || when > s.lastAnswerAt! {
                s.lastAnswer = said
                s.lastAsked = last["heard"] as? String
                s.lastAnswerAt = when
            }
        }
        return s
    }
}

/// The Pi's read-only status door.
enum StatusFetch {
    static func fetch(timeout: TimeInterval = 10) async -> StatusSnapshot {
        let old = SharedStore.snapshot
        guard var parts = URLComponents(string: SharedStore.endpoint.trimmingCharacters(in: .whitespaces)) else {
            return offline(old)
        }
        parts.path = "/car/status"
        guard let url = parts.url else { return offline(old) }
        var request = URLRequest(url: url, timeoutInterval: timeout)
        request.setValue(SharedStore.key, forHTTPHeaderField: "X-Sunday-Key")
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return offline(old) }
            let s = StatusSnapshot.parse(data, keeping: old)
            SharedStore.snapshot = s
            return s
        } catch {
            return offline(old)
        }
    }

    private static func offline(_ old: StatusSnapshot?) -> StatusSnapshot {
        var s = old ?? StatusSnapshot()
        s.piOnline = false
        s.fetchedAt = Date()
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
        if SecItemAdd(add as CFDictionary, nil) != errSecSuccess, group != nil {
            // No shared group on this build: keep it in the app's own item.
            write(account, value, group: nil)
        }
    }
}
