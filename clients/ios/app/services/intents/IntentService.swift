import AppIntents

// "Talk to Sunday" (TalkToSundayIntent) lives in app-group/, so the Control Center control and
// the widgets can run it too.

/// Ask Sunday a question in words from Shortcuts; the app opens and says the answer.
struct AskSundayIntent: AppIntent {
    static let title: LocalizedStringResource = "Ask Sunday"
    static let description = IntentDescription("Opens Sunday and asks the question you give it.")
    static let openAppWhenRun = true

    @Parameter(title: "Question")
    var question: String

    @MainActor
    func perform() async throws -> some IntentResult {
        IntentBridge.shared.pending = .ask(question)
        return .result()
    }
}

/// Opens Sunday with the mic waiting for "Sunday" (for an automation, e.g. when CarPlay connects).
struct ListenForSundayIntent: AppIntent {
    static let title: LocalizedStringResource = "Listen for Sunday"
    static let description = IntentDescription("Opens Sunday and keeps the mic open for the word “Sunday”.")
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        IntentBridge.shared.pending = .wake
        return .result()
    }
}

struct SundayShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: TalkToSundayIntent(),
                    phrases: ["Talk to \(.applicationName)", "Open \(.applicationName)"],
                    shortTitle: "Talk to Sunday",
                    systemImageName: "waveform")
        AppShortcut(intent: AskSundayIntent(),
                    phrases: ["Ask \(.applicationName)"],
                    shortTitle: "Ask Sunday",
                    systemImageName: "text.bubble")
        AppShortcut(intent: ListenForSundayIntent(),
                    phrases: ["Listen for \(.applicationName)"],
                    shortTitle: "Listen for Sunday",
                    systemImageName: "ear")
        AppShortcut(intent: RunTruckRoutineIntent(),
                    phrases: ["Run the \(.applicationName) truck routine"],
                    shortTitle: "Truck Routine",
                    systemImageName: "car")
    }
}

@MainActor
final class IntentBridge: ObservableObject {
    enum Pending: Equatable { case listen, wake, ask(String), followUp(Int, tapped: Date) }
    static let shared = IntentBridge()
    @Published var pending: Pending?
}
