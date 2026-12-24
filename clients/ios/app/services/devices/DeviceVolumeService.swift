import UIKit

/// Sends each device's volume calls one at a time, in order. The whole app shares it, so closing the Devices
/// screen loses none and opening it again starts no second line.
@MainActor
final class DeviceVolumeService {
    static let shared = DeviceVolumeService()

    /// What became of a call: its answer (nil when the Core is out of reach), or a newer one took its place.
    enum Outcome { case answered([String: Any]?), replaced }

    private struct Call {
        var action: String
        var amount: Int?
        var tells: [(Outcome) -> Void]
        var isStep: Bool { action == "up" || action == "down" }
        var signed: Int { (amount ?? 0) * (action == "up" ? 1 : -1) }
    }

    private let client = DeviceClient()
    /// The calls waiting for each device, while one is on its way.
    private var waiting: [String: [Call]] = [:]

    /// A set replaces the levels and steps still waiting, and steps in a row become one. Nothing else is dropped.
    func send(_ arguments: [String: Any], to device: String, then tell: @escaping (Outcome) -> Void) {
        var call = Call(action: arguments["action"] as? String ?? "", amount: arguments["amount"] as? Int, tells: [tell])
        let isFree = waiting[device] == nil
        var line = waiting[device] ?? []
        if call.action == "set" {
            call.tells = line.filter { $0.isStep || $0.action == "set" }.flatMap(\.tells) + call.tells
            line.removeAll { $0.isStep || $0.action == "set" }
        } else if call.isStep, let last = line.last, last.isStep {
            line.removeLast()
            let by = last.signed + call.signed
            call = Call(action: by > 0 ? "up" : "down", amount: min(100, abs(by)), tells: last.tells + call.tells)
        }
        if call.isStep, call.amount == 0 { call.tells.forEach { $0(.replaced) } } else { line.append(call) }
        waiting[device] = line
        if isFree { Task { await run(device) } }
    }

    private func run(_ device: String) async {
        // Leaving the app doesn't stop what waits. When iOS allows no more time, it is dropped: sent on the
        // next opening, it would change the volume long after the press.
        var time = UIBackgroundTaskIdentifier.invalid
        time = UIApplication.shared.beginBackgroundTask { [self] in
            let late = waiting[device] ?? []
            waiting[device] = []
            late.flatMap(\.tells).forEach { $0(.answered(nil)) }
            UIApplication.shared.endBackgroundTask(time)
            time = .invalid
        }
        while let next = waiting[device]?.first {
            waiting[device]?.removeFirst()
            var arguments: [String: Any] = ["device": device, "action": next.action]
            arguments["amount"] = next.amount
            let answer = try? await client.call("set_volume", arguments)
            next.tells.dropLast().forEach { $0(.replaced) }
            next.tells.last?(.answered(answer))
        }
        waiting[device] = nil
        UIApplication.shared.endBackgroundTask(time)
    }
}
