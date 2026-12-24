import Foundation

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
