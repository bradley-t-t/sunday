import AppIntents
import CoreLocation
import UserNotifications

/// Which run of the truck routine: weekday mornings at home, or evenings at work.
enum RoutineSlot: String, AppEnum {
    case morning, evening

    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Truck routine"
    static let caseDisplayRepresentations: [RoutineSlot: DisplayRepresentation] = [
        .morning: "Morning, at home",
        .evening: "Evening, at work",
    ]
}

/// Runs a truck routine by hand: sends the phone's location to the Pi, which decides everything
/// (phone/CarRoutine.py), and shows the result as a notification without opening the app.
struct RunTruckRoutineIntent: AppIntent {
    static let title: LocalizedStringResource = "Run Truck Routine"
    static let description = IntentDescription(
        "Asks Sunday to start the truck, then unlock it, if it should, and shows what happened as a notification.")
    static let openAppWhenRun = false

    @Parameter(title: "Routine", default: .morning)
    var slot: RoutineSlot

    @Parameter(title: "Location")
    var location: CLPlacemark?

    @Parameter(title: "Test only", description: "Decide and notify, but send nothing to the truck.", default: false)
    var test: Bool

    func perform() async throws -> some IntentResult {
        await TruckRoutine.run(slot: slot, location: location?.location, test: test)
        return .result()
    }
}

enum TruckRoutine {
    static let thread = "sunday-truck"

    /// Waits on a run that starts the truck so the notification shows the result. If iOS stops
    /// this first, the Pi sends the result as a follow-up.
    static func run(slot: RoutineSlot, location: CLLocation?, test: Bool) async {
        await FollowUpFeed.askForNotifications()
        var place = location
        if place == nil { place = await OneLocation.get(timeout: 12) }
        let day = Date().formatted(.iso8601.year().month().day())
        let id = "truck-\(slot.rawValue)-\(day)" + (test ? "-test-\(Int(Date().timeIntervalSince1970))" : "")
        let client = SundayClient()
        do {
            var got = try await client.routine(slot: slot.rawValue, at: place?.coordinate, test: test, wait: 20)
            if got.repeat {
                // One still going, started by the Pi's clock or an earlier tap: it tells how it went itself.
                if !got.done, !got.title.isEmpty { await notify(id, got.title, got.body, quiet: false) }
                return
            }
            if !got.title.isEmpty { await notify(id, got.title, got.body, quiet: !got.done) }
            let deadline = Date().addingTimeInterval(240)
            while !got.done, Date() < deadline {
                got = try await client.routineResult(got.id, wait: 20)
                if got.done, !got.title.isEmpty { await notify(id, got.title, got.body, quiet: false) }
            }
        } catch {
            Log.failed("the truck routine", error)
            await notify(id, "Truck routine didn't run", "Sunday couldn't reach its Core. \(error.localizedDescription)",
                         quiet: false)
        }
    }

    /// One notification per run: the "starting" one is replaced by how it ended.
    static func notify(_ id: String, _ title: String, _ body: String, quiet: Bool) async {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.threadIdentifier = thread
        content.sound = quiet ? nil : .default
        content.interruptionLevel = quiet ? .passive : .active
        do { try await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: content, trigger: nil)) } catch {
            Log.failed("showing the truck routine's notification", error)
        }
    }
}

/// Where the phone is right now, when the automation didn't hand one over.
enum OneLocation {
    static func get(timeout: Double) async -> CLLocation? {
        let session = CLServiceSession(authorization: .whenInUse)
        defer { session.invalidate() }
        return await withTaskGroup(of: CLLocation?.self) { group in
            group.addTask {
                do {
                    for try await update in CLLocationUpdate.liveUpdates() {
                        if let loc = update.location, loc.horizontalAccuracy >= 0, loc.horizontalAccuracy <= 200 { return loc }
                        if update.authorizationDenied || update.authorizationDeniedGlobally || update.authorizationRestricted {
                            return nil
                        }
                    }
                } catch {
                    Log.failed("reading the phone's location", error)
                }
                return nil
            }
            group.addTask {
                try? await Task.sleep(for: .seconds(timeout))
                return nil
            }
            let first = await group.next() ?? nil
            group.cancelAll()
            return first
        }
    }
}
