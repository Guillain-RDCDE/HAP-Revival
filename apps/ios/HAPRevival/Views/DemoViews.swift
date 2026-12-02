import HAPKit
import SwiftUI

/// The connect screen's way in: the built-in demo player, for anyone without a HAP at hand.
struct DemoEntry: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("demo.title").font(.system(size: 17, weight: .bold))
            Button {
                Haptics.success()
                model.startDemo()
            } label: {
                Label("demo.try", systemImage: "play.rectangle.on.rectangle")
                    .font(.system(size: 16, weight: .semibold))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
                    .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(Theme.ember.opacity(0.6), lineWidth: 1))
            }
            .buttonStyle(PressScaleStyle())
            .accessibilityIdentifier("demo.try")
            Text("demo.hint")
                .font(.system(size: 12))
                .foregroundStyle(Theme.tertiaryText)
        }
    }
}

/// A thin bar over every tab while the demo runs: it says so, and leads out.
struct DemoBar: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "sparkles").font(.system(size: 12, weight: .bold))
            Text("demo.bar")
                .font(.system(size: 12, weight: .semibold))
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            Spacer(minLength: 4)
            Button("demo.quit") { model.forgetPlayer() }
                .font(.system(size: 12, weight: .bold))
                .accessibilityIdentifier("demo.quit")
        }
        .foregroundStyle(Theme.onAccent)
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .background(Theme.accentGradient)
    }
}

/// Puts the demo bar above a tab's content (each tab: the tab view itself does
/// not pass a top inset down to its pages).
struct DemoBarInset: ViewModifier {
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        content.safeAreaInset(edge: .top, spacing: 0) {
            if model.isDemo && !LaunchOptions.hideDemoBar { DemoBar() }
        }
    }
}
