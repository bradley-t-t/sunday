import Foundation
import Observation
import UIKit

/// The Devices screen's state: the devices, how each is, and the last thing Sunday said about a press.
/// The list comes at once; each device's state comes as it answers.
@MainActor
@Observable
final class DeviceContext {
    private(set) var devices: [Device] = []
    private(set) var statuses: [String: DeviceStatus] = [:]
    /// A TV's apps and inputs, or why it couldn't list them.
    private(set) var apps: [String: Result<[DeviceApp], DeviceFailure>] = [:]
    private(set) var said: (text: String, ok: Bool, at: Date)?
    /// The Core itself doesn't answer.
    private(set) var isAway = false
    private(set) var isLoading = false

    struct DeviceFailure: Error { let say: String }

    @ObservationIgnored private let client = DeviceClient()
    @ObservationIgnored private var settle: Task<Void, Never>?

    /// A device's state is asked again this long after a press changes it.
    private static let settleTime = Duration.milliseconds(1500)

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

    /// One press on a device. What it answers is said, and the device is asked again once it settles.
    func run(_ tool: String, on id: String, _ arguments: [String: Any] = [:]) {
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        Task {
            var args = arguments
            args["device"] = id
            do {
                let answer = try await client.call(tool, args)
                let ok = Loose.bool(answer["ok"]) ?? true
                // A key press says nothing when it worked: the TV shows it.
                if !ok || tool != "press_keys" {
                    said = (Loose.string(answer["say"]) ?? (ok ? "Done." : "That didn't work."), ok, .now)
                }
            } catch {
                said = ("The Core is out of reach.", false, .now)
            }
            settle?.cancel()
            settle = Task {
                try? await Task.sleep(for: Self.settleTime)
                guard !Task.isCancelled else { return }
                await ask(id)
            }
        }
    }

    /// Clears what was said, unless something newer has been said since.
    func clearSaid(_ at: Date) { if said?.at == at { said = nil } }

    func press(_ key: String, on id: String) { run("press_keys", on: id, ["keys": [key]]) }
}
