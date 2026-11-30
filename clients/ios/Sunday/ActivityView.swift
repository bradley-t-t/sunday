import SwiftUI
import UIKit

/// What Sunday is doing in the background: the Pi's jobs (running, waiting and lately finished)
/// and the follow-ups that came back to this phone.
struct ActivityView: View {
    @EnvironmentObject var model: SundayModel
    @EnvironmentObject var pi: PiStore
    @State private var stopping: JobList.Job?
    @State private var stopError: String?
    @State private var path: [UUID] = []

    private var followUps: [Exchange] {
        model.history.filter { $0.followUp != nil }.sorted { $0.when > $1.when }
    }

    var body: some View {
        NavigationStack(path: $path) {
            GlassPage {
                jobsSections
                followUpsSection
            }
            #if DEBUG
            .demoBottom()
            #endif
            .navigationTitle("Activity")
            .navigationDestination(for: UUID.self) { FollowUpDetail(id: $0) }
            .refreshable { await pi.loadJobs() }
            .task {
                // Read the list again every little while the screen is up.
                while !Task.isCancelled {
                    await pi.loadJobs()
                    try? await Task.sleep(for: .seconds(10))
                }
            }
            .confirmationDialog("Stop this operation?",
                                isPresented: Binding(get: { stopping != nil }, set: { if !$0 { stopping = nil } }),
                                titleVisibility: .visible, presenting: stopping) { job in
                Button("Stop operation", role: .destructive) {
                    Task { stopError = await pi.stop(job) }
                }
                Button("Cancel", role: .cancel) {}
            } message: { job in
                Text("“\(job.label)” \(job.onMac ? "on your laptop" : "in the Core") stops where it is.")
            }
            .alert("Couldn't stop it", isPresented: Binding(get: { stopError != nil }, set: { if !$0 { stopError = nil } })) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(stopError ?? "")
            }
            #if DEBUG
            .onAppear {
                if DemoLaunch.name == "followup", path.isEmpty, let first = followUps.first { path = [first.id] }
            }
            #endif
        }
    }

    // MARK: Jobs

    @ViewBuilder private var jobsSections: some View {
        let list = pi.jobs
        GlassSection("Operations") {
            if let list, !list.active.isEmpty {
                ForEach(list.active) { job in
                    ActiveJobRow(job: job) { stopping = job }
                }
            } else if list == nil, let error = pi.jobsError {
                Label(error, systemImage: "exclamationmark.triangle")
                    .foregroundStyle(.secondary)
            } else if list == nil {
                HStack(spacing: 10) {
                    ProgressView()
                    Text("Loading").foregroundStyle(.secondary)
                }
            } else {
                Text("Nothing underway")
                    .foregroundStyle(.secondary)
            }
        } footer: {
            if list != nil, let error = pi.jobsError {
                Label(error, systemImage: "exclamationmark.triangle")
            }
        }
        if let finished = list?.finished, !finished.isEmpty {
            GlassSection("Finished") {
                ForEach(finished) { job in
                    NavigationLink {
                        JobDetail(job: job)
                    } label: {
                        FinishedJobRow(job: job)
                    }
                    .rowButton(chevron: true)
                }
            }
        }
    }

    // MARK: Follow-ups

    private var followUpsSection: some View {
        GlassSection("Follow-ups") {
            if followUps.isEmpty {
                Text("No follow-ups yet")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(followUps) { e in
                    NavigationLink(value: e.id) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(e.asked == "Follow-up" ? "Follow-up" : e.asked)
                                .font(.body.weight(.semibold))
                                .lineLimit(2)
                            if let said = e.said {
                                Text(said)
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(2)
                            }
                            Text("\(e.when.dayName), \(e.when.formatted(date: .omitted, time: .shortened))")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .rowButton(chevron: true)
                }
            }
        } footer: {
            Text("Answers that took longer than the question could wait. Each one is also a notification.")
        }
    }
}

/// A running or waiting job: what it is, where, for how long, and Stop.
private struct ActiveJobRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var job: JobList.Job
    var stop: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Group {
                if job.running {
                    ProgressView()
                } else {
                    Image(systemName: "clock").foregroundStyle(.secondary)
                }
            }
            .frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                Text(job.label)
                    .font(.body.weight(.semibold))
                    .fixedSize(horizontal: false, vertical: true)
                TimelineView(.periodic(from: .now, by: 1)) { _ in
                    Text(detail)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
                // At the largest text sizes Stop goes under the words, so they keep the row's width.
                if typeSize.isAccessibilitySize { stopButton.padding(.top, 4) }
            }
            if !typeSize.isAccessibilitySize {
                Spacer(minLength: 8)
                stopButton
            }
        }
    }

    private var stopButton: some View {
        Button("Stop", role: .destructive, action: stop)
            .buttonStyle(.glass)
            .controlSize(.small)
    }

    private var detail: String {
        if job.running {
            let since = job.started ?? job.created
            return job.placeText + (since.map { " · " + Date().timeIntervalSince($0).shortDuration } ?? "")
        }
        let since = job.created
        return job.placeText + " · Waiting" + (since.map { " " + Date().timeIntervalSince($0).shortDuration } ?? "")
    }
}

/// A job that ended: how, where, when, and the start of what it came back with.
private struct FinishedJobRow: View {
    var job: JobList.Job

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: JobMark(job).symbol)
                .foregroundStyle(JobMark(job).color)
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                Text(job.label)
                    .font(.body.weight(.semibold))
                if let text = job.result ?? job.error {
                    Text(text)
                        .font(.subheadline.weight(job.result == nil ? .semibold : .regular))
                        .foregroundStyle(job.result == nil ? Color.primary : Color.secondary)
                        .lineLimit(3)
                }
                Text(meta)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private var meta: String {
        var bits = [JobMark(job).word, job.placeText]
        if let ended = job.ended { bits.append(ended.relativeName) }
        return bits.joined(separator: " · ")
    }
}

struct JobMark {
    var symbol: String
    var color: Color
    var word: String

    init(_ job: JobList.Job) {
        switch job.status {
        case "done": (symbol, color, word) = ("checkmark.circle.fill", Theme.accent, "Done")
        case "failed": (symbol, color, word) = ("exclamationmark.triangle.fill", Theme.accent, "Failed")
        case "stopped": (symbol, color, word) = ("stop.circle.fill", .secondary, "Stopped")
        case "running": (symbol, color, word) = ("circle.dotted", Theme.accent, "Running")
        case "queued": (symbol, color, word) = ("clock", .secondary, "Waiting")
        default: (symbol, color, word) = ("circle", .secondary, job.status.capitalized)
        }
    }
}

/// Everything about one finished job.
private struct JobDetail: View {
    var job: JobList.Job

    var body: some View {
        GlassPage {
            GlassSection {
                LabeledContent("Status") {
                    Label(JobMark(job).word, systemImage: JobMark(job).symbol)
                        .foregroundStyle(JobMark(job).color)
                }
                LabeledContent("Where", value: job.onMac ? "Your laptop" : "The Core")
                if let started = job.started, let ended = job.ended {
                    LabeledContent("Took", value: ended.timeIntervalSince(started).shortDuration)
                }
                if let ended = job.ended {
                    LabeledContent("Ended", value: "\(ended.dayName), \(ended.formatted(date: .omitted, time: .shortened))")
                }
            }
            if let asked = job.asked {
                GlassSection("You asked") {
                    Text(asked)
                }
            }
            if let result = job.result {
                GlassSection("Result") {
                    Text(result)
                        .textSelection(.enabled)
                }
            }
            if let error = job.error {
                GlassSection("What went wrong") {
                    Text(error)
                        .fontWeight(.semibold)
                        .textSelection(.enabled)
                }
            }
        }
        .navigationTitle(job.label)
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// One follow-up, to read and play.
private struct FollowUpDetail: View {
    @EnvironmentObject var model: SundayModel
    var id: UUID

    var body: some View {
        if let e = model.history.first(where: { $0.id == id }) {
            GlassPage {
                if e.asked != "Follow-up" {
                    GlassSection("You asked") {
                        Text(e.asked)
                    }
                }
                GlassSection("Sunday") {
                    Text(e.said ?? "")
                        .textSelection(.enabled)
                } footer: {
                    Text("\(e.when.dayName), \(e.when.formatted(date: .omitted, time: .shortened))")
                }
                GlassSection {
                    Button {
                        Task { await model.play(e) }
                    } label: {
                        Label("Play", systemImage: "play.fill")
                            .fontWeight(.medium)
                    }
                    .disabled(model.speaking || model.busy)
                    .rowButton()
                    Button {
                        UIPasteboard.general.string = e.said
                    } label: {
                        Label("Copy", systemImage: "doc.on.doc")
                            .fontWeight(.medium)
                    }
                    .rowButton()
                }
            }
            .navigationTitle("Follow-up")
            .navigationBarTitleDisplayMode(.inline)
        } else {
            ContentUnavailableView("Not here any more", systemImage: "text.bubble",
                                   description: Text("The conversation was cleared."))
                .background { Backdrop() }
        }
    }
}
