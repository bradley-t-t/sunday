import Foundation

/// What the Truck and Routines screens read from the Pi: the truck routine's status, every
/// routine, and the truck button that's running. In demo mode it holds sample data and sends nothing.
@MainActor
final class PiContext: ObservableObject {
    @Published var routine: RoutineStatus?
    @Published var routineError: String?
    @Published var routines: RoutineList?
    @Published var routinesError: String?

    /// The truck button that's waiting on the truck, and what the last one said.
    @Published var truckRunning: TruckAction?
    @Published var truckResult: (ok: Bool, say: String)?

    var demo = false

    func loadRoutine() async {
        await load(\.routine, error: \.routineError) { try await SundayClient().routineStatus() }
    }

    func loadRoutines() async {
        await load(\.routines, error: \.routinesError) { try await SundayClient().routines() }
    }

    private func load<Value>(_ value: ReferenceWritableKeyPath<PiContext, Value?>,
                             error failure: ReferenceWritableKeyPath<PiContext, String?>,
                             from fetch: @MainActor () async throws -> Value) async {
        guard !demo else { return }
        do {
            self[keyPath: value] = try await fetch()
            self[keyPath: failure] = nil
        } catch {
            self[keyPath: failure] = SundayClient.message(error)
        }
    }

    /// Runs a truck button. Returns the status the Pi read after it, when it sent one.
    func truck(_ action: TruckAction) async -> StatusSnapshot? {
        guard truckRunning == nil else { return nil }
        truckRunning = action
        truckResult = nil
        defer { truckRunning = nil }
        #if DEBUG
        if demo {
            // -demo truck-running keeps the button waiting on the truck for the screenshot.
            try? await Task.sleep(for: .seconds(DemoLaunch.name == "truck-running" ? 3600 : 1.5))
            truckResult = (true, action.demoReply)
            return nil
        }
        #endif
        do {
            let reply = try await SundayClient().truck(action)
            truckResult = (reply.ok, reply.say)
            return reply.status
        } catch {
            truckResult = (false, SundayClient.message(error))
            return nil
        }
    }
}
