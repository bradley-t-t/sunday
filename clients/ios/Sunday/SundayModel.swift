import Foundation
import SwiftUI

struct Exchange: Identifiable, Codable {
    var id = UUID()
    var asked: String
    var when = Date()
    var status: Status = .waiting
    var note: String?
    var said: String?

    enum Status: String, Codable { case waiting, speaking, done, failed }
}

/// The app's state: the conversation, what's playing, and the questions in flight.
@MainActor
final class SundayModel: ObservableObject {
    @Published var history: [Exchange] = []
    @Published var speaking = false
    @Published var busy = false
    @Published var error: String?

    let listener = Listener()
    private let player = Player()
    private var replays: [UUID: [Data]] = [:]
    private var current: Task<Void, Never>?

    private static var saved: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("history.json")
    }

    init() {
        if let data = try? Data(contentsOf: Self.saved),
           let old = try? JSONDecoder().decode([Exchange].self, from: data) {
            history = old.map { var e = $0; if e.status == .waiting || e.status == .speaking { e.status = .failed; e.note = "Interrupted" }; return e }
        }
        player.onChange = { [weak self] playing in self?.speaking = playing }
    }

    private func save() {
        let keep = Array(history.suffix(200))
        if let data = try? JSONEncoder().encode(keep) { try? data.write(to: Self.saved, options: .atomic) }
    }

    private func update(_ id: UUID, _ change: (inout Exchange) -> Void) {
        guard let i = history.firstIndex(where: { $0.id == id }) else { return }
        change(&history[i])
        save()
    }

    /// Asks Sunday and plays the answer as it arrives, the same way the streaming shortcut does.
    func ask(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        stopSpeaking()
        error = nil
        let exchange = Exchange(asked: text)
        history.append(exchange)
        save()
        let id = exchange.id
        busy = true
        current = Task {
            let client = SundayClient()
            let sid = String(UInt64.random(in: 100_000_000...999_999_999_999))
            var pieces: [Data] = []
            do {
                let first = try await client.start(sid, text: text)
                pieces.append(first)
                update(id) { $0.status = .speaking }
                player.enqueue(first)
                while !Task.isCancelled, let wav = try await client.next(sid) {
                    pieces.append(wav)
                    player.enqueue(wav)
                }
                await player.drain()
                replays[id] = pieces
                update(id) { $0.status = .done }
            } catch {
                if !pieces.isEmpty { replays[id] = pieces }
                let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
                update(id) { $0.status = Task.isCancelled ? .done : .failed; if !Task.isCancelled { $0.note = message } }
                if !Task.isCancelled { self.error = message }
            }
            busy = false
        }
    }

    func canReplay(_ id: UUID) -> Bool { replays[id] != nil }

    func replay(_ id: UUID) {
        guard let pieces = replays[id] else { return }
        stopSpeaking()
        pieces.forEach(player.enqueue)
    }

    func stopSpeaking() {
        current?.cancel()
        current = nil
        player.stop()
        busy = false
    }

    func startListening() async {
        stopSpeaking()
        await listener.start()
        if let p = listener.problem { error = p }
    }

    func finishListening() async {
        let heard = await listener.stop()
        if !heard.isEmpty { ask(heard) }
    }

    /// Listens without a held button (the Action button): stops after a pause in speech.
    func listenHandsFree() async {
        await startListening()
        guard listener.listening else { return }
        var last = ""
        var quiet = 0.0
        let started = Date()
        while listener.listening {
            try? await Task.sleep(for: .milliseconds(200))
            let now = listener.transcript
            if now != last { last = now; quiet = 0 } else { quiet += 0.2 }
            if (!now.isEmpty && quiet >= 1.6) || (now.isEmpty && Date().timeIntervalSince(started) > 8) { break }
        }
        await finishListening()
    }

    /// The driving briefing, read now whether or not CarPlay armed it.
    func briefing() {
        stopSpeaking()
        error = nil
        let exchange = Exchange(asked: "Briefing")
        history.append(exchange)
        save()
        let id = exchange.id
        busy = true
        current = Task {
            let client = SundayClient()
            do {
                let said = try await client.briefingText()
                update(id) { $0.said = said; $0.status = .speaking }
                let wav = try await client.briefingAudio()
                replays[id] = [wav]
                player.enqueue(wav)
                await player.drain()
                update(id) { $0.status = .done }
            } catch {
                let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
                update(id) { $0.status = .failed; $0.note = message }
                self.error = message
            }
            busy = false
        }
    }

    func clearHistory() {
        history.removeAll()
        replays.removeAll()
        save()
    }
}
