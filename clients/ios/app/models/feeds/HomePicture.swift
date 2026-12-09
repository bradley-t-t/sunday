import Foundation

/// What the Pi's live picture (HomeFeedService.py) says of the moment: what needs the owner, what is
/// being worked on and what just ended.
struct HomePicture: Equatable, Decodable {
    struct Item: Equatable, Decodable {
        var id: String
        var title = ""
        var detail = ""
        var state = ""
        var at: Double?

        private enum Key: String, CodingKey { case id, title, detail, state, at }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Key.self)
            id = c.loose(.id) ?? UUID().uuidString
            title = c.loose(.title) ?? ""
            detail = c.loose(.detail) ?? ""
            state = c.loose(.state) ?? ""
            at = c.loose(.at)
        }

        var date: Date? { at.map { Date(timeIntervalSince1970: $0) } }
    }

    var state = ""
    var working: [Item] = []
    var finished: [Item] = []
    var attention: [Item] = []
    /// How many conversations wait on the owner.
    var waiting = 0

    private enum Key: String, CodingKey { case state, working, finished, attention, waiting }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Key.self)
        state = c.loose(.state) ?? ""
        working = c.loose(.working) ?? []
        finished = c.loose(.finished) ?? []
        attention = c.loose(.attention) ?? []
        waiting = c.loose(.waiting) ?? 0
    }

    var needsYou: Bool { waiting > 0 }
    /// "busy" also covers work with no job of its own, which isn't in the list.
    var isWorking: Bool { !working.isEmpty || state == "busy" }
    var running: Int { working.filter { $0.state == "running" }.count }
}

private extension KeyedDecodingContainer {
    /// The field, or nil when it's missing or of another type, so one odd field never fails the picture.
    func loose<T: Decodable>(_ key: Key) -> T? { try? decode(T.self, forKey: key) }
}
