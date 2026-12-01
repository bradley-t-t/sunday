import Foundation

/// What the Truck and Routines screens read from the Pi: the truck routine's status,
/// every routine, and the truck button that's running. In demo mode it holds sample data and sends nothing.
@MainActor
final class PiStore: ObservableObject {
    @Published var routine: RoutineStatus?
    @Published var routineError: String?
    @Published var routines: RoutineList?
    @Published var routinesError: String?

    /// The truck button that's waiting on the truck, and what the last one said.
    @Published var truckRunning: TruckAction?
    @Published var truckResult: (ok: Bool, say: String)?

    var demo = false

    func loadRoutine() async {
        guard !demo else { return }
        do {
            routine = try await SundayClient().routineStatus()
            routineError = nil
        } catch {
            routineError = Self.message(error)
        }
    }

    func loadRoutines() async {
        guard !demo else { return }
        do {
            routines = try await SundayClient().routines()
            routinesError = nil
        } catch {
            routinesError = Self.message(error)
        }
    }

    /// Runs a truck button. Returns the status the Pi read after it, when it sent one.
    func truck(_ action: TruckAction) async -> StatusSnapshot? {
        guard truckRunning == nil else { return nil }
        truckRunning = action
        truckResult = nil
        defer { truckRunning = nil }
        if demo {
            #if DEBUG
            // -demo truck-running keeps the button waiting on the truck for the screenshot.
            try? await Task.sleep(for: .seconds(DemoLaunch.name == "truck-running" ? 3600 : 1.5))
            #endif
            truckResult = (true, Self.demoSay[action] ?? "Done.")
            return nil
        }
        do {
            let reply = try await SundayClient().truck(action)
            truckResult = (reply.ok, reply.say)
            return reply.status
        } catch {
            truckResult = (false, Self.message(error))
            return nil
        }
    }

    static func message(_ error: Error) -> String {
        if let e = error as? LocalizedError, let d = e.errorDescription { return d }
        if (error as? URLError)?.code == .timedOut { return "The Core didn't answer in time." }
        if error is URLError { return "Can't reach the Core." }
        return error.localizedDescription
    }

    private static let demoSay: [TruckAction: String] = [
        .start: "The truck is running. It shuts off in 15 minutes unless you drive it.",
        .stop: "The truck is off.",
        .lock: "The truck is locked.",
        .unlock: "The truck is unlocked.",
        .horn: "Horn and lights sent.",
        .status: "The truck is locked and off, with about 290 miles of range.",
    ]
}

#if DEBUG
extension RoutineStatus {
    static var sample: RoutineStatus {
        let cal = Calendar.current
        func at(_ days: Int, _ h: Int, _ m: Int) -> Date {
            cal.date(bySettingHour: h, minute: m, second: 0, of: cal.date(byAdding: .day, value: days, to: Date())!)!
        }
        func day(_ days: Int) -> Date { cal.startOfDay(for: cal.date(byAdding: .day, value: days, to: Date())!) }
        return RoutineStatus(
            slots: [
                .init(slot: "morning", title: "Weekday mornings", detail: "6:25 AM, Monday to Friday, when the truck is parked at home",
                      next: at(3, 6, 25)),
                .init(slot: "evening", title: "Evenings", detail: "4:55 PM every day, when the truck is parked at work",
                      next: at(1, 16, 55)),
            ],
            runs: [
                .init(id: "r6", slot: "evening", day: day(0), test: false, outcome: "skipped", title: "Truck not started",
                      body: "The truck is parked at home, not at work.", finished: at(0, 16, 55)),
                .init(id: "r5", slot: "morning", day: day(0), test: false, outcome: "done", title: "Truck's running and unlocked",
                      body: "It started at 6:26 AM, then unlocked.", finished: at(0, 6, 27)),
                .init(id: "r4", slot: "morning", day: day(0), test: true, outcome: "test-go", title: "Truck routine test",
                      body: "Sunday would start the truck and unlock it. Nothing was sent to the truck.", finished: at(0, 6, 10)),
                .init(id: "r3", slot: "evening", day: day(-1), test: false, outcome: "unlock-unconfirmed", title: "Truck's running",
                      body: "It started at 5:01 PM. I asked it to unlock, but it hasn't confirmed.", finished: at(-1, 17, 2)),
                .init(id: "r2", slot: "morning", day: day(-1), test: false, outcome: "failed", title: "Truck didn't start",
                      body: "The Ram service didn't answer. I tried for about two minutes.", finished: at(-1, 6, 38)),
                .init(id: "r1", slot: "morning", day: day(-2), test: false, outcome: "done", title: "Truck's running and unlocked",
                      body: "It started at 6:25 AM, then unlocked.", finished: at(-2, 6, 26)),
            ],
            holidays: [
                .init(date: Loose.day("2026-11-26"), dateText: "2026-11-26", name: "Thanksgiving"),
                .init(date: Loose.day("2026-11-27"), dateText: "2026-11-27", name: "Day after Thanksgiving"),
                .init(date: Loose.day("2026-12-25"), dateText: "2026-12-25", name: "Christmas Day"),
            ])
    }
}
#endif
