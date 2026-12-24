import Foundation

/// All the words of one recognition task. Apple doesn't say whether the results after an utterance run on
/// from it or begin again without it, so this takes either.
struct Transcript {
    private(set) var text = ""
    /// The newest result, the words before it, and when in the audio it ends: 0 when iOS gave no times, as
    /// it may in partial results.
    private var words = "", before = "", end: TimeInterval = 0
    /// The recognizer marked the newest result as the end of an utterance.
    private var isOver = false
    /// The last stretch that ended, and whether the results since then begin after it.
    private var last: (words: String, before: String, end: TimeInterval)?
    private var beginsAgain = false

    mutating func take(_ new: String, from start: TimeInterval, to newEnd: TimeInterval, isOver newIsOver: Bool) {
        let old = Self.split(words), now = Self.split(new)
        let begins: Bool
        // Times can say it begins again, never that it doesn't: doubled words can be deleted, lost ones are gone.
        if end > 0, newEnd > 0, start > end {
            begins = true
        } else if isOver {
            // Running on, it still has most of the utterance's words.
            begins = old.filter(now.contains).count * 2 < old.count || now.count * 2 < old.count
        } else {
            // A correction never drops most of the words, except into digits.
            begins = now.count * 2 < old.count && !new.contains(where: \.isNumber)
        }
        if isOver || begins {
            last = (words, before, end)
            beginsAgain = begins
        } else if let last, last.end > 0, newEnd > 0, start > last.end {
            beginsAgain = true
        }
        if let last { before = beginsAgain ? Self.join(last.before, last.words) : last.before }
        (words, end, isOver) = (new, newEnd, newIsOver)
        text = Self.join(before, new)
    }

    private static func join(_ a: String, _ b: String) -> String { a.isEmpty ? b : a + " " + b }

    private static func split(_ text: String) -> [String] {
        text.lowercased().split { !$0.isLetter && !$0.isNumber && $0 != "'" && $0 != "’" }.map(String.init)
    }
}
