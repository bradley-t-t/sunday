import Foundation
import Observation
import UIKit

/// The Devices screen's state: the devices, how each is, and the last thing Sunday said about a press.
/// What was last known opens with the screen, so it shows at once and is brought up to date as each
/// device answers. A press shows the moment it's made; presses made while one is on its way go
/// together in the next call, in order, so nothing waits on the one before.
@MainActor
@Observable
final class DeviceContext {
    private(set) var devices: [Device] = []
    private(set) var statuses: [String: DeviceStatus] = [:]
    /// A TV's apps and inputs, or why it couldn't list them.
    private(set) var apps: [String: Result<[DeviceApp], DeviceFailure>] = [:]
    private(set) var said: (text: String, ok: Bool, at: Date)?
    /// The last press or call that failed, so its button can flash.
    private(set) var failed: (key: String, at: Date)?
    /// The Core itself doesn't answer.
    private(set) var isAway = false
    private(set) var isLoading = false
    /// Something is on its way to a device.
    private(set) var isSending = false

    struct DeviceFailure: Error { let say: String }

    @ObservationIgnored private let client = DeviceClient()
    @ObservationIgnored private let volumes = DeviceVolumeService.shared
    @ObservationIgnored private var settles: [String: Task<Void, Never>] = [:]
    @ObservationIgnored private var queued: [String: [String]] = [:]
    @ObservationIgnored private var flying: Set<String> = []
    @ObservationIgnored private var sending = 0 { didSet { isSending = sending > 0 } }
    @ObservationIgnored private let tap = UIImpactFeedbackGenerator(style: .light)

    /// A device is asked again this long after the last thing done to it.
    private static let settleTime = Duration.milliseconds(1200)
    private static let knownKey = "devices.known"

    private struct Known: Codable { var devices: [Device]; var statuses: [String: DeviceStatus] }

    init() {
        if let data = UserDefaults.standard.data(forKey: Self.knownKey),
           let known = try? JSONDecoder().decode(Known.self, from: data) {
            devices = known.devices
            statuses = known.statuses
        }
        tap.prepare()
    }

    private func keep() {
        guard !devices.isEmpty, let data = try? JSONEncoder().encode(Known(devices: devices, statuses: statuses)) else { return }
        UserDefaults.standard.set(data, forKey: Self.knownKey)
    }

    func load() async {
        isLoading = true
        defer { isLoading = false }
        do {
            devices = try await client.list()
            isAway = false
        } catch {
            Log.failed("listing the devices", error)
            isAway = devices.isEmpty
            return
        }
        await withTaskGroup(of: Void.self) { group in
            for d in devices { group.addTask { await self.ask(d.id) } }
        }
        keep()
    }

    func ask(_ id: String) async {
        guard let answer = try? await client.call("device_status", ["device": id]) else { return }
        statuses[id] = DeviceStatus(json: answer)
    }

    func loadApps(_ id: String) async {
        do {
            let answer = try await client.call("list_apps", ["device": id])
            let listed = Loose.list(answer["apps"]).compactMap(DeviceApp.init(json:))
            apps[id] = listed.isEmpty ? .failure(DeviceFailure(say: Loose.string(answer["say"]) ?? "No apps listed.")) : .success(listed)
        } catch {
            apps[id] = .failure(DeviceFailure(say: "The Core is out of reach."))
        }
    }

    /// Asks a device again once it has settled after the last thing done to it.
    private func askSoon(_ id: String) {
        settles[id]?.cancel()
        settles[id] = Task {
            try? await Task.sleep(for: Self.settleTime)
            guard !Task.isCancelled else { return }
            await ask(id)
            keep()
        }
    }

    private func tell(_ answer: [String: Any]?, quietly: Bool) -> Bool {
        guard let answer else {
            said = ("The Core is out of reach.", false, .now)
            return false
        }
        let ok = Loose.bool(answer["ok"]) ?? true
        if !ok || !quietly { said = (Loose.string(answer["say"]) ?? (ok ? "Done." : "That didn't work."), ok, .now) }
        return ok
    }

    /// One key on a TV's remote. It's felt at once and sent with any others pressed meanwhile.
    func press(_ key: String, on id: String) {
        tap.impactOccurred()
        tap.prepare()
        queued[id, default: []].append(key)
        flush(id)
    }

    private func flush(_ id: String) {
        guard !flying.contains(id), let keys = queued[id], !keys.isEmpty else { return }
        queued[id] = []
        flying.insert(id)
        sending += 1
        Task {
            let answer = try? await client.call("press_keys", ["device": id, "keys": keys])
            if !tell(answer, quietly: true) { failed = (keys.last ?? "", .now) }
            flying.remove(id)
            sending -= 1
            askSoon(id)
            flush(id)
        }
    }

    /// One call on a device. What it should change shows at once, and goes back if the call fails.
    func run(_ tool: String, on id: String, _ arguments: [String: Any] = [:]) {
        tap.impactOccurred()
        tap.prepare()
        let before = statuses[id]
        if var expected = before, expect(tool, arguments, &expected) { statuses[id] = expected }
        sending += 1
        let finish = { [self] (outcome: DeviceVolumeService.Outcome) in
            if case .answered(let answer) = outcome, !tell(answer, quietly: false) {
                failed = ((arguments["action"] as? String) ?? tool, .now)
                if let before { statuses[id] = before }
            }
            sending -= 1
            askSoon(id)
        }
        if tool == "set_volume" { return volumes.send(arguments, to: id, then: finish) }
        Task {
            var args = arguments
            args["device"] = id
            finish(.answered(try? await client.call(tool, args)))
        }
    }

    /// What a call is expected to change, written into the status before the device says so.
    private func expect(_ tool: String, _ args: [String: Any], _ s: inout DeviceStatus) -> Bool {
        let action = args["action"] as? String ?? ""
        switch (tool, action) {
        case ("set_power", "on"), ("set_power", "wake"): s.power = "on"
        case ("set_power", "off"), ("set_power", "sleep"), ("set_power", "shutdown"): s.power = "standby"
        case ("set_power", "lock"): s.locked = true
        case ("set_volume", "mute"): s.muted = true
        case ("set_volume", "unmute"): s.muted = false
        case ("set_volume", "set"): s.volume = args["amount"] as? Int; s.muted = false
        case ("set_volume", "up"), ("set_volume", "down"):
            guard let now = s.volume else { return false }
            let step = (args["amount"] as? Int ?? 1) * (action == "up" ? 1 : -1)
            s.volume = min(100, max(0, now + step))
        default: return false
        }
        return true
    }

    /// Whether a button's last press failed just now.
    func hasFailed(_ key: String) -> Bool {
        guard let failed else { return false }
        return failed.key == key && Date.now.timeIntervalSince(failed.at) < 1
    }

    /// Clears what was said, unless something newer has been said since.
    func clearSaid(_ at: Date) { if said?.at == at { said = nil } }
}
