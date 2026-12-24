import Foundation
import Observation
import UIKit

/// What the owner says into the composer, taken down as words. Nothing here sends a message.
///
/// A call, the Live Activity's Stop, a spoken question, leaving the app or a recognizer that gives up ends it
/// without `finish`: `phase` goes to `off` with the words still in `words`, and `finish` then hands them over at
/// once. Closing the chat or opening another calls `cancel`.
@MainActor
@Observable
final class DictationContext {
    enum Phase { case off, opening, listening, closing, refused }
    /// Why dictation can't start.
    enum Refusal {
        case microphone, speech, unsupported, noMic

        var words: String {
            switch self {
            case .microphone: return "Sunday isn't allowed to use the microphone. You can allow it in Settings."
            case .speech: return "Sunday isn't allowed to turn speech into text. You can allow it in Settings."
            case .unsupported: return "This iPhone can't turn speech into text on its own yet. Dictation never sends what you say to Apple."
            case .noMic: return "The microphone can't be opened right now. Another app or a call may be using it."
            }
        }

        /// Settings has the switch for it.
        var isInSettings: Bool { self == .microphone || self == .speech }
    }

    private(set) var phase = Phase.off
    /// Set while `phase` is `refused`.
    private(set) var refusal: Refusal?
    /// The words so far, until `finish` hands them over.
    private(set) var words = ""

    @ObservationIgnored private let voice: Voice

    /// Called as dictation starts, so Sunday stops talking.
    @ObservationIgnored var onStart: (() -> Void)?
    @ObservationIgnored private let client = ChatClient()
    @ObservationIgnored private var finishing: [CheckedContinuation<Void, Never>] = []
    /// Keeps every other device from taking what is dictated for "Sunday", or the last letting go of that.
    @ObservationIgnored private var hold: Task<Void, Never>?
    /// The Core is from before it could hold the other devices.
    @ObservationIgnored private var cannotHold = false

    /// Seconds the Core holds the other devices for, and between renewals.
    private static let holdTime = 20, renewal = 8

    init(voice: Voice) {
        self.voice = voice
        voice.onDictated = { [weak self] in self?.words = $0 }
        voice.onDictationEnd = { [weak self] in self?.ended() }
        voice.onDictationFailed = { [weak self] in
            guard let self, words.isEmpty else { return }
            refuse(.unsupported)
        }
        NotificationCenter.default.addObserver(forName: UIApplication.didEnterBackgroundNotification,
                                               object: nil, queue: .main) { [weak voice] _ in
            MainActor.assumeIsolated { voice?.endDictating() }
        }
    }

    /// How loud the mic is right now, 0 to 1. Not observed: read it as each frame is drawn.
    var level: Double { phase == .listening ? voice.level : 0 }

    /// From the press that starts it to the last word it takes down.
    var isOn: Bool { phase == .opening || phase == .listening || phase == .closing }

    func start() async {
        guard phase == .off || phase == .refused else { return }
        words = ""
        refusal = nil
        phase = .opening
        onStart?()
        takeHold()
        if let refusal = await voice.startDictating() {
            refuse(refusal)
        } else if phase == .opening {
            phase = .listening
        }
    }

    /// Ends dictation and hands over its words, the last ones included.
    func finish() async -> String {
        if phase == .opening { voice.endDictating() }
        if phase == .listening {
            phase = .closing
            voice.finishDictating()
        }
        if phase == .closing { await withCheckedContinuation { finishing.append($0) } }
        defer { words = "" }
        return words.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Ends dictation and drops its words.
    func cancel() {
        voice.endDictating()
        phase = .off
        refusal = nil
        words = ""
    }

    private func refuse(_ why: Refusal) {
        refusal = why
        phase = .refused
    }

    private func ended() {
        phase = .off
        letGo()
        finishing.forEach { $0.resume() }
        finishing = []
    }

    private func takeHold() {
        let before = hold
        hold = Task {
            await before?.value
            while !Task.isCancelled, await holdOthers(Self.holdTime) {
                try? await Task.sleep(for: .seconds(Self.renewal))
            }
        }
    }

    private func letGo() {
        let before = hold
        before?.cancel()
        hold = Task {
            await before?.value
            _ = await holdOthers(0)
        }
    }

    /// False when the Core has no such request, which is logged once.
    private func holdOthers(_ seconds: Int) async -> Bool {
        do { try await client.dictating(seconds) } catch SundayClient.Failure.missing {
            if !cannotHold { Log.failed("holding the other devices", SundayClient.Failure.missing) }
            cannotHold = true
            return false
        } catch { Log.failed("holding the other devices", error) }
        return true
    }
}
