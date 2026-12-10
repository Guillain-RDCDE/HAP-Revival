import Foundation

// MARK: - Audio format

/// What a track is encoded in, for the badges ("FLAC 24/96", "DSD64").
public struct AudioFormat: Sendable, Hashable, Codable {
    public var codec: String
    public var sampleRate: Int
    public var bitDepth: Int
    public var bitRate: Int

    public init(codec: String = "", sampleRate: Int = 0, bitDepth: Int = 0, bitRate: Int = 0) {
        self.codec = codec
        self.sampleRate = sampleRate
        self.bitDepth = bitDepth
        self.bitRate = bitRate
    }

    /// The real rate of a DSD track in Hz (2 822 400 for DSD64), or 0 if it isn't DSD.
    /// DSD64 is 2.8224 MHz, so a "sample rate" this high is DSD, not PCM. But the
    /// player's library (catalogue copy and REST tracks) gives a DSD file the rate
    /// divided by 32, at 32 bits, as "dsf" or "dsdiff": DSD64 reads 88 200 Hz. Only
    /// now-playing gives the real rate. Same rule as `tools/hap_media.dsd_rate_hz`.
    public var dsdRate: Int {
        if sampleRate >= 2_000_000 { return sampleRate }
        if sampleRate > 0, ["dsd", "dsf", "dff", "dsdiff"].contains(codec.lowercased()) { return sampleRate * 32 }
        return 0
    }
    public var isDSD: Bool { codec.lowercased().hasPrefix("ds") || dsdRate > 0 }
    public var isLossy: Bool { ["mp3", "aac", "wma", "atrac", "oma", "m4a", "ogg"].contains(codec.lowercased()) }
    /// Better than CD: more than 16 bits or more than 48 kHz, or any DSD.
    public var isHiRes: Bool { isDSD || (!isLossy && (bitDepth > 16 || sampleRate > 48_000)) }
    public var isEmpty: Bool { codec.isEmpty && sampleRate == 0 }

    /// "FLAC", "DSD", "MP3"…
    public var codecLabel: String {
        let c = codec.lowercased()
        switch c {
        case "": return ""
        case "dsd", "dsf", "dff", "dsdiff": return "DSD"
        case "lpcm", "pcm", "wav": return "WAV"
        default: return c.uppercased()
        }
    }

    /// "24/96", "16/44.1", "DSD64", "320k".
    public var resolutionLabel: String {
        if isDSD {
            guard dsdRate > 0 else { return "" }
            let multiple = Int((Double(dsdRate) / 44_100).rounded())
            return "DSD\(multiple)"
        }
        if isLossy {
            return bitRate > 0 ? "\(Int((Double(bitRate) / 1000).rounded()))k" : ""
        }
        guard sampleRate > 0 else { return "" }
        let khz = Double(sampleRate) / 1000
        let rate = khz.rounded() == khz ? String(Int(khz)) : String(format: "%.1f", khz)
        return bitDepth > 0 ? "\(bitDepth)/\(rate)" : "\(rate) kHz"
    }

    /// The badge text: "FLAC 24/96", "DSD64", "MP3 320k".
    public var badge: String {
        if isDSD { return resolutionLabel.isEmpty ? "DSD" : resolutionLabel }
        return [codecLabel, resolutionLabel].filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// A REST `codec` object: `{codec_type, sample_rate, bit_width, bit_rate}`.
    init(rest json: JSON) {
        self.init(
            codec: json.string("codec_type"), sampleRate: json.int("sample_rate"),
            bitDepth: json.int("bit_width"), bitRate: json.int("bit_rate"))
    }
}

// MARK: - Library items

public struct Artist: Sendable, Hashable, Codable, Identifiable {
    public var id: Int
    public var name: String
    public var trackCount: Int

    public init(id: Int, name: String, trackCount: Int = 0) {
        self.id = id
        self.name = name
        self.trackCount = trackCount
    }

    init?(json: JSON) {
        guard let id = json["artistid"].int else { return nil }
        self.init(id: id, name: json.string("name"), trackCount: json.int("number_of_tracks"))
    }
}

public struct Album: Sendable, Hashable, Codable, Identifiable {
    public var id: Int
    public var name: String
    public var artistName: String
    public var trackCount: Int
    public var durationSec: Int
    public var year: String
    public var imageURL: URL?

    public init(
        id: Int, name: String, artistName: String = "", trackCount: Int = 0, durationSec: Int = 0,
        year: String = "", imageURL: URL? = nil
    ) {
        self.id = id
        self.name = name
        self.artistName = artistName
        self.trackCount = trackCount
        self.durationSec = durationSec
        self.year = year
        self.imageURL = imageURL
    }

    init?(json: JSON) {
        guard let id = json["albumid"].int else { return nil }
        self.init(
            id: id, name: json.string("name"), artistName: json["album_artist"].string("name"),
            trackCount: json.int("number_of_tracks"), durationSec: json.int("duration"),
            year: String(json.string("release_date").prefix(4)),
            imageURL: json["image"]["url"].string.flatMap(URL.init(string:)))
    }
}

public enum FavoriteType: String, Sendable, Codable, CaseIterable {
    case favorite, dislike, normal

    init(wire: String) { self = FavoriteType(rawValue: wire.lowercased()) ?? .normal }
}

public struct Track: Sendable, Hashable, Codable, Identifiable {
    public var id: Int
    public var name: String
    public var durationSec: Int
    public var trackNumber: Int
    public var discNumber: Int
    public var artistID: Int?
    public var artistName: String
    public var albumID: Int?
    public var albumName: String
    public var albumImageURL: URL?
    public var format: AudioFormat
    public var favorite: FavoriteType
    public var year: String
    /// False when the player marks the file `playable: "false"` (a file it
    /// cannot decode, a disconnected USB drive). Such tracks are left out of a
    /// queue built from a list.
    public var isPlayable: Bool

    public init(
        id: Int, name: String, durationSec: Int = 0, trackNumber: Int = 0, discNumber: Int = 1,
        artistID: Int? = nil, artistName: String = "", albumID: Int? = nil, albumName: String = "",
        albumImageURL: URL? = nil, format: AudioFormat = AudioFormat(), favorite: FavoriteType = .normal,
        year: String = "", isPlayable: Bool = true
    ) {
        self.id = id
        self.name = name
        self.durationSec = durationSec
        self.trackNumber = trackNumber
        self.discNumber = discNumber
        self.artistID = artistID
        self.artistName = artistName
        self.albumID = albumID
        self.albumName = albumName
        self.albumImageURL = albumImageURL
        self.format = format
        self.favorite = favorite
        self.year = year
        self.isPlayable = isPlayable
    }

    private enum CodingKeys: String, CodingKey {
        case id, name, durationSec, trackNumber, discNumber, artistID, artistName, albumID, albumName
        case albumImageURL, format, favorite, year, isPlayable
    }

    /// Decodes catalogues cached before `isPlayable` existed as playable.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: try c.decode(Int.self, forKey: .id), name: try c.decode(String.self, forKey: .name),
            durationSec: try c.decode(Int.self, forKey: .durationSec),
            trackNumber: try c.decode(Int.self, forKey: .trackNumber),
            discNumber: try c.decode(Int.self, forKey: .discNumber),
            artistID: try c.decodeIfPresent(Int.self, forKey: .artistID),
            artistName: try c.decode(String.self, forKey: .artistName),
            albumID: try c.decodeIfPresent(Int.self, forKey: .albumID),
            albumName: try c.decode(String.self, forKey: .albumName),
            albumImageURL: try c.decodeIfPresent(URL.self, forKey: .albumImageURL),
            format: try c.decode(AudioFormat.self, forKey: .format),
            favorite: try c.decode(FavoriteType.self, forKey: .favorite),
            year: try c.decode(String.self, forKey: .year),
            isPlayable: try c.decodeIfPresent(Bool.self, forKey: .isPlayable) ?? true)
    }

    init?(json: JSON) {
        guard let id = json["trackid"].int else { return nil }
        let album = json["album"]
        self.init(
            id: id, name: json.string("name"), durationSec: json.int("duration"),
            trackNumber: json.int("track_number"), discNumber: json.int("disk_number", default: 1),
            artistID: json["artist"]["artistid"].int, artistName: json["artist"].string("name"),
            albumID: album["albumid"].int, albumName: album.string("name"),
            albumImageURL: album["image"]["url"].string.flatMap(URL.init(string:)),
            format: AudioFormat(rest: json["codec"]), favorite: FavoriteType(wire: json.string("favorite_type")),
            year: String(json.string("release_date").prefix(4)),
            // The player writes it as a string, "true" / "false"; only "false" drops a track.
            isPlayable: json["playable"].string?.lowercased() != "false")
    }

    /// Disc then track order — the order the player does not give
    /// (`audio/albums/<id>/tracks` came back 1, 6, 5, 3, 4, 2 on a Z1ES).
    /// A missing disc number counts as disc 1, a missing track number as 0;
    /// equal keys keep the order they came in.
    public static func albumOrder(_ tracks: [Track]) -> [Track] {
        tracks.enumerated()
            .sorted { a, b in
                let ka = (a.element.discNumber, a.element.trackNumber, a.offset)
                let kb = (b.element.discNumber, b.element.trackNumber, b.offset)
                return ka < kb
            }
            .map(\.element)
    }

    /// The album this track belongs to, as far as the track knows it.
    public var albumStub: Album? {
        guard let albumID else { return nil }
        return Album(id: albumID, name: albumName, artistName: artistName, imageURL: albumImageURL)
    }
}

public struct Playlist: Sendable, Hashable, Codable, Identifiable {
    public var id: Int
    public var name: String
    public var trackCount: Int
    public var version: Int

    public init(id: Int, name: String, trackCount: Int = 0, version: Int = 0) {
        self.id = id
        self.name = name
        self.trackCount = trackCount
        self.version = version
    }

    /// The player's own lists (-1 Newly Added, -2 Most Played, -3 Least Played,
    /// -4 Recently Played). They cannot be edited or deleted.
    public var isAutomatic: Bool { id < 0 }

    public enum Automatic: Int, Sendable {
        case newlyAdded = -1, mostPlayed = -2, leastPlayed = -3, recentlyPlayed = -4
    }

    init?(json: JSON) {
        guard let id = json["playlistid"].int else { return nil }
        self.init(
            id: id, name: json.string("name"), trackCount: json.int("number_of_tracks"),
            version: json.int("version"))
    }
}

/// One page of a collection plus what the player says about the rest.
public struct Page<Item: Sendable>: Sendable {
    public var items: [Item]
    public var total: Int
    public var offset: Int
    public var hasMore: Bool

    public init(items: [Item], total: Int, offset: Int, hasMore: Bool) {
        self.items = items
        self.total = total
        self.offset = offset
        self.hasMore = hasMore
    }
}

// MARK: - Device state

public enum PlaybackState: String, Sendable, Codable {
    case playing, paused, stopped, noMedia, unknown

    /// The device says `PAUSED_PLAYBACK` on some firmware paths and `PAUSED` on
    /// others (both seen on 19404R), so both mean paused.
    public init(wire: String) {
        switch wire.uppercased() {
        case "PLAYING": self = .playing
        case "PAUSED", "PAUSED_PLAYBACK": self = .paused
        case "STOPPED": self = .stopped
        case "NO_MEDIA_PRESENT": self = .noMedia
        default: self = .unknown
        }
    }

    public var isActive: Bool { self == .playing || self == .paused }
}

public struct RGBA: Sendable, Hashable, Codable {
    public var r: Int, g: Int, b: Int, a: Int
    public init(r: Int, g: Int, b: Int, a: Int = 255) {
        self.r = r
        self.g = g
        self.b = b
        self.a = a
    }
}

/// `avContent.getPlayingContentInfo` v1.2 — what the player is doing now.
public struct NowPlaying: Sendable, Hashable {
    public var state: PlaybackState
    public var title: String
    public var artist: String
    public var album: String
    public var composer: String
    public var uri: String
    public var albumURI: String
    public var storageURI: String
    public var positionSec: Double
    public var durationSec: Double
    public var format: AudioFormat
    public var coverArtURL: URL?
    public var background: RGBA?
    public var favorite: FavoriteType
    public var shuffle: String
    public var repeatMode: String
    public var listIndex: Int
    public var listCount: Int

    public static let idle = NowPlaying(state: .stopped)

    public init(
        state: PlaybackState, title: String = "", artist: String = "", album: String = "", composer: String = "",
        uri: String = "", albumURI: String = "", storageURI: String = "", positionSec: Double = 0,
        durationSec: Double = 0, format: AudioFormat = AudioFormat(), coverArtURL: URL? = nil,
        background: RGBA? = nil, favorite: FavoriteType = .normal, shuffle: String = "", repeatMode: String = "",
        listIndex: Int = 0, listCount: Int = 0
    ) {
        self.state = state
        self.title = title
        self.artist = artist
        self.album = album
        self.composer = composer
        self.uri = uri
        self.albumURI = albumURI
        self.storageURI = storageURI
        self.positionSec = positionSec
        self.durationSec = durationSec
        self.format = format
        self.coverArtURL = coverArtURL
        self.background = background
        self.favorite = favorite
        self.shuffle = shuffle
        self.repeatMode = repeatMode
        self.listIndex = listIndex
        self.listCount = listCount
    }

    public init(json r: JSON) {
        let info = r["audioInfo"][0]
        var bg: RGBA?
        if let red = r["backgroundColorR"].int {
            bg = RGBA(
                r: red, g: r.int("backgroundColorG"), b: r.int("backgroundColorB"),
                a: r.int("backgroundColorA", default: 255))
        }
        // Seconds when the player gives them, else its milliseconds.
        let pos = r["positionSec"].double ?? r["positionMsec"].double.map { $0 / 1000 } ?? 0
        let dur = r["durationSec"].double ?? r["durationMsec"].double.map { $0 / 1000 } ?? 0
        self.init(
            state: PlaybackState(wire: r.string("state", default: "STOPPED")),
            title: r.string("title"), artist: r.string("artist"), album: r.string("albumName"),
            composer: r.string("composer"), uri: r.string("uri"), albumURI: r.string("albumID"),
            storageURI: r.string("storageUri"), positionSec: pos, durationSec: dur,
            format: AudioFormat(
                codec: info.string("codec"), sampleRate: info.int("frequency"), bitDepth: info.int("bandwidth"),
                bitRate: info.int("bitrate")),
            coverArtURL: r["coverArtUrl"].string.flatMap { $0.isEmpty ? nil : URL(string: $0) },
            background: bg, favorite: FavoriteType(wire: r.string("favoriteType")),
            shuffle: r.string("shuffleType"), repeatMode: r.string("repeatType"),
            listIndex: r.int("listIndex"), listCount: r.int("listCount"))
    }

    /// The library id of the playing track, for HDD/USB content only.
    public var trackID: Int? { Self.id(in: uri, scheme: "audio:track?id=") }
    /// The library id of the playing album.
    public var albumID: Int? { Self.id(in: albumURI, scheme: "audio:album?id=") }
    /// True when the track is in the player's library (favourites only work there).
    public var isLibraryTrack: Bool { trackID != nil }
    public var hasContent: Bool { state.isActive && !(title.isEmpty && uri.isEmpty) }

    public var progress: Double {
        durationSec > 0 ? min(1, max(0, positionSec / durationSec)) : 0
    }

    /// Where it plays from: "storage:internal", "storage:usb1", a streaming service…
    public var sourceLabel: String {
        if storageURI.hasPrefix("storage:") { return String(storageURI.dropFirst("storage:".count)) }
        return storageURI
    }

    static func id(in uri: String, scheme: String) -> Int? {
        guard uri.hasPrefix(scheme) else { return nil }
        return Int(uri.dropFirst(scheme.count).prefix { $0.isNumber })
    }
}

public struct SystemInfo: Sendable, Hashable, Codable {
    public var model: String
    public var name: String
    public var firmware: String
    public var mac: String
    public var language: String

    public init(model: String, name: String = "", firmware: String = "", mac: String = "", language: String = "") {
        self.model = model
        self.name = name
        self.firmware = firmware
        self.mac = mac
        self.language = language
    }

    init(json: JSON) {
        self.init(
            model: json.string("model"), name: json.string("name"), firmware: json.string("version"),
            mac: json.string("macAddr"), language: json.string("language"))
    }

    public var isHAP: Bool { model.uppercased().contains("HAP") }
}

/// One entry of `audio.getSoundSettings` v1.1.
///
/// Read generically rather than as a fixed struct: a Z1ES lists DSEE, DSD
/// remastering, gapless, volume normalisation and oversampling; an S1 lists
/// DSEE HX and tone controls (a -10…+10 range) instead of some of those.
public struct SoundSetting: Sendable, Hashable, Identifiable {
    public var target: String
    public var currentValue: String
    /// Discrete choices ("auto"/"off", "precision"/"normal"…), in the player's order.
    public var choices: [String]
    /// A numeric range instead of choices (tone controls).
    public var range: ClosedRange<Int>?
    public var step: Int

    public var id: String { target }

    public init(target: String, currentValue: String, choices: [String] = [], range: ClosedRange<Int>? = nil, step: Int = 1) {
        self.target = target
        self.currentValue = currentValue
        self.choices = choices
        self.range = range
        self.step = step
    }

    init(json: JSON) {
        var choices: [String] = []
        var range: ClosedRange<Int>?
        var step = 1
        for c in json["candidate"].array ?? [] {
            if c["isAvailable"].bool == false { continue }
            if let value = c["value"].string, !value.isEmpty {
                choices.append(value)
            } else if let lo = c["min"].int, let hi = c["max"].int, hi > lo {
                range = lo...hi
                step = max(1, c.int("step", default: 1))
            }
        }
        self.init(
            target: json.string("target"), currentValue: json.string("currentValue"), choices: choices,
            range: range, step: step)
    }

    /// A two-way switch ("on"/"off", "auto"/"off").
    public var isToggle: Bool {
        choices.count == 2 && choices.contains("off")
    }
    public var isOn: Bool { currentValue != "off" }
    public var onValue: String { choices.first { $0 != "off" } ?? "on" }
}

public struct VolumeInfo: Sendable, Hashable {
    public var volume: Int
    public var minVolume: Int
    public var maxVolume: Int
    public var step: Int
    public var mute: String

    public init(volume: Int, minVolume: Int, maxVolume: Int, step: Int = 1, mute: String = "off") {
        self.volume = volume
        self.minVolume = minVolume
        self.maxVolume = maxVolume
        self.step = step
        self.mute = mute
    }

    init(json: JSON) {
        self.init(
            volume: json.int("volume", default: -1), minVolume: json.int("minVolume", default: -1),
            maxVolume: json.int("maxVolume", default: -1), step: json.int("step", default: 1),
            mute: json.string("mute", default: "off"))
    }

    /// A Z1ES has no amplifier and reports -1 everywhere; an S1 has a real range.
    public var isAdjustable: Bool { volume >= 0 && maxVolume > minVolume }
    /// No level, but steps and mute accepted (a Z1ES: they reach the amplifier
    /// through Amp Control). Sony's app shows +, − and mute for it.
    public var isStepOnly: Bool { !isAdjustable }
    public var isMuted: Bool { mute == "on" }
}

public struct SleepTimer: Sendable, Hashable {
    public var isOn: Bool
    public var remainingSec: Int
    public var durationSec: Int
    public var choicesSec: [Int]

    public init(isOn: Bool, remainingSec: Int = -1, durationSec: Int = -1, choicesSec: [Int] = []) {
        self.isOn = isOn
        self.remainingSec = remainingSec
        self.durationSec = durationSec
        self.choicesSec = choicesSec
    }

    init(json: JSON) {
        self.init(
            isOn: json.string("status") == "on", remainingSec: json.int("remainTimerSec", default: -1),
            durationSec: json.int("sleepTimerSec", default: -1),
            choicesSec: (json["candidateSec"].array ?? []).compactMap(\.int))
    }
}
