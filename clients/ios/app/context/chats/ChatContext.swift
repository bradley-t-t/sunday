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
    /// The private chats: `new` until they are given a passphrase, `unknown` until the Core has said.
    enum Lock { case unknown, new, locked, open }
    var lock: Lock { key != nil ? .open : vault.map { $0 == nil ? .new : .locked } ?? .unknown }
    /// Their lock, once the Core has said, nil inside when they have none yet.
    private var vault: ChatVault??
    /// What opens them, held only here and only while they are open.
    private var key: Data?
    /// What the open chat's reply is doing. Set only as it changes, so reading it isn't reading every word.
    private(set) var activity = Activity.resting
    /// The models to choose from, empty until the Core has sent them.
    private(set) var models: [ChatModel] = []
    /// The id of the chosen model, which an open chat brings with it.
    private var modelID = UserDefaults.standard.string(forKey: modelKey)
    /// How the computer the local model runs on is.
    private var computer = ChatStatus.waking
    /// The Core itself doesn't answer.
    private var isAway = false

    enum Activity {
        case resting
        /// Writing, with no word yet.
        case thinking
        case writing
    }

    private static let modelKey = "chat-model"

    @ObservationIgnored private let client = ChatClient()
    /// The open chat's reply, once the Core has taken the message.
    @ObservationIgnored private var reply: Task<String, Error>?
    @ObservationIgnored private var following: Task<Void, Never>?
    @ObservationIgnored private var waking: Task<Void, Never>?
    /// The chat picked last, until it is open.
    @ObservationIgnored private var opening = ""

    /// Tries in a row at a reply's stream before it counts as out of reach.
    private static let tries = 15

    var title: String {
        chats.first { $0.id == openID }?.title ?? (isPrivate ? "New Private Chat" : "New Chat")
    }

    var isWriting: Bool { activity != .resting }

    /// What the next message goes to: the chosen model, or the local one in Private Mode and when the
    /// chosen one isn't in the list.
    var model: ChatModel? {
        let local = models.first(where: \.isLocal)
        return isPrivate ? local : models.first { $0.id == modelID } ?? local
    }

    /// The model to ask the Core for. A chat's own is asked for before the list has been read.
    private var asked: String? { model?.id ?? (isPrivate ? nil : modelID) }

    /// A model that doesn't run on the owner's computer is ready whenever the Core is.
    var status: ChatStatus {
        if isAway { return .unreachable }
        return model?.isLocal == false ? .ready : computer
    }

    var canChooseModel: Bool { !isPrivate && models.count > 1 }

    /// Holds for the next message and for new chats from now on.
    func choose(_ model: ChatModel) {
        guard canChooseModel else { return }
        let before = self.model
        modelID = model.id
        UserDefaults.standard.set(model.id, forKey: Self.modelKey)
        wake(after: before)
    }

    /// Gets the local model ready when it takes over from another.
    private func wake(after before: ChatModel?) {
        guard let model, model.isLocal, model != before, !isWriting else { return }
        waking?.cancel()
        waking = Task { await wake() }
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
            let saved = try await client.open(id, key: key)
            guard id == openID, !isWriting else { return }
            guard let saved else { return startOver(private: isPrivate) }
            if !saved.reply.isEmpty || placed(saved.lines) != lines { show(saved.lines, reply: saved.reply, by: saved.model) }
        } catch { Log.failed("catching up on a chat", error) }
    }

    /// Reads the chats and gets the model ready, as the screen comes up.
    func start() async {
        await refresh()
        if !isWriting { await wake() }
    }

    private func wake() async {
        let asked = asked
        let isLocal = isLocal(asked)
        do {
            let reply = try await client.wake(model: asked)
            isAway = false
            for try await (_, event) in client.events(reply, after: 0) where isLocal {
                if case .status(let now) = event { computer = now }
                if case .error = event { computer = .unreachable }
            }
        } catch {
            guard !Task.isCancelled else { return }
            Log.failed("waking the chat", error)
            isAway = true
        }
    }

    /// A model that isn't in the list, or a line without one, is the local one.
    private func isLocal(_ id: String?) -> Bool { models.first { $0.id == id }?.isLocal ?? true }

    func refresh() async {
        let own = key
        do {
            let read = try await client.list(key: own)
            guard own == key else { return }        // opened or locked meanwhile, which asks again
            (chats, models) = (read.chats, read.models)
            vault = .some(read.vault)
            isAway = false
            if let own, read.vault?.opens(with: own) != true { relock() }
        } catch {
            guard !Task.isCancelled else { return }
            Log.failed("reading the chats", error)
            isAway = true
        }
    }

    /// Opens the private chats, or gives them their lock when they have none. Returns what went wrong, in words.
    func unlock(_ passphrase: String) async -> String? {
        do {
            if vault == .some(nil) {
                let made = try await ChatVault.make(passphrase)
                guard try await client.make(made.vault, key: made.key) else {
                    await refresh()       // made on another device meanwhile
                    return "These chats already have a passphrase."
                }
                vault = made.vault
                await opened(made.key)
            } else if case .some(.some(let vault)) = vault {
                guard let key = try await vault.unlock(passphrase) else { return "That isn't the passphrase." }
                await opened(key)
            }
            if let key { ChatFaceKey.keep(key) }
            return nil
        } catch {
            Log.failed("opening the private chats", "\(type(of: error))")
            return "Sunday couldn't be reached. Try again."
        }
    }

    /// Opens them with the key this phone keeps behind Face ID.
    func unlockWithFace() async -> Bool {
        guard let kept = await ChatFaceKey.read(), case .some(.some(let vault)) = vault else { return false }
        guard vault.opens(with: kept) else {
            ChatFaceKey.forget()
            return false
        }
        await opened(kept)
        return true
    }

    private func opened(_ key: Data) async {
        // Left, or put in the background, while the passphrase was being worked out.
        guard isPrivate, UIApplication.shared.applicationState != .background else { return }
        self.key = key
        await refresh()
    }

    /// Forgets the private chats' key and everything read with it. A reply being written goes on without the phone.
    func relock() {
        guard key != nil else { return }
        key = nil
        chats.removeAll(where: \.isPrivate)
        client.forgetFiles()
        if isPrivate { clear(private: true) }
    }

    func startOver(private isPrivate: Bool) {
        if !isPrivate { relock() }
        let before = model
        clear(private: isPrivate)
        modelID = UserDefaults.standard.string(forKey: Self.modelKey)
        wake(after: before)
    }

    private func clear(private isPrivate: Bool) {
        leave()
        opening = ""
        openID = ""
        lines = []
        self.isPrivate = isPrivate
    }

    /// Stops following the reply being written, which goes on without the phone.
    private func leave() {
        following?.cancel()
        following = nil
        reply = nil
        activity = .resting
    }

    func open(_ id: String) async {
        opening = id
        guard id != openID else { return }
        do {
            let saved = try await client.open(id, key: key)
            guard id == opening else { return }
            guard let saved else { return await refresh() }
            let before = model
            clear(private: chats.first { $0.id == id }?.isPrivate ?? false)
            openID = id
            modelID = saved.model
            show(saved.lines, reply: saved.reply, by: saved.model)
            wake(after: before)
        } catch { Log.failed("opening a chat", error) }
    }

    /// `reply` is the one still being written by `model`, "" for none. It is followed from its start, so
    /// its line starts empty.
    private func show(_ saved: [ChatLine], reply: String, by model: String?) {
        guard !reply.isEmpty else { return lines = placed(saved) }
        var saved = saved
        var line = ChatLine(who: .sunday, model: model)
        if let last = saved.last, last.who == .sunday {
            line.place = last.place
            line.model = last.model ?? model
            saved.removeLast()
        }
        lines = placed(saved + [line], before: 2)
        follow(Task { reply })
    }

    /// Lines read again, each with the id of the line it takes the place of, so only what is new looks new.
    /// A message refused as busy is only on the phone: it stays where it was, before the last `before` lines.
    private func placed(_ read: [ChatLine], before: Int = 0) -> [ChatLine] {
        var read = read, ids = lines.map(\.id)
        let refused = lines.indices.dropFirst().filter { lines[$0].trouble == .busy }
        for i in refused.reversed() { ids.removeSubrange(i - 1...i) }
        for (i, id) in zip(read.indices, ids) { read[i].id = id }
        for i in read.indices { read[i].trouble = read[i].trouble.map { shown($0, by: read[i].model) } }
        for i in refused { read.insert(contentsOf: lines[i - 1...i], at: max(0, min(i - 1, read.count - before))) }
        return read
    }

    func delete(_ id: String) async {
        if id == openID { startOver(private: isPrivate) }
        chats.removeAll { $0.id == id }
        do { chats = try await client.delete(id, key: key) } catch {
            Log.failed("deleting a chat", error)
            await refresh()
        }
    }

    func file(_ path: String) async -> URL? {
        do { return try await client.file(path, of: openID, key: key) } catch {
            Log.failed("opening a chat's file", error)
            return nil
        }
    }

    func send(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isWriting else { return }
        let (id, isPrivate, model, key) = (openID, isPrivate, asked, isPrivate ? key : nil)
        lines += [ChatLine(who: .you, text: text), ChatLine(who: .sunday, model: model)]
        // A task of its own, so leaving the chat doesn't call back a message on its way, and iOS gives
        // it time to arrive when the app is left right after.
        follow(Task {
            let time = UIApplication.shared.beginBackgroundTask()
            defer { UIApplication.shared.endBackgroundTask(time) }
            return try await client.send(text, in: id, private: isPrivate, key: key, model: model)
        })
    }

    private func follow(_ reply: Task<String, Error>) {
        self.reply = reply
        activity = .thinking
        following = Task {
            do {
                let id = try await reply.value
                isAway = false
                try await events(of: id)
            } catch SundayClient.Failure.server(409) {
                if !Task.isCancelled { finish(.busy) }
            } catch {
                guard !Task.isCancelled else { return }
                Log.failed("a chat's reply", error)
                isAway = true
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
            if misses >= Self.tries {
                isAway = true
                return finish(.unreachable)
            }
            try? await Task.sleep(for: .seconds(min(misses, 4)))
        }
    }

    /// The Core no longer holds the reply, so it is over and the chat has it.
    private func recover() async {
        guard !openID.isEmpty else { return finish(.failed) }
        do {
            let saved = try await client.open(openID, key: key)
            guard !Task.isCancelled else { return }
            guard let saved else { return startOver(private: isPrivate) }      // deleted on another device
            lines = placed(saved.lines)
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
        case .status(let now): if isLocal(lines[last].model) { computer = now }
        case .token(let text):
            lines[last].text += text
            if activity == .thinking, text.contains(where: { !$0.isWhitespace }) { activity = .writing }
        case .answer(let text):
            lines[last].text = ""
            return take(.token(text))
        case .step(let step): lines[last].steps.append(step)
        case .file(let file): lines[last].files.append(file)
        case .done: finish(); return true
        case .error(let why):
            if why == .unreachable, isLocal(lines[last].model) { computer = .unreachable }
            finish(why)
            return true
        }
        return false
    }

    private func shown(_ trouble: ChatLine.Trouble, by model: String?) -> ChatLine.Trouble {
        trouble == .unreachable && !isLocal(model) ? .unanswered : trouble
    }

    private func finish(_ trouble: ChatLine.Trouble? = nil) {
        activity = .resting
        reply = nil
        following = nil
        guard let line = lines.last, line.who == .sunday else { return }
        if let trouble { lines[lines.count - 1].trouble = shown(trouble, by: line.model) }
        else if line.trouble == nil, line.text.isEmpty, line.steps.isEmpty { lines.removeLast() }
    }

    /// Ends the reply being written. What it has said so far stays.
    func stop() {
        guard isWriting, let stopped = reply else { return }
        following?.cancel()
        finish()
        Task { do { try await client.stop(try await stopped.value) } catch { Log.failed("stopping a reply", error) } }
    }
}
