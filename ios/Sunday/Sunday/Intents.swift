import AppIntents

/// The Action button (or the "Sunday" Vocal Shortcut) opens the app already listening.
struct TalkToSundayIntent: AppIntent {
    static let title: LocalizedStringResource = "Talk to Sunday"
    static let description = IntentDescription("Opens Sunday and starts listening.")
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        IntentBridge.shared.pending = .listen
        return .result()
    }
}

/// Ask Sunday a question in words from Shortcuts; the app opens and plays the answer.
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

struct SundayShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: TalkToSundayIntent(),
                    phrases: ["Talk to \(.applicationName)", "Open \(.applicationName)"],
                    shortTitle: "Talk to Sunday",
                    systemImageName: "mic.fill")
        AppShortcut(intent: AskSundayIntent(),
                    phrases: ["Ask \(.applicationName)"],
                    shortTitle: "Ask Sunday",
                    systemImageName: "text.bubble")
    }
}

@MainActor
final class IntentBridge: ObservableObject {
    enum Pending: Equatable { case listen, ask(String) }
    static let shared = IntentBridge()
    @Published var pending: Pending?
}
