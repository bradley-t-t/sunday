import SwiftUI

/// Voice first: one full-screen surface, and the reactor is the app. Sunday's words and his are
/// drawn straight on the field under it, with no cards. Typing (swipe up, or the small keyboard),
/// Earlier (the small clock, or swipe down) and Settings (the small gear) stay out of the way, and
/// only those sheets are glass. Truck commands are spoken, never buttons.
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
    @State private var typed = ""
    @FocusState private var fieldFocused: Bool

    private var mood: Mood { model.mood }

    var body: some View {
        GeometryReader { g in
            let orb = typing ? 132 : min(340, g.size.width * 0.86)
            ZStack {
                DeckField(center: UnitPoint(x: 0.5, y: typing ? 0.14 : 0.38))
                DeckCorners(opacity: 0.22, length: 22, ticks: false)
                    .padding(EdgeInsets(top: 4, leading: 12, bottom: 4, trailing: 12))
                VStack(spacing: 0) {
                    corner
                        .padding(.horizontal, 18).padding(.top, 4)
                    if !typing { Spacer(minLength: 0) }
                    reactor(orb)
                    words
                        .padding(.horizontal, 30)
                        .padding(.top, typing ? 14 : 26)
                        .frame(minHeight: typing ? 60 : 190, alignment: .top)
                    Spacer(minLength: 0)
                    if typing {
                        composer.padding(.horizontal, 18).padding(.bottom, 10)
                    } else {
                        quietKeys.padding(.horizontal, 22).padding(.bottom, 6)
                    }
                }
            }
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 30).onEnded(swipe))
        }
        .animation(.spring(duration: 0.5), value: mood)
        .animation(.spring(duration: 0.45), value: typing)
    }

    // MARK: The reactor is the orb

    private func reactor(_ size: CGFloat) -> some View {
        ZStack {
            OrbHalo(mood: mood, size: size)
            Reactor(mood: mood, level: mood == .speaking ? model.speakingLevel : voice.level)
                .frame(width: size, height: size)
        }
        .frame(width: size * 1.1, height: size * 1.1)
        .contentShape(Circle())
        .onTapGesture { Task { await model.tapOrb() } }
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

    // MARK: The words, drawn on the field

    private var stateLine: (String, Color) {
        if model.error != nil && !mood.active { return ("Couldn't Answer", Palette.red) }
        switch mood {
        case .idle: return (voice.phase == .waiting ? "Listening for Sunday" : "Standing By", voice.phase == .waiting ? Palette.cyan : Palette.faint)
        default: return (mood.label, mood.tone)
        }
    }

    @ViewBuilder private var words: some View {
        let (label, tone) = stateLine
        VStack(spacing: 12) {
            DeckLabel(label, color: tone, size: 10, spacing: 0.32, glow: tone != Palette.faint)
                .contentTransition(.opacity)
            switch mood {
            case .listening:
                Text(voice.heard.isEmpty ? "Listening…" : voice.heard)
                    .font(DeckFont.body(voice.heard.count > 70 ? 26 : 32))
                    .foregroundStyle(voice.heard.isEmpty ? Palette.dim : Palette.text)
                    .multilineTextAlignment(.center)
                    .lineLimit(typing ? 2 : 5)
                    .minimumScaleFactor(0.75)
                    .contentTransition(.interpolate)
                if !typing {
                    Text("Stops when you pause").font(DeckFont.mono(11)).foregroundStyle(Palette.faint).padding(.top, 4)
                }
            case .thinking:
                if let q = model.asking {
                    Text("“\(q)”").font(DeckFont.body(21, .medium)).foregroundStyle(Palette.dim)
                        .multilineTextAlignment(.center).lineLimit(typing ? 2 : 4)
                }
                DeckTrack(tone: Palette.sky).frame(width: 120).padding(.top, 8)
            case .speaking:
                if let q = model.asking, !typing {
                    Text("“\(q)”").font(DeckFont.body(16, .medium)).foregroundStyle(Palette.faint)
                        .multilineTextAlignment(.center).lineLimit(2)
                }
                Text(model.answer ?? "…")
                    .font(DeckFont.body((model.answer?.count ?? 0) > 140 ? 23 : 27))
                    .foregroundStyle(Palette.text)
                    .multilineTextAlignment(.center)
                    .lineLimit(typing ? 3 : 7)
                    .minimumScaleFactor(0.75)
                    .contentTransition(.opacity)
            case .idle, .off:
                if typing {
                    Text("Type instead").font(DeckFont.body(24)).foregroundStyle(Palette.text)
                    Text("Voice stays on.").font(DeckFont.body(16, .medium)).foregroundStyle(Palette.faint)
                } else {
                    Text(voice.phase == .waiting ? "Say “Sunday”" : "Tap to talk")
                        .font(DeckFont.body(34, .bold)).foregroundStyle(Palette.text)
                    Text(voice.phase == .waiting ? "or tap the reactor" : "Turn on Always listen in Settings to just say “Sunday”")
                        .font(DeckFont.body(17, .medium)).foregroundStyle(Palette.faint).multilineTextAlignment(.center)
                    if model.error == nil, let last = lastAnswer {
                        VStack(spacing: 6) {
                            DeckLabel("Last answer" + (last.1.map { " · " + $0.formatted(date: .omitted, time: .shortened) } ?? ""),
                                      color: Palette.faint2, size: 8)
                            Text(last.0).font(DeckFont.body(17, .medium)).foregroundStyle(Palette.dim)
                                .multilineTextAlignment(.center).lineLimit(2)
                        }
                        .padding(.top, 22)
                        .onTapGesture { showHistory = true }
                        .accessibilityElement(children: .combine)
                        .accessibilityHint("Opens Earlier")
                    }
                }
            }
            if let error = model.error, !mood.active {
                Text(error).font(DeckFont.body(17, .medium)).foregroundStyle(Palette.red)
                    .multilineTextAlignment(.center).lineLimit(3).padding(.top, 4)
            }
        }
        .frame(maxWidth: .infinity)
        .shadow(color: .black.opacity(0.6), radius: 3, y: 1)
    }

    private var lastAnswer: (String, Date?)? {
        if let e = model.history.last(where: { $0.said != nil && $0.status == .done }) { return (e.said!, e.when) }
        if let s = model.status.lastAnswer { return (s, model.status.lastAnswerAt) }
        return nil
    }

    // MARK: The small ways in: the gear, the keyboard and the clock, plain glyphs on the field

    private var corner: some View {
        HStack {
            if model.status.fetchedAt != nil && !model.status.piOnline {
                HStack(spacing: 7) {
                    DeckDot(color: Palette.red, size: 6)
                    DeckLabel("Pi offline", color: Palette.red, size: 8)
                }
            }
            Spacer()
            QuietKey(symbol: "gearshape", label: "Settings") { showSettings = true }
        }
        .frame(height: 40)
    }

    private var quietKeys: some View {
        HStack {
            QuietKey(symbol: "keyboard", label: "Type") { openTyping() }
            Spacer()
            QuietKey(symbol: "clock", label: "Earlier") { showHistory = true }
        }
    }

    private func swipe(_ g: DragGesture.Value) {
        let dy = g.translation.height
        guard abs(dy) > abs(g.translation.width), abs(dy) > 40 else { return }
        if typing {
            if dy > 0 { closeTyping() }
        } else if dy < 0 {
            openTyping()
        } else {
            showHistory = true
        }
    }

    // MARK: Typing: a line over the keyboard, no card

    private var composer: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                QuietKey(symbol: "waveform", label: "Back to voice") { closeTyping() }
                TextField("", text: $typed, prompt: Text("Ask Sunday").foregroundStyle(Palette.faint))
                    .font(DeckFont.body(21))
                    .foregroundStyle(Palette.text)
                    .tint(Palette.cyan)
                    .focused($fieldFocused)
                    .submitLabel(.send)
                    .onSubmit(send)
                QuietKey(symbol: "arrow.up.circle.fill", label: "Send", tone: typed.isEmpty ? Palette.faint2 : Palette.cyan, size: 26, action: send)
                    .disabled(typed.isEmpty)
            }
            .padding(.bottom, 10)
            Rectangle()
                .fill(LinearGradient(colors: [Palette.cyan.opacity(0), Palette.cyan.opacity(fieldFocused ? 0.7 : 0.35), Palette.cyan.opacity(0)],
                                     startPoint: .leading, endPoint: .trailing))
                .frame(height: 1)
        }
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }

    private func openTyping() { typing = true; fieldFocused = true }
    private func closeTyping() { fieldFocused = false; typing = false }

    private func send() {
        guard !typed.isEmpty else { return }
        model.ask(typed)
        typed = ""
        closeTyping()
    }
}

/// A plain glyph on the field: no circle, no glass, just a quiet way in.
struct QuietKey: View {
    var symbol: String
    var label: String
    var tone: Color = Palette.faint
    var size: CGFloat = 19
    var action: () -> Void
    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: size, weight: .light))
                .foregroundStyle(tone)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// The light round the reactor, in its color: a glow that breathes and the deck's dashed ring
/// turning slowly. No lens, no glass.
struct OrbHalo: View {
    var mood: Mood
    var size: CGFloat
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 20)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            let breath = 0.5 - 0.5 * cos(t / 3.6 * 2 * .pi)
            let lit = mood.active ? 0.26 : mood == .off ? 0.08 : 0.16
            ZStack {
                Circle()
                    .fill(RadialGradient(colors: [mood.reactor.opacity(lit), mood.reactor.opacity(0)], center: .center,
                                         startRadius: 0, endRadius: size * 0.62))
                    .frame(width: size * 1.24, height: size * 1.24)
                    .scaleEffect(1 - 0.04 * breath)
                    .opacity(1 - 0.5 * breath)
                Circle()
                    .stroke(mood.reactor.opacity(0.22), style: StrokeStyle(lineWidth: 1, dash: [3, 5]))
                    .frame(width: size * 1.06, height: size * 1.06)
                    .rotationEffect(.degrees(t.truncatingRemainder(dividingBy: 90) / 90 * 360))
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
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
                    DeckChipButton(text: "Clear", tone: Palette.dim) { model.clearHistory() }.padding(.top, 22)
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
                    DeckTrack(tone: Palette.sky).frame(width: 120).padding(.top, 6)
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
                DeckChipButton(text: "Clear conversation", tone: Palette.dim) { model.clearHistory() }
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
