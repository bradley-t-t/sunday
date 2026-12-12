import Foundation

/// One chat as the list shows it.
struct ChatEntry: Decodable, Identifiable, Equatable {
    let id: String
    let title: String
    /// Milliseconds since 1970.
    let updated: Double
    let isPrivate: Bool
    /// A reply is being written in it.
    let isWriting: Bool

    private enum CodingKeys: String, CodingKey {
        case id, title, updated, isPrivate = "private", isWriting = "writing"
    }

    var date: Date { Date(timeIntervalSince1970: updated / 1000) }
}

/// One side of a chat: what the owner wrote, or Sunday's reply with the steps it took, the files
/// it wrote and what went wrong.
struct ChatLine: Identifiable, Equatable {
    enum Who: String { case you, sunday }
    enum Trouble: String {
        case unreachable, failed

        var words: String {
            switch self {
            case .unreachable: return "Sunday is out of reach right now. The computer she runs on may be asleep or off."
            case .failed: return "Something went wrong with that one. Try it again."
            }
        }
    }

    static let core = "core"

    let id = UUID()
    let who: Who
    var text = ""
    var steps: [String] = []
    var files: [String] = []
    /// Where it was written. Its files are there.
    var place = Self.core
    var trouble: Trouble?
}

extension ChatLine {
    /// A line of the Core's JSON, or nil for one that isn't a line.
    init?(json: [String: Any]) {
        guard let who = Loose.string(json["who"]).flatMap(Who.init) else { return nil }
        self.who = who
        text = json["text"] as? String ?? ""
        steps = json["steps"] as? [String] ?? []
        files = json["files"] as? [String] ?? []
        place = Loose.string(json["place"]) ?? Self.core
        trouble = Loose.string(json["trouble"]).map { Trouble(rawValue: $0) ?? .failed }
    }
}

/// One thing that happened while a reply was being written.
enum ChatEvent: Equatable {
    case chat(id: String, title: String)
    case status(ChatStatus)
    case token(String)
    case step(String)
    case file(String)
    case done
    case error(ChatLine.Trouble)

    init?(json: [String: Any]) {
        let text = json["text"] as? String ?? ""
        switch Loose.string(json["type"]) {
        case "chat": self = .chat(id: Loose.string(json["id"]) ?? "", title: Loose.string(json["title"]) ?? "")
        case "status": self = .status(Loose.string(json["status"]).flatMap(ChatStatus.init) ?? .ready)
        case "token": self = .token(text)
        case "step": self = .step(text)
        case "file": self = .file(text)
        case "done": self = .done
        case "error": self = .error(Loose.string(json["why"]).flatMap(ChatLine.Trouble.init) ?? .failed)
        default: return nil
        }
    }
}

enum ChatStatus: String {
    case ready, waking, unreachable

    var words: String {
        switch self {
        case .ready: return "Ready"
        case .waking: return "Waking Up"
        case .unreachable: return "Out of Reach"
        }
    }
}
