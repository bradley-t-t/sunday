import Foundation

/// The key lives in the Keychain group the widgets share. A build also carries the PhoneKey file
/// from scripts/phone-key.sh, so a fresh install works without typing the key.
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
