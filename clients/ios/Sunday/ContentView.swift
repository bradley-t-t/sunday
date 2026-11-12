import SwiftUI

/// Voice first, drawn like the desktop deck: the reactor in its glass lens is the app, with the
/// live exchange on glass under it and the controls in a rail along the bottom. Text is tucked
/// away behind the Type button (or a swipe up on the reactor); truck commands are spoken, never
/// buttons.
struct ContentView: View {
    @EnvironmentObject var model: SundayModel
    @State var typing = false
    @State var showSettings = false
    @State var showHistory = false

    var body: some View {
        MainScreen(voice: model.voice, typing: $typing, showSettings: $showSettings, showHistory: $showHistory)
            .sheet(isPresented: $showSettings) {
                SettingsView().deckSheet()
            }
            .sheet(isPresented: $showHistory) {
                HistorySheet().deckSheet().presentationDetents([.medium, .large])
            }
    }
}

struct MainScreen: View {
    @EnvironmentObject var model: SundayModel
    @ObservedObject var voice: Voice
    @Binding var typing: Bool
    @Binding var showSettings: Bool
    @Binding var showHistory: Bool
    @AppStorage("always-listen") private var always = true
    @State private var typed = ""
    @FocusState private var fieldFocused: Bool

    private var mood: Mood { model.mood }

    var body: some View {
        GeometryReader { g in
            let lens = min(236, g.size.width * 0.59)
            ZStack(alignment: .top) {
                DeckField(center: UnitPoint(x: 0.5, y: typing ? 0.12 : 0.37))
                DeckCorners(opacity: typing ? 0.3 : 0.6)
                    .padding(EdgeInsets(top: 52, leading: 10, bottom: 18, trailing: 10))
                    .ignoresSafeArea()
                VStack(spacing: 0) {
                    if typing {
                        miniBar.padding(.horizontal, 12).padding(.top, 8)
                        earlier.padding(.horizontal, 24).padding(.top, 22)
                        Spacer(minLength: 12)
                        composer.padding(.horizontal, 12).padding(.bottom, 8)
                    } else {
                        topBar.padding(.horizontal, 24).padding(.top, 10)
                        stage(lens: lens, width: g.size.width)
                        caption.padding(.horizontal, 16)
                        if mood == .idle || mood == .off { earlier.padding(.horizontal, 24).padding(.top, 20) }
                        Spacer(minLength: 12)
                        dock.padding(.horizontal, 16).padding(.bottom, 6)
                    }
                }
            }
        }
        .animation(.spring(duration: 0.5), value: mood)
        .animation(.spring(duration: 0.45), value: typing)
    }

    // MARK: Top: the brand, the status capsule and the clock

    private var topBar: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 14) {
                HStack(spacing: 10) {
                    DeckBrandMark(size: 26)
                    Text("SUNDAY").font(DeckFont.display(18, .bold)).tracking(18 * 0.24)
                        .foregroundStyle(Palette.text)
                        .shadow(color: Palette.cyan.opacity(0.6), radius: 7)
                }
                statusCapsule
            }
            Spacer(minLength: 8)
            TimelineView(.everyMinute) { tl in
                VStack(alignment: .trailing, spacing: 6) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(Self.clock.string(from: tl.date))
                            .font(DeckFont.display(30)).tracking(1.2).foregroundStyle(Palette.text)
                        Text(Self.ampm.string(from: tl.date))
                            .font(DeckFont.display(10, .medium)).tracking(1).foregroundStyle(Palette.cyan)
                    }
                    DeckLabel(tl.date.formatted(.dateTime.weekday(.wide).day(.twoDigits).month(.abbreviated)).replacingOccurrences(of: ",", with: ""),
                              color: Palette.dim, size: 7.5)
                }
                .shadow(color: .black.opacity(0.55), radius: 2, y: 1)
            }
        }
    }

    private static let clock: DateFormatter = { let f = DateFormatter(); f.dateFormat = "h:mm"; return f }()
    private static let ampm: DateFormatter = { let f = DateFormatter(); f.dateFormat = "a"; return f }()
    private static let short: DateFormatter = { let f = DateFormatter(); f.dateFormat = "h:mm"; return f }()

    private var capsuleItems: [(Color, String)] {
        var items: [(Color, String)]
        switch mood {
        case .off: items = [(Palette.faint, "Mic off")]
        case .idle: items = [voice.phase == .waiting ? (Palette.cyan, "Listening for Sunday") : (Palette.faint, "Mic idle")]
        case .listening, .speaking: items = [(Palette.cyan, "Mic live")]
        case .thinking: items = [(Palette.cyan, "Mic live"), (Palette.amber, "Working")]
        }
        if model.status.fetchedAt != nil && !model.status.piOnline { items.append((Palette.red, "Pi offline")) }
        return items
    }

    private var statusCapsule: some View {
        HStack(spacing: 16) {
            ForEach(Array(capsuleItems.enumerated()), id: \.offset) { _, item in
                HStack(spacing: 7) {
                    DeckDot(color: item.0, size: 7, glow: item.0 != Palette.faint)
                    DeckLabel(item.1, color: item.0 == Palette.faint ? Palette.faint : item.0, size: 8)
                }
            }
        }
        .padding(.horizontal, 13).frame(height: 28)
        .fixedSize()
        .deckGlass(14)
    }

    // MARK: The stage: orbit, lens and reactor

    private func stage(lens: CGFloat, width: CGFloat) -> some View {
        ZStack {
            DeckOrbit(lens: lens).frame(width: width, height: lens * 2.1)
            DeckLens(mood: mood, size: lens)
            Reactor(mood: mood, level: mood == .speaking ? model.speakingLevel : voice.level)
                .frame(width: lens * 0.86, height: lens * 0.86)
        }
        .frame(maxWidth: .infinity)
        .frame(height: lens * 1.62)
        .contentShape(Circle().inset(by: -10))
        .onTapGesture { Task { await model.tapOrb() } }
        .gesture(DragGesture(minimumDistance: 30).onEnded { g in
            if g.translation.height < -40 { openTyping() }
        })
        .accessibilityElement()
        .accessibilityLabel(reactorLabel)
        .accessibilityAddTraits(.isButton)
    }

    private var reactorLabel: String {
        switch mood {
        case .speaking, .thinking: return "Stop"
        case .listening: return "Stop listening"
        default: return "Talk to Sunday"
        }
    }

    // MARK: The caption: the live exchange, on glass under the reactor

    private struct Line {
        var label: String
        var tone: Color
        var glow = true
        var meta: String?
        var asked: String?
        var said: String
        var quiet = false
        var tail = false
        var wave = false
        var track = false
        var hint: String?
    }

    private var now: String { Date().formatted(date: .omitted, time: .shortened) }

    private var line: Line {
        if let error = model.error, !mood.active {
            return Line(label: "Couldn't Answer", tone: Palette.red, asked: model.asking, said: error, quiet: true)
        }
        switch mood {
        case .off:
            return Line(label: mood.label, tone: Palette.faint, glow: false,
                        said: "Tap the reactor to talk, or turn the mic on below to just say “Sunday.”", quiet: true)
        case .idle:
            return Line(label: mood.label, tone: Palette.faint, glow: false,
                        said: voice.phase == .waiting ? "Say “Sunday” to ask anything." : "Tap the reactor to talk.", quiet: true)
        case .listening:
            return Line(label: mood.label, tone: mood.tone, meta: now, said: voice.heard.isEmpty ? "Listening…" : voice.heard,
                        tail: true, wave: true, hint: "Stops when you pause")
        case .thinking:
            return Line(label: mood.label, tone: mood.tone, meta: now, said: model.asking ?? "…", track: true)
        case .speaking:
            return Line(label: mood.label, tone: mood.tone, meta: now, asked: model.asking, said: model.answer ?? "…", wave: true)
        }
    }

    private var caption: some View {
        let l = line
        let size: CGFloat = l.quiet ? 20 : l.said.count <= 60 ? 28 : l.said.count <= 130 ? 24 : 21
        return VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                DeckDot(color: l.tone, size: 7, glow: l.glow)
                DeckLabel(l.label, color: l.tone, size: 10, spacing: 0.3, glow: l.glow)
                Spacer(minLength: 8)
                if let meta = l.meta { Text(meta).font(DeckFont.mono(11)).foregroundStyle(Palette.faint) }
            }
            if let asked = l.asked, !asked.isEmpty {
                Text("“\(asked)”").font(DeckFont.body(16, .medium)).foregroundStyle(Palette.dim)
                    .lineLimit(2).padding(.top, 10)
            }
            Text(l.said)
                .font(DeckFont.body(size, l.quiet ? .medium : .semibold))
                .foregroundStyle(l.quiet ? Palette.faint : l.tail ? Palette.dim : Palette.text)
                .lineLimit(l.quiet ? 3 : 6)
                .minimumScaleFactor(0.75)
                .fixedSize(horizontal: false, vertical: true)
                .contentTransition(.opacity)
                .padding(.top, 8)
            if l.track { DeckTrack(tone: l.tone).padding(.top, 16).padding(.bottom, 4) }
            if l.wave {
                DeckWave(tone: l.tone, on: true, level: { mood == .speaking ? max(model.speakingLevel, 0.25) : max(voice.level, 0.15) })
                    .padding(.top, 12)
            }
            if let hint = l.hint { Text(hint).font(DeckFont.mono(11)).foregroundStyle(Palette.faint).padding(.top, 8) }
        }
        .padding(.horizontal, 20).padding(.vertical, 18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .deckGlass(16)
    }

    // MARK: The last few answers, fading as they age

    private var recent: [Exchange] {
        Array(model.history.filter { $0.said != nil && $0.status == .done }.suffix(3).reversed())
    }

    @ViewBuilder private var earlier: some View {
        let rows = recent
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                DeckLabel("Earlier", color: Palette.faint, size: 9)
                ForEach(Array(rows.enumerated()), id: \.element.id) { i, e in
                    HStack(alignment: .firstTextBaseline, spacing: 12) {
                        Text(Self.short.string(from: e.when))
                            .font(DeckFont.mono(11)).foregroundStyle(Palette.cyan)
                            .frame(width: 54, alignment: .leading)
                        Text(e.said ?? "").font(DeckFont.body(16, .medium)).foregroundStyle(Palette.text).lineLimit(1)
                    }
                    .opacity([1, 0.85, 0.6][i])
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .shadow(color: .black.opacity(0.55), radius: 2, y: 1)
            .contentShape(Rectangle())
            .onTapGesture { showHistory = true }
            .accessibilityElement(children: .combine)
            .accessibilityHint("Opens Earlier")
            .transition(.opacity)
        }
    }

    // MARK: The rail of controls

    private var dock: some View {
        HStack(spacing: 0) {
            dockButton(always ? "mic" : "mic.slash", always ? "Listening" : "Mic Off", on: always,
                       a11y: always ? "Stop listening for Sunday" : "Listen for Sunday") {
                Task { await model.setAlwaysListen(!always) }
            }
            dockButton("keyboard", "Type", a11y: "Type") { openTyping() }
            dockButton("clock", "Earlier", a11y: "Earlier") { showHistory = true }
            dockButton("slider.horizontal.3", "Settings", a11y: "Settings") { showSettings = true }
        }
        .padding(.top, 10).padding(.bottom, 12)
        .deckGlass(16)
    }

    private func dockButton(_ symbol: String, _ title: String, on: Bool = false, a11y: String, action: @escaping () -> Void) -> some View {
        VStack(spacing: 8) {
            DeckRound(symbol: symbol, size: 48, on: on, label: a11y, action: action)
            DeckLabel(title, color: on ? Palette.text : Palette.dim, size: 8).accessibilityHidden(true)
        }
        .frame(maxWidth: .infinity)
    }

    // MARK: Typing: the head bar up top and the composer over the keyboard

    private var head: (Mood, String, String) {
        switch mood {
        case .listening: return (mood, mood.label, voice.heard.isEmpty ? "Listening…" : voice.heard)
        case .thinking: return (mood, mood.label, model.asking ?? "…")
        case .speaking: return (mood, mood.label, model.answer ?? model.asking ?? "…")
        default:
            if let last = recent.first?.said { return (.speaking, "Answered", last) }
            return (mood, mood.label, "Type a question. Voice stays on.")
        }
    }

    private var miniBar: some View {
        let (look, title, text) = head
        let tone = look == .speaking && !mood.active ? Palette.mint : look.tone
        return HStack(spacing: 14) {
            ZStack {
                Circle().fill(RadialGradient(colors: [tone.opacity(0.16), tone.opacity(0)], center: .center, startRadius: 0, endRadius: 32))
                    .frame(width: 64, height: 64)
                Reactor(mood: look, mini: true).frame(width: 52, height: 52)
            }
            .frame(width: 52, height: 52)
            .onTapGesture { Task { await model.tapOrb() } }
            .accessibilityLabel(reactorLabel)
            .accessibilityAddTraits(.isButton)
            VStack(alignment: .leading, spacing: 5) {
                HStack {
                    DeckLabel(title, color: tone, size: 9.5, spacing: 0.3, glow: true)
                    Spacer()
                    Text(recent.first.map { $0.when.formatted(date: .omitted, time: .shortened) } ?? now)
                        .font(DeckFont.mono(11)).foregroundStyle(Palette.faint)
                }
                Text(text).font(DeckFont.body(19)).foregroundStyle(Palette.text).lineLimit(2)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 16)
        .deckGlass(16)
    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                DeckLabel("Type to Sunday", color: Palette.cyan, size: 9, glow: true)
                Spacer()
                Text("Voice stays on").font(DeckFont.mono(11)).foregroundStyle(Palette.faint)
            }
            .padding(.horizontal, 6)
            HStack(spacing: 10) {
                DeckRound(symbol: "waveform", size: 40, label: "Back to voice") { closeTyping() }
                TextField("", text: $typed, prompt: Text("Ask Sunday").foregroundStyle(Palette.faint))
                    .font(DeckFont.body(20))
                    .foregroundStyle(Palette.text)
                    .tint(Palette.cyan)
                    .focused($fieldFocused)
                    .submitLabel(.send)
                    .onSubmit(send)
                DeckRound(symbol: "arrow.up", size: 40, on: !typed.isEmpty, iconColor: typed.isEmpty ? Palette.faint : Palette.cyan,
                          label: "Send", action: send)
                    .disabled(typed.isEmpty)
            }
            .padding(6)
            .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color(hex: 0x020A11, opacity: 0.55)))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Palette.hair, lineWidth: 1))
        }
        .padding(14)
        .deckGlass(16)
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

// MARK: - Sheets: the details sheet's glass (popup/canvas.css)

struct SheetBackground: View {
    var body: some View {
        ZStack {
            Palette.sheet
            EllipticalGradient(colors: [.white.opacity(0.07), .white.opacity(0)], center: UnitPoint(x: 0.18, y: 0),
                               startRadiusFraction: 0, endRadiusFraction: 0.45)
            RoundedRectangle(cornerRadius: 22, style: .continuous).strokeBorder(DeckGlass.rim, lineWidth: 1)
        }
        .ignoresSafeArea()
    }
}

extension View {
    func deckSheet() -> some View {
        self.presentationBackground { SheetBackground() }
            .presentationCornerRadius(22)
            .presentationDragIndicator(.hidden)
    }
}

/// The sheet's head: the lit dot and its label, and the round close button.
struct SheetHeader: View {
    var title: String
    var note: String?
    var close: () -> Void
    var body: some View {
        HStack(spacing: 10) {
            DeckDot(color: Palette.cyan)
            DeckLabel(title, color: Palette.cyan)
            if let note { DeckLabel("· " + note, color: Palette.faint) }
            Spacer()
            DeckRound(symbol: "xmark", size: 34, iconColor: Palette.text, label: "Close", action: close)
        }
    }
}

struct HistorySheet: View {
    @EnvironmentObject var model: SundayModel
    @Environment(\.dismiss) private var dismiss

    private var days: [(Date, [Exchange])] {
        let cal = Calendar.current
        let groups = Dictionary(grouping: model.history) { cal.startOfDay(for: $0.when) }
        return groups.keys.sorted(by: >).map { ($0, groups[$0]!.sorted { $0.when > $1.when }) }
    }

    private func dayName(_ d: Date) -> String {
        let cal = Calendar.current
        if cal.isDateInToday(d) { return "Today" }
        if cal.isDateInYesterday(d) { return "Yesterday" }
        return d.formatted(.dateTime.weekday(.wide).day().month(.abbreviated))
    }

    private var todayCount: Int { model.history.filter { Calendar.current.isDateInToday($0.when) }.count }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                SheetHeader(title: "Earlier", note: todayCount > 0 ? "\(todayCount) today" : nil) { dismiss() }
                if model.history.isEmpty {
                    Text("Nothing yet").font(DeckFont.body(27, .bold)).foregroundStyle(Palette.text).padding(.top, 18)
                    Text("Say “Sunday” and ask anything.").font(DeckFont.body(17, .medium)).foregroundStyle(Palette.faint).padding(.top, 6)
                } else {
                    ForEach(Array(days.enumerated()), id: \.element.0) { i, day in
                        if i == 0 {
                            Text(dayName(day.0)).font(DeckFont.body(27, .bold)).foregroundStyle(Palette.text).padding(.top, 18)
                        } else {
                            DeckLabel(dayName(day.0), color: Palette.cyan, size: 10.5, spacing: 0.2).padding(.top, 22)
                        }
                        ForEach(day.1) { e in
                            row(e)
                            Rectangle().fill(Palette.hair).frame(height: 1)
                        }
                    }
                    DeckChipButton(text: "Clear", tone: Palette.red) { model.clearHistory() }.padding(.top, 22)
                }
            }
            .padding(.horizontal, 22).padding(.top, 20).padding(.bottom, 40)
        }
        .scrollIndicators(.hidden)
        .background(SheetBackground())
        .preferredColorScheme(.dark)
    }

    private func row(_ e: Exchange) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 10) {
                    Text(e.when.formatted(date: .omitted, time: .shortened)).font(DeckFont.mono(11)).foregroundStyle(Palette.cyan)
                    if e.status == .failed {
                        DeckDot(color: Palette.red, size: 6)
                        DeckLabel("Couldn't answer", color: Palette.red, size: 8)
                    }
                }
                Text("“\(e.asked)”").font(DeckFont.body(15, .medium)).foregroundStyle(Palette.faint)
                if let said = e.said {
                    Text(said).font(DeckFont.body(18)).foregroundStyle(Palette.text).fixedSize(horizontal: false, vertical: true)
                } else if e.status == .failed, let note = e.note {
                    Text(note).font(DeckFont.body(15, .medium)).foregroundStyle(Palette.red.opacity(0.85))
                } else if e.status == .waiting || e.status == .speaking {
                    DeckTrack(tone: Palette.amber).frame(width: 120).padding(.top, 6)
                }
            }
            Spacer(minLength: 0)
            if model.canReplay(e.id) {
                DeckRound(symbol: "play.fill", size: 34, on: true, tone: Palette.mint, label: "Replay") { model.replay(e.id) }
            } else if e.status == .failed {
                DeckRound(symbol: "arrow.clockwise", size: 34, label: "Retry") { model.ask(e.asked) }
            }
        }
        .padding(.vertical, 16)
    }
}

struct SettingsView: View {
    @EnvironmentObject var model: SundayModel
    @Environment(\.dismiss) private var dismiss
    @State private var endpoint = Settings.endpoint
    @State private var key = Settings.key
    @State private var always = Settings.alwaysListen
    @State private var pause = Settings.pause
    @State private var health: (String, Color)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                SheetHeader(title: "Settings") { save(); dismiss() }
                Text("How Sunday listens").font(DeckFont.body(27, .bold)).foregroundStyle(Palette.text).padding(.top, 18)

                section("Voice")
                Toggle(isOn: $always) {
                    Text("Always listen for “Sunday”").font(DeckFont.body(18)).foregroundStyle(Palette.text)
                }
                .toggleStyle(DeckToggleStyle())
                .onChange(of: always) { _, on in Task { await model.setAlwaysListen(on) } }
                .padding(.vertical, 12)
                Rectangle().fill(Palette.hair).frame(height: 1)
                HStack(spacing: 10) {
                    Text("Stop after a pause").font(DeckFont.body(18)).foregroundStyle(Palette.text)
                    Spacer()
                    DeckRound(symbol: "minus", size: 30, label: "Shorter pause") { setPause(pause - 0.2) }
                    Text(String(format: "%.1f s", pause)).font(DeckFont.mono(12)).foregroundStyle(Palette.text).frame(width: 44)
                    DeckRound(symbol: "plus", size: 30, label: "Longer pause") { setPause(pause + 0.2) }
                }
                .padding(.vertical, 12)
                note("The mic stays open (the orange dot) and keeps listening with the phone locked, until iOS ends the audio session, for example for a phone call.")

                section("Sunday on the Pi")
                fieldLabel("Endpoint")
                TextField("", text: $endpoint)
                    .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    .deckField()
                fieldLabel("Phone key").padding(.top, 14)
                SecureField("", text: $key).deckField()
                HStack(spacing: 14) {
                    DeckChipButton(text: "Check connection") { check() }
                    if let health {
                        HStack(spacing: 7) {
                            DeckDot(color: health.1, size: 7, glow: health.1 != Palette.faint)
                            Text(health.0).font(DeckFont.mono(11)).foregroundStyle(health.1)
                        }
                    }
                }
                .padding(.top, 16)

                section("Conversation")
                DeckChipButton(text: "Clear conversation", tone: Palette.red) { model.clearHistory() }
                note("Truck commands work by voice only. Widgets show the last-known truck status from the Pi and never contact the truck.")
                    .padding(.top, 10)
            }
            .padding(.horizontal, 22).padding(.top, 20).padding(.bottom, 40)
        }
        .scrollIndicators(.hidden)
        .scrollDismissesKeyboard(.interactively)
        .background(SheetBackground())
        .preferredColorScheme(.dark)
        .onDisappear(perform: save)
    }

    private func section(_ title: String) -> some View {
        DeckLabel(title, color: Palette.cyan, size: 10.5, spacing: 0.2).padding(.top, 30).padding(.bottom, 6)
    }
    private func fieldLabel(_ title: String) -> some View {
        DeckLabel(title, color: Palette.faint, size: 8).padding(.bottom, 8)
    }
    private func note(_ s: String) -> some View {
        Text(s).font(DeckFont.body(14.5, .medium)).foregroundStyle(Palette.faint2).fixedSize(horizontal: false, vertical: true)
            .padding(.top, 6)
    }

    private func setPause(_ v: Double) {
        pause = min(3, max(0.8, (v * 10).rounded() / 10))
        Settings.pause = pause
        model.voice.quietToFinish = pause
    }

    private func check() {
        Task {
            health = ("Checking", Palette.faint)
            var c = SundayClient(); c.endpoint = endpoint
            health = await c.health() ? ("The Pi is up", Palette.mint) : ("Can't reach the Pi", Palette.red)
        }
    }

    private func save() {
        guard endpoint != Settings.endpoint || key != Settings.key else { return }
        Settings.endpoint = endpoint
        Settings.key = key
        Task { await model.refreshStatus() }
    }
}

private extension View {
    /// A field on the sheet: mono text in a dark well with a hairline.
    func deckField() -> some View {
        self.font(DeckFont.mono(12.5))
            .foregroundStyle(Palette.text)
            .tint(Palette.cyan)
            .padding(.horizontal, 14).frame(height: 42)
            .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color(hex: 0x020A11, opacity: 0.55)))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Palette.hair, lineWidth: 1))
    }
}
