import AVFoundation
import Speech

/// Push-to-talk speech recognition, on the phone when it can be.
@MainActor
final class Listener: ObservableObject {
    @Published var transcript = ""
    @Published var listening = false
    @Published var problem: String?

    private let engine = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))

    func authorize() async -> Bool {
        let speech = await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        let mic = await AVAudioApplication.requestRecordPermission()
        if speech != .authorized || !mic {
            problem = "Allow the microphone and speech recognition for Sunday in Settings."
            return false
        }
        return true
    }

    func start() async {
        guard !listening else { return }
        guard await authorize(), let recognizer, recognizer.isAvailable else {
            problem = problem ?? "Speech recognition isn't available right now."
            return
        }
        problem = nil
        transcript = ""
        Player.activateSession()
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        request.addsPunctuation = true
        if recognizer.supportsOnDeviceRecognition { request.requiresOnDeviceRecognition = true }
        self.request = request

        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            request.append(buffer)
        }
        engine.prepare()
        do { try engine.start() } catch {
            problem = "The microphone wouldn't start."
            return
        }
        listening = true
        task = recognizer.recognitionTask(with: request) { [weak self] result, _ in
            guard let text = result?.bestTranscription.formattedString else { return }
            Task { @MainActor in self?.transcript = text }
        }
    }

    /// Stops listening and returns what was heard.
    func stop() async -> String {
        guard listening else { return transcript }
        listening = false
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        request?.endAudio()
        // Give the recognizer a moment to settle on the last words.
        try? await Task.sleep(for: .milliseconds(600))
        task?.cancel()
        task = nil
        request = nil
        return transcript.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
