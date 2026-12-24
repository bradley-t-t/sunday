import Foundation

/// Saved as JSON: a new field must be optional or use decodeIfPresent in init(from:), or old
/// saved snapshots won't decode.
struct StatusSnapshot: Codable, Equatable {
    var piOnline = false
    var lastAnswer: String?
    var lastAnswerAt: Date?
    /// From the app: how many things need the owner, how many are being worked on, and how many
    /// routines failed their last run.
    var needsYou: Int = 0
    var working: Int = 0
    var failingRoutines: Int = 0
    /// Up to four lines for the medium widget: needs first, then working, failed, next.
    var rows: [WidgetRow] = []
    /// The routine that runs next with when ("Speech audit in 7m"), "" when none.
    var nextRoutine: String = ""

    static let sample = StatusSnapshot(piOnline: true,
                                       lastAnswer: "The truck was locked at 7:40 PM, from your last command.",
                                       lastAnswerAt: Date().addingTimeInterval(-600))

    /// Reads the Pi's /car/status JSON.
    static func parse(_ data: Data, keeping old: StatusSnapshot?) -> StatusSnapshot {
        var s = old ?? StatusSnapshot()
        guard let json = Loose.object(data) else { return s }
        s.piOnline = Loose.bool(json["ok"]) ?? false
        if let last = json["last_answer"] as? [String: Any], let said = Loose.string(last["said"]),
           let when = Loose.date(last["at"]), s.lastAnswerAt == nil || when > s.lastAnswerAt! {
            s.lastAnswer = said
            s.lastAnswerAt = when
        }
        return s
    }
}

extension StatusSnapshot {
    /// A snapshot saved before a field existed still decodes, with that field at its default.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        piOnline = try c.decodeIfPresent(Bool.self, forKey: .piOnline) ?? false
        lastAnswer = try c.decodeIfPresent(String.self, forKey: .lastAnswer)
        lastAnswerAt = try c.decodeIfPresent(Date.self, forKey: .lastAnswerAt)
        needsYou = try c.decodeIfPresent(Int.self, forKey: .needsYou) ?? 0
        working = try c.decodeIfPresent(Int.self, forKey: .working) ?? 0
        failingRoutines = try c.decodeIfPresent(Int.self, forKey: .failingRoutines) ?? 0
        rows = try c.decodeIfPresent([WidgetRow].self, forKey: .rows) ?? []
        nextRoutine = try c.decodeIfPresent(String.self, forKey: .nextRoutine) ?? ""
    }
}

/// One line of the medium widget. `kind` is "needs", "working", "failed" or "next".
struct WidgetRow: Codable, Hashable {
    var title: String
    var side: String
    var kind: String
}
