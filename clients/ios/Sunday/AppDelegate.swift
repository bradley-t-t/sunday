import UIKit
import UserNotifications

final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    /// A notification was tapped.
    @MainActor static var onOpen: (@MainActor () -> Void)?

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        FollowUpFeed.registerRefresh()
        return true
    }

    func applicationDidEnterBackground(_ application: UIApplication) {
        FollowUpFeed.scheduleRefresh()
    }

    /// With the app in front, a follow-up is in the thread he's looking at and shows nothing
    /// more. The truck routine's is shown with its sound: it is the only word of what the truck did.
    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        notification.request.content.threadIdentifier == TruckRoutine.thread ? [.banner, .list, .sound] : []
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        await MainActor.run { AppDelegate.onOpen?() }
    }
}
