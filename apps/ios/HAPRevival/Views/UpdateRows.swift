import SwiftUI

/// Settings › Updates: the version installed, whether a newer one is on the
/// App Store, and the way to it. The app cannot update itself: "Install" opens
/// its App Store page.
struct UpdateSection: View {
    @State private var checker = UpdateChecker.shared

    var body: some View {
        Section {
            SettingRow(icon: "app.badge.checkmark", title: String(localized: "update.installed")) {
                Text(checker.build.isEmpty ? checker.installed : "\(checker.installed) (\(checker.build))")
                    .monospacedDigit().foregroundStyle(Theme.secondaryText).lineLimit(1).minimumScaleFactor(0.7)
            }
            switch checker.status {
            case .testFlight:
                SettingRow(icon: "airplane", title: String(localized: "update.testflight"), info: String(localized: "update.testflight.note")) {
                    Button("update.openTestFlight") { checker.openTestFlight() }
                        .buttonStyle(.bordered).tint(Theme.ember)
                }
            case .available(let version):
                UpdateAvailableRow(version: version)
            default:
                Button {
                    Task { await checker.check() }
                } label: {
                    SettingRow(icon: "arrow.triangle.2.circlepath", title: String(localized: "update.check")) {
                        if checker.status == .checking { ProgressView() } else { statusText }
                    }
                }
                .disabled(checker.status == .checking)
                .accessibilityIdentifier("update.check")
            }
        } header: {
            SettingHeader(title: String(localized: "update.section"), icon: "arrow.down.app", info: String(localized: "update.note"))
        }
    }

    @ViewBuilder private var statusText: some View {
        switch checker.status {
        case .upToDate: Text("update.upToDate").foregroundStyle(Theme.secondaryText)
        case .notPublished: Text("update.notPublished").foregroundStyle(Theme.secondaryText)
        case .failed: Text("update.failed").foregroundStyle(Theme.secondaryText)
        default: EmptyView()
        }
    }
}

/// "Update available — Install": shown in the Updates section, and at the top of Settings.
struct UpdateAvailableRow: View {
    let version: String

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: "arrow.down.circle.fill")
                .font(.system(size: 26))
                .foregroundStyle(Theme.ember)
            VStack(alignment: .leading, spacing: 2) {
                Text("update.available").font(.system(size: 15, weight: .semibold))
                Text("update.version \(version)").font(.system(size: 12)).foregroundStyle(Theme.secondaryText)
            }
            Spacer(minLength: 6)
            Button("update.install") { UpdateChecker.shared.openStore() }
                .buttonStyle(.borderedProminent)
                .tint(Theme.ember)
                .foregroundStyle(Theme.onAccent)
                .accessibilityIdentifier("update.install")
        }
        .padding(.vertical, 2)
    }
}
