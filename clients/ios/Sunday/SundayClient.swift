import CoreLocation
import Foundation

/// The Pi's car gateway, the same door the Sunday shortcut uses (sunday-car/car_gateway.py).
struct SundayClient {
    enum Failure: LocalizedError {
        case wrongKey, shutOut, server(Int), notAudio(String)
        var errorDescription: String? {
            switch self {
            case .wrongKey: return "The Pi refused the key. Check it in Settings."
            case .shutOut: return "Too many wrong keys. The Pi will let you back in shortly."
            case .server(let code): return "Sunday failed (HTTP \(code))."
            case .notAudio(let text): return "Unexpected reply: \(text)"
            }
        }
    }

    var endpoint = Settings.endpoint
    var key = Settings.key

    private static let session: URLSession = {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 90
        config.timeoutIntervalForResource = 300
        config.waitsForConnectivity = true
        return URLSession(configuration: config)
    }()

    private func url(_ path: String, _ items: [URLQueryItem]) -> URL {
        var parts = URLComponents(string: endpoint.trimmingCharacters(in: .whitespaces))!
        parts.path = "/car" + path
        parts.queryItems = items.isEmpty ? nil : items
        return parts.url!
    }

    private func get(_ path: String, _ items: [URLQueryItem] = []) async throws -> (Data, String) {
        let (data, kind, _) = try await fetch(path, items)
        return (data, kind)
    }

    private func fetch(_ path: String, _ items: [URLQueryItem] = [],
                       headers: [String: String] = [:]) async throws -> (Data, String, String?) {
        var request = URLRequest(url: url(path, items))
        request.setValue(key, forHTTPHeaderField: "X-Sunday-Key")
        for (name, value) in headers { request.setValue(value, forHTTPHeaderField: name) }
        let (data, response) = try await Self.session.data(for: request)
        let http = response as? HTTPURLResponse
        switch http?.statusCode ?? 0 {
        case 200: break
        case 403: throw Failure.wrongKey
        case 429: throw Failure.shutOut
        case let code: throw Failure.server(code)
        }
        let said = http?.value(forHTTPHeaderField: "X-Sunday-Said")?.removingPercentEncoding
        return (data, http?.value(forHTTPHeaderField: "Content-Type") ?? "", said?.isEmpty == false ? said : nil)
    }

    /// Starts an answer and returns its first spoken piece, with the answer's words when the
    /// Pi sends them (X-Sunday-Said).
    func start(_ sid: String, text: String) async throws -> (Data, String?) {
        let (data, kind, said) = try await fetch("/phone/stream", [.init(name: "sid", value: sid), .init(name: "text", value: text)])
        guard kind.hasPrefix("audio") else { throw Failure.notAudio(String(decoding: data.prefix(80), as: UTF8.self)) }
        return (data, said)
    }

    /// The next spoken piece, or nil once the answer is finished.
    func next(_ sid: String) async throws -> Data? {
        let (data, kind) = try await get("/phone/next", [.init(name: "sid", value: sid)])
        return kind.hasPrefix("audio") ? data : nil
    }

    func briefingText() async throws -> String {
        let (data, _) = try await get("/briefing/text", [.init(name: "force", value: "1")])
        let json = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        return (json?["said"] as? String) ?? ""
    }

    func briefingAudio() async throws -> Data {
        try await get("/briefing", [.init(name: "force", value: "1")]).0
    }

    struct FollowUps: Decodable {
        let items: [FollowUpFeed.Item]
        let latest: Int
    }

    /// What took longer than its question could wait, newer than `after`. The Pi holds the
    /// request open up to `wait` seconds for one to land, so it comes as soon as it's in.
    func followUps(after: Int, wait: Int) async throws -> FollowUps {
        let (data, _) = try await get("/followups", [.init(name: "after", value: String(after)),
                                                     .init(name: "wait", value: String(wait))])
        return try JSONDecoder().decode(FollowUps.self, from: data)
    }

    /// A follow-up's words as sound, to say it in the app.
    func followUpAudio(_ n: Int) async throws -> Data {
        let (data, kind) = try await get("/followups/audio", [.init(name: "n", value: String(n))])
        guard kind.hasPrefix("audio") else { throw Failure.notAudio(String(decoding: data.prefix(80), as: UTF8.self)) }
        return data
    }

    /// One run of the truck routine as the Pi tells it (sunday-car/routine.py).
    struct RoutineRun: Decodable {
        let id: String
        let stage: String?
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
        let (data, _, _) = try await fetch("/routine", items, headers: headers)
        return try JSONDecoder().decode(RoutineRun.self, from: data)
    }

    /// That run once it's finished, waiting up to `wait` seconds.
    func routineResult(_ id: String, wait: Int) async throws -> RoutineRun {
        let (data, _) = try await get("/routine/result", [.init(name: "id", value: id), .init(name: "wait", value: String(wait))])
        return try JSONDecoder().decode(RoutineRun.self, from: data)
    }

    func health() async -> Bool {
        guard let (data, _) = try? await Self.session.data(from: url("/health", [])) else { return false }
        return String(decoding: data, as: UTF8.self).contains("true")
    }
}
