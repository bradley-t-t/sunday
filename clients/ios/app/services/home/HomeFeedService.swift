import Foundation

/// Holds the Pi's live picture open (`GET /car/home/stream`, server-sent events) while the app is in
/// front, and reconnects by itself.
@MainActor
final class HomeFeed {
    private(set) var picture = HomePicture()
    /// When the newest picture came in.
    private(set) var seenAt: Date?
    /// When a working item last came out finished.
    private(set) var finishedAt: Date?
    /// Steps done since it started working: an item that ended, or went on to its next thing.
    private(set) var steps = 0
    /// Called when the picture changes.
    var onChange: () -> Void = {}

    private var misses = 0
    /// One miss is a hiccup; this many in a row means the Pi can't be reached.
    var reachable: Bool { misses < 3 }

    private struct Event: Decodable {
        struct Body: Decodable { var home: HomePicture? }
        var data: Body?
    }

    private static let session: URLSession = {
        let config = URLSessionConfiguration.default
        // The Pi sends at least a ping every 12 seconds.
        config.timeoutIntervalForRequest = 20
        config.timeoutIntervalForResource = 24 * 3600
        return URLSession(configuration: config)
    }()

    /// Runs until cancelled.
    func run() async {
        defer { misses = 0 }
        while !Task.isCancelled {
            do { try await stream() } catch { Log.failed("the home stream", error) }
            if Task.isCancelled { break }
            misses += 1
            try? await Task.sleep(for: .seconds(3))
        }
    }

    private func stream() async throws {
        guard var request = SharedStore.request("/car/home/stream", key: Settings.key) else { return }
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        let (bytes, response) = try await Self.session.bytes(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { return }
        for try await line in bytes.lines where line.hasPrefix("data:") {
            misses = 0
            receive(Data(line.dropFirst(5).utf8))
        }
    }

    private func receive(_ data: Data) {
        guard let next = try? JSONDecoder().decode(Event.self, from: data).data?.home else { return }
        seenAt = Date()
        guard next != picture else { return }
        let was = Dictionary(picture.working.map { ($0.id, $0.detail) }, uniquingKeysWith: { a, _ in a })
        let ended = next.finished.filter { item in
            guard was[item.id] != nil, item.state == "done", let at = item.date else { return false }
            // The app may be back from hours away, when what it last saw working is long done.
            return Date().timeIntervalSince(at) < 60
        }
        if !ended.isEmpty { finishedAt = Date() }
        let moved = next.working.filter { was[$0.id] != nil && was[$0.id] != $0.detail }
        steps = next.isWorking ? steps + ended.count + moved.count : 0
        picture = next
        onChange()
    }
}
