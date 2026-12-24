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

/// The Live Activity's Stop button. A LiveActivityIntent runs in the app's own process (iOS starts
/// it in the background if needed), so it can reach the live SundayContext directly.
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
