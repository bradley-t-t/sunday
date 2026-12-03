import SwiftUI

// Home is what Sunday is working on and thinking about right now, and what needs the owner. The Pi keeps one
// live picture of it (`car/services/feeds/HomeFeedService.py`) and sends it already shaped. The page draws the copy it kept
// from the last visit, then asks for a fresh snapshot (`/car/home`) and holds a server-sent event
// stream open (`/car/home/stream`); whatever arrives replaces the copy in place.

// MARK: The picture

struct HomeEntry: Identifiable, Equatable, Decodable {
    var id: String
    var title = ""
    var detail = ""
    var text = ""
    var state = ""
    var level = ""
    var symbol = ""
    var at: Double?

    private enum Key: String, CodingKey { case id, title, detail, text, state, level, symbol, at }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Key.self)
        id = c.loose(.id) ?? UUID().uuidString
        title = c.loose(.title) ?? ""
        detail = c.loose(.detail) ?? ""
        text = c.loose(.text) ?? ""
        state = c.loose(.state) ?? ""
        level = c.loose(.level) ?? ""
        symbol = c.loose(.symbol) ?? ""
        at = c.loose(.at)
    }

    var date: Date? { at.map { Date(timeIntervalSince1970: $0) } }
}

struct HomePage: Equatable, Decodable {
    var state = "calm"
    var headline = ""
    var detail = ""
    var working: [HomeEntry] = []
    var thought: HomeEntry?
    var finished: [HomeEntry] = []
    var attention: [HomeEntry] = []
    var today: [HomeEntry] = []

    private enum Key: String, CodingKey { case state, headline, detail, working, thought, finished, attention, today }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Key.self)
        state = c.loose(.state) ?? "calm"
        headline = c.loose(.headline) ?? ""
        detail = c.loose(.detail) ?? ""
        working = c.loose(.working) ?? []
        thought = c.loose(.thought)
        finished = c.loose(.finished) ?? []
        attention = c.loose(.attention) ?? []
        today = c.loose(.today) ?? []
    }
}

private extension KeyedDecodingContainer {
    /// The field, or nil when it's missing or of another type, so one odd field never fails the page.
    func loose<T: Decodable>(_ key: Key) -> T? { try? decode(T.self, forKey: key) }
}

private struct HomeSnapshot: Decodable {
    struct Body: Decodable { var home: HomePage? }
    var data: Body?
}

// MARK: The store

/// Keeps the latest page, on disk too, so the next visit opens on it. It reconnects by itself.
@MainActor
final class HomeStore: ObservableObject {
    @Published var page = HomePage()
    @Published var live = false
    @Published var loaded = false
    @Published var savedAt: Date?

    private static let file = URL.cachesDirectory.appending(path: "home-page.json")
    private static let session: URLSession = {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 45
        config.timeoutIntervalForResource = 24 * 3600
        return URLSession(configuration: config)
    }()

    init() {
        // The copy from the last visit, read before the first frame.
        if let data = try? Data(contentsOf: Self.file), let page = Self.decode(data) {
            self.page = page
            loaded = true
            savedAt = (try? Self.file.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
        }
    }

    /// The last page couldn't be read.
    private static var unreadable = false

    private static func decode(_ data: Data) -> HomePage? {
        do {
            let home = try JSONDecoder().decode(HomeSnapshot.self, from: data).data?.home
            unreadable = false
            return home
        } catch {
            // Once for each run of failures.
            if !unreadable { Log.failed("reading the home page", error) }
            unreadable = true
            return nil
        }
    }

    private func request(_ path: String, timeout: TimeInterval) -> URLRequest? {
        SharedStore.request(path, key: Settings.key, timeout: timeout)
    }

    /// Runs until cancelled: one quick snapshot right away, and the stream behind it.
    func run() async {
        async let first: Void = snapshot()
        while !Task.isCancelled {
            do { try await stream() } catch is CancellationError { break } catch {
                Log.failed("the home page's stream", error)
            }
            live = false
            try? await Task.sleep(for: .seconds(3))
        }
        live = false
        await first
    }

    /// Pull to refresh, and the first look: one request, no waiting for the stream to connect.
    func snapshot() async {
        guard let request = request("/car/home", timeout: 10) else { return }
        do {
            let (data, response) = try await Self.session.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return }
            receive(data)
        } catch {
            Log.failed("fetching the home page", error)
        }
    }

    private func stream() async throws {
        guard var request = request("/car/home/stream", timeout: 45) else { return }
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        let (bytes, response) = try await Self.session.bytes(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { return }
        for try await line in bytes.lines where line.hasPrefix("data:") {
            receive(Data(line.dropFirst(5).trimmingCharacters(in: .whitespaces).utf8))
        }
    }

    private func receive(_ data: Data) {
        guard let next = Self.decode(data) else { return }
        live = true
        if next != page || !loaded {
            withAnimation(.smooth(duration: 0.45)) {
                page = next
                loaded = true
            }
        }
        savedAt = .now
        do { try data.write(to: Self.file, options: .atomic) } catch { Log.failed("keeping the home page", error) }
    }
}

// MARK: The page

struct HomeView: View {
    @EnvironmentObject var model: SundayContext
    @StateObject private var store = HomeStore()
    @Environment(\.scenePhase) private var phase

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    top
                    if store.loaded {
                        attention
                        working
                        thinking
                        finished
                        today
                    } else {
                        skeleton
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 32)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background { Backdrop() }
            .toolbar(.hidden, for: .navigationBar)
            .refreshable { await store.snapshot() }
            .task(id: phase) {
                guard phase == .active, !model.demo else { return }
                await store.run()
            }
        }
    }

    // MARK: Top

    private var top: some View {
        let page = store.page
        return VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 8) {
                Text(Date.now.formatted(.dateTime.weekday(.wide).month(.wide).day()))
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                status
            }
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 10) {
                    Pulse(on: page.state != "calm")
                    Text(page.headline.isEmpty ? "Sunday" : page.headline)
                        .font(.system(size: 30, weight: .bold, design: .rounded))
                        .fixedSize(horizontal: false, vertical: true)
                        .contentTransition(.opacity)
                }
                if !page.detail.isEmpty {
                    Text(page.detail)
                        .font(.body)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .contentTransition(.opacity)
                }
            }
            .animation(.smooth, value: page.headline + page.detail)
        }
        .padding(.horizontal, 4)
    }

    @ViewBuilder private var status: some View {
        if store.live {
            Label("Live", systemImage: "circle.fill")
                .labelStyle(.titleAndIcon)
                .font(.footnote.weight(.semibold))
                .foregroundStyle(.secondary)
                .imageScale(.small)
        } else if let saved = store.savedAt {
            Text("Updated \(saved.relativeName)")
                .font(.footnote)
                .foregroundStyle(.secondary)
        } else {
            Text("Connecting")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
    }

    // MARK: Sections

    @ViewBuilder private var attention: some View {
        let items = store.page.attention
        HomeSection("Needs you") {
            if items.isEmpty {
                Quiet(symbol: "checkmark", text: "Nothing needs you right now.")
            } else {
                Pane(items) { item in
                    Row(symbol: item.symbol.isEmpty ? "exclamationmark.circle" : item.symbol,
                        title: item.title, detail: item.detail, bold: item.level == "high") {
                        if let d = item.date { Stamp(date: d) }
                    }
                }
            }
        }
    }

    @ViewBuilder private var working: some View {
        let items = store.page.working
        HomeSection("Working on") {
            if items.isEmpty {
                Quiet(symbol: "moon.zzz", text: "Nothing running.")
            } else {
                Pane(items) { item in
                    Row(symbol: item.state == "queued" ? "hourglass" : "circle.dotted", title: item.title, detail: item.detail,
                        spinning: item.state == "running") {
                        if let d = item.date, item.state == "running" { Stamp(date: d, running: true) }
                    }
                }
            }
        }
    }

    @ViewBuilder private var thinking: some View {
        if let thought = store.page.thought, !thought.text.isEmpty {
            HomeSection("Thinking about") { Thought(entry: thought) }
        }
    }

    @ViewBuilder private var finished: some View {
        let items = store.page.finished
        HomeSection("Finished") {
            if items.isEmpty {
                Quiet(symbol: "tray", text: "Nothing finished in the last two hours.")
            } else {
                Pane(items) { item in
                    Row(symbol: Self.outcome(item.state), title: item.title, detail: item.detail, bold: item.state == "failed") {
                        if let d = item.date { Stamp(date: d) }
                    }
                }
            }
        }
    }

    @ViewBuilder private var today: some View {
        let items = store.page.today
        if !items.isEmpty {
            HomeSection("Today") {
                Pane(items) { item in
                    Row(symbol: item.symbol.isEmpty ? "circle" : item.symbol, title: item.title, detail: item.detail) {
                        if let d = item.date, d > .now { Stamp(date: d) }
                    }
                }
            }
        }
    }

    private static func outcome(_ state: String) -> String {
        switch state {
        case "failed": "xmark.circle.fill"
        case "stopped": "stop.circle"
        default: "checkmark.circle"
        }
    }

    private var skeleton: some View {
        VStack(spacing: 22) {
            ForEach(0..<3, id: \.self) { _ in
                RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
                    .fill(.quaternary)
                    .frame(height: 92)
                    .phaseAnimator([0.4, 0.9]) { v, o in v.opacity(o) } animation: { _ in .easeInOut(duration: 0.9) }
            }
        }
    }
}

// MARK: Pieces

private struct HomeSection<Content: View>: View {
    var title: String
    @ViewBuilder var content: Content

    init(_ title: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.secondary)
                .padding(.horizontal, 4)
            content
        }
    }
}

/// One pane of glass holding a list of rows, split by hairlines.
private struct Pane<Item: Identifiable, Line: View>: View {
    var items: [Item]
    @ViewBuilder var row: (Item) -> Line

    init(_ items: [Item], @ViewBuilder row: @escaping (Item) -> Line) {
        self.items = items
        self.row = row
    }

    var body: some View {
        VStack(spacing: 0) {
            ForEach(items) { item in
                row(item)
                if item.id != items.last?.id {
                    Divider().padding(.leading, 52)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .glassPane()
        .animation(.smooth(duration: 0.45), value: items.map(\.id))
    }
}

private struct Row<Trailing: View>: View {
    var symbol: String
    var title: String
    var detail: String
    var bold = false
    var spinning = false
    var titleLines = 2
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol)
                .font(.body.weight(.medium))
                .symbolEffect(.variableColor.iterative, isActive: spinning)
                .frame(width: 28, height: 28)
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.subheadline.weight(bold ? .bold : .semibold))
                    .lineLimit(titleLines)
                    .fixedSize(horizontal: false, vertical: true)
                if !detail.isEmpty {
                    Text(detail)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 8)
            trailing
                .font(.caption)
                .foregroundStyle(.secondary)
                .monospacedDigit()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .accessibilityElement(children: .combine)
    }
}

/// What's on Sunday's mind, in its own one to three sentences. The Pi rewrites it while the page is
/// open; each new one blurs in over the last, and the pane grows or shrinks to fit it.
private struct Thought: View {
    var entry: HomeEntry

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "sparkles")
                .font(.body.weight(.medium))
                .symbolEffect(.bounce, value: entry.id)
                .frame(width: 28, height: 28)
            VStack(alignment: .leading, spacing: 6) {
                Text(entry.text)
                    .font(.subheadline.weight(.medium))
                    .lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .id(entry.id)
                    .transition(.blurReplace)
                if let d = entry.date, d.timeIntervalSince1970 > 1_000_000 {
                    // Worded again every half minute, so a thought that stays reads its true age.
                    TimelineView(.periodic(from: .now, by: 30)) { _ in
                        Text(d.relativeName)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .contentTransition(.opacity)
                    }
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .glassPane()
        .animation(.smooth(duration: 0.6), value: entry.id)
        .accessibilityElement(children: .combine)
    }
}

/// A time that words itself and keeps counting: "3 min", or the time a job has run.
private struct Stamp: View {
    var date: Date
    var running = false

    var body: some View {
        if date > .now {
            Text(date, style: .relative).multilineTextAlignment(.trailing)
        } else if running {
            Text(date, style: .timer)
        } else {
            Text(date.relativeName).multilineTextAlignment(.trailing)
        }
    }
}

/// One calm line for a section with nothing in it.
private struct Quiet: View {
    var symbol: String
    var text: String

    var body: some View {
        Label(text, systemImage: symbol)
            .font(.subheadline)
            .foregroundStyle(.secondary)
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .glassPane()
    }
}

/// A dot that breathes while Sunday is busy.
private struct Pulse: View {
    var on: Bool

    var body: some View {
        ZStack {
            if on {
                Circle().fill(Color.primary)
                    .phaseAnimator([0.3, 1.0]) { v, o in v.opacity(o) } animation: { _ in .easeInOut(duration: 1.0) }
            } else {
                Circle().strokeBorder(Color.secondary, lineWidth: 2)
            }
        }
        .frame(width: 12, height: 12)
        .accessibilityHidden(true)
    }
}
