import Foundation
import Security

/// Where Sunday lives and the key it wants. The key is kept in the Keychain; a build
/// carries the Pi's phone key (the PhoneKey file scripts/phone-key.sh puts in the bundle),
/// so a fresh install works without typing it.
enum Settings {
    static let defaultEndpoint = "https://sunday.tail1f78d7.ts.net"

    static var endpoint: String {
        get { UserDefaults.standard.string(forKey: "endpoint") ?? defaultEndpoint }
        set { UserDefaults.standard.set(newValue, forKey: "endpoint") }
    }

    static var key: String {
        get {
            if let saved = Keychain.read("phone-key"), !saved.isEmpty { return saved }
            let built = bundledKey
            if !built.isEmpty { Keychain.write("phone-key", built) }
            return built
        }
        set { Keychain.write("phone-key", newValue) }
    }

    /// The phone key the build put in the app, or "".
    static var bundledKey: String {
        guard let url = Bundle.main.url(forResource: "PhoneKey", withExtension: nil),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return "" }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

enum Keychain {
    private static let service = "com.trentontaylor.sunday"

    static func read(_ account: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func write(_ account: String, _ value: String) {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(base as CFDictionary)
        guard !value.isEmpty else { return }
        var add = base
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(add as CFDictionary, nil)
    }
}
