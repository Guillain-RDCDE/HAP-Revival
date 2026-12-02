import HAPKit
import Observation
import SwiftUI

/// What the player is doing, kept fresh, and the controls that change it.
///
/// Freshness comes from push when the player grants it (a track change shows
/// up the moment it happens) and from a timer underneath: every 3 s without
/// push, every 10 s with it — the same cadence as the web remote. Between
/// readings the position is advanced locally, so the scrubber moves smoothly
/// without asking the player once a second.
@MainActor
@Observable
final class PlayerStore {
    private(set) var nowPlaying: NowPlaying = .idle
    /// When `nowPlaying` was read; the local clock extrapolates the position from here.
    private(set) var readAt = Date()
    private(set) var soundSettings: [SoundSetting] = []
    private(set) var volume: VolumeInfo?
    private(set) var sleepTimer: SleepTimer?
    private(set) var power: String = ""
    private(set) var pushActive = false
    private(set) var lastError: UserFacingError?
    /// A seek in progress: the scrubber shows this instead of the player's position.
    var scrubbing: Double?

    private var client: HAPClient?
    private var pollTask: Task<Void, Never>?
    private var pushTask: Task<Void, Never>?
    private let push = PushListener()
    private var refreshRequested = false
    /// The list last started from the app, so next/previous can show their track at once.
    private var queue: [Track] = []
    /// After an optimistic change, readings that still show the old state are
    /// ignored for a few seconds (the player's read-back lags).
    private var expected: (trackID: Int?, state: PlaybackState?, until: Date)?

    /// Called on every state change, for the lock screen.
    var onChange: ((NowPlaying, Date) -> Void)?

    // MARK: Lifecycle

    func start(client: HAPClient, usePush: Bool = true) {
        stop()
        self.client = client
        isFresh = false
        lastReading = nil
        pollTask = Task { [weak self] in await self?.pollLoop() }
        if usePush {
            let events = push.start(client: client)
            pushTask = Task { [weak self] in
                for await event in events {
                    guard let self else { return }
                    self.pushActive = true
                    if event.event == "powerstateChanged" { await self.refreshPower() }
                    if event.affectsNowPlaying { await self.refresh() }
                }
            }
        }
        Task { await refreshSettings() }
    }

    func stop() {
        pollTask?.cancel()
        pushTask?.cancel()
        push.stop()
        pollTask = nil
        pushTask = nil
        pushActive = false
        client = nil
    }

    /// Now playing every 3 s (10 s with push), the power state with it, and
    /// slower in standby: nothing plays, and the player is left in peace.
    private func pollLoop() async {
        var n = 0
        while !Task.isCancelled {
            // Not while the app is away (it may be woken briefly for the cover
            // downloads: the player must not get two requests at once).
            if UIApplication.shared.applicationState == .background {
                try? await Task.sleep(for: .seconds(3))
                continue
            }
            await refresh()
            if isStandby || n % 2 == 0 { await refreshPower() }
            n += 1
            let interval: Duration = isStandby ? .seconds(15) : pushActive ? .seconds(10) : .seconds(3)
            try? await Task.sleep(for: interval)
        }
    }

    var isStandby: Bool { power == "standby" }

    /// Read the power state. After a change (the remote, the front panel, the
    /// app) the rest follows: settings and now playing on wake.
    func refreshPower() async {
        guard let client, let p = try? await client.powerStatus() else { return }
        await ArtworkStore.shared.availability.power(p)
        guard p != power else { return }
        let wasStandby = isStandby
        power = p
        if wasStandby && !isStandby {
            await refreshSettings()
            await refresh()
        }
    }

    /// Read now playing. Requests that arrive while one is pending collapse into it.
    func refresh() async {
        guard let client else { return }
        if refreshRequested { return }
        refreshRequested = true
        defer { refreshRequested = false }
        do {
            let raw = try await client.nowPlaying()
            let np = Self.realState(raw, previous: lastReading, power: power)
            // Remember when the position last moved (or the track changed), so a
            // frozen position shows up once readings 4 s apart agree.
            if let last = lastReading, last.np.uri == raw.uri, abs(last.np.positionSec - raw.positionSec) < 0.01 {
                // unchanged: keep the older reading
            } else {
                lastReading = Reading(np: raw, raw: raw.state, at: Date())
            }
            isFresh = true
            if let e = expected, Date() < e.until {
                let trackOK = e.trackID == nil || np.trackID == e.trackID
                let stateOK = e.state == nil || np.state == e.state
                if !(trackOK && stateOK) { return }  // not caught up yet: keep what the person sees
            }
            expected = nil
            apply(np)
            lastError = nil
            await ArtworkStore.shared.availability.answered()
        } catch {
            lastError = UserFacingError(error)
            if (error as? HAPError)?.isUnreachable == true { await ArtworkStore.shared.availability.unreachable() }
        }
    }

    /// True once a reading has come in since launch or since the app came back
    /// to the front: before that, nothing claims the player is playing.
    private(set) var isFresh = false

    struct Reading {
        var np: NowPlaying
        var raw: PlaybackState
        var at: Date
    }

    private var lastReading: Reading?

    /// The player's state as it really is. A Z1ES can go on answering
    /// "PLAYING" for a track that ended long ago (seen 2026-12-02: the card
    /// said "now playing" with nothing playing). So "playing" also needs the
    /// position to move: a frozen position between two readings at least 4 s
    /// apart, a position at the end of the track, or a player in standby
    /// means stopped.
    static func realState(_ np: NowPlaying, previous: Reading?, power: String, now: Date = Date()) -> NowPlaying {
        guard np.state == .playing else { return np }
        var out = np
        if power == "standby" {
            out.state = .stopped
        } else if np.durationSec > 0 && np.positionSec >= np.durationSec - 0.5 {
            out.state = .stopped
        } else if np.isLibraryTrack, np.durationSec > 0, let p = previous, p.np.uri == np.uri,
                  now.timeIntervalSince(p.at) >= 4, abs(p.np.positionSec - np.positionSec) < 0.01 {
            out.state = .stopped
        }
        return out
    }

    /// The app came back to the front: nothing shown as playing until the
    /// player has answered.
    func becameActive() async {
        isFresh = false
        await refresh()
        if let client, let p = try? await client.powerStatus() { power = p }
    }

    func refreshSettings() async {
        guard let client else { return }
        if let s = try? await client.soundSettings() { soundSettings = s }
        if let v = try? await client.volumeInfo() { volume = v }
        if let t = try? await client.sleepTimer() { sleepTimer = t }
        if let p = try? await client.powerStatus() { power = p }
    }

    private func apply(_ np: NowPlaying) {
        if np.hasContent { Perf.once("nowplaying.first", np.title) }
        nowPlaying = np
        readAt = Date()
        onChange?(np, readAt)
    }

    /// For previews, tests and screenshots.
    func inject(_ np: NowPlaying, sound: [SoundSetting] = [], volume: VolumeInfo? = nil) {
        apply(np)
        if !sound.isEmpty { soundSettings = sound }
        if let volume { self.volume = volume }
    }

    // MARK: Derived

    /// The position now, extrapolated from the last reading while playing.
    func position(at date: Date) -> Double {
        if let scrubbing { return scrubbing }
        var pos = nowPlaying.positionSec
        if nowPlaying.state == .playing { pos += date.timeIntervalSince(readAt) }
        return nowPlaying.durationSec > 0 ? min(max(0, pos), nowPlaying.durationSec) : max(0, pos)
    }

    var isPlaying: Bool { nowPlaying.state == .playing }
    var currentTrackID: Int? { nowPlaying.trackID }

    func coverURL(using connection: HAPConnection?) -> URL? {
        guard let url = nowPlaying.coverArtURL else { return nil }
        return connection?.localize(url) ?? url
    }

    // MARK: Controls

    private func perform(_ action: @escaping @Sendable (HAPClient) async throws -> Void, thenRefresh: Bool = true) {
        guard let client else { return }
        Task {
            do {
                try await action(client)
                lastError = nil
            } catch {
                lastError = UserFacingError(error)
                Haptics.error()
            }
            if thenRefresh {
                await refresh()
            }
        }
    }

    func togglePlayPause() {
        Haptics.tap()
        // Optimistic: flip now, correct on the next reading.
        var np = nowPlaying
        let pos = position(at: Date())
        np.positionSec = pos
        if np.state == .playing { np.state = .paused } else if np.state == .paused { np.state = .playing }
        apply(np)
        expected = (nil, np.state, Date().addingTimeInterval(3))
        perform { try await $0.togglePlayback() }
    }

    /// Optimistic: the next track of the list shows at once when the app knows
    /// the list; the player's answer confirms or corrects it.
    func next() {
        Haptics.tap()
        step(by: 1)
        perform { try await $0.next() }
    }

    func previous() {
        Haptics.tap()
        // Like the player: back to the start of the track unless it just began.
        if position(at: Date()) > 3 || nowPlaying.listIndex == 0 {
            var np = nowPlaying
            np.positionSec = 0
            apply(np)
        } else {
            step(by: -1)
        }
        perform { try await $0.previous() }
    }

    private func step(by delta: Int) {
        let i = nowPlaying.listIndex + delta
        if nowPlaying.listCount == queue.count, queue.indices.contains(i), queue.indices.contains(nowPlaying.listIndex),
           queue[nowPlaying.listIndex].id == nowPlaying.trackID {
            showStarting(queue[i], index: i, count: queue.count)
            expected = (queue[i].id, nil, Date().addingTimeInterval(4))
        } else {
            var np = nowPlaying
            np.positionSec = 0
            apply(np)
        }
    }

    func seek(to seconds: Double) {
        var np = nowPlaying
        np.positionSec = seconds
        apply(np)
        scrubbing = nil
        perform { try await $0.seek(to: seconds) }
    }

    func skip(by delta: Double) {
        seek(to: max(0, min(nowPlaying.durationSec, position(at: Date()) + delta)))
    }

    /// Play one track on its own (search results, favourites, Home shelves).
    func play(_ track: Track) {
        Haptics.select()
        queue = [track]
        showStarting(track, index: 0, count: 1)
        expected = (track.id, nil, Date().addingTimeInterval(6))
        let id = track.id
        perform({ try await $0.playTrack(id) }, thenRefresh: false)
        Task {
            try? await Task.sleep(for: .seconds(2))
            await refresh()
        }
    }

    /// Play a whole list (an album, a playlist) as the player's queue, from
    /// `index`. Next and previous then move inside it. Throws when the player
    /// did not take it; the screen says so.
    func play(list tracks: [Track], from index: Int) async throws {
        guard let client, tracks.indices.contains(index) else { return }
        Haptics.select()
        queue = tracks
        showStarting(tracks[index], index: index, count: tracks.count)
        expected = (tracks[index].id, nil, Date().addingTimeInterval(6))
        do {
            try await client.playTracks(tracks.map(\.id), startIndex: index)
            lastError = nil
        } catch {
            lastError = UserFacingError(error)
            Haptics.error()
            await refresh()
            throw error
        }
        Task {
            try? await Task.sleep(for: .seconds(2))
            await refresh()
        }
    }

    /// Show the choice immediately; the player confirms a few seconds later
    /// (the read-back lags, docs/03-network-api.md).
    private func showStarting(_ track: Track, index: Int, count: Int) {
        var np = NowPlaying(
            state: .playing, title: track.name, artist: track.artistName, album: track.albumName,
            uri: "audio:track?id=\(track.id)", albumURI: track.albumID.map { "audio:album?id=\($0)" } ?? "",
            positionSec: 0, durationSec: Double(track.durationSec), format: track.format,
            coverArtURL: track.albumImageURL ?? nowPlaying.coverArtURL, favorite: track.favorite,
            listIndex: index, listCount: count)
        np.storageURI = nowPlaying.storageURI
        apply(np)
    }

    func setFavorite(_ value: FavoriteType, trackID: Int? = nil) {
        guard let id = trackID ?? nowPlaying.trackID else { return }
        Haptics.success()
        if id == nowPlaying.trackID {
            var np = nowPlaying
            np.favorite = value
            apply(np)
        }
        perform { try await $0.setFavorite(trackID: id, value) }
    }

    func setSound(_ target: String, _ value: String) {
        Haptics.select()
        if let i = soundSettings.firstIndex(where: { $0.target == target }) {
            soundSettings[i].currentValue = value
        }
        // Sound settings never push: read them back after writing (gotcha 5).
        perform({ try await $0.setSoundSetting(target: target, value: value) }, thenRefresh: false)
        Task {
            try? await Task.sleep(for: .seconds(1))
            if let s = try? await client?.soundSettings() { soundSettings = s }
        }
    }

    func setVolume(_ value: Int) {
        volume?.volume = value
        perform({ try await $0.setVolume(value) }, thenRefresh: false)
    }

    /// + / −: one step on an S1's own level, a relative step otherwise (a Z1ES
    /// passes it to the amplifier). Never more than one step per tap.
    func stepVolume(up: Bool) {
        Haptics.tap()
        if let v = volume, v.isAdjustable {
            let next = min(v.maxVolume, max(v.minVolume, v.volume + (up ? v.step : -v.step)))
            setVolume(next)
            return
        }
        perform({ try await $0.stepVolume(up: up) }, thenRefresh: false)
    }

    func toggleMute() {
        Haptics.tap()
        perform({ try await $0.toggleMute() }, thenRefresh: false)
        Task {
            try? await Task.sleep(for: .milliseconds(600))
            if let v = try? await client?.volumeInfo() { volume = v }
        }
    }

    func setSleepTimer(_ seconds: Int?) {
        Haptics.select()
        sleepTimer?.isOn = seconds != nil
        sleepTimer?.durationSec = seconds ?? -1
        sleepTimer?.remainingSec = seconds ?? -1
        perform({ try await $0.setSleepTimer(seconds: seconds) }, thenRefresh: false)
        Task {
            try? await Task.sleep(for: .milliseconds(600))
            if let t = try? await client?.sleepTimer() { sleepTimer = t }
        }
    }

    func cycleRepeat() {
        let order = ["off", "all", "one"]
        let current = order.firstIndex(of: nowPlaying.repeatMode) ?? 0
        let next = order[(current + 1) % order.count]
        var np = nowPlaying
        np.repeatMode = next
        apply(np)
        Haptics.select()
        perform { try await $0.setRepeat(next) }
    }

    func toggleShuffle() {
        let next = (nowPlaying.shuffle.isEmpty || nowPlaying.shuffle == "off") ? "track" : "off"
        var np = nowPlaying
        np.shuffle = next
        apply(np)
        Haptics.select()
        perform { try await $0.setShuffle(next) }
    }

    /// Power: shown at once, confirmed by the player's own reading.
    func wake() {
        Haptics.tap()
        power = "active"
        Task { await ArtworkStore.shared.availability.power("active") }
        perform({ try await $0.wake() })
        Task {
            try? await Task.sleep(for: .seconds(2))
            await refreshSettings()
            await refresh()
        }
    }

    func standby() {
        Haptics.tap()
        power = "standby"
        Task { await ArtworkStore.shared.availability.power("standby") }
        var np = nowPlaying
        if np.state == .playing { np.state = .stopped; apply(np) }
        perform({ try await $0.standby() }, thenRefresh: false)
        Task {
            try? await Task.sleep(for: .seconds(3))
            if let client, let p = try? await client.powerStatus() { power = p }
        }
    }
}
