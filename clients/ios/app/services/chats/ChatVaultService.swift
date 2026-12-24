import CommonCrypto
import CryptoKit
import Foundation
import LocalAuthentication
import Security

/// The lock on the private chats, as the Core keeps it (popup/services/chats/ChatVaultService.js): their key,
/// sealed under one made from the owner's passphrase. Both are worked out on the phone. Never log either.
struct ChatVault: Codable, Equatable {
    let salt: Data
    let rounds: Int
    let sealed: Data
    let check: Data

    /// The desktop's is in ChatVaultService.js.
    static let shortest = 16
    /// About three seconds on the PC for each guess at the passphrase.
    private static let rounds = 2_000_000

    /// A new vault for a passphrase, and its key.
    static func make(_ passphrase: String) async throws -> (vault: ChatVault, key: Data) {
        let key = SymmetricKey(size: .bits256), salt = SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) }
        let bytes = key.withUnsafeBytes { Data($0) }
        let wrap = try await wrapping(passphrase, salt: salt, rounds: rounds)
        return (ChatVault(salt: salt, rounds: rounds, sealed: try seal(bytes, with: wrap, as: "vault"),
                          check: try seal(Data("open".utf8), with: key, as: "check")), bytes)
    }

    /// The vault's key, or nil for a passphrase that isn't its own.
    func unlock(_ passphrase: String) async throws -> Data? {
        let wrap = try await Self.wrapping(passphrase, salt: salt, rounds: rounds)
        return try? Self.unseal(sealed, with: wrap, as: "vault")
    }

    func opens(with key: Data) -> Bool {
        (try? Self.unseal(check, with: SymmetricKey(data: key), as: "check")) != nil
    }

    private static func seal(_ data: Data, with key: SymmetricKey, as what: String) throws -> Data {
        guard let whole = try AES.GCM.seal(data, using: key, authenticating: Data(what.utf8)).combined else { throw CryptoKitError.incorrectParameterSize }
        return whole
    }

    private static func unseal(_ data: Data, with key: SymmetricKey, as what: String) throws -> Data {
        try AES.GCM.open(AES.GCM.SealedBox(combined: data), using: key, authenticating: Data(what.utf8))
    }

    private static func wrapping(_ passphrase: String, salt: Data, rounds: Int) async throws -> SymmetricKey {
        try await Task.detached(priority: .userInitiated) {
            let words = Array(passphrase.trimmingCharacters(in: .whitespacesAndNewlines).precomposedStringWithCompatibilityMapping.utf8)
            var out = [UInt8](repeating: 0, count: 32)
            let status = words.withUnsafeBytes { typed in
                salt.withUnsafeBytes { salt in
                    CCKeyDerivationPBKDF(CCPBKDFAlgorithm(kCCPBKDF2), typed.bindMemory(to: CChar.self).baseAddress, words.count,
                                         salt.bindMemory(to: UInt8.self).baseAddress, salt.count,
                                         CCPseudoRandomAlgorithm(kCCPRFHmacAlgSHA512), UInt32(rounds), &out, out.count)
                }
            }
            guard status == kCCSuccess else { throw CryptoKitError.incorrectParameterSize }
            return SymmetricKey(data: out)
        }.value
    }
}

/// The vault's key behind Face ID, on this phone only. iOS gives it up only to the owner's face as it is enrolled
/// now, and drops it when that changes or the phone's passcode is turned off.
enum ChatFaceKey {
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.trentontaylor.sunday.private-chats",
        kSecAttrAccount as String: "vault-key",
    ]

    static var isKept: Bool {
        let quiet = LAContext()
        quiet.interactionNotAllowed = true
        let status = SecItemCopyMatching(query.merging([kSecUseAuthenticationContext as String: quiet]) { $1 } as CFDictionary, nil)
        return status == errSecSuccess || status == errSecInteractionNotAllowed
    }

    static func keep(_ key: Data) {
        forget()
        guard let access = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly, .biometryCurrentSet, nil) else { return }
        let status = SecItemAdd(query.merging([kSecValueData as String: key, kSecAttrAccessControl as String: access]) { $1 } as CFDictionary, nil)
        if status != errSecSuccess { Log.failed("keeping the private chats' key behind Face ID", "status \(status)") }
    }

    static func forget() { SecItemDelete(query as CFDictionary) }

    /// Asks for the owner's face. nil when it isn't given.
    static func read() async -> Data? {
        await Task.detached(priority: .userInitiated) {
            let face = LAContext()
            face.localizedReason = "Open your private chats"
            face.localizedFallbackTitle = ""
            var item: CFTypeRef?
            let asked: [String: Any] = [kSecReturnData as String: true, kSecUseAuthenticationContext as String: face]
            guard SecItemCopyMatching(query.merging(asked) { $1 } as CFDictionary, &item) == errSecSuccess else { return nil }
            return item as? Data
        }.value
    }
}
