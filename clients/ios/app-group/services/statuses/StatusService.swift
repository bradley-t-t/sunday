import Foundation

/// The Pi's read-only status door.
enum StatusFetch {
    @discardableResult
    static func fetch(timeout: TimeInterval = 10) async -> StatusSnapshot {
        guard let request = SharedStore.request("/car/status", timeout: timeout) else { return offline() }
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return offline() }
            SharedStore.change { $0 = StatusSnapshot.parse(data, keeping: $0) }
            return SharedStore.snapshot ?? StatusSnapshot()
        } catch {
            Log.failed("reading the status", error)
            return offline()
        }
    }

    private static func offline() -> StatusSnapshot {
        SharedStore.change { $0.piOnline = false }
        return SharedStore.snapshot ?? StatusSnapshot()
    }
}
