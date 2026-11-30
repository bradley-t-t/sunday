import SwiftUI

/// Every routine Sunday knows of: what the Core runs on a clock (its crontab and timers) and the
/// routines in the cloud (the Claude app's scheduled tasks, which a computer's Sunday app reads
/// and hands to the Core). Grouped by what is happening and what runs next, each one opening to
/// its schedule, its last run, what it does and the end of its log.
struct RoutinesView: View {
    @EnvironmentObject var pi: PiStore
    @State private var show: Show = .all
    @State private var path: [String] = []

    enum Show: String, CaseIterable, Identifiable {
        case all = "All", core = "Core", cloud = "Cloud"
        var id: String { rawValue }
    }

    private var shown: [RoutineList.Routine] {
        let all = pi.routines?.all ?? []
        switch show {
        case .all: return all
        case .core: return all.filter { !$0.inCloud }
        case .cloud: return all.filter(\.inCloud)
        }
    }

    var body: some View {
        NavigationStack(path: $path) {
            GlassPage {
                Picker("Show", selection: $show) {
                    ForEach(Show.allCases) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)
                .padding(.horizontal, 4)
                sections
            }
            #if DEBUG
            .demoBottom()
            #endif
            .navigationTitle("Routines")
            .navigationDestination(for: String.self) { id in
                if let r = pi.routines?.all.first(where: { $0.id == id }) { RoutineDetail(routine: r) }
            }
            .refreshable { await pi.loadRoutines() }
            #if DEBUG
            .onAppear { if DemoLaunch.name == "routine-detail", path.isEmpty { path = ["core:rh-grow"] } }
            #endif
            .task {
                while !Task.isCancelled {
                    await pi.loadRoutines()
                    try? await Task.sleep(for: .seconds(30))
                }
            }
        }
    }

    @ViewBuilder private var sections: some View {
        if pi.routines == nil {
            GlassSection {
                if let error = pi.routinesError {
                    Label(error, systemImage: "exclamationmark.triangle").foregroundStyle(.secondary)
                } else {
                    HStack(spacing: 10) {
                        ProgressView()
                        Text("Loading").foregroundStyle(.secondary)
                    }
                }
            }
        } else {
            let groups = RoutineList.grouped(shown)
            if groups.isEmpty {
                GlassSection {
                    Text(show == .cloud ? "No routines in the cloud yet" : "No routines").foregroundStyle(.secondary)
                } footer: {
                    if show == .cloud {
                        Text("Open Sunday on a computer and sign in on its Routines page to bring them in.")
                    }
                }
            }
            ForEach(groups, id: \.title) { group in
                GlassSection(group.title) {
                    ForEach(group.items) { r in
                        NavigationLink(value: r.id) { RoutineRow(routine: r) }
                            .rowButton(chevron: true)
                    }
                }
            }
            if let error = pi.routinesError {
                Label(error, systemImage: "exclamationmark.triangle")
                    .font(.footnote).foregroundStyle(.secondary).padding(.horizontal, 18)
            } else if let kept = pi.routines?.cloudAt, show != .core {
                Text("Cloud routines as of \(kept.relativeName).")
                    .font(.footnote).foregroundStyle(.secondary).padding(.horizontal, 18)
            }
        }
    }
}

/// One routine in the list: its state as a symbol, its name, how often, and when it runs next.
private struct RoutineRow: View {
    var routine: RoutineList.Routine

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            RoutineMarkView(routine: routine).frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                Text(routine.name)
                    .font(.body.weight(.semibold))
                    .lineLimit(2)
                Text([routine.inCloud ? "Cloud" : "Core", routine.schedule].filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
            Spacer(minLength: 8)
            Text(routine.sideText)
                .font(.subheadline.weight(routine.result == "failed" ? .semibold : .regular))
                .foregroundStyle(routine.result == "failed" ? Color.primary : Color.secondary)
                .monospacedDigit()
        }
    }
}

/// A routine's state without a color: a spinner while it runs, a triangle when it failed, a
/// pause mark when paused, a check when the last run went well, a clock otherwise.
private struct RoutineMarkView: View {
    var routine: RoutineList.Routine

    var body: some View {
        switch routine.result {
        case "running": ProgressView().controlSize(.small)
        case "failed": Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Theme.accent)
        case "paused": Image(systemName: "pause.circle").foregroundStyle(.secondary)
        case "ok": Image(systemName: "checkmark.circle").foregroundStyle(.secondary)
        default: Image(systemName: "clock").foregroundStyle(.secondary)
        }
    }
}

/// Everything about one routine, and the end of its log for one in the Core.
private struct RoutineDetail: View {
    @EnvironmentObject var pi: PiStore
    var routine: RoutineList.Routine
    @State private var log: [String]?
    @State private var logError: String?
    @State private var showAll = false

    var body: some View {
        GlassPage {
            GlassSection {
                LabeledContent("Status") {
                    HStack(spacing: 6) {
                        RoutineMarkView(routine: routine)
                        Text(routine.stateWord)
                    }
                }
                LabeledContent("Where", value: routine.inCloud ? "The cloud" : "The Core")
                if !routine.schedule.isEmpty { LabeledContent("Runs", value: routine.schedule) }
                LabeledContent("Next", value: routine.result == "paused" ? "Paused" : routine.next?.nextName ?? "Not scheduled")
                LabeledContent("Last", value: routine.last?.relativeName ?? "No record")
                if let model = routine.modelName { LabeledContent("Model", value: model) }
            }
            if !routine.summary.isEmpty {
                GlassSection("How the last run went") {
                    Text(routine.summary).textSelection(.enabled)
                }
            }
            if !routine.about.isEmpty {
                GlassSection("What it does") {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(routine.about)
                            .lineLimit(showAll ? nil : 8)
                            .textSelection(.enabled)
                        if routine.about.count > 380 {
                            Button(showAll ? "Show less" : "Show all") { showAll.toggle() }
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
            if !routine.inCloud {
                GlassSection("Latest output") {
                    if let log, !log.isEmpty {
                        ScrollView(.horizontal, showsIndicators: false) {
                            Text(log.joined(separator: "\n"))
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    } else if log != nil {
                        Text("Nothing written yet").foregroundStyle(.secondary)
                    } else if let logError {
                        Label(logError, systemImage: "exclamationmark.triangle").foregroundStyle(.secondary)
                    } else {
                        HStack(spacing: 10) {
                            ProgressView()
                            Text("Reading it").foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .navigationTitle(routine.name)
        .navigationBarTitleDisplayMode(.inline)
        .task {
            guard !routine.inCloud else { return }
            do { log = try await pi.routineLog(routine.id) } catch { logError = PiStore.message(error) }
        }
    }
}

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
        var enabled = true
        var model = ""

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
        /// "Opus 5.5" from "claude-opus-5-5".
        var modelName: String? {
            guard !model.isEmpty else { return nil }
            let parts = model.replacingOccurrences(of: "claude-", with: "").split(separator: "-")
            guard let name = parts.first else { return model }
            return ([name.capitalized] + [parts.dropFirst().joined(separator: ".")]).filter { !$0.isEmpty }.joined(separator: " ")
        }
    }

    var core: [Routine] = []
    var cloud: [Routine] = []
    var cloudAt: Date?

    init(core: [Routine] = [], cloud: [Routine] = [], cloudAt: Date? = nil) {
        self.core = core
        self.cloud = cloud
        self.cloudAt = cloudAt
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
                               enabled: enabled, model: Loose.string(r["model"]) ?? "")
            }
        }
        core = rows(json["core"])
        cloud = rows(json["cloud"])
        cloudAt = Loose.date(json["cloud_at"])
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

#if DEBUG
extension RoutineList {
    static var sample: RoutineList {
        let now = Date()
        return RoutineList(core: [
            .init(id: "core:email-management-check", name: "Email Management Check", about: "Runs the Outlook filter every hour and checks the other mail readers.",
                  schedule: "Every hour", next: now.addingTimeInterval(2700), last: now.addingTimeInterval(-900), result: "running"),
            .init(id: "core:rh-grow", name: "RH grow", about: "Grows the employer record overnight and lands it on develop.",
                  schedule: "Every day at 1 AM", next: now.addingTimeInterval(14 * 3600), last: now.addingTimeInterval(-20 * 3600),
                  result: "failed", summary: "The crawl stopped after 2 h with the board list half read."),
            .init(id: "core:speech-audit", name: "Speech audit", about: "Hourly check of Sunday's speech log for repeats and stale answers.",
                  schedule: "Every hour at :20", next: now.addingTimeInterval(400), last: now.addingTimeInterval(-3200), result: "ok"),
            .init(id: "core:sunday-design", name: "Design upkeep", about: "One careful improvement a day to Sunday's design system and its apps.",
                  schedule: "Every day at 4:30 AM", next: now.addingTimeInterval(7 * 3600), last: now.addingTimeInterval(-17 * 3600), result: "ok",
                  summary: "Tightened the Conversations list's row spacing on the Mac and matched it on the phone."),
        ], cloud: [
            .init(id: "cloud:map", name: "Material Locations Map Sync", about: "Keeps the map page and the sheet in step.",
                  schedule: "Every day at 5:23 AM", next: now.addingTimeInterval(9 * 3600), on: "cloud", model: "claude-fable-5-2"),
            .init(id: "cloud:aujs", name: "AUJS Order Notes Cleanup", schedule: "Monday to Saturday at 5 PM", result: "paused",
                  on: "cloud", enabled: false, model: "claude-opus-5-5"),
        ], cloudAt: now.addingTimeInterval(-1800))
    }
}
#endif
