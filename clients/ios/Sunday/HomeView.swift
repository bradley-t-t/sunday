import Charts
import CoreLocation
import SwiftUI

// Home is what Sunday is thinking and working on right now. The Pi keeps one live feed of everything
// (voice turns, tool work, jobs, weather, calendar, truck, presence, sites, mail, recent actions) and a
// model arranges it: which blocks, in what order and how big, in one of four layouts. The app draws
// whatever arrangement it's handed from a fixed set of components, and the numbers inside them move
// live over a server-sent event stream (`/car/home/stream`).

// MARK: The feed

/// One block of the arrangement: a component, the source it shows and how big.
struct HomeBlock: Identifiable, Equatable {
    var id: String
    var type: String
    var source: String
    var metric: String?
    var size: String
    var title: String?
    var text: String?

    init?(_ json: [String: Any]) {
        guard let id = Loose.string(json["id"]), let type = Loose.string(json["type"]) else { return nil }
        self.id = id
        self.type = type
        source = Loose.string(json["source"]) ?? ""
        metric = Loose.string(json["metric"])
        size = Loose.string(json["size"]) ?? "m"
        title = Loose.string(json["title"])
        text = Loose.string(json["text"])
    }
}

/// A summary of one source, as the Pi shaped it.
struct HomeCard: Equatable {
    var title: String
    var headline: String
    var detail: String
    var symbol: String
    var status: String

    init(_ json: [String: Any]) {
        title = Loose.string(json["title"]) ?? ""
        headline = Loose.string(json["headline"]) ?? ""
        detail = Loose.string(json["detail"]) ?? ""
        symbol = Loose.string(json["symbol"]) ?? "circle"
        status = Loose.string(json["status"]) ?? "ok"
    }
}

struct HomeLine: Identifiable, Equatable {
    var id: String
    var time: String
    var title: String
    var detail: String
    var state: String
}

struct HomeFeed: Equatable {
    var layout = "focus"
    var headline = ""
    var summary = ""
    var blocks: [HomeBlock] = []
    var data: [String: Any] = [:]
    var rev = 0

    static func == (a: HomeFeed, b: HomeFeed) -> Bool { a.rev == b.rev }

    init() {}

    init?(_ json: [String: Any]) {
        guard let layout = json["layout"] as? [String: Any] else { return nil }
        self.layout = Loose.string(layout["layout"]) ?? "focus"
        headline = Loose.string(layout["headline"]) ?? ""
        summary = Loose.string(layout["summary"]) ?? ""
        blocks = (layout["blocks"] as? [[String: Any]] ?? []).compactMap(HomeBlock.init)
        data = json["data"] as? [String: Any] ?? [:]
        rev = Int(Loose.double(json["rev"]) ?? 0)
    }

    private func dict(_ group: String, _ key: String) -> [String: Any]? {
        (data[group] as? [String: Any])?[key] as? [String: Any]
    }

    func card(_ source: String) -> HomeCard? { dict("cards", source).map(HomeCard.init) }

    func metric(_ key: String) -> (value: String, label: String, symbol: String)? {
        guard let m = dict("metrics", key) else { return nil }
        return (Loose.string(m["value"]) ?? "", Loose.string(m["label"]) ?? "", Loose.string(m["symbol"]) ?? "circle")
    }

    func ring(_ key: String) -> (fraction: Double, value: String, label: String)? {
        guard let r = dict("rings", key) else { return nil }
        return (min(1, max(0, Loose.double(r["fraction"]) ?? 0)), Loose.string(r["value"]) ?? "", Loose.string(r["label"]) ?? "")
    }

    func ticker(_ key: String) -> [String] {
        (data["tickers"] as? [String: Any])?[key] as? [String] ?? []
    }

    func timeline(_ key: String) -> [HomeLine] {
        ((data["timelines"] as? [String: Any])?[key] as? [[String: Any]] ?? []).compactMap { l in
            guard let id = Loose.string(l["id"]) else { return nil }
            return HomeLine(id: id, time: Loose.string(l["time"]) ?? "", title: Loose.string(l["title"]) ?? "",
                            detail: Loose.string(l["detail"]) ?? "", state: Loose.string(l["state"]) ?? "past")
        }
    }

    func chart(_ key: String) -> (label: String, unit: String, points: [(Date, Double)])? {
        guard let c = dict("charts", key) else { return nil }
        let pts = (c["points"] as? [[String: Any]] ?? []).compactMap { p -> (Date, Double)? in
            guard let t = Loose.double(p["t"]), let v = Loose.double(p["v"]) else { return nil }
            return (Date(timeIntervalSince1970: t), v)
        }
        return (Loose.string(c["label"]) ?? "", Loose.string(c["unit"]) ?? "", pts)
    }

    var truckState: String { Loose.string((data["truck"] as? [String: Any])?["state"]) ?? "Unknown" }
    var truckRange: Int? { Loose.double((data["truck"] as? [String: Any])?["range"]).map(Int.init) }
}

/// Holds the stream open and keeps the latest feed. It reconnects by itself.
@MainActor
final class HomeStore: ObservableObject {
    @Published var feed = HomeFeed()
    @Published var live = false
    @Published var loaded = false
    @Published var error: String?

    private static let session: URLSession = {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 45
        config.timeoutIntervalForResource = 24 * 3600
        config.waitsForConnectivity = true
        return URLSession(configuration: config)
    }()

    /// Runs until cancelled: connect, read events, and connect again when the line drops.
    func run() async {
        let place = await OneLocation.get(timeout: 3)
        while !Task.isCancelled {
            do {
                try await stream(place)
            } catch is CancellationError {
                break
            } catch {
                self.error = PiStore.message(error)
            }
            live = false
            try? await Task.sleep(for: .seconds(3))
        }
        live = false
    }

    private func stream(_ place: CLLocation?) async throws {
        var parts = URLComponents(string: Settings.endpoint.trimmingCharacters(in: .whitespaces))!
        parts.path = "/car/home/stream"
        if let c = place?.coordinate {
            parts.queryItems = [.init(name: "lat", value: String(c.latitude)), .init(name: "lon", value: String(c.longitude))]
        }
        var request = URLRequest(url: parts.url!)
        request.setValue(Settings.key, forHTTPHeaderField: "X-Sunday-Key")
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        let (bytes, response) = try await Self.session.bytes(for: request)
        switch (response as? HTTPURLResponse)?.statusCode ?? 0 {
        case 200: break
        case 403: throw SundayClient.Failure.wrongKey
        case 404: throw SundayClient.Failure.missing
        case 429: throw SundayClient.Failure.shutOut
        case let code: throw SundayClient.Failure.server(code)
        }
        var name = ""
        for try await line in bytes.lines {
            if line.hasPrefix("event:") {
                name = line.dropFirst(6).trimmingCharacters(in: .whitespaces)
            } else if line.hasPrefix("data:") {
                let body = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
                if let json = Loose.object(Data(body.utf8)), let next = HomeFeed(json) {
                    receive(next, event: name)
                }
            }
        }
    }

    private func receive(_ next: HomeFeed, event: String) {
        error = nil
        live = true
        withAnimation(.smooth(duration: 0.55)) {
            feed = next
            loaded = true
        }
    }
}

// MARK: The page

struct HomeView: View {
    @EnvironmentObject var model: SundayModel
    @EnvironmentObject var pi: PiStore
    @StateObject private var store = HomeStore()
    @Environment(\.scenePhase) private var phase
    @State private var confirm: TruckAction?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    header
                    if store.loaded {
                        blocks
                    } else {
                        placeholder
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 6)
                .padding(.bottom, 28)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background { Backdrop() }
            .toolbar(.hidden, for: .navigationBar)
            .refreshable { try? await Task.sleep(for: .milliseconds(400)) }
            .task(id: phase) {
                guard phase == .active, !model.demo else { return }
                await store.run()
            }
            .confirmationDialog("Are you sure?",
                                isPresented: Binding(get: { confirm != nil }, set: { if !$0 { confirm = nil } }),
                                titleVisibility: .visible, presenting: confirm) { action in
                Button(action.confirmTitle) { run(action) }
                Button("Cancel", role: .cancel) {}
            } message: { action in
                Text(action.confirmMessage)
            }
        }
    }

    private func run(_ action: TruckAction) {
        Task { if let status = await pi.truck(action) { model.apply(status) } }
    }

    // MARK: Header

    private var header: some View {
        let feed = store.feed
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                LiveDot(on: store.live)
                Text(store.live ? "Live" : (store.error ?? "Connecting"))
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .contentTransition(.opacity)
                Spacer()
                Text(Date.now.formatted(.dateTime.weekday(.wide).month().day()))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            Text(feed.headline.isEmpty ? "Sunday" : feed.headline)
                .font(.system(size: feed.layout == "briefing" ? 34 : 28, weight: .bold, design: .rounded))
                .fixedSize(horizontal: false, vertical: true)
                .contentTransition(.opacity)
            if !feed.summary.isEmpty {
                Text(feed.summary)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .contentTransition(.opacity)
            }
        }
        .padding(.horizontal, 4)
        .animation(.smooth, value: feed.headline + feed.summary)
    }

    private var placeholder: some View {
        VStack(spacing: 14) {
            ForEach(0..<3, id: \.self) { _ in
                RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
                    .fill(.quaternary)
                    .frame(height: 96)
                    .phaseAnimator([0.45, 1.0]) { v, o in v.opacity(o) } animation: { _ in .easeInOut(duration: 0.9) }
            }
        }
    }

    // MARK: Arrangement

    /// The blocks as rows: a large block is a row to itself, and two others share one. "stack" is one column.
    private var rows: [[HomeBlock]] {
        let feed = store.feed
        let all = feed.blocks
        if feed.layout == "stack" || feed.layout == "briefing" { return all.map { [$0] } }
        var out: [[HomeBlock]] = []
        var i = 0
        if feed.layout == "focus", let first = all.first { out.append([first]); i = 1 }
        while i < all.count {
            let b = all[i]
            if b.size == "l" || b.type == "controls" || b.type == "actions" || b.type == "timeline" && b.size != "s" || i + 1 >= all.count {
                out.append([b]); i += 1
            } else if let n = all[safe: i + 1], !(n.size == "l" || n.type == "controls" || n.type == "actions" || n.type == "timeline" && n.size != "s") {
                out.append([b, n]); i += 2
            } else {
                out.append([b]); i += 1
            }
        }
        return out
    }

    private var blocks: some View {
        VStack(spacing: 12) {
            if store.feed.layout == "briefing", !store.feed.ticker("tasks").isEmpty || !store.feed.ticker("actions").isEmpty {
                // The briefing layout opens on a ticker.
                TickerBlock(feed: store.feed, source: store.feed.ticker("tasks").isEmpty ? "actions" : "tasks", title: nil)
                    .transition(.opacity)
            }
            ForEach(rows, id: \.first!.id) { row in
                HStack(alignment: .top, spacing: 12) {
                    ForEach(row) { block in
                        cell(block)
                            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .transition(.asymmetric(insertion: .scale(scale: 0.94).combined(with: .opacity), removal: .opacity))
            }
        }
        .animation(.smooth(duration: 0.6), value: store.feed.blocks.map(\.id))
    }

    @ViewBuilder private func cell(_ block: HomeBlock) -> some View {
        let feed = store.feed
        switch block.type {
        case "card": CardBlock(card: feed.card(block.source), title: block.title)
        case "stat": StatBlock(metric: block.metric.flatMap(feed.metric))
        case "ring": RingBlock(ring: block.metric.flatMap(feed.ring), card: feed.card(block.source))
        case "ticker": TickerBlock(feed: feed, source: block.source, title: block.title)
        case "timeline": TimelineBlock(feed: feed, source: block.source, title: block.title)
        case "chart": ChartBlock(chart: block.metric.flatMap(feed.chart))
        case "text": TextBlock(text: block.text ?? "")
        case "controls": ControlsBlock(feed: feed, confirm: $confirm, run: run)
        case "actions": ActionsBlock()
        default: EmptyView()
        }
    }
}

private extension Array {
    subscript(safe i: Int) -> Element? { indices.contains(i) ? self[i] : nil }
}

// MARK: Pieces

/// A pane of glass every block sits on.
private struct Tile<Content: View>: View {
    var title: String?
    var symbol: String?
    var status = "ok"
    @ViewBuilder var content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
        VStack(alignment: .leading, spacing: 10) {
            if title != nil || symbol != nil {
                HStack(spacing: 6) {
                    if let symbol { Image(systemName: symbol).font(.footnote.weight(.semibold)) }
                    if let title { Text(title).font(.footnote.weight(.semibold)) }
                    Spacer(minLength: 0)
                    if status == "live" { LiveDot(on: true) }
                    if status == "alert" { Image(systemName: "exclamationmark.triangle.fill").font(.footnote) }
                    if status == "watch" { Image(systemName: "circle.fill").font(.system(size: 6)) }
                }
                .foregroundStyle(.secondary)
            }
            content
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .glassEffect(.regular, in: shape)
        .overlay {
            if status == "live" {
                shape.strokeBorder(Color.primary.opacity(0.18), lineWidth: 1)
                    .phaseAnimator([0.3, 1.0]) { v, o in v.opacity(o) } animation: { _ in .easeInOut(duration: 1.4) }
            }
        }
    }
}

/// A dot that breathes while the thing it marks is live.
private struct LiveDot: View {
    var on: Bool

    var body: some View {
        ZStack {
            if on {
                Circle().fill(Color.primary)
                    .phaseAnimator([0.35, 1.0]) { v, o in v.opacity(o) } animation: { _ in .easeInOut(duration: 1.0) }
            } else {
                Circle().strokeBorder(Color.secondary, lineWidth: 1.5)
            }
        }
        .frame(width: 8, height: 8)
        .accessibilityHidden(true)
    }
}

private struct CardBlock: View {
    var card: HomeCard?
    var title: String?

    var body: some View {
        if let c = card {
            Tile(title: title ?? c.title, symbol: c.symbol, status: c.status) {
                Text(c.headline)
                    .font(.title3.weight(.semibold))
                    .fixedSize(horizontal: false, vertical: true)
                    .contentTransition(.opacity)
                if !c.detail.isEmpty {
                    Text(c.detail)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .contentTransition(.opacity)
                }
            }
            .animation(.smooth, value: c)
        }
    }
}

private struct StatBlock: View {
    var metric: (value: String, label: String, symbol: String)?

    var body: some View {
        if let m = metric {
            Tile(title: m.label, symbol: m.symbol) {
                Text(m.value)
                    .font(.system(size: 40, weight: .semibold, design: .rounded))
                    .minimumScaleFactor(0.5)
                    .lineLimit(1)
                    .contentTransition(.numericText())
            }
            .animation(.smooth, value: m.value)
        }
    }
}

private struct RingBlock: View {
    var ring: (fraction: Double, value: String, label: String)?
    var card: HomeCard?

    var body: some View {
        if let r = ring {
            Tile(title: r.label, symbol: nil, status: card?.status ?? "ok") {
                ZStack {
                    Circle().stroke(Color.primary.opacity(0.12), lineWidth: 9)
                    Circle()
                        .trim(from: 0, to: max(0.001, r.fraction))
                        .stroke(Color.primary, style: StrokeStyle(lineWidth: 9, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                    Text(r.value)
                        .font(.system(.headline, design: .rounded).weight(.semibold))
                        .contentTransition(.numericText())
                }
                .frame(width: 84, height: 84)
                .frame(maxWidth: .infinity)
                .animation(.smooth(duration: 0.8), value: r.fraction)
                if let c = card, c.status == "alert" {
                    Text(c.detail).font(.caption).foregroundStyle(.secondary).lineLimit(3)
                }
            }
        }
    }
}

private struct TickerBlock: View {
    var feed: HomeFeed
    var source: String
    var title: String?

    private var heading: String {
        title ?? ["tasks": "Working on", "actions": "Lately", "voice": "Voice", "mind": "Thinking about", "jobs": "Jobs"][source] ?? "Activity"
    }

    var body: some View {
        let lines = Array(feed.ticker(source).prefix(4))
        Tile(title: heading, symbol: "text.line.first.and.arrowtriangle.forward", status: lines.isEmpty ? "ok" : "live") {
            if lines.isEmpty {
                Text("Quiet right now.").font(.subheadline).foregroundStyle(.secondary)
            }
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(lines.enumerated()), id: \.element) { i, line in
                    Text(line)
                        .font(i == 0 ? .subheadline.weight(.semibold) : .footnote)
                        .foregroundStyle(i == 0 ? .primary : .secondary)
                        .lineLimit(2)
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
            }
            .animation(.smooth(duration: 0.5), value: lines)
        }
    }
}

private struct TimelineBlock: View {
    var feed: HomeFeed
    var source: String
    var title: String?

    var body: some View {
        let items = Array(feed.timeline(source).prefix(5))
        let heading = title ?? ["calendar": "Coming up", "actions": "Recent actions", "jobs": "Jobs"][source] ?? "Timeline"
        Tile(title: heading, symbol: source == "calendar" ? "calendar" : "clock.arrow.circlepath") {
            if items.isEmpty {
                Text(source == "calendar" ? "Nothing on the calendar." : "Nothing yet.").font(.subheadline).foregroundStyle(.secondary)
            }
            VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(items.enumerated()), id: \.element.id) { i, item in
                    HStack(alignment: .top, spacing: 12) {
                        VStack(spacing: 0) {
                            marker(item.state)
                                .frame(width: 12, height: 12)
                                .padding(.top, 4)
                            if i < items.count - 1 {
                                Rectangle().fill(Color.primary.opacity(0.15)).frame(width: 1.5).frame(maxHeight: .infinity)
                            }
                        }
                        VStack(alignment: .leading, spacing: 2) {
                            Text(item.title)
                                .font(.subheadline.weight(item.state == "now" || item.state == "next" || item.state == "bad" ? .semibold : .regular))
                                .lineLimit(2)
                            Text([item.time, item.detail].filter { !$0.isEmpty }.joined(separator: " · "))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                        .padding(.bottom, 12)
                        Spacer(minLength: 0)
                    }
                    .transition(.opacity.combined(with: .move(edge: .leading)))
                }
            }
            .animation(.smooth(duration: 0.5), value: items)
        }
    }

    @ViewBuilder private func marker(_ state: String) -> some View {
        switch state {
        case "now": Circle().fill(Color.primary)
        case "next": Circle().strokeBorder(Color.primary, lineWidth: 2)
        case "bad": Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11))
        default: Circle().fill(Color.primary.opacity(0.3))
        }
    }
}

extension HomeLine: Hashable {}

private struct ChartBlock: View {
    var chart: (label: String, unit: String, points: [(Date, Double)])?

    var body: some View {
        if let c = chart, c.points.count > 1 {
            Tile(title: c.label, symbol: "chart.xyaxis.line") {
                Chart(Array(c.points.enumerated()), id: \.offset) { _, p in
                    AreaMark(x: .value("Time", p.0), y: .value(c.label, p.1))
                        .interpolationMethod(.catmullRom)
                        .foregroundStyle(LinearGradient(colors: [Color.primary.opacity(0.25), .clear], startPoint: .top, endPoint: .bottom))
                    LineMark(x: .value("Time", p.0), y: .value(c.label, p.1))
                        .interpolationMethod(.catmullRom)
                        .foregroundStyle(Color.primary)
                        .lineStyle(StrokeStyle(lineWidth: 2.5, lineCap: .round))
                }
                .chartYScale(domain: .automatic(includesZero: false))
                .chartXAxis { AxisMarks(values: .stride(by: .hour, count: 3)) { AxisValueLabel(format: .dateTime.hour()) } }
                .chartYAxis { AxisMarks(position: .leading) { v in AxisValueLabel { if let d = v.as(Double.self) { Text("\(Int(d))\(c.unit)") } } } }
                .frame(height: 110)
            }
            .animation(.smooth(duration: 0.8), value: c.points.map(\.1))
        }
    }
}

private struct TextBlock: View {
    var text: String

    var body: some View {
        Tile(title: nil, symbol: nil) {
            Text(text)
                .font(.body)
                .fixedSize(horizontal: false, vertical: true)
                .contentTransition(.opacity)
        }
        .animation(.smooth, value: text)
    }
}

/// The truck at a glance with its four main buttons. Unlock and start ask first.
private struct ControlsBlock: View {
    @EnvironmentObject var pi: PiStore
    var feed: HomeFeed
    @Binding var confirm: TruckAction?
    var run: (TruckAction) -> Void

    var body: some View {
        let look = TruckLook(feed.truckState)
        Tile(title: "Truck", symbol: look.symbol, status: feed.card("truck")?.status ?? "ok") {
            HStack(alignment: .firstTextBaseline) {
                Text(look.title)
                    .font(.title3.weight(.semibold))
                    .contentTransition(.opacity)
                Spacer()
                if let r = feed.truckRange {
                    Text("\(r) mi")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .contentTransition(.numericText())
                }
            }
            .animation(.smooth, value: feed.truckState)
            HStack(spacing: 8) {
                ForEach([TruckAction.lock, .unlock, .start, .stop]) { action in
                    Button {
                        if action.asksFirst { confirm = action } else { run(action) }
                    } label: {
                        VStack(spacing: 4) {
                            if pi.truckRunning == action {
                                ProgressView().frame(height: 22)
                            } else {
                                Image(systemName: action.symbol).font(.title3).frame(height: 22)
                            }
                            Text(action.title).font(.caption2.weight(.semibold))
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 8)
                    }
                    .buttonStyle(.glass)
                    .disabled(pi.truckRunning != nil)
                }
            }
            if let result = pi.truckResult {
                Label(result.say, systemImage: result.ok ? "checkmark" : "exclamationmark.triangle.fill")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .transition(.opacity)
            }
        }
        .animation(.smooth, value: pi.truckResult?.say)
    }
}

private struct ActionsBlock: View {
    @EnvironmentObject var model: SundayModel

    var body: some View {
        HStack(spacing: 10) {
            Button { model.tab = .chat } label: {
                Label("Talk", systemImage: "waveform").frame(maxWidth: .infinity)
            }
            .buttonStyle(.glassProminent)
            Button { model.tab = .truck } label: {
                Label("Truck", systemImage: "truck.pickup.side").frame(maxWidth: .infinity)
            }
            .buttonStyle(.glass)
            Button { model.tab = .routines } label: {
                Label("Routines", systemImage: "repeat").frame(maxWidth: .infinity)
            }
            .buttonStyle(.glass)
        }
        .controlSize(.large)
        .labelStyle(.titleAndIcon)
        .font(.subheadline.weight(.semibold))
    }
}
