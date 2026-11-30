import CoreLocation
import Foundation

/// The Pi's car gateway, the same door the Sunday shortcut uses (sunday-car/car_gateway.py).
struct SundayClient {
    enum Failure: LocalizedError {
        case wrongKey, shutOut, missing, server(Int), notAudio(String), refused(String)
        var errorDescription: String? {
            switch self {
            case .wrongKey: return "The Core refused the key. Check it in Settings."
            case .shutOut: return "Too many wrong keys. The Core will let you back in shortly."
            case .missing: return "The Core doesn't know this yet. It needs an update."
            case .refused(let why): return why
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
                       headers: [String: String] = [:], timeout: TimeInterval? = nil) async throws -> (Data, String, String?) {
        var request = URLRequest(url: url(path, items))
        if let timeout { request.timeoutInterval = timeout }
        request.setValue(key, forHTTPHeaderField: "X-Sunday-Key")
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

    // MARK: The Truck screen

    /// What a truck button asked for, as the Pi answered: whether it went through, one sentence
    /// to show, and the status after it.
    struct TruckReply {
        var ok: Bool
        var say: String
        var action: String?
        var status: StatusSnapshot?
    }

    /// Runs it on the truck (`GET /car/truck?do=`). It really goes to the truck and can take up
    /// to a minute, so it waits up to 75 seconds.
    func truck(_ action: TruckAction) async throws -> TruckReply {
        let (data, _, _) = try await fetch("/truck", [.init(name: "do", value: action.rawValue)], timeout: 75)
        guard let json = Loose.object(data) else { throw Failure.notAudio(String(decoding: data.prefix(80), as: UTF8.self)) }
        let ok = Loose.bool(json["ok"]) ?? false
        let status = (json["status"] as? [String: Any]).map { StatusSnapshot.parse(json: $0, keeping: SharedStore.snapshot) }
        return TruckReply(ok: ok,
                          say: Loose.string(json["say"]) ?? (ok ? "Done." : "The truck didn't answer."),
                          action: Loose.string(json["action"]),
                          status: status)
    }

    /// The truck routine's slots, its latest runs and the holidays it skips (`/car/routine/status`).
    func routineStatus() async throws -> RoutineStatus {
        let (data, _, _) = try await fetch("/routine/status", timeout: 20)
        guard let json = Loose.object(data) else { throw Failure.notAudio(String(decoding: data.prefix(80), as: UTF8.self)) }
        return RoutineStatus(json: json)
    }

    // MARK: The Routines screen

    /// Every routine on the Core and in the cloud (`/car/routines`).
    func routines() async throws -> RoutineList {
        let (data, _, _) = try await fetch("/routines", timeout: 30)
        guard let json = Loose.object(data) else { throw Failure.notAudio(String(decoding: data.prefix(80), as: UTF8.self)) }
        if Loose.bool(json["ok"]) == false, json["core"] == nil {
            throw Failure.refused(Loose.string(json["reason"]) ?? "The routines didn't answer.")
        }
        return RoutineList(json: json)
    }

    /// One line of the chat about a routine, as the Pi keeps it.
    struct RoutineMessage: Identifiable, Equatable {
        var id = UUID()
        var mine: Bool
        var text: String
    }

    /// What the Pi answered to a chat message about a routine: Sunday's words, whether a change
    /// was made, and the conversation so far.
    struct RoutineChatReply {
        var reply: String
        var changed: Bool
        var thread: [RoutineMessage]
    }

    private func routineChatReply(_ data: Data) throws -> RoutineChatReply {
        guard let json = Loose.object(data) else { throw Failure.notAudio(String(decoding: data.prefix(80), as: UTF8.self)) }
        if Loose.bool(json["ok"]) == false {
            throw Failure.refused(Loose.string(json["reason"]) ?? "That didn't work.")
        }
        let thread = Loose.list(json["thread"]).compactMap { m -> RoutineMessage? in
            guard let text = Loose.string(m["text"]) else { return nil }
            return RoutineMessage(mine: Loose.string(m["role"]) == "user", text: text)
        }
        return RoutineChatReply(reply: Loose.string(json["reply"]) ?? "", changed: Loose.bool(json["changed"]) ?? false, thread: thread)
    }

    /// The conversation so far about a routine, or about the new one (`id` "new"): `/car/routines/chat`.
    func routineThread(_ id: String, reset: Bool = false) async throws -> [RoutineMessage] {
        var items: [URLQueryItem] = [.init(name: "id", value: id)]
        if reset { items.append(.init(name: "reset", value: "1")) }
        let (data, _, _) = try await fetch("/routines/chat", items, timeout: 20)
        return try routineChatReply(data).thread
    }

    /// Sends one message about a routine. Claude answers, and makes the change once he has agreed
    /// to it, which can take a while.
    func routineChat(_ id: String, text: String) async throws -> RoutineChatReply {
        let (data, _, _) = try await fetch("/routines/chat", [.init(name: "id", value: id), .init(name: "text", value: text)], timeout: 175)
        return try routineChatReply(data)
    }

    /// Deletes a routine from the Core's crontab (`/car/routines/delete`).
    func routineDelete(_ id: String) async throws {
        let (data, _, _) = try await fetch("/routines/delete", [.init(name: "id", value: id)], timeout: 40)
        if let json = Loose.object(data), Loose.bool(json["ok"]) == false {
            throw Failure.refused(Loose.string(json["reason"]) ?? "That didn't work.")
        }
    }

    // MARK: Settings

    enum Check: Equatable {
        case ok, wrongKey, unreachable(String)
    }

    /// Settings' Test connection: the status door with this address and key.
    func check() async -> Check {
        do {
            _ = try await fetch("/status", timeout: 10)
            return .ok
        } catch Failure.wrongKey {
            return .wrongKey
        } catch Failure.shutOut {
            return .unreachable(Failure.shutOut.errorDescription ?? "")
        } catch {
            return .unreachable("Can't reach the Core.")
        }
    }
}

/// A button on the Truck screen, as `/car/truck?do=` names it.
enum TruckAction: String, CaseIterable, Identifiable {
    case start, stop, lock, unlock, horn, status

    var id: String { rawValue }

    var title: String {
        switch self {
        case .start: return "Start"
        case .stop: return "Stop"
        case .lock: return "Lock"
        case .unlock: return "Unlock"
        case .horn: return "Horn & lights"
        case .status: return "Refresh"
        }
    }

    var symbol: String {
        switch self {
        case .start: return "engine.combustion.fill"
        case .stop: return "stop.circle.fill"
        case .lock: return "lock.fill"
        case .unlock: return "lock.open.fill"
        case .horn: return "horn.blast.fill"
        case .status: return "arrow.clockwise"
        }
    }

    /// Start, stop, unlock and the horn ask "Are you sure?" first; lock and refresh don't.
    var asksFirst: Bool { self == .start || self == .stop || self == .unlock || self == .horn }

    var confirmTitle: String {
        switch self {
        case .start: return "Start the truck"
        case .stop: return "Stop the truck"
        case .unlock: return "Unlock the truck"
        case .horn: return "Sound the horn"
        case .lock: return "Lock the truck"
        case .status: return "Refresh"
        }
    }

    var confirmMessage: String {
        switch self {
        case .start: return "Sunday will start the truck now. It can take up to a minute."
        case .stop: return "Sunday will turn the truck off now."
        case .unlock: return "Sunday will unlock the truck now."
        case .horn: return "Sunday will sound the horn and flash the lights."
        case .lock, .status: return ""
        }
    }
}

/// `/car/routine/status`: the two slots, the latest runs (newest first) and the next holidays the
/// morning run skips.
struct RoutineStatus {
    struct Slot: Identifiable {
        var slot: String
        var title: String
        var detail: String
        var next: Date?
        var id: String { slot }
    }

    struct Run: Identifiable {
        var id: String
        var slot: String
        var day: Date?
        var test: Bool
        var outcome: String?
        var title: String
        var body: String
        var finished: Date?

        enum Kind { case good, skipped, partial, failed, pending }

        /// routine.py's outcomes: done and test-go went ahead, skipped and test-skip didn't need
        /// to, the unconfirmed ones half went through, failed and error didn't.
        var kind: Kind {
            switch outcome ?? "" {
            case "done", "test-go": return .good
            case "skipped", "test-skip": return .skipped
            case "unconfirmed", "unlock-unconfirmed", "unlock-failed": return .partial
            case "failed", "error": return .failed
            case "": return .pending
            default: return .partial
            }
        }
    }

    struct Holiday: Identifiable {
        var date: Date?
        var dateText: String
        var name: String
        var id: String { dateText + name }
    }

    var slots: [Slot] = []
    var runs: [Run] = []
    var holidays: [Holiday] = []

    init(slots: [Slot] = [], runs: [Run] = [], holidays: [Holiday] = []) {
        self.slots = slots
        self.runs = runs
        self.holidays = holidays
    }

    init(json: [String: Any]) {
        slots = Loose.list(json["slots"]).compactMap { s in
            guard let slot = Loose.string(s["slot"]) else { return nil }
            return Slot(slot: slot, title: Loose.string(s["title"]) ?? slot.capitalized,
                        detail: Loose.string(s["detail"]) ?? "", next: Loose.date(s["next"]))
        }
        runs = Loose.list(json["runs"]).enumerated().map { i, r in
            Run(id: Loose.string(r["id"]) ?? "run-\(i)",
                slot: Loose.string(r["slot"]) ?? "",
                day: Loose.day(r["day"]),
                test: Loose.bool(r["test"]) ?? false,
                outcome: Loose.string(r["outcome"]),
                title: Loose.string(r["title"]) ?? "Truck routine",
                body: Loose.string(r["body"]) ?? "",
                finished: Loose.date(r["finished"]))
        }
        holidays = Loose.list(json["holidays"]).compactMap { h in
            guard let name = Loose.string(h["name"]) else { return nil }
            let text = Loose.string(h["date"]) ?? ""
            return Holiday(date: Loose.day(text), dateText: text, name: name)
        }
    }
}
