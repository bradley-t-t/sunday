import Foundation

enum Level {
    /// Ordinary speech as 0 to 1: -50 dB is silence, -10 dB is as loud as it gets.
    static func from(decibels: Float) -> Double {
        min(1, max(0, (Double(decibels) + 50) / 40))
    }
}
