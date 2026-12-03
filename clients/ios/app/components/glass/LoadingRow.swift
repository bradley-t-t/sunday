import SwiftUI

/// A row that waits on the Pi: a spinner and "Loading".
struct LoadingRow: View {
    var body: some View {
        HStack(spacing: 10) {
            ProgressView()
            Text("Loading").foregroundStyle(.secondary)
        }
    }
}
