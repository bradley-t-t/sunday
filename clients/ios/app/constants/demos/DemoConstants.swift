#if DEBUG
import Foundation

/// `-demo <state>` holds the Reactor in one state and `-demo widgets` shows the widgets, with no mic
/// and nothing sent.
enum DemoLaunch {
    static let name: String? = {
        guard let i = CommandLine.arguments.firstIndex(of: "-demo"), i + 1 < CommandLine.arguments.count else { return nil }
        return CommandLine.arguments[i + 1]
    }()

    static var state: ReactorState? { name.flatMap(ReactorState.init) }
}
#endif
