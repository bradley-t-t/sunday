import ActivityKit
import AppIntents

/// One step for the Action button, the Control Center control, a widget, or the "Sunday"
/// Vocal Shortcut: open Sunday already listening.
struct TalkToSundayIntent: AppIntent {
    static let title: LocalizedStringResource = "Talk to Sunday"
    static let description = IntentDescription("Opens Sunday and starts listening.")
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        SharedStore.requestListen()
        #if SUNDAY_APP
        IntentBridge.shared.pending = .listen
        #endif
        return .result()
    }
}

/// The Stop button on the Live Activity: the same stop as the app's own Stop button, so the mic
/// goes back to waiting for "Sunday" (or closes, with Always Listen off).
/// A LiveActivityIntent runs in the app's own process (iOS starts the app in the background if
/// it isn't running), so it reaches the app's live SundayContext directly.
struct StopSundayIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Stop Sunday"
    static let description = IntentDescription("Stops Sunday talking.")

    @MainActor
    func perform() async throws -> some IntentResult {
        #if SUNDAY_APP
        SundayContext.running?.stopSpeaking(resume: true)
        #endif
        return .result()
    }
}

/// The Live Activity shown while Sunday is listening for its name.
struct ListeningAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        var mood: Mood
        var line: String
        /// The second line: a hint while waiting, the reply while speaking.
        var detail: String = ""
        /// The question being answered, while thinking or speaking.
        var said: String = ""
    }
}

extension ListeningAttributes.ContentState {
    /// A state sent before detail and said existed still decodes.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        mood = try c.decode(Mood.self, forKey: .mood)
        line = try c.decode(String.self, forKey: .line)
        detail = try c.decodeIfPresent(String.self, forKey: .detail) ?? ""
        said = try c.decodeIfPresent(String.self, forKey: .said) ?? ""
    }
}
