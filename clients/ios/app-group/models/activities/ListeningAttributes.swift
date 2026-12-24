import ActivityKit

/// The Live Activity shown while Sunday is listening for its name.
struct ListeningAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        var state: ReactorState
        /// The second line: a hint while waiting, the reply while speaking.
        var detail: String = ""
        /// The question being answered, while thinking or speaking.
        var said: String = ""
    }
}

extension ListeningAttributes.ContentState {
    /// An activity an earlier build left up still decodes.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = (try? c.decode(ReactorState.self, forKey: .state)) ?? .ready
        detail = try c.decodeIfPresent(String.self, forKey: .detail) ?? ""
        said = try c.decodeIfPresent(String.self, forKey: .said) ?? ""
    }
}
