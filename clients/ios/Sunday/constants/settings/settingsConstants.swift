import Foundation

/// The key Sunday wants and how it listens. The key is kept in the Keychain (in the group the
/// widgets share); a build carries the Pi's phone key (the PhoneKey file scripts/phone-key.sh
/// puts in the bundle), so a fresh install works without typing it.
enum Settings {
    static var key: String {
        let saved = SharedStore.key
        if !saved.isEmpty { return saved }
        let built = bundledKey
        if !built.isEmpty { SharedStore.key = built }
        return built
    }

    /// The phone key the build put in the app, or "".
    private static var bundledKey: String {
        guard let url = Bundle.main.url(forResource: "PhoneKey", withExtension: nil) else { return "" }
        do { return try String(contentsOf: url, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines) } catch {
            Log.failed("reading the phone key in the app", error)
            return ""
        }
    }

    /// Keep the mic open for "Sunday" (on by default).
    static var alwaysListen: Bool {
        get { UserDefaults.standard.object(forKey: "always-listen") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "always-listen") }
    }

    /// Seconds of quiet that end a question.
    static var pause: Double { UserDefaults.standard.object(forKey: "pause") as? Double ?? 1.4 }
}
