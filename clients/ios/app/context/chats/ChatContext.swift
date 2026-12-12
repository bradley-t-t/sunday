import Foundation
import Observation

/// The chat screen's state: the saved chats, the open one, and the reply being written. A private
/// chat's lines are only ever here.
@MainActor
@Observable
final class ChatContext {
    private(set) var chats: [ChatEntry] = []
    /// The open chat's lines, oldest first.
    private(set) var lines: [ChatLine] = []
    /// The saved chat that is open, "" for a new or a private one.
    private(set) var openID = ""
    private(set) var isPrivate = false
    private(set) var status = ChatStatus.waking
    private(set) var isWriting = false

    @ObservationIgnored private let client = ChatClient()
    @ObservationIgnored private var reply = ""
    @ObservationIgnored private var following: Task<Void, Never>?

    /// Tries in a row at a reply's stream before it counts as out of reach.
    private static let tries = 15

    var title: String {
        if isPrivate { return "Private Chat" }
        return chats.first { $0.id == openID }?.title ?? "New Chat"
    }

    var steps: [String] { lines.flatMap(\.steps) }
    var files: [String] {
        var seen = Set<String>()
        return lines.flatMap(\.files).filter { seen.insert($0).inserted }
    }

    /// Reads the chats and gets the model ready, as the screen comes up.
    func start() async {
        await refresh()
        guard !isWriting else { return }
        do {
            for try await (_, event) in client.events(try await client.wake(), after: 0) {
                if case .status(let now) = event { status = now }
                if case .error = event { status = .unreachable }
            }
        } catch {
            guard !Task.isCancelled else { return }
            Log.failed("waking the chat", error)
            status = .unreachable
        }
    }

    private func refresh() async {
        do { chats = try await client.list() } catch { Log.failed("reading the chats", error) }
    }

    func startOver(private isPrivate: Bool) {
        stop()
        openID = ""
        lines = []
        self.isPrivate = isPrivate
    }

    func open(_ id: String) async {
        guard id != openID else { return }
        do {
            guard let saved = try await client.open(id) else { return await refresh() }
            startOver(private: false)
            openID = id
            lines = saved
        } catch { Log.failed("opening a chat", error) }
    }

    func delete(_ id: String) async {
        if id == openID { startOver(private: false) }
        chats.removeAll { $0.id == id }
        do { chats = try await client.delete(id) } catch {
            Log.failed("deleting a chat", error)
            await refresh()
        }
    }

    func file(_ path: String) async -> URL? {
        do { return try await client.file(path, of: openID) } catch {
            Log.failed("opening a chat's file", error)
            return nil
        }
    }

    func send(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isWriting else { return }
        let before = lines
        lines += [ChatLine(who: .you, text: text), ChatLine(who: .sunday)]
        isWriting = true
        following = Task {
            do {
                reply = isPrivate ? try await client.sendPrivately(text, after: before) : try await client.send(text, in: openID)
                // Stopped while the message was on its way.
                if Task.isCancelled { try? await client.stop(reply); return }
                try await follow()
            } catch {
                guard !Task.isCancelled else { return }
                Log.failed("a chat's reply", error)
                finish(.unreachable)
            }
        }
    }

    /// Follows the reply to its end. A stream that breaks (the phone slept, or changed networks) is
    /// picked up where it left off.
    private func follow() async throws {
        var seen = 0, misses = 0
        while !Task.isCancelled {
            do {
                for try await (number, event) in client.events(reply, after: seen) {
                    seen = number
                    misses = 0
                    if take(event) { return }
                }
            } catch SundayClient.Failure.missing {
                return await recover()
            } catch {
                if misses + 1 >= Self.tries { throw error }
            }
            if Task.isCancelled { return }
            misses += 1
            if misses >= Self.tries { return finish(.unreachable) }
            try? await Task.sleep(for: .seconds(min(misses, 4)))
        }
    }

    /// The Core no longer holds the reply: a saved chat has it, and a private one lost it.
    private func recover() async {
        guard !isPrivate, !openID.isEmpty, let saved = try? await client.open(openID), !Task.isCancelled else { return finish(.failed) }
        lines = saved
        finish()
    }

    /// Takes in one event and says whether it was the last.
    private func take(_ event: ChatEvent) -> Bool {
        guard !lines.isEmpty else { return true }
        let last = lines.count - 1
        switch event {
        case .chat(let id, let title):
            openID = id
            chats.removeAll { $0.id == id }
            chats.insert(ChatEntry(id: id, title: title, updated: Date().timeIntervalSince1970 * 1000), at: 0)
        case .status(let now): status = now
        case .token(let text): lines[last].text += text
        case .step(let step): lines[last].steps.append(step)
        case .file(let file): lines[last].files.append(file)
        case .done: finish(); return true
        case .error(let why): finish(why); return true
        }
        return false
    }

    private func finish(_ trouble: ChatLine.Trouble? = nil) {
        isWriting = false
        reply = ""
        following = nil
        if trouble == .unreachable { status = .unreachable }
        guard let line = lines.last, line.who == .sunday else { return }
        if let trouble { lines[lines.count - 1].trouble = trouble }
        else if line.text.isEmpty, line.steps.isEmpty { lines.removeLast() }
    }

    /// Ends the reply being written. What it has said so far stays.
    func stop() {
        guard isWriting else { return }
        let stopped = reply
        following?.cancel()
        finish()
        if !stopped.isEmpty {
            Task { do { try await client.stop(stopped) } catch { Log.failed("stopping a reply", error) } }
        }
    }
}
