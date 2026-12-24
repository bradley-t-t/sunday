import UIKit
import UserNotifications

final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        FollowUpFeed.registerRefresh()
        return true
    }

    func applicationDidEnterBackground(_ application: UIApplication) {
        FollowUpFeed.scheduleRefresh()
    }

    /// Shown with the app in front too: the screen has no words, so this is the only place to read it.
    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .list, .sound]
    }

    /// A tapped follow-up is said in full: its notification has two sentences at most.
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        guard let n = FollowUpFeed.number(response.notification.request.identifier) else { return }
        await MainActor.run { IntentBridge.shared.pending = .followUp(n, tapped: Date()) }
    }
}
