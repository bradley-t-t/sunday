import Foundation
import Security

/// Where Sunday lives and the key it wants. The key is kept in the Keychain; a build
/// carries the Pi's phone key (BuildKey) so a fresh install works without typing it.
enum Settings {
    static let defaultEndpoint = "https://sunday.tail1f78d7.ts.net"

    static var endpoint: String {
        get { UserDefaults.standard.string(forKey: "endpoint") ?? defaultEndpoint }
        set { UserDefaults.standard.set(newValue, forKey: "endpoint") }
    }

    static var key: String {
        get {
            if let saved = Keychain.read("phone-key"), !saved.isEmpty { return saved }
            return BuildKey.phone
        }
        set { Keychain.write("phone-key", newValue) }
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
