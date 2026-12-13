import Foundation

/// A model a chat can be written with. The list is the Core's.
struct ChatModel: Identifiable, Equatable {
    let id: String
    let name: String
    /// What it is, in a few words.
    let detail: String
    /// Runs on the owner's own computer, so it answers only while that computer does.
    let isLocal: Bool
}

extension ChatModel {
    /// A model of the Core's JSON, or nil for one that isn't a model.
    init?(json: [String: Any]) {
        guard let id = Loose.string(json["id"]) else { return nil }
        self.id = id
        name = Loose.string(json["name"]) ?? id
        detail = Loose.string(json["detail"]) ?? ""
        isLocal = Loose.bool(json["local"]) ?? false
    }
}
