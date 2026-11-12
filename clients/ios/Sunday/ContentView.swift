import SwiftUI
import UIKit

/// Voice first: one full-screen surface, and the reactor is the app. Sunday's words and his are
/// drawn straight on the field under it, with no cards. When the words won't fit under the big orb,
/// or while he types, the orb shrinks to the top and the words become a thread. Typing (swipe up, or the small keyboard),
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
    /// The thread stays up after an answer too long for the big orb, until he talks again or swipes it away.
    @State private var pinned = false
    @FocusState private var fieldFocused: Bool

    private var mood: Mood { model.mood }

    var body: some View {
        GeometryReader { g in
            let threaded = typing || pinned
            let orb = threaded ? 76 : Self.bigOrb(g.size.width)
            ZStack {
                DeckField(center: UnitPoint(x: 0.5, y: threaded ? 0.1 : 0.38))
                DeckCorners(opacity: 0.22, length: 22, ticks: false)
                    .padding(EdgeInsets(top: 4, leading: 12, bottom: 4, trailing: 12))
                VStack(spacing: 0) {
                    corner
                        .padding(.horizontal, 18).padding(.top, 4)
                    if !threaded { Spacer(minLength: 0) }
                    reactor(orb)
                        .padding(.top, threaded ? -34 : 0)
                    if threaded {
                        threadHead
                        thread
                    } else {
                        words
                            .padding(.horizontal, 30)
                            .padding(.top, 26)
                            .frame(minHeight: 190, alignment: .top)
                        Spacer(minLength: 0)
                    }
                    if typing {
                        composer.padding(.horizontal, 18).padding(.bottom, 10)
                    } else {
                        quietKeys.padding(.horizontal, 22).padding(.bottom, 6)
                    }
                }
            }
            .contentShape(Rectangle())
            // In the thread the words scroll, so the swipes live on the orb at the top instead.
            .gesture(DragGesture(minimumDistance: 30).onEnded(swipe), including: threaded ? .subviews : .all)
            .onChange(of: overflows(g.size), initial: true) { _, over in
                if over && !pinned { withAnimation(.spring(duration: 0.55)) { pinned = true } }
            }
        }
        .animation(.spring(duration: 0.5), value: mood)
        .animation(.spring(duration: 0.5), value: typing)
        .animation(.spring(duration: 0.55), value: pinned)
        .onChange(of: mood) { _, now in
            // Talking again goes back to the big orb; a long answer brings the thread back.
            if now == .listening && pinned { pinned = false }
        }
    }

    private static func bigOrb(_ width: CGFloat) -> CGFloat { min(340, width * 0.86) }

    // MARK: Does it fit under the big orb?

    /// True when the question or answer won't fit in the room under the full-size reactor, so it
    /// shrinks to the top and the words become a thread instead of being cut off.
    private func overflows(_ size: CGSize) -> Bool {
        let width = size.width - 60
        let room = size.height - 44 - Self.bigOrb(size.width) * 1.1 - 26 - 56 - 20
        let head: CGFloat = 14 + 12
        switch mood {
        case .speaking:
            let a = model.answer ?? ""
            var need = head + Self.height(of: a, "Rajdhani-SemiBold", a.count > 140 ? 23 : 27, width)
            if let q = model.asking { need += 12 + min(Self.height(of: "“\(q)”", "Rajdhani-Medium", 16, width), 42) }
            return need > room
        case .thinking:
            guard let q = model.asking else { return false }
            return head + Self.height(of: "“\(q)”", "Rajdhani-Medium", 21, width) + 23 > room
        default:
            return false
        }
    }

    private static func height(of text: String, _ font: String, _ size: CGFloat, _ width: CGFloat) -> CGFloat {
        let f = UIFont(name: font, size: size) ?? .systemFont(ofSize: size, weight: .semibold)
        let r = (text as NSString).boundingRect(with: CGSize(width: max(width, 1), height: .greatestFiniteMagnitude),
                                                options: [.usesLineFragmentOrigin, .usesFontLeading],
                                                attributes: [.font: f], context: nil)
        return ceil(r.height)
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
        .gesture(DragGesture(minimumDistance: 20).onEnded(swipe))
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
                    .lineLimit(5)
                    .minimumScaleFactor(0.75)
                    .contentTransition(.interpolate)
                Text("Stops when you pause").font(DeckFont.mono(11)).foregroundStyle(Palette.faint).padding(.top, 4)
            case .thinking:
                if let q = model.asking {
                    Text("“\(q)”").font(DeckFont.body(21, .medium)).foregroundStyle(Palette.dim)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                }
                DeckTrack(tone: Palette.sky).frame(width: 120).padding(.top, 8)
            case .speaking:
                if let q = model.asking {
                    Text("“\(q)”").font(DeckFont.body(16, .medium)).foregroundStyle(Palette.faint)
                        .multilineTextAlignment(.center).lineLimit(2)
                }
                // Never cut off: an answer that doesn't fit here moves the screen into the thread.
                Text(model.answer ?? "…")
                    .font(DeckFont.body((model.answer?.count ?? 0) > 140 ? 23 : 27))
                    .foregroundStyle(Palette.text)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .contentTransition(.opacity)
            case .idle, .off:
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
                    .contentShape(Rectangle())
                    .onTapGesture { pinned = true }
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(.isButton)
                    .accessibilityHint("Opens the conversation")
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

    // MARK: The thread: the orb small at the top, the conversation under it

    private var threadHead: some View {
        let (label, tone) = stateLine
        return DeckLabel(label, color: tone, size: 8.5, spacing: 0.32, glow: tone != Palette.faint)
            .contentTransition(.opacity)
            .padding(.top, 2).padding(.bottom, 6)
            .frame(maxWidth: .infinity)
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 20).onEnded(swipe))
    }

    /// The last stretch of the conversation, oldest first.
    private var recent: [Exchange] { Array(model.history.suffix(40)) }

    /// Changes whenever something new lands in the thread, to keep the newest in view.
    private var threadKey: String {
        let last = model.history.last
        return "\(model.history.count)|\(last?.status.rawValue ?? "")|\(last?.said?.count ?? 0)|\(mood.rawValue)|\(model.error ?? "")"
    }

    private var thread: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(spacing: 0) {
                    if recent.isEmpty && mood != .listening {
                        VStack(spacing: 6) {
                            Text(typing ? "Type instead" : "Nothing yet").font(DeckFont.body(24)).foregroundStyle(Palette.text)
                            Text(typing ? "Voice stays on." : "Say “Sunday” and ask anything.")
                                .font(DeckFont.body(16, .medium)).foregroundStyle(Palette.faint)
                        }
                        .padding(.top, 40)
                    }
                    ForEach(Array(recent.enumerated()), id: \.element.id) { i, e in
                        ThreadExchange(exchange: e,
                                       showTime: i == 0 || e.when.timeIntervalSince(recent[i - 1].when) > 600,
                                       live: i == recent.count - 1 && (mood == .speaking || mood == .thinking))
                            .id(e.id)
                    }
                    if mood == .listening {
                        HStack {
                            Spacer(minLength: 48)
                            Text(voice.heard.isEmpty ? "Listening…" : voice.heard)
                                .font(DeckFont.body(18, .medium))
                                .foregroundStyle(voice.heard.isEmpty ? Palette.faint : Palette.cyan.opacity(0.9))
                                .multilineTextAlignment(.trailing)
                                .contentTransition(.interpolate)
                        }
                        .padding(.vertical, 10)
                    }
                    if let error = model.error, !mood.active, model.history.last?.status != .failed {
                        Text(error).font(DeckFont.body(16, .medium)).foregroundStyle(Palette.red)
                            .frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 8)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .padding(.horizontal, 22).padding(.top, 10).padding(.bottom, 14)
            }
            .scrollIndicators(.hidden)
            .scrollDismissesKeyboard(.interactively)
            .defaultScrollAnchor(.bottom)
            .mask(LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.05),
                                         .init(color: .black, location: 0.96), .init(color: .clear, location: 1)],
                                 startPoint: .top, endPoint: .bottom))
            .onAppear { showNewest(proxy, animated: false) }
            .onChange(of: threadKey) { _, _ in showNewest(proxy, animated: true) }
            .onChange(of: voice.heard) { _, _ in if mood == .listening { proxy.scrollTo("end", anchor: .bottom) } }
            .transition(.opacity.combined(with: .move(edge: .bottom)))
        }
    }

    /// Brings the newest exchange into view from its start, so a long answer reads from the top.
    private func showNewest(_ proxy: ScrollViewProxy, animated: Bool) {
        let go = {
            if mood == .listening || model.history.isEmpty { proxy.scrollTo("end", anchor: .bottom) }
            else if let last = model.history.last { proxy.scrollTo(last.id, anchor: .top) }
        }
        if animated { withAnimation(.easeOut(duration: 0.35)) { go() } } else { go() }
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
            if pinned {
                QuietKey(symbol: "circle.circle", label: "Back to the orb") { pinned = false }
                Spacer()
            }
            QuietKey(symbol: "clock", label: "Earlier") { showHistory = true }
        }
    }

    private func swipe(_ g: DragGesture.Value) {
        let dy = g.translation.height
        guard abs(dy) > abs(g.translation.width), abs(dy) > 40 else { return }
        if typing {
            if dy > 0 { closeTyping() }
        } else if pinned {
            if dy > 0 { pinned = false } else { openTyping() }
        } else if dy < 0 {
            openTyping()
        } else {
            showHistory = true
        }
    }

    // MARK: Typing: the thread with a line over the keyboard, like texting

    private var composer: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                QuietKey(symbol: "waveform", label: "Back to voice") { closeTyping() }
                TextField("", text: $typed, prompt: Text("Ask Sunday").foregroundStyle(Palette.faint), axis: .vertical)
                    .lineLimit(1...5)
                    .font(DeckFont.body(21))
                    .foregroundStyle(Palette.text)
                    .tint(Palette.cyan)
                    .focused($fieldFocused)
                    .submitLabel(.send)
                    .onSubmit(send)
                    .onChange(of: typed) { _, now in
                        // The vertical field takes Return as a newline; treat it as Send.
                        if now.hasSuffix("\n") { typed = String(now.dropLast()); send() }
                    }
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
    private func closeTyping() { fieldFocused = false; typing = false; pinned = false }

    /// Sends and stays in the thread, field ready for the next one, the way texting works.
    private func send() {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { typed = ""; return }
        model.ask(text)
        typed = ""
    }
}

/// One exchange in the thread: his words on the right, dim in a faint bubble, and Sunday's on the
/// left as plain text on the field, with a thin line in the answer's tone. Replay and Retry sit
/// under the answer.
struct ThreadExchange: View {
    @EnvironmentObject var model: SundayModel
    var exchange: Exchange
    var showTime: Bool
    var live: Bool

    var body: some View {
        let e = exchange
        VStack(alignment: .leading, spacing: 12) {
            if showTime {
                Text(stamp(e.when)).font(DeckFont.mono(10)).foregroundStyle(Palette.faint2)
                    .frame(maxWidth: .infinity).padding(.top, 6)
            }
            HStack {
                Spacer(minLength: 56)
                Text(e.asked)
                    .font(DeckFont.body(18, .medium))
                    .foregroundStyle(Palette.dim)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Color.white.opacity(0.045)))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Palette.hair, lineWidth: 1))
                    .textSelection(.enabled)
            }
            HStack(alignment: .top, spacing: 12) {
                Capsule().fill(lineTone).frame(width: 2)
                    .shadow(color: live ? lineTone : .clear, radius: 4)
                VStack(alignment: .leading, spacing: 8) {
                    if let said = e.said {
                        Text(said)
                            .font(DeckFont.body(21))
                            .foregroundStyle(Palette.text)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                            .contentTransition(.opacity)
                    } else if e.status == .failed {
                        Text(e.note ?? "Couldn't answer").font(DeckFont.body(17, .medium)).foregroundStyle(Palette.red.opacity(0.9))
                    } else if e.status == .waiting || e.status == .speaking {
                        DeckTrack(tone: Palette.sky).frame(width: 110).padding(.vertical, 10)
                    }
                    if model.canReplay(e.id) && !live {
                        inline(symbol: "play.fill", text: "Replay", tone: Palette.mint) { model.replay(e.id) }
                    } else if e.status == .failed {
                        inline(symbol: "arrow.clockwise", text: "Retry", tone: Palette.dim) { model.ask(e.asked) }
                    }
                }
                Spacer(minLength: 28)
            }
        }
        .padding(.vertical, 10)
    }

    private var lineTone: Color {
        if exchange.status == .failed { return Palette.red.opacity(0.6) }
        if live { return exchange.said == nil ? Palette.sky.opacity(0.8) : Palette.mint.opacity(0.85) }
        return Palette.hair
    }

    private func stamp(_ d: Date) -> String {
        let cal = Calendar.current
        let time = d.formatted(date: .omitted, time: .shortened)
        if cal.isDateInToday(d) { return time }
        if cal.isDateInYesterday(d) { return "Yesterday " + time }
        return d.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day()) + " " + time
    }

    private func inline(symbol: String, text: String, tone: Color, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: symbol).font(.system(size: 9, weight: .semibold))
                DeckLabel(text, color: tone, size: 8)
            }
            .foregroundStyle(tone)
            .frame(minHeight: 28)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(text)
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
        let groups = Dictionary(grouping: entries) { cal.startOfDay(for: $0.when) }
        return groups.keys.sorted(by: >).map { ($0, groups[$0]!.sorted { $0.when > $1.when }) }
    }

    private func dayName(_ d: Date) -> String {
        let cal = Calendar.current
        if cal.isDateInToday(d) { return "Today" }
        if cal.isDateInYesterday(d) { return "Yesterday" }
        return d.formatted(.dateTime.weekday(.wide).day().month(.abbreviated))
    }

    /// The conversation with repeated requests folded into one entry, so the list and the count agree.
    private var entries: [Exchange] { Exchange.merged(model.history) }

    private var todayCount: Int { entries.filter { Calendar.current.isDateInToday($0.when) }.count }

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
                } else if e.status == .done {
                    Text("Stopped before an answer").font(DeckFont.body(15, .medium)).foregroundStyle(Palette.dim)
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
