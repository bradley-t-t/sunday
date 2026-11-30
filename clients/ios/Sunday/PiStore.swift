import Foundation

/// What the Truck, Activity and Routines screens read from the Pi: the truck routine's status,
/// the background jobs, every routine, and the truck button that's running. In demo mode it holds sample data and sends nothing.
@MainActor
final class PiStore: ObservableObject {
    @Published var routine: RoutineStatus?
    @Published var routineError: String?
    @Published var jobs: JobList?
    @Published var jobsError: String?
    @Published var loadingJobs = false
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

    func loadJobs() async {
        guard !demo else { return }
        loadingJobs = true
        defer { loadingJobs = false }
        do {
            jobs = try await SundayClient().jobs()
            jobsError = nil
        } catch {
            jobsError = Self.message(error)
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

    /// The end of one routine's log, newest last.
    func routineLog(_ id: String) async throws -> [String] {
        if demo {
            return ["# Speech audit, 8:20 PM", "", "Last hour: 15 heard, 0 said, 0 cut off.", "", "No repeats or stale answers.", "", "ROUTINE-STATUS: ok"]
        }
        return try await SundayClient().routineLog(id)
    }

    /// Stops a job and reads the list again. Nil when it went through, else why not.
    func stop(_ job: JobList.Job) async -> String? {
        if demo {
            if let i = jobs?.jobs.firstIndex(where: { $0.id == job.id }) {
                jobs?.jobs[i].status = "stopped"
                jobs?.jobs[i].ended = Date()
            }
            return nil
        }
        do {
            try await SundayClient().stopJob(job.id)
            await loadJobs()
            return nil
        } catch {
            await loadJobs()
            return Self.message(error)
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
                .init(slot: "morning", title: "Weekday mornings", detail: "6:35 AM, Monday to Friday, when your phone is at home",
                      next: at(3, 6, 35)),
                .init(slot: "evening", title: "Evenings", detail: "5:00 PM every day, when the truck is parked at work",
                      next: at(1, 17, 0)),
            ],
            runs: [
                .init(id: "r6", slot: "evening", day: day(0), test: false, outcome: "skipped", title: "Truck not started",
                      body: "The truck is parked at home, not at work.", finished: at(0, 17, 0)),
                .init(id: "r5", slot: "morning", day: day(0), test: false, outcome: "done", title: "Truck's running and unlocked",
                      body: "It started at 6:36 AM, then unlocked.", finished: at(0, 6, 37)),
                .init(id: "r4", slot: "morning", day: day(0), test: true, outcome: "test-go", title: "Truck routine test",
                      body: "Sunday would start the truck and unlock it. Nothing was sent to the truck.", finished: at(0, 6, 20)),
                .init(id: "r3", slot: "evening", day: day(-1), test: false, outcome: "unlock-unconfirmed", title: "Truck's running",
                      body: "It started at 5:01 PM. I asked it to unlock, but it hasn't confirmed.", finished: at(-1, 17, 2)),
                .init(id: "r2", slot: "morning", day: day(-1), test: false, outcome: "failed", title: "Truck didn't start",
                      body: "The Ram service didn't answer. I tried for about two minutes.", finished: at(-1, 6, 38)),
                .init(id: "r1", slot: "morning", day: day(-2), test: false, outcome: "done", title: "Truck's running and unlocked",
                      body: "It started at 6:35 AM, then unlocked.", finished: at(-2, 6, 36)),
            ],
            holidays: [
                .init(date: Loose.day("2026-11-26"), dateText: "2026-11-26", name: "Thanksgiving"),
                .init(date: Loose.day("2026-11-27"), dateText: "2026-11-27", name: "Day after Thanksgiving"),
                .init(date: Loose.day("2026-12-25"), dateText: "2026-12-25", name: "Christmas Day"),
            ])
    }
}

extension JobList {
    static var sample: JobList {
        let now = Date()
        return JobList(jobs: [
            .init(id: "j4", label: "Find the Garden Club server's ssh timeout", status: "running", whereRun: "mac",
                  asked: "Why does Garden Club keep timing out?", created: now.addingTimeInterval(-420),
                  started: now.addingTimeInterval(-401)),
            .init(id: "j5", label: "Compare truck insurance quotes", status: "queued", whereRun: "pi",
                  asked: "Compare the insurance quotes in my email", created: now.addingTimeInterval(-60)),
            .init(id: "j3", label: "Sync the pipeline calendar", status: "done", whereRun: "pi",
                  created: now.addingTimeInterval(-3000), started: now.addingTimeInterval(-2990), ended: now.addingTimeInterval(-2750),
                  result: "The pipeline calendar is caught up. The James Scott follow-up is on tomorrow at 10 AM."),
            .init(id: "j2", label: "Check the rh-mail credentials", status: "failed", whereRun: "mac",
                  created: now.addingTimeInterval(-5400), started: now.addingTimeInterval(-5390), ended: now.addingTimeInterval(-5100),
                  error: "The Microsoft sign-in needs you: the app password was revoked."),
            .init(id: "j1", label: "Draft the Hillside proposal", status: "stopped", whereRun: "mac",
                  created: now.addingTimeInterval(-7000), started: now.addingTimeInterval(-6990), ended: now.addingTimeInterval(-6600)),
        ], describe: "One operation underway on your laptop and one waiting.")
    }
}
#endif
