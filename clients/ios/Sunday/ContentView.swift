import SwiftUI

struct ContentView: View {
    @EnvironmentObject var model: SundayModel
    @ObservedObject private var listenerProxy = ListenerProxy.shared
    @State private var typed = ""
    @State private var showSettings = false
    @FocusState private var typing: Bool

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                conversation
                if let error = model.error {
                    Text(error)
                        .font(.footnote)
                        .foregroundStyle(.orange)
                        .padding(.horizontal)
                        .padding(.top, 6)
                }
                TruckBar()
                    .padding(.horizontal)
                    .padding(.top, 8)
                composer
                    .padding()
            }
            .navigationTitle("Sunday")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button { model.briefing() } label: { Image(systemName: "sun.horizon") }
                        .accessibilityLabel("Briefing")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showSettings = true } label: { Image(systemName: "gearshape") }
                }
            }
            .sheet(isPresented: $showSettings) { SettingsView() }
        }
        .onAppear { listenerProxy.attach(model.listener) }
    }

    private var conversation: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if model.history.isEmpty {
                        Text("Hold the mic and talk, or type below.")
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity)
                            .padding(.top, 60)
                    }
                    ForEach(model.history) { e in
                        ExchangeRow(exchange: e).id(e.id)
                    }
                    if listenerProxy.listening {
                        Text(listenerProxy.transcript.isEmpty ? "Listening…" : listenerProxy.transcript)
                            .padding(10)
                            .background(.blue.opacity(0.25), in: RoundedRectangle(cornerRadius: 12))
                            .frame(maxWidth: .infinity, alignment: .trailing)
                            .id("live")
                    }
                }
                .padding()
            }
            .onChange(of: model.history.count) { _, _ in
                withAnimation { proxy.scrollTo(model.history.last?.id, anchor: .bottom) }
            }
            .onChange(of: listenerProxy.transcript) { _, _ in proxy.scrollTo("live", anchor: .bottom) }
        }
    }

    private var composer: some View {
        HStack(spacing: 12) {
            TextField("Ask Sunday", text: $typed)
                .textFieldStyle(.roundedBorder)
                .focused($typing)
                .submitLabel(.send)
                .onSubmit(send)
            if !typed.isEmpty {
                Button(action: send) { Image(systemName: "arrow.up.circle.fill").font(.title) }
            } else if model.speaking || model.busy {
                Button { model.stopSpeaking() } label: { Image(systemName: "stop.circle.fill").font(.system(size: 44)) }
                    .tint(.red)
            } else {
                TalkButton()
            }
        }
    }

    private func send() {
        model.ask(typed)
        typed = ""
        typing = false
    }
}

/// Re-publishes the listener so views redraw as words come in.
@MainActor
final class ListenerProxy: ObservableObject {
    static let shared = ListenerProxy()
    @Published var listening = false
    @Published var transcript = ""
    private var bound = false

    func attach(_ listener: Listener) {
        guard !bound else { return }
        bound = true
        listener.$listening.assign(to: &$listening)
        listener.$transcript.assign(to: &$transcript)
    }
}

struct TalkButton: View {
    @EnvironmentObject var model: SundayModel
    @ObservedObject private var proxy = ListenerProxy.shared
    @State private var pressed = false

    var body: some View {
        Image(systemName: proxy.listening ? "waveform.circle.fill" : "mic.circle.fill")
            .font(.system(size: 44))
            .foregroundStyle(proxy.listening ? .red : .accentColor)
            .scaleEffect(pressed ? 1.2 : 1)
            .animation(.spring(duration: 0.2), value: pressed)
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { _ in
                        guard !pressed else { return }
                        pressed = true
                        Task { await model.startListening() }
                    }
                    .onEnded { _ in
                        pressed = false
                        Task { await model.finishListening() }
                    }
            )
            .accessibilityLabel("Hold to talk")
    }
}

struct ExchangeRow: View {
    @EnvironmentObject var model: SundayModel
    let exchange: Exchange

    var body: some View {
        VStack(alignment: .trailing, spacing: 4) {
            Text(exchange.asked)
                .padding(10)
                .background(.blue.opacity(0.35), in: RoundedRectangle(cornerRadius: 12))
            if let said = exchange.said, !said.isEmpty {
                Text(said)
                    .font(.callout)
                    .padding(10)
                    .background(.gray.opacity(0.25), in: RoundedRectangle(cornerRadius: 12))
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack(spacing: 8) {
                switch exchange.status {
                case .waiting: ProgressView().controlSize(.mini); Text("Thinking")
                case .speaking: Image(systemName: "speaker.wave.2.fill"); Text("Speaking")
                case .done: Text(exchange.when, style: .time)
                case .failed: Image(systemName: "exclamationmark.triangle"); Text(exchange.note ?? "Failed")
                }
                if model.canReplay(exchange.id) && exchange.status == .done {
                    Button("Replay") { model.replay(exchange.id) }
                }
                if exchange.status == .failed {
                    Button("Retry") { model.ask(exchange.asked) }
                }
            }
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
    }
}

struct TruckBar: View {
    @EnvironmentObject var model: SundayModel
    private let actions: [(String, String, String)] = [
        ("Start", "power", "start the truck"),
        ("Off", "power.dotted", "turn the truck off"),
        ("Lock", "lock.fill", "lock the truck"),
        ("Unlock", "lock.open.fill", "unlock the truck"),
        ("Status", "truck.pickup.side.fill", "is the truck locked"),
    ]

    var body: some View {
        HStack {
            ForEach(actions, id: \.0) { title, icon, say in
                Button { model.ask(say) } label: {
                    VStack(spacing: 2) {
                        Image(systemName: icon).font(.title3)
                        Text(title).font(.caption2)
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
        }
    }
}

struct SettingsView: View {
    @EnvironmentObject var model: SundayModel
    @Environment(\.dismiss) private var dismiss
    @State private var endpoint = Settings.endpoint
    @State private var key = Settings.key
    @State private var health: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("Pi") {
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
                    if let health { Text(health).foregroundStyle(.secondary) }
                }
                Section {
                    Button("Clear conversation", role: .destructive) { model.clearHistory() }
                }
            }
            .navigationTitle("Settings")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        Settings.endpoint = endpoint
                        Settings.key = key
                        dismiss()
                    }
                }
            }
        }
    }
}
