import SwiftUI

/// Voice first: the orb is the app. Text is tucked away behind the keyboard button (or a
/// swipe up on the orb); truck commands are spoken, never buttons.
struct ContentView: View {
    @EnvironmentObject var model: SundayModel
    @State var typing = false
    @State var showSettings = false
    @State var showHistory = false

    var body: some View {
        MainScreen(voice: model.voice, typing: $typing, showSettings: $showSettings, showHistory: $showHistory)
            .sheet(isPresented: $showSettings) { SettingsView() }
            .sheet(isPresented: $showHistory) {
                HistorySheet()
                    .presentationDetents([.medium, .large])
                    .presentationBackground(Palette.bg2)
            }
    }
}

struct MainScreen: View {
    @EnvironmentObject var model: SundayModel
    @ObservedObject var voice: Voice
    @Binding var typing: Bool
    @Binding var showSettings: Bool
    @Binding var showHistory: Bool
    @State private var typed = ""
    @FocusState private var fieldFocused: Bool

    private var mood: Mood { model.mood }

    var body: some View {
        ZStack {
            Ambient(mood: mood)
            VStack(spacing: 0) {
                topBar
                    .padding(.horizontal, 20)
                    .padding(.top, 8)
                Spacer(minLength: 0)
                OrbView(mood: mood, micLevel: voice.level, speakingLevel: { model.speakingLevel })
                    .frame(width: typing ? 120 : 300, height: typing ? 120 : 300)
                    .contentShape(Circle())
                    .onTapGesture { Task { await model.tapOrb() } }
                    .gesture(DragGesture(minimumDistance: 30).onEnded { g in
                        if g.translation.height < -40 { openTyping() }
                        if g.translation.height > 40 { closeTyping() }
                    })
                    .accessibilityLabel(orbLabel)
                    .accessibilityAddTraits(.isButton)
                words
                    .padding(.horizontal, 30)
                    .padding(.top, typing ? 20 : 34)
                    .frame(minHeight: typing ? 80 : 170, alignment: .top)
                Spacer(minLength: 0)
                if typing {
                    composer.padding(.horizontal, 16).padding(.bottom, 10)
                } else {
                    if mood == .idle || mood == .off, let last = lastAnswer { lastCard(last).padding(.horizontal, 30) }
                    bottomBar.padding(.horizontal, 30).padding(.top, 22).padding(.bottom, 8)
                }
            }
        }
        .animation(.spring(duration: 0.5), value: mood)
        .animation(.spring(duration: 0.45), value: typing)
    }

    private var orbLabel: String {
        switch mood {
        case .speaking, .thinking: return "Stop"
        case .listening: return "Stop listening"
        default: return "Talk to Sunday"
        }
    }

    // MARK: Top

    private var topBar: some View {
        HStack {
            HStack(spacing: 8) {
                Circle().fill(pillDot).frame(width: 8, height: 8)
                Text(pillText).font(.system(size: 13, weight: .medium)).foregroundStyle(Palette.dim)
                    .contentTransition(.opacity)
            }
            .padding(.horizontal, 14)
            .frame(height: 34)
            .background(Palette.card.opacity(0.8), in: Capsule())
            .overlay(Capsule().stroke(Palette.line, lineWidth: 1))
            Spacer()
            CircleButton(system: "gearshape.fill", label: "Settings") { showSettings = true }
                .frame(width: 36, height: 36)
        }
    }

    private var pillText: String {
        switch mood {
        case .listening: return "Listening…"
        case .thinking: return "Thinking…"
        case .speaking: return "Speaking · tap to stop"
        case .off: return "Tap the orb to talk"
        case .idle: return voice.phase == .waiting ? "Listening for “Sunday”" : "Tap the orb to talk"
        }
    }

    private var pillDot: Color {
        switch mood {
        case .listening: return Palette.amber
        case .thinking: return Palette.violet
        case .speaking: return Palette.teal
        case .off: return Palette.faint
        case .idle: return voice.phase == .waiting ? Palette.green : Palette.faint
        }
    }

    // MARK: Middle

    @ViewBuilder private var words: some View {
        VStack(spacing: 10) {
            switch mood {
            case .listening:
                Text(voice.heard.isEmpty ? "Listening…" : voice.heard)
                    .font(.system(size: voice.heard.count > 60 ? 26 : 32, weight: .semibold))
                    .tracking(-1)
                    .foregroundStyle(voice.heard.isEmpty ? Palette.dim : Palette.text)
                    .multilineTextAlignment(.center)
                    .contentTransition(.interpolate)
                Text("Stops when you pause").font(.system(size: 13, weight: .medium)).foregroundStyle(Palette.faint)
                    .padding(.top, 14)
            case .thinking:
                if let q = model.asking {
                    Text("“\(q)”").font(.system(size: 20, weight: .medium)).tracking(-0.5)
                        .foregroundStyle(Palette.dim).multilineTextAlignment(.center)
                }
                ThinkingDots().padding(.top, 22)
            case .speaking:
                VStack(alignment: .leading, spacing: 14) {
                    if let q = model.asking {
                        Text("You · \(q)").font(.system(size: 13, weight: .medium)).foregroundStyle(Palette.dim)
                            .lineLimit(1)
                            .padding(.horizontal, 12).padding(.vertical, 7)
                            .background(Palette.card.opacity(0.8), in: Capsule())
                    }
                    Text(model.answer ?? "…").font(.system(size: 24, weight: .medium)).tracking(-0.8)
                        .foregroundStyle(Palette.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            case .idle, .off:
                if typing {
                    Text("Type instead").font(.system(size: 22, weight: .semibold)).foregroundStyle(Palette.text)
                    Text("Voice stays on.").font(.system(size: 14)).foregroundStyle(Palette.dim)
                } else {
                    Text(voice.phase == .waiting ? "Say “Sunday”" : "Tap to talk")
                        .font(.system(size: 30, weight: .semibold)).tracking(-1).foregroundStyle(Palette.text)
                    Text(voice.phase == .waiting ? "or tap the orb" : "Turn on Always listen in Settings to just say “Sunday”")
                        .font(.system(size: 15)).foregroundStyle(Palette.dim).multilineTextAlignment(.center)
                }
            }
            if let error = model.error {
                Text(error).font(.footnote).foregroundStyle(Palette.sun).multilineTextAlignment(.center).padding(.top, 8)
            }
        }
    }

    private var lastAnswer: (String, Date?)? {
        if let e = model.history.last(where: { $0.said != nil && $0.status == .done }) { return (e.said!, e.when) }
        if let s = model.status.lastAnswer { return (s, model.status.lastAnswerAt) }
        return nil
    }

    private func lastCard(_ last: (String, Date?)) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("LAST ANSWER" + (last.1.map { " · " + $0.formatted(date: .omitted, time: .shortened) } ?? ""))
                .font(.system(size: 11, weight: .semibold)).tracking(0.7).foregroundStyle(Palette.faint)
            Text(last.0).font(.system(size: 15)).foregroundStyle(Palette.text).lineLimit(3)
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Palette.card.opacity(0.7), in: RoundedRectangle(cornerRadius: 22, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous).stroke(Palette.line, lineWidth: 1))
        .transition(.opacity.combined(with: .move(edge: .bottom)))
    }

    // MARK: Bottom

    private var bottomBar: some View {
        HStack {
            CircleButton(system: "keyboard", label: "Type") { openTyping() }.frame(width: 48, height: 48)
            Spacer()
            CircleButton(system: "clock", label: "Recent") { showHistory = true }.frame(width: 48, height: 48)
        }
    }

    private var composer: some View {
        HStack(spacing: 10) {
            Button { closeTyping() } label: {
                Image(systemName: "waveform").font(.system(size: 16, weight: .semibold)).foregroundStyle(Palette.dim)
                    .frame(width: 44, height: 44)
            }
            .accessibilityLabel("Back to voice")
            TextField("", text: $typed, prompt: Text("Ask Sunday").foregroundStyle(Palette.faint))
                .font(.system(size: 16))
                .foregroundStyle(Palette.text)
                .focused($fieldFocused)
                .submitLabel(.send)
                .onSubmit(send)
            Button(action: send) {
                Image(systemName: "arrow.up").font(.system(size: 17, weight: .bold)).foregroundStyle(Palette.ink)
                    .frame(width: 36, height: 36)
                    .background(LinearGradient(colors: [Palette.amber, Palette.sun], startPoint: .top, endPoint: .bottom), in: Circle())
                    .opacity(typed.isEmpty ? 0.35 : 1)
            }
            .disabled(typed.isEmpty)
            .accessibilityLabel("Send")
        }
        .padding(.leading, 6).padding(.trailing, 8).frame(height: 52)
        .background(Palette.card.opacity(0.95), in: Capsule())
        .overlay(Capsule().stroke(Palette.line, lineWidth: 1))
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }

    private func openTyping() { typing = true; fieldFocused = true }
    private func closeTyping() { fieldFocused = false; typing = false }

    private func send() {
        model.ask(typed)
        typed = ""
        closeTyping()
    }
}

/// The tinted wash at the top of the screen, in the orb's color.
struct Ambient: View {
    var mood: Mood
    var body: some View {
        ZStack {
            Palette.bg
            RadialGradient(colors: [mood.tint.opacity(0.35), mood.tint.opacity(0)], center: UnitPoint(x: 0.5, y: 0.1),
                           startRadius: 0, endRadius: 420)
        }
        .ignoresSafeArea()
    }
}

struct CircleButton: View {
    var system: String
    var label: String
    var action: () -> Void
    var body: some View {
        Button(action: action) {
            GeometryReader { g in
                Image(systemName: system)
                    .font(.system(size: g.size.width * 0.4, weight: .medium))
                    .foregroundStyle(Palette.dim)
                    .frame(width: g.size.width, height: g.size.height)
                    .background(Palette.card.opacity(0.85), in: Circle())
                    .overlay(Circle().stroke(Palette.line, lineWidth: 1))
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// The living orb: it breathes while waiting, swells with his voice while listening, an arc
/// circles it while Sunday thinks, and bars move with Sunday's voice while it talks.
struct OrbView: View {
    var mood: Mood
    var micLevel: Double
    var speakingLevel: () -> Double

    var body: some View {
        GeometryReader { g in
            let s = min(g.size.width, g.size.height)
            TimelineView(.animation(minimumInterval: 1 / 30, paused: false)) { tl in
                let t = tl.date.timeIntervalSinceReferenceDate
                let breathe = 1 + 0.025 * sin(t * 1.6)
                let swell = mood == .listening ? 1 + micLevel * 0.12 : 1
                let core = s * 0.53
                ZStack {
                    Circle()
                        .fill(RadialGradient(colors: [mood.mid.opacity(mood == .off ? 0.15 : 0.42), mood.mid.opacity(0)],
                                             center: .center, startRadius: 0, endRadius: s * 0.5))
                    if mood == .listening {
                        ForEach(0..<2) { i in
                            let phase = (t * 0.6 + Double(i) * 0.5).truncatingRemainder(dividingBy: 1)
                            Circle().stroke(mood.mid.opacity(0.55 * (1 - phase)), lineWidth: 1.5)
                                .frame(width: core * (1.1 + phase * 0.75), height: core * (1.1 + phase * 0.75))
                        }
                    }
                    if mood == .thinking {
                        Circle()
                            .trim(from: 0, to: 0.7)
                            .stroke(AngularGradient(colors: [mood.mid.opacity(0), mood.light], center: .center,
                                                    startAngle: .degrees(0), endAngle: .degrees(252)),
                                    style: StrokeStyle(lineWidth: 3, lineCap: .round))
                            .frame(width: core * 1.33, height: core * 1.33)
                            .rotationEffect(.radians(t * 2.4))
                    }
                    OrbBall(mood: mood, size: core)
                        .scaleEffect(breathe * swell)
                        .opacity(mood == .off ? 0.7 : 1)
                    if mood == .speaking || mood == .listening {
                        Bars(t: t, level: mood == .speaking ? max(speakingLevel(), 0.25) : max(micLevel, 0.12),
                             count: mood == .speaking ? 9 : 7, height: core * (mood == .speaking ? 0.42 : 0.2))
                    }
                }
                .frame(width: s, height: s)
            }
        }
    }
}

struct Bars: View {
    var t: Double
    var level: Double
    var count: Int
    var height: CGFloat
    var body: some View {
        HStack(spacing: 4) {
            ForEach(0..<count, id: \.self) { i in
                let wave = 0.35 + 0.65 * abs(sin(t * 5 + Double(i) * 0.9))
                let shape = 1 - abs(Double(i) - Double(count - 1) / 2) / Double(count) * 0.9
                Capsule().fill(.white.opacity(0.9))
                    .frame(width: 5, height: max(6, height * wave * shape * (0.5 + level)))
            }
        }
    }
}

struct ThinkingDots: View {
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 20, paused: false)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            HStack(spacing: 10) {
                ForEach(0..<3) { i in
                    Circle().fill(Palette.violet)
                        .frame(width: 10, height: 10)
                        .opacity(0.35 + 0.65 * max(0, sin(t * 4 - Double(i) * 0.8)))
                }
            }
        }
    }
}

struct HistorySheet: View {
    @EnvironmentObject var model: SundayModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Recent").font(.system(size: 28, weight: .bold)).tracking(-1).foregroundStyle(Palette.text)
                Spacer()
                if !model.history.isEmpty {
                    Button("Clear") { model.clearHistory() }.font(.system(size: 15, weight: .medium)).tint(Palette.amber)
                }
            }
            .padding(.horizontal, 24).padding(.top, 28).padding(.bottom, 16)
            if model.history.isEmpty {
                Text("Nothing yet. Say “Sunday” and ask anything.")
                    .font(.system(size: 15)).foregroundStyle(Palette.dim).padding(.horizontal, 24)
                Spacer()
            } else {
                ScrollView {
                    LazyVStack(spacing: 12) {
                        ForEach(model.history.reversed()) { e in row(e) }
                    }
                    .padding(.horizontal, 16).padding(.bottom, 30)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Palette.bg2)
        .preferredColorScheme(.dark)
    }

    private func row(_ e: Exchange) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                Text(e.asked).font(.system(size: 15, weight: .semibold)).foregroundStyle(Palette.text)
                Text(e.said ?? e.note ?? (e.status == .failed ? "Didn’t get an answer" : "…"))
                    .font(.system(size: 14)).foregroundStyle(e.status == .failed ? Palette.sun : Palette.dim)
                    .lineLimit(3)
            }
            Spacer(minLength: 0)
            VStack(alignment: .trailing, spacing: 12) {
                Text(e.when.formatted(date: .omitted, time: .shortened))
                    .font(.system(size: 12, weight: .medium)).foregroundStyle(Palette.faint)
                if model.canReplay(e.id) {
                    Button { model.replay(e.id) } label: {
                        Image(systemName: "play.fill").font(.system(size: 11, weight: .bold)).foregroundStyle(Palette.text)
                            .frame(width: 28, height: 28).background(Palette.line, in: Circle())
                    }
                    .accessibilityLabel("Replay")
                } else if e.status == .failed {
                    Button { model.ask(e.asked) } label: {
                        Image(systemName: "arrow.clockwise").font(.system(size: 11, weight: .bold)).foregroundStyle(Palette.text)
                            .frame(width: 28, height: 28).background(Palette.line, in: Circle())
                    }
                    .accessibilityLabel("Retry")
                }
            }
        }
        .padding(18)
        .background(Palette.card.opacity(0.8), in: RoundedRectangle(cornerRadius: 20, style: .continuous))
    }
}

struct SettingsView: View {
    @EnvironmentObject var model: SundayModel
    @Environment(\.dismiss) private var dismiss
    @State private var endpoint = Settings.endpoint
    @State private var key = Settings.key
    @State private var always = Settings.alwaysListen
    @State private var pause = Settings.pause
    @State private var health: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Toggle("Always listen for “Sunday”", isOn: $always)
                        .tint(Palette.green)
                        .onChange(of: always) { _, on in Task { await model.setAlwaysListen(on) } }
                    HStack {
                        Text("Stop after a pause")
                        Spacer()
                        Text(String(format: "%.1f s", pause)).foregroundStyle(Palette.dim)
                        Stepper("", value: $pause, in: 0.8...3, step: 0.2).labelsHidden()
                            .onChange(of: pause) { _, v in Settings.pause = v; model.voice.quietToFinish = v }
                    }
                } header: { Text("Voice") } footer: {
                    Text("The mic stays open (the orange dot) and keeps listening with the phone locked, until iOS ends the audio session, for example for a phone call.")
                }
                Section("Sunday on the Pi") {
                    TextField("Endpoint", text: $endpoint)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("Phone key", text: $key)
                    Button("Check connection") {
                        Task {
                            health = "Checking…"
                            var c = SundayClient(); c.endpoint = endpoint
                            health = await c.health() ? "The Pi is up." : "Can't reach the Pi."
                        }
                    }
                    .tint(Palette.amber)
                    if let health { Text(health).foregroundStyle(Palette.dim) }
                }
                Section {
                    Button("Clear conversation", role: .destructive) { model.clearHistory() }
                } footer: {
                    Text("Truck commands work by voice only. Widgets show the last-known truck status from the Pi and never contact the truck.")
                }
            }
            .scrollContentBackground(.hidden)
            .background(Palette.bg)
            .navigationTitle("Settings")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        Settings.endpoint = endpoint
                        Settings.key = key
                        dismiss()
                        Task { await model.refreshStatus() }
                    }
                    .tint(Palette.amber)
                }
            }
        }
        .preferredColorScheme(.dark)
    }
}
