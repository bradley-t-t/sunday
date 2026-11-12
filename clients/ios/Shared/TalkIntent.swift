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

/// The Live Activity shown while Sunday is listening for its name.
struct ListeningAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        var mood: Mood
        var line: String
    }
}
