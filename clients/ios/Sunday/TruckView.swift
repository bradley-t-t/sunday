import SwiftUI

/// The truck: its last-known status, buttons that run on the truck through the Pi, the morning
/// and evening routine, and the driving briefing.
struct TruckView: View {
    @EnvironmentObject var model: SundayModel
    @EnvironmentObject var pi: PiStore
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var confirm: TruckAction?
    @State private var showRuns = false

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                List {
                    statusSection
                    controlsSection
                    routineSection
                    holidaysSection
                    briefingSection
                }
                #if DEBUG
                .demoBottom(proxy, to: "briefing-end")
                #endif
            }
            .listStyle(.insetGrouped)
            .navigationTitle("Truck")
            .navigationDestination(isPresented: $showRuns) { RoutineRunsView() }
            .refreshable {
                await model.refreshStatus()
                await pi.loadRoutine()
            }
            .task { await pi.loadRoutine() }
            .confirmationDialog("Are you sure?",
                                isPresented: Binding(get: { confirm != nil }, set: { if !$0 { confirm = nil } }),
                                titleVisibility: .visible, presenting: confirm) { action in
                Button(action.confirmTitle) { run(action) }
                Button("Cancel", role: .cancel) {}
            } message: { action in
                Text(action.confirmMessage)
            }
            #if DEBUG
            .onAppear {
                if DemoLaunch.name == "routine-runs", !showRuns { showRuns = true }
                if DemoLaunch.name == "truck-running", pi.truckRunning == nil { Task { await pi.truck(.start) } }
            }
            #endif
        }
    }

    // MARK: Status

    private var statusSection: some View {
        let s = model.status
        let look = TruckLook(s.truckState)
        return Section {
            HStack(spacing: 14) {
                Image(systemName: look.symbol)
                    .font(.title2.weight(.semibold))
                    .foregroundStyle(look.color)
                    .frame(width: 48, height: 48)
                    .background(look.color.opacity(0.14), in: .circle)
                VStack(alignment: .leading, spacing: 2) {
                    Text(look.title)
                        .font(.title3.weight(.semibold))
                    Text(updated(s))
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
            .padding(.vertical, 4)
            .accessibilityElement(children: .combine)
            LabeledContent {
                Text(s.rangeMiles.map { "\($0) mi" } ?? "Unknown")
            } label: {
                Label("Range", systemImage: "fuelpump")
            }
            LabeledContent {
                Text(tires(s.lowTires))
                    .foregroundStyle(s.lowTires?.isEmpty == false ? Theme.warning : .secondary)
            } label: {
                Label("Tires", systemImage: s.lowTires?.isEmpty == false ? "exclamationmark.tirepressure" : "tirepressure")
            }
        } header: {
            Text("Status")
        } footer: {
            if let say = s.truckSay { Text(say) }
        }
    }

    private func updated(_ s: StatusSnapshot) -> String {
        guard let at = s.truckAt else { return "No report yet" }
        return "Updated \(at.relativeName)" + (s.truckFromCommand ? ", from your last command" : "")
    }

    private func tires(_ low: [String]?) -> String {
        guard let low else { return "Unknown" }
        if low.isEmpty { return "Normal" }
        let names = ListFormatter.localizedString(byJoining: low)
        return names.prefix(1).uppercased() + names.dropFirst() + " low"
    }

    // MARK: Controls

    private var controlsSection: some View {
        let columns = Array(repeating: GridItem(.flexible(), spacing: 10), count: typeSize.isAccessibilitySize ? 2 : 3)
        return Section {
            LazyVGrid(columns: columns, spacing: 10) {
                ForEach(TruckAction.allCases) { action in
                    TruckButton(action: action,
                                running: pi.truckRunning == action,
                                dimmed: pi.truckRunning != nil && pi.truckRunning != action) {
                        if action.asksFirst { confirm = action } else { run(action) }
                    }
                }
            }
            .listRowInsets(EdgeInsets())
            .listRowBackground(Color.clear)
        } header: {
            Text("Controls")
        } footer: {
            if let result = pi.truckResult {
                Label(result.say, systemImage: result.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    .font(.subheadline)
                    .foregroundStyle(result.ok ? Theme.success : Theme.danger)
                    .transition(.opacity)
            } else if pi.truckRunning != nil {
                Text("Waiting on the truck. This can take up to a minute.")
            }
        }
        .animation(.easeOut(duration: 0.2), value: pi.truckRunning)
    }

    private func run(_ action: TruckAction) {
        Task {
            if let status = await pi.truck(action) { model.apply(status) }
        }
    }

    // MARK: Routine

    private var routineSection: some View {
        Section {
            if let r = pi.routine {
                ForEach(r.slots) { SlotRow(slot: $0) }
                NavigationLink {
                    RoutineRunsView()
                } label: {
                    LabeledContent {
                        if let latest = r.runs.first {
                            Text((latest.day ?? latest.finished ?? Date()).dayName)
                        }
                    } label: {
                        Label("Recent runs", systemImage: "clock.arrow.circlepath")
                    }
                }
            } else if let error = pi.routineError {
                Label(error, systemImage: "exclamationmark.triangle")
                    .foregroundStyle(.secondary)
                Button("Try again") { Task { await pi.loadRoutine() } }
            } else {
                HStack(spacing: 10) {
                    ProgressView()
                    Text("Loading").foregroundStyle(.secondary)
                }
            }
        } header: {
            Text("Routine")
        }
    }

    @ViewBuilder private var holidaysSection: some View {
        if let days = pi.routine?.holidays, !days.isEmpty {
            Section {
                ForEach(days) { day in
                    LabeledContent(day.name) {
                        Text(day.date.map { $0.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day()) } ?? day.dateText)
                    }
                }
            } header: {
                Text("Skipped holidays")
            } footer: {
                Text("The weekday morning start doesn't run on these days.")
            }
        }
    }

    // MARK: Briefing

    private var briefingSection: some View {
        let s = model.status
        let playing = model.history.last.map { $0.asked == "Briefing" && $0.live } ?? false
        return Section {
            Button {
                model.briefing()
            } label: {
                HStack {
                    Label("Driving briefing", systemImage: "play.circle.fill")
                    Spacer()
                    if playing { ProgressView() }
                }
            }
            .disabled(playing)
            if let said = s.briefingSaid {
                VStack(alignment: .leading, spacing: 4) {
                    Text(said)
                        .font(.subheadline)
                        .fixedSize(horizontal: false, vertical: true)
                    if let at = s.briefingAt {
                        Text("\(at.dayName) at \(at.formatted(date: .omitted, time: .shortened))")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                .padding(.vertical, 2)
                .id("briefing-end")
            }
        } header: {
            Text("Briefing")
        } footer: {
            Text("Plays it now, the same one CarPlay reads when you start driving.")
        }
    }
}

/// How the truck's state looks: its word, its symbol and its color.
struct TruckLook {
    var title: String
    var symbol: String
    var color: Color

    init(_ state: String?) {
        switch state {
        case "Locked": (title, symbol, color) = ("Locked", "lock.fill", Theme.success)
        case "Unlocked": (title, symbol, color) = ("Unlocked", "lock.open.fill", Theme.warning)
        case "Running": (title, symbol, color) = ("Running", "engine.combustion.fill", Theme.accent)
        case "Off": (title, symbol, color) = ("Off", "power", .secondary)
        default: (title, symbol, color) = ("Unknown", "questionmark", .secondary)
        }
    }
}

/// A large truck button: its symbol and word, a spinner in place of the symbol while it runs.
private struct TruckButton: View {
    var action: TruckAction
    var running: Bool
    var dimmed: Bool
    var tap: () -> Void

    var body: some View {
        Button(action: tap) {
            VStack(spacing: 8) {
                ZStack {
                    if running {
                        ProgressView()
                    } else {
                        Image(systemName: action.symbol)
                            .font(.title2)
                            .foregroundStyle(Theme.accent)
                    }
                }
                .frame(height: 30)
                Text(action.title)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.primary)
                    .multilineTextAlignment(.center)
                    .lineLimit(2)
                    .minimumScaleFactor(0.85)
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, minHeight: 88)
            .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: Theme.cardRadius, style: .continuous))
            .contentShape(.rect(cornerRadius: Theme.cardRadius, style: .continuous))
        }
        .buttonStyle(TilePress())
        .disabled(running || dimmed)
        .opacity(dimmed ? 0.4 : 1)
        .accessibilityLabel(action.title)
        .accessibilityValue(running ? "Waiting on the truck" : "")
    }
}

/// Dims and settles a tile a touch while it's pressed.
struct TilePress: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .opacity(configuration.isPressed ? 0.6 : 1)
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
            .animation(.easeOut(duration: 0.15), value: configuration.isPressed)
    }
}

private struct SlotRow: View {
    var slot: RoutineStatus.Slot

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: slot.slot == "evening" ? "sunset.fill" : "sunrise.fill")
                .foregroundStyle(.secondary)
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                Text(slot.title)
                    .font(.body.weight(.semibold))
                if !slot.detail.isEmpty {
                    Text(slot.detail)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let next = slot.next {
                    Text("Next: \(next.nextName)")
                        .font(.subheadline)
                        .padding(.top, 1)
                }
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Recent runs

/// The routine's latest runs, by day, newest first.
struct RoutineRunsView: View {
    @EnvironmentObject var pi: PiStore

    private var days: [(Date, [RoutineStatus.Run])] {
        let runs = pi.routine?.runs ?? []
        var order: [Date] = []
        var groups: [Date: [RoutineStatus.Run]] = [:]
        for run in runs {
            let day = Calendar.current.startOfDay(for: run.day ?? run.finished ?? Date())
            if groups[day] == nil { order.append(day) }
            groups[day, default: []].append(run)
        }
        return order.sorted(by: >).map { ($0, groups[$0]!) }
    }

    var body: some View {
        List {
            ForEach(days, id: \.0) { day, runs in
                Section(day.dayName) {
                    ForEach(runs) { RunRow(run: $0) }
                }
            }
        }
        .listStyle(.insetGrouped)
        .overlay {
            if pi.routine != nil && days.isEmpty {
                ContentUnavailableView("No runs yet", systemImage: "truck.pickup.side",
                                       description: Text("Each morning and evening run shows here with how it went."))
            } else if pi.routine == nil, let error = pi.routineError {
                ContentUnavailableView("Couldn't load the runs", systemImage: "exclamationmark.triangle",
                                       description: Text(error))
            }
        }
        .navigationTitle("Recent runs")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await pi.loadRoutine() }
    }
}

private struct RunRow: View {
    var run: RoutineStatus.Run

    private var mark: (String, Color) {
        switch run.kind {
        case .good: return ("checkmark.circle.fill", Theme.success)
        case .skipped: return ("minus.circle.fill", .secondary)
        case .partial: return ("exclamationmark.circle.fill", Theme.warning)
        case .failed: return ("xmark.circle.fill", Theme.danger)
        case .pending: return ("clock", .secondary)
        }
    }

    private var meta: String {
        var bits: [String] = []
        if !run.slot.isEmpty { bits.append(run.slot == "evening" ? "Evening" : run.slot == "morning" ? "Morning" : run.slot.capitalized) }
        if let at = run.finished { bits.append(at.formatted(date: .omitted, time: .shortened)) }
        return bits.joined(separator: " · ")
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: mark.0)
                .font(.title3)
                .foregroundStyle(mark.1)
                .frame(width: 26)
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 6 }
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 8) {
                    Text(run.title).font(.body.weight(.semibold))
                    if run.test { TestBadge() }
                }
                if !run.body.isEmpty {
                    Text(run.body)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !meta.isEmpty {
                    Text(meta)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }
}

struct TestBadge: View {
    var body: some View {
        Text("Test")
            .font(.caption2.weight(.semibold))
            .foregroundStyle(.secondary)
            .padding(.horizontal, 7)
            .padding(.vertical, 2)
            .background(Color.secondary.opacity(0.15), in: .capsule)
    }
}
