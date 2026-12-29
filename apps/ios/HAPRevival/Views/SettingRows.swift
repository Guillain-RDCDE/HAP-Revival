import HAPKit
import SwiftUI

/// One setting on one line: icon, short label, its control, and an ⓘ that
/// unfolds the explanation just below (folded by default).
struct SettingRow<Control: View>: View {
    let icon: String
    let title: String
    var info: String?
    @ViewBuilder var control: Control
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 12) {
                Image(systemName: icon)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Theme.ember)
                    .frame(width: 26)
                Text(title)
                    .lineLimit(2)
                    .minimumScaleFactor(0.85)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 6)
                control
                if let info, !info.isEmpty {
                    Button {
                        withAnimation(.snappy) { open.toggle() }
                    } label: {
                        Image(systemName: open ? "info.circle.fill" : "info.circle")
                            .font(.system(size: 17))
                            .foregroundStyle(open ? Theme.ember : Theme.tertiaryText)
                            .frame(width: 30, height: 30)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(Text("common.info"))
                }
            }
            if open, let info {
                Text(info)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 38)
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
        }
    }
}

/// A section title with an optional ⓘ for the section's explanation.
struct SettingHeader: View {
    let title: String
    let icon: String
    var info: String?
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Image(systemName: icon)
                Text(title)
                Spacer()
                if let info, !info.isEmpty {
                    Button {
                        withAnimation(.snappy) { open.toggle() }
                    } label: {
                        Image(systemName: open ? "info.circle.fill" : "info.circle")
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(Text("common.info"))
                }
            }
            if open, let info {
                Text(info)
                    .textCase(nil)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// Settings › Storage: covers kept forever by default, or within a limit.
struct StorageSection: View {
    @Environment(CatalogStore.self) private var catalog
    @AppStorage(ArtworkStore.capKey) private var capMB = 0
    @State private var usedBytes = 0

    static let caps = [0, 500, 1024, 2048, 5120, 10240]

    var body: some View {
        Section {
            SettingRow(icon: "externaldrive", title: String(localized: "storage.cap"), info: String(localized: "storage.cap.note")) {
                Picker("", selection: $capMB) {
                    ForEach(Self.caps, id: \.self) { mb in
                        Text(mb == 0 ? String(localized: "storage.unlimited")
                             : ByteCountFormatter.string(fromByteCount: Int64(mb) << 20, countStyle: .file)).tag(mb)
                    }
                }
                .labelsHidden()
                .pickerStyle(.menu)
                .fixedSize()
                .onChange(of: capMB) { ArtworkStore.shared.setCap(megabytes: capMB) }
            }
            SettingRow(icon: "internaldrive", title: String(localized: "storage.used")) {
                Text(ByteCountFormatter.string(fromByteCount: Int64(usedBytes), countStyle: .file))
                    .monospacedDigit().foregroundStyle(Theme.secondaryText)
            }
            if catalog.coversTotal > 0 {
                SettingRow(icon: "photo.stack", title: String(localized: "catalog.covers")) {
                    Text(String(localized: "catalog.coversReady \(catalog.coversReady) \(catalog.coversTotal)"))
                        .monospacedDigit().foregroundStyle(Theme.secondaryText)
                }
                if catalog.isDownloadingAll {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 12) {
                            ProgressView(value: Double(catalog.coversReady), total: Double(max(1, catalog.coversTotal)))
                                .tint(Theme.ember)
                            Button(role: .cancel) { catalog.stopDownloadingAll() } label: {
                                Label("storage.stop", systemImage: "stop.circle.fill")
                            }
                            .buttonStyle(.bordered)
                        }
                        if let pause = catalog.coverPause {
                            Label(pause == .standby ? "storage.paused.standby" : "storage.paused.unreachable",
                                  systemImage: pause == .standby ? "moon.zzz" : "wifi.slash")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(Theme.amber)
                        } else {
                            Text("storage.leaveHint")
                                .font(.system(size: 12))
                                .foregroundStyle(Theme.secondaryText)
                        }
                    }
                } else if catalog.coversReady < catalog.coversTotal {
                    SettingRow(icon: "arrow.down.circle", title: String(localized: "storage.downloadAll"),
                               info: String(localized: "storage.downloadAll.note")) {
                        Button { catalog.downloadAllCovers() } label: {
                            Image(systemName: "play.circle.fill").font(.system(size: 22))
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(Theme.ember)
                        .accessibilityLabel(Text("storage.downloadAll"))
                    }
                }
            }
        } header: {
            SettingHeader(title: String(localized: "storage.title"), icon: "internaldrive")
        }
        .task {
            while !Task.isCancelled {
                usedBytes = await ArtworkStore.shared.cache.diskBytes
                try? await Task.sleep(for: .seconds(2))
            }
        }
    }
}
