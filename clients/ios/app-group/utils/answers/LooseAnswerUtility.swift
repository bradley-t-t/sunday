import Foundation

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
