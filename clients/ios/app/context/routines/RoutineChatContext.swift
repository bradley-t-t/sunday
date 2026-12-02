import Foundation

/// The conversation about one routine (or "new", the one being made), kept on the Pi.
@MainActor
final class RoutineChatContext: ObservableObject {
    let id: String
    @Published var messages: [SundayClient.RoutineMessage] = []
    @Published var sending = false
    @Published var error: String?
    /// Called when an answer made a change.
    var onChanged: () -> Void = {}

    init(id: String) { self.id = id }

    func load(reset: Bool = false) async {
        do { messages = try await SundayClient().routineThread(id, reset: reset) } catch {
            Log.failed("reading a routine's conversation", error)
        }
    }

    /// Sends one message. Returns whether it made a change.
    @discardableResult
    func send(_ text: String) async -> Bool {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !sending else { return false }
        sending = true
        error = nil
        messages.append(.init(mine: true, text: text))
        defer { sending = false }
        do {
            let got = try await SundayClient().routineChat(id, text: text)
            messages = got.thread.isEmpty ? messages + [.init(mine: false, text: got.reply)] : got.thread
            if got.changed { onChanged() }
            if got.changed, id == "new" { messages.append(.init(mine: false, text: "It's in your list now.")) }
            return got.changed
        } catch {
            self.error = SundayClient.message(error)
            return false
        }
    }
}
