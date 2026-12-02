import HAPKit
import SwiftUI

/// The "Player" tab: which player, its power, its sound, the catalogue, the app.
struct PlayerSettingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(PlayerStore.self) private var player
    @Environment(CatalogStore.self) private var catalog
    @State private var confirmStandby = false
    @State private var confirmForget = false
    @State private var showAppearance = LaunchOptions.screen == "appearance"

    var body: some View {
        @Bindable var model = model
        List {
            Section {
                playerCard
                    .listRowInsets(EdgeInsets())
                    .listRowBackground(Color.clear)
            }

            Section {
                SoundSettingsRows()
                    .disabled(player.isStandby)
            } header: {
                Text("sound.title")
            } footer: {
                Text("sound.footer")
            }

            Section("playback.title") {
                if let volume = player.volume, volume.isAdjustable {
                    VolumeRow(volume: volume)
                } else if player.volume != nil {
                    VStack(alignment: .leading, spacing: 8) {
                        Label("vol.amp", systemImage: "speaker.wave.2")
                        VolumeStepRow(light: false)
                        Text("vol.amp.note")
                            .font(.system(size: 12))
                            .foregroundStyle(Theme.secondaryText)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.vertical, 4)
                }
                SleepTimerRow()
            }

            Section {
                LabeledContent { Text(count(catalog.albums.count, catalog.albumsPhase)) } label: { Label("lib.albums", systemImage: "square.stack") }
                LabeledContent { Text(count(catalog.artists.count, catalog.artistsPhase)) } label: { Label("lib.artists", systemImage: "music.mic") }
                LabeledContent { Text(count(catalog.playlists.count, catalog.playlistsPhase)) } label: { Label("lib.playlists", systemImage: "music.note.list") }
                LabeledContent {
                    Text(catalog.source == .database ? "\(catalog.counts.tracks)"
                         : catalog.tracks.isEmpty ? String(localized: "catalog.notIndexed") : "\(catalog.tracks.count)")
                } label: { Label("search.tracks", systemImage: "music.note") }
                if catalog.coversTotal > 0 {
                    LabeledContent {
                        Text(String(localized: "catalog.coversReady \(catalog.coversReady) \(catalog.coversTotal)"))
                            .monospacedDigit()
                    } label: { Label("catalog.covers", systemImage: "photo.stack") }
                }
                LabeledContent {
                    Text(Format.ago(catalog.source == .database ? catalog.lastSyncedAt : catalog.snapshot?.albumsAt))
                } label: { Label("catalog.readAt", systemImage: "clock") }
                Button {
                    catalog.refreshAll()
                    model.showToast(catalog.source == .rest ? String(localized: "catalog.refreshing") : String(localized: "catalog.checking"))
                } label: { Label("catalog.refresh", systemImage: "arrow.clockwise") }
                .disabled(catalog.isReadingRoots)
            } header: {
                Text("catalog.title")
            } footer: {
                Text(catalog.source == .rest ? "catalog.footer" : "catalog.footer.database")
            }

            Section {
                NavigationLink {
                    AppearanceView()
                } label: {
                    LabeledContent {
                        Text(ThemeStore.shared.theme.title)
                    } label: { Label("appearance.title", systemImage: "paintpalette") }
                }
                ListDisplayPicker()
                NavigationLink {
                    AppIconPicker()
                } label: {
                    Label("appicon.title", systemImage: "app.badge")
                }
                LanguagePicker()
            } header: {
                Text("appearance.section")
            }

            Section {
                Toggle(isOn: $model.lockScreenEnabled) {
                    Label("lockscreen.title", systemImage: "lock.iphone")
                }
                .tint(Theme.ember)
            } header: {
                Text("app.title")
            } footer: {
                Text("lockscreen.footer")
            }

            Section("about.title") {
                LabeledContent("about.version", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "1.0")
                Link(destination: URL(string: "https://github.com/Guillain-RDCDE/HAP-Revival")!) {
                    Label("about.project", systemImage: "chevron.left.forwardslash.chevron.right")
                }
                Text("about.body")
                    .font(.footnote)
                    .foregroundStyle(Theme.secondaryText)
            }
        }
        .scrollContentBackground(.hidden)
        .background(Theme.background)
        .navigationTitle(Text("tab.player"))
        .navigationDestination(isPresented: $showAppearance) { AppearanceView() }
        .refreshable { await player.refreshSettings() }
        .task { await player.refreshSettings() }
        .confirmationDialog("power.standby.confirm", isPresented: $confirmStandby, titleVisibility: .visible) {
            Button("power.standby", role: .destructive) { player.standby() }
        }
        .confirmationDialog("conn.forget.confirm", isPresented: $confirmForget, titleVisibility: .visible) {
            Button("conn.change", role: .destructive) { model.forgetPlayer() }
        }
    }

    private func count(_ n: Int, _ phase: CatalogStore.Phase) -> String {
        switch phase {
        case .loading: return n > 0 ? "\(n)…" : String(localized: "catalog.readingShort")
        case .failed: return n > 0 ? "\(n)" : String(localized: "catalog.failedShort")
        default: return "\(n)"
        }
    }

    private var playerCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 14) {
                ZStack {
                    RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Theme.accentGradient)
                    Image(systemName: "hifispeaker.2.fill").font(.system(size: 26, weight: .semibold)).foregroundStyle(Theme.onAccent.opacity(0.85))
                }
                .frame(width: 60, height: 60)
                VStack(alignment: .leading, spacing: 3) {
                    Text(model.systemInfo?.model ?? "HAP")
                        .font(.system(size: 20, weight: .bold))
                    PlayerChip(showsName: false)
                    Text([model.host, model.systemInfo.map { String(localized: "player.firmware \($0.firmware)") }]
                        .compactMap { $0 }.joined(separator: " · "))
                        .font(.system(size: 12).monospaced())
                        .foregroundStyle(Theme.tertiaryText)
                }
                Spacer()
            }
            HStack(spacing: 10) {
                if player.power == "standby" {
                    Button { player.wake() } label: { Label("power.wake", systemImage: "power").frame(maxWidth: .infinity) }
                        .buttonStyle(.borderedProminent)
                        .tint(Theme.ember)
                        .foregroundStyle(Theme.onAccent)
                } else {
                    Button { confirmStandby = true } label: { Label("power.standby", systemImage: "power").frame(maxWidth: .infinity) }
                        .buttonStyle(.bordered)
                }
                Button { confirmForget = true } label: { Label("conn.switch", systemImage: "arrow.left.arrow.right").frame(maxWidth: .infinity) }
                    .buttonStyle(.bordered)
            }
            .controlSize(.large)
            .font(.system(size: 15, weight: .semibold))
            .lineLimit(1)
            .minimumScaleFactor(0.8)
            .tint(Theme.text)
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(LinearGradient(colors: [Theme.elevated, Theme.surface], startPoint: .top, endPoint: .bottom))
        )
        .padding(.vertical, 4)
    }
}

/// The player's sound settings, generically: whatever `getSoundSettings`
/// lists — five switches on a Z1ES, DSEE HX and tone controls on an S1.
struct SoundSettingsRows: View {
    @Environment(PlayerStore.self) private var player

    var body: some View {
        if player.soundSettings.isEmpty {
            HStack { ProgressView(); Text("sound.loading").foregroundStyle(Theme.secondaryText) }
        }
        ForEach(player.soundSettings) { setting in
            SoundSettingRow(setting: setting)
        }
    }
}

struct SoundSettingRow: View {
    let setting: SoundSetting
    @Environment(PlayerStore.self) private var player

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if setting.isToggle {
                Toggle(isOn: Binding(
                    get: { setting.isOn },
                    set: { player.setSound(setting.target, $0 ? setting.onValue : "off") }
                )) {
                    Text(SoundNames.title(setting.target))
                }
                .tint(Theme.ember)
            } else if let range = setting.range {
                Stepper(value: Binding(
                    get: { Int(setting.currentValue) ?? 0 },
                    set: { player.setSound(setting.target, String($0)) }
                ), in: range, step: setting.step) {
                    HStack {
                        Text(SoundNames.title(setting.target))
                        Spacer()
                        Text(signed(setting.currentValue)).monospacedDigit().foregroundStyle(Theme.secondaryText)
                    }
                }
            } else {
                Text(SoundNames.title(setting.target))
                Picker(SoundNames.title(setting.target), selection: Binding(
                    get: { setting.currentValue },
                    set: { player.setSound(setting.target, $0) }
                )) {
                    ForEach(setting.choices, id: \.self) { choice in
                        Text(SoundNames.value(choice)).tag(choice)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }
            if let note = SoundNames.note(setting.target) {
                Text(note)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 2)
    }

    private func signed(_ v: String) -> String {
        guard let n = Int(v) else { return v }
        return n > 0 ? "+\(n)" : "\(n)"
    }
}

enum SoundNames {
    static func title(_ target: String) -> String {
        switch target {
        case "dsee": return String(localized: "sound.dsee")
        case "dseeHX": return String(localized: "sound.dseeHX")
        case "dsdRemastering": return String(localized: "sound.dsd")
        case "gaplessPlayback": return String(localized: "sound.gapless")
        case "volumeNormalization": return String(localized: "sound.volnorm")
        case "oversampling": return String(localized: "sound.oversampling")
        case "toneControlBass": return String(localized: "sound.bass")
        case "toneControlTreble": return String(localized: "sound.treble")
        case "toneControlBypass": return String(localized: "sound.toneBypass")
        default: return target
        }
    }

    static func note(_ target: String) -> String? {
        switch target {
        case "dsee", "dseeHX": return String(localized: "sound.dsee.note")
        case "dsdRemastering": return String(localized: "sound.dsd.note")
        case "gaplessPlayback": return String(localized: "sound.gapless.note")
        case "volumeNormalization": return String(localized: "sound.volnorm.note")
        case "oversampling": return String(localized: "sound.oversampling.note")
        default: return nil
        }
    }

    static func value(_ v: String) -> String {
        switch v {
        case "precision": return String(localized: "sound.value.precision")
        case "normal": return String(localized: "sound.value.normal")
        case "auto": return String(localized: "sound.value.auto")
        case "on": return String(localized: "sound.value.on")
        case "off": return String(localized: "sound.value.off")
        default: return v
        }
    }
}

struct SleepTimerRow: View {
    @Environment(PlayerStore.self) private var player

    var body: some View {
        let timer = player.sleepTimer
        Picker(selection: Binding(
            get: { timer?.isOn == true ? (timer?.durationSec ?? 0) : 0 },
            set: { player.setSleepTimer($0 == 0 ? nil : $0) }
        )) {
            Text("sleep.off").tag(0)
            ForEach(timer?.choicesSec ?? [], id: \.self) { sec in
                Text("sleep.minutes \(sec / 60)").tag(sec)
            }
        } label: {
            Label("sleep.title", systemImage: "moon.zzz")
        }
    }
}

/// Sound settings as a sheet over Now Playing.
struct SoundSettingsView: View {
    var compact = false
    @Environment(PlayerStore.self) private var player
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        List {
            Section {
                SoundSettingsRows()
            } footer: {
                Text("sound.footer")
            }
            Section {
                SleepTimerRow()
            }
        }
        .scrollContentBackground(.hidden)
        .navigationTitle(Text("sound.title"))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) { Button("common.done") { dismiss() } }
        }
        .task { await player.refreshSettings() }
    }
}
