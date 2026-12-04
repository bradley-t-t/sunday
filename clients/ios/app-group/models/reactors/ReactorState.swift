import Foundation

/// What Sunday is doing, by the names ReactorParts.js draws.
enum ReactorState: String, Codable, Hashable, CaseIterable {
    case ready, name, you, thinking, working, talking, interrupt
    case yourTurn = "your-turn"
    case news
    case needsYou = "needs-you"
    case finished, trouble, offline
    case micOff = "mic-off"

    /// The state in words, for VoiceOver and the Live Activity.
    var words: String {
        switch self {
        case .ready: return "Ready"
        case .name: return "Heard its name"
        case .you: return "Listening"
        case .thinking: return "Thinking"
        case .working: return "Working"
        case .talking: return "Speaking"
        case .interrupt: return "Stopped"
        case .yourTurn: return "Your turn"
        case .news: return "Has news"
        case .needsYou: return "Needs you"
        case .finished: return "Finished"
        case .trouble: return "Something went wrong"
        case .offline: return "Out of reach"
        case .micOff: return "Mic off"
        }
    }
}
