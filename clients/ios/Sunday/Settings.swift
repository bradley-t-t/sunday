import Foundation

/// Where Sunday lives and the key it wants. The key is kept in the Keychain (in the group the
/// widgets share); a build carries the Pi's phone key (the PhoneKey file scripts/phone-key.sh
/// puts in the bundle), so a fresh install works without typing it.
enum Settings {
    static let defaultEndpoint = SharedStore.defaultEndpoint

    static var endpoint: String {
        get { SharedStore.endpoint }
        set { SharedStore.endpoint = newValue }
    }

    static var key: String {
        get {
            let saved = SharedStore.key
            if !saved.isEmpty { return saved }
            let built = bundledKey
            if !built.isEmpty { SharedStore.key = built }
            return built
        }
        set { SharedStore.key = newValue }
    }

    /// The phone key the build put in the app, or "".
    static var bundledKey: String {
        guard let url = Bundle.main.url(forResource: "PhoneKey", withExtension: nil),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return "" }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Keep the mic open for "Sunday" (on by default).
    static var alwaysListen: Bool {
        get { UserDefaults.standard.object(forKey: "always-listen") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "always-listen") }
    }

    /// Seconds of quiet that end a question.
    static var pause: Double {
        get { UserDefaults.standard.object(forKey: "pause") as? Double ?? 1.4 }
        set { UserDefaults.standard.set(newValue, forKey: "pause") }
    }
}
