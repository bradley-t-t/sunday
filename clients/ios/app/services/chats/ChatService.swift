import Foundation

/// The chats on the Core (`/car/chat/...`), whose replies a local model writes. What is said goes in
/// the body of a request, never in its URL.
struct ChatClient {
    private static let session: URLSession = {
        // Ephemeral, so nothing of a chat is cached on the phone.
        let config = URLSessionConfiguration.ephemeral
        // The Core sends at least a ping every 12 seconds while a reply is being written.
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 24 * 3600
        return URLSession(configuration: config)
    }()

    private func request(_ path: String, _ items: [URLQueryItem] = [], body: [String: Any]? = nil) throws -> URLRequest {
        guard var request = SharedStore.request("/car/chat" + path, items, key: Settings.key) else { throw URLError(.badURL) }
        if let body {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        return request
    }

    private static func check(_ response: URLResponse) throws {
        switch (response as? HTTPURLResponse)?.statusCode ?? 0 {
        case 200: break
        case 403: throw SundayClient.Failure.wrongKey
        case 404: throw SundayClient.Failure.missing
        case 429: throw SundayClient.Failure.shutOut
        case let code: throw SundayClient.Failure.server(code)
        }
    }

    private func data(_ path: String, body: [String: Any]? = nil) async throws -> Data {
        let (data, response) = try await Self.session.data(for: request(path, body: body))
        try Self.check(response)
        return data
    }

    private struct Entries: Decodable { let chats: [ChatEntry] }

    func list() async throws -> [ChatEntry] {
        try JSONDecoder().decode(Entries.self, from: await data("/list")).chats
    }

    func delete(_ id: String) async throws -> [ChatEntry] {
        try JSONDecoder().decode(Entries.self, from: await data("/delete", body: ["id": id])).chats
    }

    /// A saved chat's lines, or nil when the Core no longer has it.
    func open(_ id: String) async throws -> [ChatLine]? {
        guard let chat = Loose.object(try await data("/open", body: ["id": id]))?["chat"] as? [String: Any] else { return nil }
        return Loose.list(chat["lines"]).compactMap(ChatLine.init(json:))
    }

    /// A file that saved chat wrote, put where the phone can show it.
    func file(_ path: String, of id: String) async throws -> URL {
        let data = try await data("/file", body: ["id": id, "file": path])
        let folder = FileManager.default.temporaryDirectory.appending(path: "chat-files", directoryHint: .isDirectory)
        try? FileManager.default.removeItem(at: folder)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let url = folder.appending(path: (path as NSString).lastPathComponent)
        try data.write(to: url)
        return url
    }

    private func reply(_ path: String, _ body: [String: Any]) async throws -> String {
        guard let id = Loose.string(Loose.object(try await data(path, body: body))?["reply"]) else {
            throw SundayClient.Failure.unexpected("no reply")
        }
        return id
    }

    /// Sends a message in a saved chat ("" for a new one) and returns the reply to follow.
    func send(_ text: String, in id: String) async throws -> String {
        try await reply("/send", ["id": id, "text": text])
    }

    /// Sends a message in a private chat, whose earlier lines only the phone has.
    func sendPrivately(_ text: String, after lines: [ChatLine]) async throws -> String {
        try await reply("/send", ["private": true, "text": text,
                                  "lines": lines.map { ["who": $0.who.rawValue, "text": $0.text] }])
    }

    /// Gets the model ready. What comes of it is followed like a reply.
    func wake() async throws -> String { try await reply("/wake", ["wake": true]) }

    func stop(_ reply: String) async throws { _ = try await data("/stop", body: ["reply": reply]) }

    /// What happens in a reply past the first `after` things, each with its number.
    func events(_ reply: String, after: Int) -> AsyncThrowingStream<(Int, ChatEvent), Error> {
        AsyncThrowingStream { stream in
            let task = Task {
                do {
                    let (bytes, response) = try await Self.session.bytes(for: request("/events", [
                        .init(name: "reply", value: reply), .init(name: "after", value: String(after))]))
                    try Self.check(response)
                    var number = after
                    for try await line in bytes.lines {
                        if line.hasPrefix("id:") { number = Int(line.dropFirst(3).trimmingCharacters(in: .whitespaces)) ?? number }
                        guard line.hasPrefix("data:"), let json = Loose.object(Data(line.dropFirst(5).utf8)),
                              let event = ChatEvent(json: json) else { continue }
                        stream.yield((number, event))
                    }
                    stream.finish()
                } catch { stream.finish(throwing: error) }
            }
            stream.onTermination = { _ in task.cancel() }
        }
    }
}
