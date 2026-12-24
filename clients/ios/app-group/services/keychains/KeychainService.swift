import Foundation
import Security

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
