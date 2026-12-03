import HAPKit
import SwiftUI

/// First launch, or after "Change player": find the HAP on the network.
struct ConnectView: View {
    @Environment(AppModel.self) private var model
    @State private var found: [DiscoveredPlayer] = []
    @State private var searching = false
    @State private var manualHost = ""
    @State private var checking = false
    @State private var manualError: String?
    @FocusState private var manualFocused: Bool

    var body: some View {
        ScrollView {
            VStack(spacing: 28) {
                hero
                    .padding(.top, 40)

                VStack(alignment: .leading, spacing: 12) {
                    HStack {
                        Text("connect.found").font(.system(size: 17, weight: .bold))
                        Spacer()
                        if searching {
                            ProgressView().tint(Theme.ember)
                        } else {
                            Button("connect.searchAgain") { Task { await discover() } }
                                .font(.system(size: 13, weight: .semibold))
                        }
                    }
                    if found.isEmpty {
                        Text(searching ? "connect.searching" : "connect.none")
                            .font(.system(size: 13))
                            .foregroundStyle(Theme.secondaryText)
                            .padding(.vertical, 6)
                    }
                    ForEach(found) { player in
                        Button {
                            Haptics.success()
                            model.connect(to: player.host)
                        } label: {
                            HStack(spacing: 12) {
                                Image(systemName: "hifispeaker.2.fill")
                                    .font(.system(size: 20))
                                    .foregroundStyle(Theme.onAccent)
                                    .frame(width: 44, height: 44)
                                    .background(Theme.accentGradient, in: RoundedRectangle(cornerRadius: 10))
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(player.model).font(.system(size: 16, weight: .semibold))
                                    Text(player.host).font(.system(size: 12).monospaced()).foregroundStyle(Theme.secondaryText)
                                }
                                Spacer()
                                Image(systemName: "chevron.right").foregroundStyle(Theme.tertiaryText)
                            }
                            .padding(12)
                            .background(Theme.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                        }
                        .buttonStyle(PressScaleStyle())
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                    }
                }

                VStack(alignment: .leading, spacing: 10) {
                    Text("connect.manual").font(.system(size: 17, weight: .bold))
                    HStack {
                        TextField("connect.manual.placeholder", text: $manualHost)
                            .keyboardType(.numbersAndPunctuation)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($manualFocused)
                            .submitLabel(.go)
                            .onSubmit { Task { await tryManual() } }
                            .padding(12)
                            .background(Theme.surface, in: RoundedRectangle(cornerRadius: 10))
                        Button {
                            Task { await tryManual() }
                        } label: {
                            Group {
                                if checking { ProgressView().tint(Theme.onAccent) } else { Image(systemName: "arrow.right") }
                            }
                            .font(.system(size: 17, weight: .bold))
                            .foregroundStyle(Theme.onAccent)
                            .frame(width: 46, height: 46)
                            .background(Theme.accentGradient, in: RoundedRectangle(cornerRadius: 10))
                        }
                        .disabled(manualHost.isEmpty || checking)
                    }
                    if let manualError {
                        Text(manualError).font(.system(size: 12)).foregroundStyle(.red)
                    }
                    Text("connect.manual.hint")
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.tertiaryText)
                }

                DemoEntry()
            }
            .padding(.horizontal, 20)
            .padding(.bottom, 30)
        }
        .scrollDismissesKeyboard(.interactively)
        .background {
            ZStack {
                Theme.background
                RadialGradient(colors: [Theme.ember.opacity(0.35), .clear], center: .top, startRadius: 0, endRadius: 420)
            }
            .ignoresSafeArea()
        }
        .animation(.spring(duration: 0.4), value: found)
        .task { await discover() }
    }

    private var hero: some View {
        VStack(spacing: 16) {
            PulsingRecord(active: searching)
                .frame(width: 150, height: 150)
            Text("HAP Revival")
                .font(.system(size: 34, weight: .heavy))
            Text("connect.tagline")
                .font(.system(size: 15))
                .foregroundStyle(Theme.secondaryText)
                .multilineTextAlignment(.center)
            // iOS asks for Local Network access as soon as the search starts:
            // say beforehand why, in one sentence.
            Label("connect.localNetwork", systemImage: "wifi")
                .font(.system(size: 13))
                .foregroundStyle(Theme.tertiaryText)
                .multilineTextAlignment(.center)
        }
    }

    private func discover() async {
        searching = true
        _ = await PlayerDiscovery.discover { player in
            await MainActor.run {
                if !found.contains(player) { found.append(player) }
            }
        }
        searching = false
    }

    private func tryManual() async {
        let host = manualHost.trimmingCharacters(in: .whitespaces)
        guard !host.isEmpty else { return }
        manualFocused = false
        checking = true
        manualError = nil
        if await PlayerDiscovery.identify(host: host, via: .manual, timeout: 8) != nil {
            Haptics.success()
            model.connect(to: host)
        } else {
            Haptics.error()
            manualError = String(localized: "connect.manual.failed \(host)")
        }
        checking = false
    }
}

/// The brand mark: a record with a glowing ember label, rippling while it searches.
struct PulsingRecord: View {
    var active: Bool
    @State private var spin = false
    @State private var pulse = false

    var body: some View {
        ZStack {
            ForEach(0..<3, id: \.self) { i in
                Circle()
                    .stroke(Theme.ember.opacity(active ? 0.35 : 0), lineWidth: 1.5)
                    .scaleEffect(pulse ? 1.6 + Double(i) * 0.25 : 0.9)
                    .opacity(pulse ? 0 : 1)
                    .animation(active ? .easeOut(duration: 2.2).repeatForever(autoreverses: false).delay(Double(i) * 0.5) : .default, value: pulse)
            }
            RecordMark()
                .rotationEffect(.degrees(spin ? 360 : 0))
                .animation(active ? .linear(duration: 6).repeatForever(autoreverses: false) : .default, value: spin)
        }
        .onAppear { spin = true; pulse = true }
    }
}

struct RecordMark: View {
    var body: some View {
        ZStack {
            Circle().fill(Color(white: 0.07))
            ForEach(0..<7, id: \.self) { i in
                Circle().stroke(Theme.text.opacity(0.06), lineWidth: 1).padding(CGFloat(10 + i * 7))
            }
            Circle()
                .fill(AngularGradient(colors: [.clear, .white.opacity(0.10), .clear, .white.opacity(0.06), .clear], center: .center))
            Circle().fill(Theme.accentGradient).padding(48)
                .shadow(color: Theme.ember.opacity(0.7), radius: 14)
            Circle().fill(Color(white: 0.07)).frame(width: 8, height: 8)
        }
        .shadow(color: .black.opacity(0.6), radius: 20, y: 10)
    }
}
