import Foundation
import Observation
import UIKit

/// The chat screen's state: the chats, which are the Core's and the same on every device, the open one,
/// and the reply being written in it. A reply goes on without the phone, and is picked up again when its
/// chat is opened.
@MainActor
@Observable
final class ChatContext {
    private(set) var chats: [ChatEntry] = []
    /// The open chat's lines, oldest first.
    private(set) var lines: [ChatLine] = []
    /// The chat that is open, "" for a new one.
    private(set) var openID = ""
    private(set) var isPrivate = false
    private(set) var status = ChatStatus.waking
    private(set) var isWriting = false

    @ObservationIgnored private let client = ChatClient()
    /// The open chat's reply, once the Core has taken the message.
    @ObservationIgnored private var reply: Task<String, Error>?
    @ObservationIgnored private var following: Task<Void, Never>?

    /// Tries in a row at a reply's stream before it counts as out of reach.
    private static let tries = 15

    var title: String {
        chats.first { $0.id == openID }?.title ?? (isPrivate ? "New Private Chat" : "New Chat")
    }

    var steps: [String] { lines.flatMap(\.steps) }
    var files: [String] {
        var seen = Set<String>()
        return lines.flatMap(\.files).filter { seen.insert($0).inserted }
    }

    /// Whether a file can be shown here: only the Core hands its files over.
    func canOpen(_ file: String) -> Bool { lines.contains { $0.place == ChatLine.core && $0.files.contains(file) } }

    /// Takes in what happened on other devices while the app was away.
    func catchUp() async {
        await refresh()
        let id = openID
        guard !id.isEmpty, !isWriting else { return }
        do {
            let saved = try await client.open(id)
            guard id == openID, !isWriting else { return }
            guard let saved else { return startOver(private: isPrivate) }
            if saved.lines.count != lines.count || !saved.reply.isEmpty { show(saved.lines, reply: saved.reply) }
        } catch { Log.failed("catching up on a chat", error) }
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

    func refresh() async {
        do { chats = try await client.list() } catch { Log.failed("reading the chats", error) }
    }

    func startOver(private isPrivate: Bool) {
        leave()
        openID = ""
        lines = []
        self.isPrivate = isPrivate
    }

    /// Stops following the reply being written, which goes on without the phone.
    private func leave() {
        following?.cancel()
        following = nil
        reply = nil
        isWriting = false
    }

    func open(_ id: String) async {
        guard id != openID else { return }
        do {
            guard let saved = try await client.open(id) else { return await refresh() }
            startOver(private: chats.first { $0.id == id }?.isPrivate ?? false)
            openID = id
            show(saved.lines, reply: saved.reply)
        } catch { Log.failed("opening a chat", error) }
    }

    /// `reply` is the one still being written, "" for none. It is followed from its start, so its line
    /// starts empty.
    private func show(_ saved: [ChatLine], reply: String) {
        lines = saved
        guard !reply.isEmpty else { return }
        var line = ChatLine(who: .sunday)
        if let last = lines.last, last.who == .sunday {
            line.place = last.place
            lines.removeLast()
        }
        lines.append(line)
        follow(Task { reply })
    }

    func delete(_ id: String) async {
        if id == openID { startOver(private: isPrivate) }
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
        lines += [ChatLine(who: .you, text: text), ChatLine(who: .sunday)]
        let (id, isPrivate) = (openID, isPrivate)
        // A task of its own, so leaving the chat doesn't call back a message on its way, and iOS gives
        // it time to arrive when the app is left right after.
        follow(Task {
            let time = UIApplication.shared.beginBackgroundTask()
            defer { UIApplication.shared.endBackgroundTask(time) }
            return try await client.send(text, in: id, private: isPrivate)
        })
    }

    private func follow(_ reply: Task<String, Error>) {
        self.reply = reply
        isWriting = true
        following = Task {
            do {
                try await events(of: try await reply.value)
            } catch {
                guard !Task.isCancelled else { return }
                Log.failed("a chat's reply", error)
                finish(.unreachable)
            }
        }
    }

    /// Follows the reply to its end. A stream that breaks (the phone slept, or changed networks) is
    /// picked up where it left off.
    private func events(of reply: String) async throws {
        var seen = 0, misses = 0
        while !Task.isCancelled {
            do {
                for try await (number, event) in client.events(reply, after: seen) {
                    guard !Task.isCancelled else { return }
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

    /// The Core no longer holds the reply, so it is over and the chat has it.
    private func recover() async {
        guard !openID.isEmpty else { return finish(.failed) }
        do {
            let saved = try await client.open(openID)
            guard !Task.isCancelled else { return }
            guard let saved else { return startOver(private: isPrivate) }      // deleted on another device
            lines = saved.lines
            finish()
        } catch {
            if !Task.isCancelled { finish(.failed) }
        }
    }

    /// Takes in one event and says whether it was the last.
    private func take(_ event: ChatEvent) -> Bool {
        guard !lines.isEmpty else { return true }
        let last = lines.count - 1
        switch event {
        case .chat(let id, let title):
            openID = id
            chats.removeAll { $0.id == id }
            chats.insert(ChatEntry(id: id, title: title, updated: Date().timeIntervalSince1970 * 1000,
                                   isPrivate: isPrivate, isWriting: true), at: 0)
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
        reply = nil
        following = nil
        if trouble == .unreachable { status = .unreachable }
        guard let line = lines.last, line.who == .sunday else { return }
        if let trouble { lines[lines.count - 1].trouble = trouble }
        else if line.text.isEmpty, line.steps.isEmpty { lines.removeLast() }
    }

    /// Ends the reply being written. What it has said so far stays.
    func stop() {
        guard isWriting, let stopped = reply else { return }
        following?.cancel()
        finish()
        Task { do { try await client.stop(try await stopped.value) } catch { Log.failed("stopping a reply", error) } }
    }
}
