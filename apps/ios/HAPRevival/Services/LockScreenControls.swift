import AVFoundation
import HAPKit
import MediaPlayer
import UIKit

/// The HAP on the lock screen and in Control Center.
///
/// iOS only shows Now Playing controls for the app that owns the audio
/// session, and a remote plays no sound of its own. So, when the person turns
/// this on, the app holds a silent, looping audio session: it becomes the
/// "now playing" app, its metadata is the HAP's, and the lock-screen buttons
/// drive the player. It also keeps the app alive in the background so the
/// metadata follows track changes. Off by default: it takes the audio session
/// from other apps on the phone and costs a little battery.
@MainActor
final class LockScreenControls {
    private var player: AVAudioPlayer?
    private var commandsInstalled = false
    private(set) var isEnabled = false
    private var lastArtworkURL: URL?
    private var artwork: MPMediaItemArtwork?

    weak var store: PlayerStore?

    func setEnabled(_ enabled: Bool) {
        guard enabled != isEnabled else { return }
        isEnabled = enabled
        if enabled {
            installCommands()
            startSilence()
            if let store { update(store.nowPlaying, readAt: store.readAt, cover: nil) }
        } else {
            player?.stop()
            player = nil
            MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    private func startSilence() {
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .default, options: [])
        try? session.setActive(true)
        guard let player = try? AVAudioPlayer(data: Self.silentWAV()) else { return }
        player.numberOfLoops = -1
        player.volume = 0
        player.play()
        self.player = player
    }

    /// One second of 16-bit mono silence as a WAV file in memory.
    static func silentWAV(sampleRate: Int = 8000) -> Data {
        let samples = sampleRate
        let dataSize = samples * 2
        var d = Data()
        func u32(_ v: Int) { var x = UInt32(v).littleEndian; d.append(Data(bytes: &x, count: 4)) }
        func u16(_ v: Int) { var x = UInt16(v).littleEndian; d.append(Data(bytes: &x, count: 2)) }
        d.append(contentsOf: Array("RIFF".utf8)); u32(36 + dataSize)
        d.append(contentsOf: Array("WAVE".utf8))
        d.append(contentsOf: Array("fmt ".utf8)); u32(16); u16(1); u16(1); u32(sampleRate); u32(sampleRate * 2); u16(2); u16(16)
        d.append(contentsOf: Array("data".utf8)); u32(dataSize)
        d.append(Data(count: dataSize))
        return d
    }

    private func installCommands() {
        guard !commandsInstalled else { return }
        commandsInstalled = true
        let center = MPRemoteCommandCenter.shared()
        center.togglePlayPauseCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { self?.store?.togglePlayPause() }
            return .success
        }
        center.playCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { if self?.store?.isPlaying == false { self?.store?.togglePlayPause() } }
            return .success
        }
        center.pauseCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { if self?.store?.isPlaying == true { self?.store?.togglePlayPause() } }
            return .success
        }
        center.nextTrackCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { self?.store?.next() }
            return .success
        }
        center.previousTrackCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { self?.store?.previous() }
            return .success
        }
        center.changePlaybackPositionCommand.addTarget { [weak self] event in
            guard let event = event as? MPChangePlaybackPositionCommandEvent else { return .commandFailed }
            let position = event.positionTime
            MainActor.assumeIsolated { self?.store?.seek(to: position) }
            return .success
        }
    }

    /// Mirror the player's state into Now Playing.
    func update(_ np: NowPlaying, readAt: Date, cover: URL?) {
        guard isEnabled else { return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: np.title.isEmpty ? String(localized: "np.nothing") : np.title,
            MPMediaItemPropertyArtist: np.artist,
            MPMediaItemPropertyAlbumTitle: np.album,
            MPMediaItemPropertyPlaybackDuration: np.durationSec,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: np.positionSec + (np.state == .playing ? Date().timeIntervalSince(readAt) : 0),
            MPNowPlayingInfoPropertyPlaybackRate: np.state == .playing ? 1.0 : 0.0,
            MPNowPlayingInfoPropertyMediaType: MPNowPlayingInfoMediaType.audio.rawValue,
        ]
        if let artwork, cover == lastArtworkURL { info[MPMediaItemPropertyArtwork] = artwork }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
        MPNowPlayingInfoCenter.default().playbackState = np.state == .playing ? .playing : .paused

        if let cover, cover != lastArtworkURL {
            lastArtworkURL = cover
            Task {
                guard let image = await ArtworkStore.shared.image(for: cover, size: .large, priority: .background) else { return }
                let art = MPMediaItemArtwork(boundsSize: image.size) { _ in image }
                self.artwork = art
                var current = MPNowPlayingInfoCenter.default().nowPlayingInfo ?? [:]
                current[MPMediaItemPropertyArtwork] = art
                MPNowPlayingInfoCenter.default().nowPlayingInfo = current
            }
        }
    }
}
