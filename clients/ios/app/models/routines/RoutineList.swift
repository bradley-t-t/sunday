import Foundation

/// The Core's answer to `/car/routines`: its own routines and the ones in the cloud.
struct RoutineList {
    struct Routine: Identifiable {
        var id: String
        var name: String
        var about = ""
        var schedule = ""
        var next: Date?
        var last: Date?
        var result = ""
        var summary = ""
        var on = "core"
        /// A crontab routine on the Core: the app can change it, by chat, or delete it.
        var editable = false
        /// The deploy that carries every change to the Core: shown, never changed or deleted here.
        var protected = false

        var inCloud: Bool { on == "cloud" }
        var stateWord: String {
            ["running": "Running", "failed": "Failed", "ok": "Healthy", "paused": "Paused"][result] ?? "Scheduled"
        }
        /// What the list shows on the right: the state while it's running or failed, else when it runs next.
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

    var core: [Routine] = []
    var cloud: [Routine] = []

    init(core: [Routine] = [], cloud: [Routine] = []) {
        self.core = core
        self.cloud = cloud
    }

    init(json: [String: Any]) {
        func rows(_ v: Any?) -> [Routine] {
            Loose.list(v).compactMap { r in
                guard let id = Loose.string(r["id"]), let name = Loose.string(r["name"]) else { return nil }
                let enabled = Loose.bool(r["enabled"]) ?? true
                return Routine(id: id, name: name, about: Loose.string(r["about"]) ?? "",
                               schedule: Loose.string(r["schedule"]) ?? "", next: Loose.date(r["next"]),
                               last: Loose.date(r["last"]),
                               result: enabled ? (Loose.string(r["result"]) ?? "") : "paused",
                               summary: Loose.string(r["summary"]) ?? "", on: Loose.string(r["on"]) ?? "core",
                               editable: Loose.bool(r["editable"]) ?? false, protected: Loose.bool(r["protected"]) ?? false)
            }
        }
        core = rows(json["core"])
        cloud = rows(json["cloud"])
    }

    /// Every routine: running and failing first, then by when each runs next.
    var all: [Routine] {
        let rank = ["running": 0, "failed": 1]
        return (core + cloud).sorted { a, b in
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

    struct Group { var title: String; var items: [Routine] }

    /// The list's groups, in order: what is happening, then by when it runs next.
    static func grouped(_ items: [Routine]) -> [Group] {
        let cal = Calendar.current
        func bucket(_ r: Routine) -> String {
            if r.result == "running" { return "Running now" }
            if r.result == "failed" { return "Failing" }
            if r.result == "paused" { return "Paused" }
            guard let next = r.next else { return "Not scheduled" }
            if next.timeIntervalSinceNow < 3600 { return "Within the hour" }
            if cal.isDateInToday(next) { return "Later today" }
            if cal.isDateInTomorrow(next) { return "Tomorrow" }
            return "This week"
        }
        let order = ["Running now", "Failing", "Within the hour", "Later today", "Tomorrow", "This week", "Not scheduled", "Paused"]
        let byGroup = Dictionary(grouping: items, by: bucket)
        return order.compactMap { t in byGroup[t].map { Group(title: t, items: $0) } }
    }
}
