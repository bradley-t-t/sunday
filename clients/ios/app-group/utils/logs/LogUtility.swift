import Foundation
import os

/// The log the app and its widgets share, read in Console or with `log stream` on the subsystem.
enum Log {
    private static let log = Logger(subsystem: "com.trentontaylor.sunday", category: "sunday")

    /// Something that failed and was carried on from. The network being away is expected, so it's
    /// kept at debug level; a cancelled task isn't a failure.
    static func failed(_ what: String, _ error: Error) {
        if error is CancellationError { return }
        if error is URLError {
            log.debug("\(what, privacy: .public) failed: \(String(reflecting: error), privacy: .private)")
        } else {
            log.error("\(what, privacy: .public) failed: \(String(describing: error), privacy: .public)")
        }
    }

    static func failed(_ what: String, _ why: String) {
        log.error("\(what, privacy: .public) failed: \(why, privacy: .public)")
    }
}
