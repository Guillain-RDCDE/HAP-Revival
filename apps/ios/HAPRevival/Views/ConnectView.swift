import HAPKit
import SwiftUI

/// First launch, or after "Change player": find the HAP on the network.
///
/// One thing at a time, no jargon: the record spins while it looks; a player
/// found is one big button with its name; nothing found is one sentence and
/// "Search again". Typing an address and the demo are behind "Other options".
/// (iOS asks for local-network access by itself, with the app's own sentence.)
struct ConnectView: View {
    @Environment(AppModel.self) private var model
    @State private var found: [DiscoveredPlayer] = []
    @State private var searching = false
    @State private var manualHost = ""
    @State private var checking = false
    @State private var manualError: String?
    @State private var showMore = false
    @FocusState private var manualFocused: Bool

    var body: some View {
        VStack(spacing: 0) {
            Spacer(minLength: 40)
            PulsingRecord(active: searching)
                .frame(width: 170, height: 170)
            Text("HAP Revival")
                .font(.system(size: 34, weight: .heavy))
                .padding(.top, 22)
            status
                .frame(minHeight: 150, alignment: .top)
                .padding(.top, 26)
            Spacer()
            Button {
                showMore = true
            } label: {
                Text("connect.more")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(Theme.secondaryText)
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity)
            }
            .accessibilityIdentifier("connect.more")
        }
        .padding(.horizontal, 28)
        .padding(.bottom, 8)
        .background {
            ZStack {
                Theme.background
                RadialGradient(colors: [Theme.ember.opacity(0.35), .clear], center: .top, startRadius: 0, endRadius: 420)
            }
            .ignoresSafeArea()
        }
        .animation(.spring(duration: 0.4), value: found)
        .animation(.easeInOut(duration: 0.25), value: searching)
        .task { await discover() }
        .sheet(isPresented: $showMore) { more }
    }

    /// What the search says: looking, the players found, or nothing.
    @ViewBuilder private var status: some View {
        if !found.isEmpty {
            VStack(spacing: 12) {
                ForEach(found) { player in
                    Button {
                        Haptics.success()
                        model.connect(to: player.host)
                    } label: {
                        Label(player.model, systemImage: "hifispeaker.2.fill")
                            .font(.system(size: 19, weight: .bold))
                            .foregroundStyle(Theme.onAccent)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 18)
                            .background(Theme.accentGradient, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    }
                    .buttonStyle(PressScaleStyle())
                    .transition(.scale.combined(with: .opacity))
                }
            }
        } else if searching {
            Text("connect.searching")
                .font(.system(size: 17, weight: .medium))
                .foregroundStyle(Theme.secondaryText)
        } else {
            VStack(spacing: 14) {
                Text("connect.none")
                    .font(.system(size: 19, weight: .bold))
                Text("connect.noneHint")
                    .font(.system(size: 15))
                    .foregroundStyle(Theme.secondaryText)
                    .multilineTextAlignment(.center)
                Button {
                    Task { await discover() }
                } label: {
                    Text("connect.searchAgain")
                        .font(.system(size: 17, weight: .bold))
                        .foregroundStyle(Theme.onAccent)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 16)
                        .background(Theme.accentGradient, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                }
                .buttonStyle(PressScaleStyle())
                .padding(.top, 6)
            }
        }
    }

    /// "Other options": the address by hand, or the demo.
    private var more: some View {
        NavigationStack {
            VStack(alignment: .leading, spacing: 28) {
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
                }
                DemoEntry()
                Spacer()
            }
            .padding(20)
            .background(Theme.background.ignoresSafeArea())
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button { showMore = false } label: { Image(systemName: "xmark") }
                }
            }
        }
        .presentationDetents([.medium])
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
            showMore = false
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
