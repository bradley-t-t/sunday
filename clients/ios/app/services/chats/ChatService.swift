import Foundation

/// The chats on the Core (`/car/chat/...`), whose replies the chosen model writes. What is said goes in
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

    private struct Entries: Decodable { let chats: [ChatEntry]; let vault: ChatVault? }

    /// A request's body with the private chats' key, for as long as they are open.
    private func keyed(_ body: [String: Any], _ key: Data?) -> [String: Any] {
        var body = body
        body["key"] = key?.base64EncodedString()
        return body
    }

    /// The chats, the private ones only with their key, their lock (nil until they have one), and the models to
    /// choose from (none from a Core that doesn't send them).
    func list(key: Data?) async throws -> (chats: [ChatEntry], vault: ChatVault?, models: [ChatModel]) {
        let data = try await data("/list", body: keyed(["list": true], key))
        let entries = try JSONDecoder().decode(Entries.self, from: data)
        return (entries.chats, entries.vault, Loose.list(Loose.object(data)?["models"]).compactMap(ChatModel.init(json:)))
    }

    /// Gives the private chats their lock. False when they have one already.
    func make(_ vault: ChatVault, key: Data) async throws -> Bool {
        let body: [String: Any] = ["vault": ["salt": vault.salt.base64EncodedString(), "rounds": vault.rounds,
                                             "sealed": vault.sealed.base64EncodedString(), "check": vault.check.base64EncodedString()]]
        return Loose.object(try await data("/vault", body: keyed(body, key)))?["ok"] as? Bool ?? false
    }

    func delete(_ id: String, key: Data?) async throws -> [ChatEntry] {
        forgetFiles()
        return try JSONDecoder().decode(Entries.self, from: await data("/delete", body: keyed(["id": id], key))).chats
    }

    func forgetFiles() { try? FileManager.default.removeItem(at: Self.files) }

    /// A chat's lines, the reply being written in it ("" for none) and the id of its last model, or nil when
    /// the Core no longer has it.
    func open(_ id: String, key: Data?) async throws -> (lines: [ChatLine], reply: String, model: String?)? {
        let answer = Loose.object(try await data("/open", body: keyed(["id": id], key)))
        guard let chat = answer?["chat"] as? [String: Any] else { return nil }
        return (Loose.list(chat["lines"]).compactMap(ChatLine.init(json:)), Loose.string(answer?["reply"]) ?? "",
                Loose.string(chat["model"]))
    }

    /// Where a chat's file is put for the phone to show, one at a time.
    private static let files = FileManager.default.temporaryDirectory.appending(path: "chat-files", directoryHint: .isDirectory)

    /// A file that chat wrote, put where the phone can show it.
    func file(_ path: String, of id: String, key: Data?) async throws -> URL {
        let data = try await data("/file", body: keyed(["id": id, "file": path], key))
        try? FileManager.default.removeItem(at: Self.files)
        try FileManager.default.createDirectory(at: Self.files, withIntermediateDirectories: true)
        let url = Self.files.appending(path: (path as NSString).lastPathComponent)
        try data.write(to: url)
        return url
    }

    private func reply(_ path: String, _ body: [String: Any]) async throws -> String {
        guard let id = Loose.string(Loose.object(try await data(path, body: body))?["reply"]) else {
            throw SundayClient.Failure.unexpected("no reply")
        }
        return id
    }

    /// Sends a message in a chat ("" for a new one) and returns the reply to follow. Without a model the
    /// Core uses its own.
    func send(_ text: String, in id: String, private isPrivate: Bool, key: Data?, model: String?) async throws -> String {
        var body: [String: Any] = ["id": id, "text": text, "private": isPrivate]
        body["model"] = model
        return try await reply("/send", keyed(body, key))
    }

    /// Gets the model ready. What comes of it is followed like a reply.
    func wake(model: String?) async throws -> String {
        var body: [String: Any] = ["wake": true]
        body["model"] = model
        return try await reply("/wake", body)
    }

    func stop(_ reply: String) async throws { _ = try await data("/stop", body: ["reply": reply]) }

    /// Keeps every device from listening for "Sunday" for that many seconds; 0 lets go.
    func dictating(_ seconds: Int) async throws { _ = try await data("/dictating", body: ["s": seconds]) }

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
