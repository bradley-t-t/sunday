import SwiftUI
import UIKit
import UserNotifications

/// How Sunday listens, its notifications, where it lives, the truck routine and the app itself.
struct SettingsView: View {
    @EnvironmentObject var model: SundayModel
    @Environment(\.scenePhase) private var phase
    @State private var always = Settings.alwaysListen
    @State private var pause = Settings.pause
    @State private var endpoint = Settings.endpoint
    @State private var key = Settings.key
    @State private var checking = false
    @State private var check: SundayClient.Check?
    @State private var notifications: UNAuthorizationStatus?
    @State private var testSlot: RoutineSlot = .morning
    @State private var testing = false
    @State private var tested = false

    var body: some View {
        NavigationStack {
            GlassPage {
                voiceSections
                notificationsSection
                connectionSection
                routineSection
                aboutSection
            }
            #if DEBUG
            .demoBottom()
            #endif
            .navigationTitle("Settings")
            .scrollDismissesKeyboard(.interactively)
            .refreshable { await model.refreshStatus() }
            .task { await readNotifications() }
            .onDisappear(perform: save)
            .onChange(of: phase) { _, now in
                if now == .active { Task { await readNotifications() } } else { save() }
            }
        }
    }

    // MARK: Voice

    @ViewBuilder private var voiceSections: some View {
        GlassSection("Voice") {
            Toggle("Always listen", isOn: $always)
                .tint(Theme.switchOn)
                .onChange(of: always) { _, on in Task { await model.setAlwaysListen(on) } }
        } footer: {
            Text("Sunday keeps the mic open for its name, so iOS shows the orange dot. It keeps listening with the phone locked until iOS ends the audio session, for example for a phone call.")
        }
        GlassSection {
            VStack(alignment: .leading, spacing: 8) {
                LabeledContent("Pause before answering") {
                    Text("\(pause, format: .number.precision(.fractionLength(1))) s")
                }
                .monospacedDigit()
                Slider(value: $pause, in: 0.8...3.0, step: 0.1) {
                    Text("Pause before answering")
                } minimumValueLabel: {
                    Image(systemName: "hare").foregroundStyle(.secondary).accessibilityLabel("Shorter")
                } maximumValueLabel: {
                    Image(systemName: "tortoise").foregroundStyle(.secondary).accessibilityLabel("Longer")
                }
                .onChange(of: pause) { _, value in
                    Settings.pause = value
                    model.voice.quietToFinish = value
                }
            }
        } footer: {
            Text("How long you stop talking before Sunday takes the question as finished.")
        }
    }

    // MARK: Notifications

    private var notificationsSection: some View {
        GlassSection("Notifications") {
            LabeledContent("Notifications", value: notificationWord)
            switch notifications {
            case .denied:
                Button("Open Settings") {
                    if let url = URL(string: UIApplication.openNotificationSettingsURLString) { UIApplication.shared.open(url) }
                }
                .fontWeight(.medium)
                .rowButton()
            case .notDetermined:
                Button("Allow notifications") {
                    Task {
                        await FollowUpFeed.askForNotifications()
                        await readNotifications()
                    }
                }
                .fontWeight(.medium)
                .rowButton()
            default:
                EmptyView()
            }
        } footer: {
            Text("Follow-ups and the truck routine's results come as notifications.")
        }
    }

    private var notificationWord: String {
        switch notifications {
        case .authorized, .provisional, .ephemeral: return "On"
        case .denied: return "Off"
        case .notDetermined: return "Not set up"
        default: return "Checking"
        }
    }

    private func readNotifications() async {
        notifications = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
    }

    // MARK: Connection

    private var connectionSection: some View {
        GlassSection("Connection") {
            VStack(alignment: .leading, spacing: 4) {
                Text("Core address")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                TextField("Server address", text: $endpoint, prompt: Text(Settings.defaultEndpoint))
                    .keyboardType(.URL)
                    .textContentType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .onSubmit(save)
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("Phone key")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                SecureField("Phone key", text: $key, prompt: Text("From the Core"))
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .onSubmit(save)
            }
            Button {
                test()
            } label: {
                HStack {
                    Text("Test connection")
                        .fontWeight(.medium)
                    Spacer()
                    if checking {
                        ProgressView()
                    } else if let check {
                        checkLabel(check)
                    }
                }
            }
            .disabled(checking)
            .rowButton()
        } footer: {
            Text("The key is kept in the Keychain and shared with the widgets. Each build carries the Core's key, so a fresh install already has it.")
        }
    }

    @ViewBuilder private func checkLabel(_ check: SundayClient.Check) -> some View {
        switch check {
        case .ok:
            Label("Connected", systemImage: "checkmark.circle.fill").foregroundStyle(Theme.accent)
        case .wrongKey:
            Label("Wrong key", systemImage: "exclamationmark.triangle.fill").foregroundStyle(Theme.accent)
                .fontWeight(.semibold)
        case .unreachable(let why):
            Label(why, systemImage: "exclamationmark.triangle.fill").foregroundStyle(Theme.accent)
                .fontWeight(.semibold)
        }
    }

    private func test() {
        save()
        checking = true
        check = nil
        Task {
            var client = SundayClient()
            client.endpoint = endpoint
            client.key = key
            check = await client.check()
            checking = false
        }
    }

    private func save() {
        let e = endpoint.trimmingCharacters(in: .whitespacesAndNewlines)
        let k = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !model.demo, e != Settings.endpoint || k != Settings.key else { return }
        if !e.isEmpty { Settings.endpoint = e }
        Settings.key = k
        Task { await model.refreshStatus() }
    }

    // MARK: Truck routine

    private var routineSection: some View {
        GlassSection("Truck routine") {
            Text("Two Shortcuts automations run Run Truck Routine: weekdays at 6:35 AM and every day at 5 PM. It tells Sunday where your phone is, and Sunday decides whether to start the truck and then unlock it. How it went comes as a notification.")
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            LabeledContent("Routine") {
                Picker("Routine", selection: $testSlot) {
                    Text("Morning").tag(RoutineSlot.morning)
                    Text("Evening").tag(RoutineSlot.evening)
                }
                .labelsHidden()
                .pickerStyle(.menu)
                .fixedSize()
                .padding(.vertical, -8)
            }
            Button {
                runTest()
            } label: {
                HStack {
                    Text("Run a test now")
                        .fontWeight(.medium)
                    Spacer()
                    if testing {
                        ProgressView()
                    } else if tested {
                        Label("Sent", systemImage: "checkmark.circle.fill")
                            .foregroundStyle(Theme.accent)
                    }
                }
            }
            .disabled(testing)
            .rowButton()
        } footer: {
            Text("A test makes every check and sends the notification, but nothing goes to the truck.")
        }
    }

    private func runTest() {
        testing = true
        tested = false
        Task {
            if !model.demo { await TruckRoutine.run(slot: testSlot, location: nil, test: true) }
            testing = false
            tested = true
        }
    }

    // MARK: About

    private var aboutSection: some View {
        let s = model.status
        return GlassSection("About") {
            LabeledContent("Version", value: Self.version)
            LabeledContent("Core") {
                HStack(spacing: 6) {
                    StatusDot(up: s.piOnline)
                    Text(s.fetchedAt == nil ? "Not checked yet" : s.piOnline ? "Online" : "Offline")
                }
            }
            LabeledContent("Mind", value: s.claudeOut == true ? "On reserve" : s.claudeOut == false ? "Clear" : "Unknown")
            LabeledContent("Checked", value: s.fetchedAt.map { $0.relativeName.prefix(1).uppercased() + $0.relativeName.dropFirst() } ?? "Never")
        }
    }

    private static var version: String {
        let info = Bundle.main.infoDictionary
        let v = info?["CFBundleShortVersionString"] as? String ?? "?"
        let b = info?["CFBundleVersion"] as? String ?? "?"
        return "\(v) (\(b))"
    }
}
