import SwiftUI

/// Every routine Sunday knows of: what the Core runs on a clock (its crontab and timers) and the
/// Claude app's scheduled tasks in the cloud, as one list grouped by what is happening and what
/// runs next. Each opens to its schedule, its last run and what it does.
struct RoutinesView: View {
    @EnvironmentObject var pi: PiStore
    @State private var path: [String] = []
    @State private var adding = false

    private var shown: [RoutineList.Routine] { pi.routines?.all ?? [] }

    var body: some View {
        NavigationStack(path: $path) {
            GlassPage {
                sections
            }
            #if DEBUG
            .demoBottom()
            #endif
            .navigationTitle("Routines")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { HomeButtonView() }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { adding = true } label: { Image(systemName: "plus") }
                        .accessibilityLabel("Add a routine")
                }
            }
            .sheet(isPresented: $adding) {
                NewRoutineSheet()
            }
            .navigationDestination(for: String.self) { id in
                if let r = pi.routines?.all.first(where: { $0.id == id }) {
                    RoutineDetail(routine: r) { path.removeAll() }
                }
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
                    LoadingRow()
                }
            }
        } else {
            let groups = RoutineList.grouped(shown)
            if groups.isEmpty {
                GlassSection {
                    Text("No routines").foregroundStyle(.secondary)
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
                if !routine.schedule.isEmpty {
                    Text(routine.schedule)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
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

/// Everything about one routine: how it runs, how its last run went and what it does.
private struct RoutineDetail: View {
    @EnvironmentObject var pi: PiStore
    @EnvironmentObject var model: SundayModel
    var routine: RoutineList.Routine
    /// Leaves the detail once the routine is gone.
    var gone: () -> Void = {}
    @State private var showAll = false
    @StateObject private var chat: RoutineChat
    @State private var confirmDelete = false
    @State private var deleting = false
    @State private var deleteError: String?

    init(routine: RoutineList.Routine, gone: @escaping () -> Void = {}) {
        self.routine = routine
        self.gone = gone
        _chat = StateObject(wrappedValue: RoutineChat(id: routine.id))
    }

    var body: some View {
        GlassPage {
            GlassSection {
                LabeledContent("Status") {
                    HStack(spacing: 6) {
                        RoutineMarkView(routine: routine)
                        Text(routine.stateWord)
                    }
                }
                if !routine.schedule.isEmpty { LabeledContent("Runs", value: routine.schedule) }
                LabeledContent("Next", value: routine.result == "paused" ? "Paused" : routine.next?.nextName ?? "Not scheduled")
                LabeledContent("Last", value: routine.last?.relativeName ?? "No record")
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
            if routine.editable {
                if !chat.messages.isEmpty || chat.sending || chat.error != nil {
                    GlassSection("Changing it") {
                        RoutineThread(chat: chat)
                    }
                }
                GlassSection(panel: false) {
                    Button(role: .destructive) { confirmDelete = true } label: {
                        Label(deleting ? "Deleting" : "Delete routine", systemImage: "trash")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.glass)
                    .buttonBorderShape(.capsule)
                    .controlSize(.large)
                    .disabled(deleting || routine.protected)
                } footer: {
                    if let deleteError {
                        Label(deleteError, systemImage: "exclamationmark.triangle")
                    } else if routine.protected {
                        Text("This one carries every change to Sunday's Core, so it can't be deleted here.")
                    }
                }
            } else {
                GlassSection(panel: false) { EmptyView() } footer: {
                    Text(routine.inCloud ? "This routine lives in Claude, so change it there." : "The system runs this one, so it can't be changed here.")
                }
            }
        }
        .safeAreaInset(edge: .bottom) {
            if routine.editable && !routine.protected {
                RoutineComposer(chat: chat, prompt: "Tell Sunday what to change") {
                    Task { await pi.loadRoutines() }
                }
            }
        }
        .navigationTitle(routine.name)
        .navigationBarTitleDisplayMode(.inline)
        .task { await chat.load() }
        // While this page is open, what he says or types anywhere in the app is about this
        // routine: it goes to this routine's own chat, by its id, not to the general one.
        .onAppear {
            guard routine.editable && !routine.protected else { return }
            chat.onChanged = { Task { await pi.loadRoutines() } }
            model.openRoutine = chat
        }
        .onDisappear { if model.openRoutine === chat { model.openRoutine = nil } }
        .confirmationDialog("Delete \(routine.name)?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete routine", role: .destructive) {
                Task {
                    deleting = true
                    deleteError = nil
                    do {
                        try await SundayClient().routineDelete(routine.id)
                        await pi.loadRoutines()
                        gone()
                    } catch {
                        deleteError = SundayClient.message(error)
                    }
                    deleting = false
                }
            }
        } message: {
            Text("It stops running and is removed from the Core.")
        }
    }
}

// MARK: - Changing routines by chat

/// The conversation about one routine (or "new", the one being made), kept on the Pi.
@MainActor
final class RoutineChat: ObservableObject {
    let id: String
    @Published var messages: [SundayClient.RoutineMessage] = []
    @Published var sending = false
    @Published var error: String?
    /// Called when an answer made a change.
    var onChanged: () -> Void = {}

    init(id: String) { self.id = id }

    func load(reset: Bool = false) async {
        do { messages = try await SundayClient().routineThread(id, reset: reset) } catch {
            Log.failed("reading a routine's conversation", error)
        }
    }

    /// Sends one message. Returns whether it made a change.
    @discardableResult
    func send(_ text: String) async -> Bool {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !sending else { return false }
        sending = true
        error = nil
        messages.append(.init(mine: true, text: text))
        defer { sending = false }
        do {
            let got = try await SundayClient().routineChat(id, text: text)
            messages = got.thread.isEmpty ? messages + [.init(mine: false, text: got.reply)] : got.thread
            if got.changed { onChanged() }
            if got.changed, id == "new" { messages.append(.init(mine: false, text: "It's in your list now.")) }
            return got.changed
        } catch {
            self.error = SundayClient.message(error)
            return false
        }
    }
}

/// The messages of the conversation: his on the right in ink, Sunday's on glass, three dots while it thinks.
private struct RoutineThread: View {
    @ObservedObject var chat: RoutineChat

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(chat.messages) { m in
                HStack(spacing: 0) {
                    if m.mine { Spacer(minLength: 44) }
                    BubbleView(text: m.text, mine: m.mine)
                    if !m.mine { Spacer(minLength: 44) }
                }
            }
            if chat.sending {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("Working on it").font(.subheadline).foregroundStyle(.secondary)
                }
            }
            if let error = chat.error {
                Label(error, systemImage: "exclamationmark.triangle").font(.footnote.weight(.semibold))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The field at the bottom of a routine (or the new-routine sheet) to message Sunday from.
private struct RoutineComposer: View {
    @ObservedObject var chat: RoutineChat
    var prompt: String
    /// Called when an answer made a change.
    var changed: () -> Void = {}
    @State private var typed = ""
    @FocusState private var focused: Bool

    private var hasText: Bool { !typed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    var body: some View {
        HStack(alignment: .bottom, spacing: 6) {
            TextField(prompt, text: $typed, axis: .vertical)
                .lineLimit(1...5)
                .focused($focused)
                .submitLabel(.send)
                .onSubmit(send)
                .padding(.vertical, 11)
            if hasText {
                SendButton(action: send).disabled(chat.sending)
            }
        }
        .padding(.leading, 16)
        .padding(.trailing, hasText ? 7 : 16)
        .frame(minHeight: 44)
        .glassPane()
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
    }

    private func send() {
        guard hasText, !chat.sending else { return }
        let text = typed
        typed = ""
        Task { if await chat.send(text) { changed() } }
    }
}

/// The add button's sheet: a chat where Sunday helps make a new routine and adds it once he agrees.
private struct NewRoutineSheet: View {
    @EnvironmentObject var pi: PiStore
    @Environment(\.dismiss) private var dismiss
    @StateObject private var chat = RoutineChat(id: "new")

    var body: some View {
        NavigationStack {
            GlassPage {
                if chat.messages.isEmpty && !chat.sending {
                    VStack(spacing: 8) {
                        Image(systemName: "clock.badge.checkmark").font(.system(size: 34)).foregroundStyle(.secondary)
                        Text("What should it do, and when?")
                            .font(.title3.weight(.semibold))
                        Text("Say it the way you'd tell a person: “Every Friday at 4, remind me to send my timesheet.” Sunday asks if anything is unclear and adds it to the list.")
                            .font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.top, 48).padding(.horizontal, 12)
                }
                RoutineThread(chat: chat)
            }
            .safeAreaInset(edge: .bottom) {
                RoutineComposer(chat: chat, prompt: "Describe the routine") {
                    Task { await pi.loadRoutines() }
                }
            }
            .navigationTitle("New routine")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Start over") { Task { await chat.load(reset: true) } }
                        .disabled(chat.messages.isEmpty || chat.sending)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { dismiss() }
                }
            }
            .task { await chat.load() }
        }
        .presentationDetents([.large])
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
