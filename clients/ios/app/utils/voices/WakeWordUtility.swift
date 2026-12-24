import Foundation

/// Finds the "Sunday" that is said to Sunday in what the recognizer heard, and the words after it.
enum WakeWord {
    private static let wake = try! NSRegularExpression(pattern: "\\b(?:hey |ok |okay )?sunday\\b[,.!?]?\\s*",
                                                       options: [.caseInsensitive])
    /// "Sunday" counts only at the start of what was said or of a sentence, so "see you Sunday
    /// at the game" in room talk isn't a wake.
    private static let opening = try! NSRegularExpression(pattern: "(?:^|[.!?]\\s+)((?:hey |ok |okay )?sunday\\b[,.!?]?\\s*)",
                                                          options: [.caseInsensitive])
    private static let afterPause = try! NSRegularExpression(pattern: "[\\s,.!?]*((?:hey |ok |okay )?sunday\\b[,.!?]?\\s*)",
                                                             options: [.caseInsensitive])
    /// The day, not a name: "Sunday's", "Sunday night", "Sunday morning service".
    private static let theDay = try! NSRegularExpression(
        pattern: "^(?:['’]s\\b|(?:night|nights|morning|mornings|afternoon|evening|evenings|brunch|lunch|dinner|school|service|services|mass|church|football|game|games|paper|best|funday)\\b)",
        options: [.caseInsensitive])

    /// Returns where the addressed "Sunday" starts and the words after it, or nil when there's none
    /// or it means the day ("Sunday night"). `previous` is the transcript before a pause.
    static func addressed(_ words: String, previous: String, paused: Bool) -> (Int, String)? {
        let ns = words as NSString
        var found = opening.matches(in: words, range: NSRange(location: 0, length: ns.length)).last?.range(at: 1)
        let start = (previous as NSString).length
        if found == nil, paused, !previous.isEmpty, words.hasPrefix(previous), start < ns.length {
            found = afterPause.firstMatch(in: words, options: .anchored,
                                          range: NSRange(location: start, length: ns.length - start))?.range(at: 1)
        }
        guard let r = found else { return nil }
        let after = ns.substring(from: r.location + r.length).trimmingCharacters(in: .whitespacesAndNewlines)
        let a = after as NSString
        if theDay.firstMatch(in: after, range: NSRange(location: 0, length: a.length)) != nil { return nil }
        return (r.location, after)
    }

    /// The words after the "Sunday" that starts at `at`, or nil if it isn't there (the
    /// transcript was rewritten); then the first "Sunday" near where it was.
    static func afterWake(_ words: String, at: Int) -> String? {
        let ns = words as NSString
        guard at <= ns.length else { return nil }
        let m = wake.firstMatch(in: words, options: .anchored, range: NSRange(location: at, length: ns.length - at))
            ?? wake.firstMatch(in: words, range: NSRange(location: max(0, at - 12), length: ns.length - max(0, at - 12)))
        guard let m else { return nil }
        return ns.substring(from: m.range.location + m.range.length).trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
