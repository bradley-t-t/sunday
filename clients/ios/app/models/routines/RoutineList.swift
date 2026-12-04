import Foundation

/// The Core's answer to `/car/routines`: what the widgets say of its routines.
struct RoutineList {
    struct Routine {
        var name: String
        var next: Date?
        var result = ""

        /// What a widget shows on the right: the state while it's running or failed, else when it runs next.
        var sideText: String {
            switch result {
            case "running": return "Running"
            case "failed": return "Failed"
            case "paused": return "Paused"
            default:
                guard let next else { return "" }
                let s = next.timeIntervalSinceNow
                if s < 60 { return "Now" }
                if s < 3600 { return "in \(Int((s / 60).rounded()))m" }
                if s < 86400 { return "in \(Int((s / 3600).rounded()))h" }
                return next.formatted(.dateTime.weekday(.abbreviated))
            }
        }
    }

    /// Running and failing first, then by when each runs next.
    let all: [Routine]

    init(json: [String: Any]) {
        let rank = ["running": 0, "failed": 1]
        all = Loose.list(json["core"]).compactMap { r in
            guard let name = Loose.string(r["name"]) else { return nil }
            let enabled = Loose.bool(r["enabled"]) ?? true
            return Routine(name: name, next: Loose.date(r["next"]), result: enabled ? (Loose.string(r["result"]) ?? "") : "paused")
        }.sorted { a, b in
            let ra = rank[a.result] ?? 5, rb = rank[b.result] ?? 5
            if ra != rb { return ra < rb }
            switch (a.next, b.next) {
            case let (x?, y?) where x != y: return x < y
            case (nil, _?): return false
            case (_?, nil): return true
            default: return a.name < b.name
            }
        }
    }
}
