import Foundation

/// The house's devices on the Core (`/car/devices`): the device manager's own tools, the ones the voice
/// and the chats use.
struct DeviceClient {
    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        // A TV asleep or a computer over SSH can take a while to answer.
        config.timeoutIntervalForRequest = 70
        return URLSession(configuration: config)
    }()

    private func send(_ request: URLRequest) async throws -> [String: Any] {
        let (data, response) = try await Self.session.data(for: request)
        switch (response as? HTTPURLResponse)?.statusCode ?? 0 {
        case 200: return Loose.object(data) ?? [:]
        case 403: throw SundayClient.Failure.wrongKey
        case 429: throw SundayClient.Failure.shutOut
        case let code: throw SundayClient.Failure.server(code)
        }
    }

    /// Every device, at once, without asking each how it is.
    func list() async throws -> [Device] {
        guard let request = SharedStore.request("/car/devices", [URLQueryItem(name: "status", value: "0")], key: Settings.key) else {
            throw URLError(.badURL)
        }
        return Loose.list(try await send(request)["devices"]).compactMap(Device.init(json:))
    }

    /// One of the device manager's tools. What it's asked to type or show goes in the body, never the URL.
    func call(_ tool: String, _ arguments: [String: Any]) async throws -> [String: Any] {
        guard var request = SharedStore.request("/car/devices/do", key: Settings.key) else { throw URLError(.badURL) }
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: ["tool": tool, "arguments": arguments])
        return try await send(request)
    }
}
