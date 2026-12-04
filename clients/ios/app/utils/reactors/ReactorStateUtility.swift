import Foundation

/// What is going on, gathered from the voice, the player and the Pi's live picture.
struct ReactorFacts {
    var reachable = true
    /// False once the mic has been shut for longer than a hiccup.
    var micOpen = true
    var talking = false
    var hearing = false
    /// A question is out and its answer hasn't started, since when, and whether the Pi has begun
    /// something it wasn't doing before.
    var asking = false
    var askedAt: Date?
    var beganWork = false
    var needsYou = false
    var working = false

    /// When each of these last happened.
    var interruptedAt: Date?
    var namedAt: Date?
    var failedAt: Date?
    var newsAt: Date?
    var finishedAt: Date?

    /// The same with the moments that pass in seconds left out, for the Live Activity.
    var lasting: ReactorFacts {
        var f = self
        f.interruptedAt = nil
        f.namedAt = nil
        f.newsAt = nil
        f.finishedAt = nil
        return f
    }
}

extension ReactorState {
    static let interruptTime: TimeInterval = 0.8
    static let nameTime: TimeInterval = 0.45
    static let troubleTime: TimeInterval = 6
    static let newsTime: TimeInterval = 2.2
    static let finishedTime: TimeInterval = 3
    /// A question out this long is being worked on, not just thought about.
    static let thinkingTime: TimeInterval = 6

    /// The first that holds wins, so the order is the rule. `yourTurn` isn't here: the mic never
    /// stays open for a reply without the name.
    static func resolve(_ f: ReactorFacts, now: Date) -> ReactorState {
        func within(_ seconds: TimeInterval, of moment: Date?) -> Bool {
            guard let moment else { return false }
            return now.timeIntervalSince(moment) < seconds
        }
        if !f.reachable { return .offline }
        if !f.micOpen, !f.talking, !f.hearing, !f.asking { return .micOff }
        if f.talking { return .talking }
        if within(interruptTime, of: f.interruptedAt) { return .interrupt }
        if within(nameTime, of: f.namedAt) { return .name }
        if f.hearing { return .you }
        if f.asking { return f.beganWork || !within(thinkingTime, of: f.askedAt) ? .working : .thinking }
        if within(troubleTime, of: f.failedAt) { return .trouble }
        if within(newsTime, of: f.newsAt) { return .news }
        if within(finishedTime, of: f.finishedAt) { return .finished }
        if f.needsYou { return .needsYou }
        if f.working { return .working }
        return .ready
    }
}
