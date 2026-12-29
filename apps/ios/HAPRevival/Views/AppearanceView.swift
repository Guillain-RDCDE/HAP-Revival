import SwiftUI

/// Settings › Appearance: the ready-made themes, previewed live, applied at once.
struct AppearanceView: View {
    @Environment(ThemeStore.self) private var themes

    private let columns = [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)]

    var body: some View {
        @Bindable var themes = themes
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Toggle(isOn: $themes.followSystem) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("appearance.followSystem").font(.system(size: 15, weight: .semibold))
                        Text("appearance.followSystem.note").font(.system(size: 12)).foregroundStyle(Theme.secondaryText)
                    }
                }
                .tint(Theme.ember)
                .padding(14)
                .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))

                LazyVGrid(columns: columns, spacing: 12) {
                    ForEach(ThemeID.allCases) { id in
                        Button {
                            Haptics.select()
                            withAnimation(.easeInOut(duration: 0.3)) { themes.theme = id }
                        } label: {
                            ThemePreviewCard(id: id, palette: id.palette(albumColor: themes.albumColor), selected: themes.theme == id)
                        }
                        .buttonStyle(PressScaleStyle())
                        .accessibilityLabel(Text(id.title))
                        .accessibilityAddTraits(themes.theme == id ? .isSelected : [])
                    }
                }
                Text("appearance.album.note")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.secondaryText)
            }
            .padding(16)
        }
        .background(Theme.background)
        .navigationTitle(Text("appearance.title"))
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// A small card drawn with the theme itself: background, a surface, a cover,
/// two lines of text and the accent's play button.
struct ThemePreviewCard: View {
    let id: ThemeID
    let palette: Palette
    var selected = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                RoundedRectangle(cornerRadius: 4)
                    .fill(LinearGradient(colors: [palette.accent.color, palette.accent2.color.opacity(0.6)], startPoint: .topLeading, endPoint: .bottomTrailing))
                    .frame(width: 34, height: 34)
                VStack(alignment: .leading, spacing: 3) {
                    Text(verbatim: "Copper Skies").font(.system(size: 11, weight: .bold)).foregroundStyle(palette.text.color)
                    Text(verbatim: "Ines Morow").font(.system(size: 10)).foregroundStyle(palette.secondaryText.color)
                }
                Spacer(minLength: 0)
                Image(systemName: "play.fill")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(palette.onAccent.color)
                    .frame(width: 22, height: 22)
                    .background(palette.accent.color, in: Circle())
            }
            .padding(8)
            .background(palette.surface.color, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            HStack(spacing: 4) {
                Capsule().fill(palette.accent.color).frame(width: 28, height: 4)
                Capsule().fill(palette.elevated.color).frame(height: 4)
            }
            Text(id.title)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(palette.text.color)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .padding(10)
        .background(palette.background.color, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(selected ? Theme.ember : Theme.text.opacity(0.12), lineWidth: selected ? 2.5 : 1)
        )
        .overlay(alignment: .topTrailing) {
            if selected {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 18))
                    .foregroundStyle(Theme.onAccent, Theme.ember)
                    .padding(6)
            }
        }
    }
}

/// The app follows the system language; this overrides it for HAP Revival only.
struct LanguagePicker: View {
    static let languages = ["en", "fr", "de", "es", "it", "ja", "zh-Hans", "ru"]
    @State private var choice: String = LanguagePicker.current
    @State private var changed = false

    static var current: String {
        (UserDefaults.standard.array(forKey: "AppleLanguages") as? [String])
            .flatMap { list in UserDefaults.standard.bool(forKey: "language.override") ? list.first : nil }
            .map { selection(for: $0) } ?? "system"
    }

    static func selection(for identifier: String) -> String {
        let tag = identifier.replacingOccurrences(of: "_", with: "-")
        return languages.first { tag == $0 || tag.hasPrefix($0 + "-") } ?? "system"
    }

    var body: some View {
        Picker(selection: $choice) {
            Text("language.system").tag("system")
            ForEach(Self.languages, id: \.self) { code in
                Text(verbatim: Locale(identifier: code).localizedString(forIdentifier: code)?.capitalized ?? code).tag(code)
            }
        } label: {
            Label("language.title", systemImage: "globe")
        }
        .fixedSize() // the choice on one line
        .onChange(of: choice) {
            if choice == "system" {
                UserDefaults.standard.removeObject(forKey: "AppleLanguages")
                UserDefaults.standard.set(false, forKey: "language.override")
            } else {
                UserDefaults.standard.set([choice], forKey: "AppleLanguages")
                UserDefaults.standard.set(true, forKey: "language.override")
            }
            changed = true
        }
        if changed {
            Text("language.restart")
                .font(.system(size: 12))
                .foregroundStyle(Theme.secondaryText)
        }
    }
}


/// Settings › Display › App icon: the same record on other colours, for those who care.
struct AppIconPicker: View {
    /// (asset name, nil for the default icon)
    static let icons: [(preview: String, name: String?, title: LocalizedStringKey)] = [
        ("IconPreview-Ember", nil, "appicon.ember"),
        ("IconPreview-Cream", "AppIcon-Cream", "appicon.cream"),
        ("IconPreview-Petrol", "AppIcon-Petrol", "appicon.petrol"),
        ("IconPreview-Walnut", "AppIcon-Walnut", "appicon.walnut"),
        ("IconPreview-Forest", "AppIcon-Forest", "appicon.forest"),
        ("IconPreview-Midnight", "AppIcon-Midnight", "appicon.midnight"),
        ("IconPreview-Burgundy", "AppIcon-Burgundy", "appicon.burgundy"),
        ("IconPreview-Graphite", "AppIcon-Graphite", "appicon.graphite"),
        ("IconPreview-Champagne", "AppIcon-Champagne", "appicon.champagne"),
        ("IconPreview-Vintage", "AppIcon-Vintage", "appicon.vintage"),
        ("IconPreview-Night", "AppIcon-Night", "appicon.night"),
    ]
    @State private var current: String? = UIApplication.shared.alternateIconName

    var body: some View {
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 92), spacing: 16)], spacing: 20) {
                ForEach(Self.icons, id: \.preview) { icon in
                    Button {
                        guard UIApplication.shared.supportsAlternateIcons, current != icon.name else { return }
                        Haptics.select()
                        let name = icon.name
                        Task {
                            do {
                                try await UIApplication.shared.setAlternateIconName(name)
                                current = name
                            } catch {}
                        }
                    } label: {
                        VStack(spacing: 8) {
                            Image(icon.preview)
                                .resizable()
                                .frame(width: 76, height: 76)
                                .clipShape(RoundedRectangle(cornerRadius: 17, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 17, style: .continuous)
                                        .strokeBorder(current == icon.name ? Theme.ember : .clear, lineWidth: 3)
                                        .padding(-5)
                                )
                                .shadow(color: .black.opacity(0.25), radius: 6, y: 3)
                            Text(icon.title)
                                .font(.system(size: 12, weight: current == icon.name ? .bold : .medium))
                                .foregroundStyle(current == icon.name ? Theme.ember : Theme.text)
                        }
                    }
                    .buttonStyle(PressScaleStyle())
                    .accessibilityAddTraits(current == icon.name ? .isSelected : [])
                }
            }
            .padding(20)
        }
        .background(Theme.background)
        .navigationTitle(Text("appicon.title"))
        .navigationBarTitleDisplayMode(.inline)
    }
}
