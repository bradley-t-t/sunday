import CoreLocation
import Foundation

/// The Pi's car gateway (car/CarGateway.py), the same door the Sunday shortcut uses.
struct SundayClient {
    enum Failure: LocalizedError {
        case wrongKey, shutOut, missing, server(Int), unexpected(String), refused(String)
        var errorDescription: String? {
            switch self {
            case .wrongKey: return "The Core refused the key."
            case .shutOut: return "Too many wrong keys. The Core will let you back in shortly."
            case .missing: return "The Core doesn't know this yet. It needs an update."
            case .refused(let why): return why
            case .server(let code): return "Sunday failed (HTTP \(code))."
            case .unexpected(let text): return "Unexpected reply: \(text)"
            }
        }

        /// The Pi's reason for an answer of `"ok": false`.
        static func refused(_ json: [String: Any], or fallback: String) -> Failure {
            .refused(Loose.string(json["reason"]) ?? fallback)
        }
    }

    let key = Settings.key

    private static let session: URLSession = {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 90
        config.timeoutIntervalForResource = 300
        config.waitsForConnectivity = true
        return URLSession(configuration: config)
    }()

    private struct Reply {
        var data: Data
        var kind: String
        /// The answer's words (X-Sunday-Said), when the Pi sends them.
        var said: String?

        var isAudio: Bool { kind.hasPrefix("audio") }

        func audio() throws -> Data {
            guard isAudio else { throw unexpected }
            return data
        }

        func object() throws -> [String: Any] {
            guard let json = Loose.object(data) else { throw unexpected }
            return json
        }

        func decoded<Value: Decodable>() throws -> Value {
            try JSONDecoder().decode(Value.self, from: data)
        }

        /// A reply that isn't what was asked for, with its start.
        private var unexpected: Failure { .unexpected(String(decoding: data.prefix(80), as: UTF8.self)) }
    }

    private func fetch(_ path: String, _ items: [URLQueryItem] = [],
                       headers: [String: String] = [:], timeout: TimeInterval? = nil) async throws -> Reply {
        guard var request = SharedStore.request("/car" + path, items, key: key, timeout: timeout) else {
            throw URLError(.badURL)
        }
        for (name, value) in headers { request.setValue(value, forHTTPHeaderField: name) }
        let (data, response) = try await Self.session.data(for: request)
        let http = response as? HTTPURLResponse
        switch http?.statusCode ?? 0 {
        case 200: break
        case 403: throw Failure.wrongKey
        case 404: throw Failure.missing
        case 429: throw Failure.shutOut
        case let code: throw Failure.server(code)
        }
        let said = http?.value(forHTTPHeaderField: "X-Sunday-Said")?.removingPercentEncoding
        return Reply(data: data, kind: http?.value(forHTTPHeaderField: "Content-Type") ?? "",
                     said: said?.isEmpty == false ? said : nil)
    }

    /// Returns the first spoken piece and the answer's words if the Pi sends them.
    func start(_ sid: String, text: String) async throws -> (Data, String?) {
        let reply = try await fetch("/phone/stream", [.init(name: "sid", value: sid), .init(name: "text", value: text)])
        return (try reply.audio(), reply.said)
    }

    /// The next spoken piece, or nil once the answer is finished.
    func next(_ sid: String) async throws -> Data? {
        let reply = try await fetch("/phone/next", [.init(name: "sid", value: sid)])
        return reply.isAudio ? reply.data : nil
    }

    struct FollowUps: Decodable {
        let items: [FollowUpFeed.Item]
        let latest: Int
    }

    /// What took longer than its question could wait, newer than `after`. The Pi holds the
    /// request open up to `wait` seconds for one to land, so it comes as soon as it's in.
    func followUps(after: Int, wait: Int) async throws -> FollowUps {
        let reply = try await fetch("/followups", [.init(name: "after", value: String(after)),
                                                   .init(name: "wait", value: String(wait))])
        return try reply.decoded()
    }

    /// The app says or shows follow-up n itself, so the Pi doesn't push it. True when it already
    /// did (the app was asleep): the phone has its notification, so the app shows nothing more.
    func claimFollowUp(_ n: Int) async throws -> Bool {
        struct Claim: Decodable { let pushed: Bool }
        let reply = try await fetch("/followups/claim", [.init(name: "n", value: String(n))])
        let claim: Claim = try reply.decoded()
        return claim.pushed
    }

    /// A follow-up's words as sound, to say it in the app.
    func followUpAudio(_ n: Int) async throws -> Data {
        try await fetch("/followups/audio", [.init(name: "n", value: String(n))]).audio()
    }

    /// One run of the truck routine as the Pi tells it (car/CarRoutine.py).
    struct RoutineRun: Decodable {
        let id: String
        let done: Bool
        let title: String
        let body: String
        let `repeat`: Bool
    }

    /// Start (or find) today's run for slot. Where the phone is goes in headers, never the URL.
    func routine(slot: String, at place: CLLocationCoordinate2D?, test: Bool, wait: Int) async throws -> RoutineRun {
        var items: [URLQueryItem] = [.init(name: "slot", value: slot), .init(name: "wait", value: String(wait))]
        if test { items.append(.init(name: "test", value: "1")) }
        var headers: [String: String] = [:]
        if let place {
            headers["X-Sunday-Lat"] = String(format: "%.6f", place.latitude)
            headers["X-Sunday-Lon"] = String(format: "%.6f", place.longitude)
        }
        let reply = try await fetch("/routine", items, headers: headers)
        return try reply.decoded()
    }

    /// That run once it's finished, waiting up to `wait` seconds.
    func routineResult(_ id: String, wait: Int) async throws -> RoutineRun {
        let reply = try await fetch("/routine/result", [.init(name: "id", value: id), .init(name: "wait", value: String(wait))])
        return try reply.decoded()
    }

    /// Every routine on the Core (`/car/routines`).
    func routines() async throws -> RoutineList {
        let json = try await fetch("/routines", timeout: 30).object()
        if Loose.bool(json["ok"]) == false, json["core"] == nil {
            throw Failure.refused(json, or: "The routines didn't answer.")
        }
        return RoutineList(json: json)
    }
}
