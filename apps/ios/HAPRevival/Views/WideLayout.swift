import SwiftUI

/// The unfolded iPhone Duo (and any window as wide): the tabs on the left,
/// Now Playing always open on the right, like Spotify on a large screen.
/// Folded, or on any other iPhone, nothing changes.
enum WideLayout {
    /// From this width (points) the screen holds both panes. The Duo's outer
    /// screen (466 pt) and every other iPhone stay below it; the unfolded Duo
    /// (951 pt across, 669 pt held upright) is above.
    static let minWidth: CGFloat = 640

    static func isWide(_ size: CGSize) -> Bool { size.width >= minWidth }

    /// The Now Playing pane: about two fifths of the screen, so the left pane
    /// keeps an iPhone's width (369 pt upright, 571 pt across on the Duo).
    static func panelWidth(for width: CGFloat) -> CGFloat {
        min(420, max(300, (width * 0.4).rounded()))
    }
}

private struct WideLayoutKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    /// True when Now Playing is shown as the right-hand pane.
    var isWideLayout: Bool {
        get { self[WideLayoutKey.self] }
        set { self[WideLayoutKey.self] = newValue }
    }
}
