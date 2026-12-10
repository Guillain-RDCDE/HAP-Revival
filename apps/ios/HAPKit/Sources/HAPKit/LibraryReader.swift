import Foundation

/// The library, read from the downloaded copy of the player's database.
///
/// Every screen reads here, not from the player: the album list, an album's
/// tracks, an artist's albums, playlists, favourites, search, the 46 px
/// thumbnails. Queries run on this actor, off the main thread, and only what a
/// screen shows is turned into Swift values (no 80 000-track arrays).
///
/// Column meanings are Sony's (research/notes/2026-12-02-database-download.md §5,
/// `tools/hap_db.py` `Catalog`). The ids are the REST API's, so a track read
/// here plays with `audio:track?id=N`.
public actor LibraryReader {
    private let db: SQLiteDB
    /// `http://<ip>:60200`, for the full-size cover URLs.
    public nonisolated let base: URL

    public struct Counts: Sendable, Equatable {
        public var albums = 0, artists = 0, tracks = 0, playlists = 0, thumbnails = 0
        public init() {}
    }

    public init(url: URL, base: URL) throws {
        db = try SQLiteDB(path: url.path, readOnly: true)
        self.base = base
    }

    /// The player's full-size cover of an album: `cover_art/A` + the id in 7 hex digits.
    public nonisolated static func coverURL(albumID: Int, base: URL) -> URL {
        base.appendingPathComponent("sony/contentdb/v100/audio/albums/images/cover_art/A" + String(format: "%07X", albumID))
    }

    /// `PROP304B` -> REST `codec_type`, checked live on one track of each.
    static let codecs: [Int: String] = [49: "flac", 81: "mp3", 97: "aac", 65: "alac", 129: "wma", 17: "wav", 33: "aiff",
                                         145: "dsf", 146: "dsdiff", 0: ""]

    // MARK: Counts

    public func counts() throws -> Counts {
        var c = Counts()
        c.albums = try db.scalarInt("SELECT count(*) FROM FT000A") ?? 0
        c.artists = try db.scalarInt("SELECT count(*) FROM FT5202") ?? 0
        c.tracks = try db.scalarInt("SELECT count(*) FROM FT0002") ?? 0
        c.playlists = try db.scalarInt("SELECT count(*) FROM FTF003") ?? 0
        c.thumbnails = try db.scalarInt("SELECT count(*) FROM FT000A WHERE PROPAA10 != 0 OR length(PROP78D9) > 0") ?? 0
        return c
    }

    // MARK: Albums

    private static let albumSQL = """
        SELECT a.PROP3601, a.PROP7020, a.PROP7055, a.PROP6844, s.n, s.dur, a.PROP7065
        FROM FT000A a LEFT JOIN rv_album s ON s.id = a.PROP3601
        """

    private func album(_ s: Statement) -> Album {
        let id = s.int(0)
        let year = s.int(3)
        return Album(
            id: id, name: s.text(1), artistName: s.text(2), trackCount: s.int(4), durationSec: s.int(5),
            year: year > 0 ? String(year) : "", imageURL: Self.coverURL(albumID: id, base: base))
    }

    /// Every album, in the player's own sort order (`PROP7065`). Light values only.
    public func albums() throws -> [Album] {
        try db.rows(Self.albumSQL + " ORDER BY a.PROP7065 COLLATE NOCASE, a.PROP3601") { album($0) }
    }

    public func album(id: Int) throws -> Album? {
        try db.rows(Self.albumSQL + " WHERE a.PROP3601 = ?", [.int(id)]) { album($0) }.first
    }

    public func albums(ids: [Int]) throws -> [Album] {
        guard !ids.isEmpty else { return [] }
        let list = ids.map(String.init).joined(separator: ",")
        let found = try db.rows(Self.albumSQL + " WHERE a.PROP3601 IN (\(list))") { album($0) }
        let byID = Dictionary(found.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return ids.compactMap { byID[$0] }
    }

    /// The albums an artist appears on, oldest first.
    public func albums(artistID: Int) throws -> [Album] {
        try db.rows(
            Self.albumSQL + " WHERE a.PROP3601 IN (SELECT PROPB2BB FROM FT0002 WHERE PROP7052 = ?) ORDER BY a.PROP6844, a.PROP7065",
            [.int(artistID)]) { album($0) }
    }

    /// The albums the player has a cover for (`PROPAA10`, the "thumbnail exists" flag).
    public func albumIDsWithArtwork() throws -> Set<Int> {
        Set(try db.rows("SELECT PROP3601 FROM FT000A WHERE PROPAA10 != 0 OR length(PROP78D9) > 0") { $0.int(0) })
    }

    /// The 46 × 46 JPEG the player keeps for an album, if any.
    public func thumbnail(albumID: Int) throws -> Data? {
        try db.rows("SELECT PROP78D9 FROM FT000A WHERE PROP3601 = ?", [.int(albumID)]) { $0.blob(0) }.first
    }

    // MARK: Artists

    /// Every artist with at least one track, in the player's sort order.
    public func artists() throws -> [Artist] {
        try db.rows("""
            SELECT r.PROP3601, r.PROP7020, s.n FROM FT5202 r JOIN rv_artist s ON s.id = r.PROP3601
            WHERE r.PROP7020 != '' ORDER BY r.PROP7065 COLLATE NOCASE, r.PROP3601
            """) { Artist(id: $0.int(0), name: $0.text(1), trackCount: $0.int(2)) }
    }

    // MARK: Tracks

    private static let trackSQL = """
        SELECT t.PROP3601, t.PROP7020, t.PROP3047, t.PROP2053, t.PROP10A3, t.PROP7052, r.PROP7020,
               t.PROPB2BB, a.PROP7020, t.PROP304B, t.PROP3048, t.PROP10DE, t.PROP304C, t.PROP087E,
               t.PROP6844, t.PROP58DF
        FROM FT0002 t LEFT JOIN FT000A a ON a.PROP3601 = t.PROPB2BB
        LEFT JOIN FT5202 r ON r.PROP3601 = t.PROP7052
        """

    private func track(_ s: Statement) -> Track {
        let albumID = s.int(7)
        let fav: FavoriteType = s.int(13) == 1 ? .favorite : (s.int(13) == 2 ? .dislike : .normal)
        let year = s.int(14)
        return Track(
            id: s.int(0), name: s.text(1), durationSec: s.int(2), trackNumber: s.int(3),
            discNumber: max(1, s.int(4)), artistID: s.int(5), artistName: s.text(6), albumID: albumID,
            albumName: s.text(8), albumImageURL: Self.coverURL(albumID: albumID, base: base),
            format: AudioFormat(codec: Self.codecs[s.int(9)] ?? "", sampleRate: s.int(10), bitDepth: s.int(11), bitRate: s.int(12)),
            favorite: fav, year: year > 0 ? String(year) : "", isPlayable: s.isNull(15) || s.int(15) != 0)
    }

    /// An album's tracks in disc, then track order (the player's REST answer is not).
    public func tracks(albumID: Int) throws -> [Track] {
        try db.rows(Self.trackSQL + " WHERE t.PROPB2BB = ? ORDER BY t.PROP10A3, t.PROP2053, t.PROP3601", [.int(albumID)]) { track($0) }
    }

    /// Every track of an artist, album by album (oldest album first), in album order.
    public func tracks(artistID: Int) throws -> [Track] {
        try db.rows(Self.trackSQL + " WHERE t.PROP7052 = ? ORDER BY a.PROP6844, a.PROP7065, t.PROPB2BB, t.PROP10A3, t.PROP2053",
                    [.int(artistID)]) { track($0) }
    }

    /// The artist of this exact name, if the player knows one.
    public func artist(named name: String) throws -> Artist? {
        try db.rows("""
            SELECT r.PROP3601, r.PROP7020, s.n FROM FT5202 r LEFT JOIN rv_artist s ON s.id = r.PROP3601
            WHERE r.PROP7020 = ? ORDER BY s.n DESC LIMIT 1
            """, [.text(name)]) { Artist(id: $0.int(0), name: $0.text(1), trackCount: $0.int(2)) }.first
    }

    public func favorites() throws -> [Track] {
        try db.rows(Self.trackSQL + " WHERE t.PROP087E = 1 ORDER BY t.PROP3601 DESC") { track($0) }
    }

    public func tracks(ids: [Int]) throws -> [Track] {
        guard !ids.isEmpty else { return [] }
        let list = ids.map(String.init).joined(separator: ",")
        let found = try db.rows(Self.trackSQL + " WHERE t.PROP3601 IN (\(list))") { track($0) }
        let byID = Dictionary(found.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return ids.compactMap { byID[$0] }
    }

    /// Tracks whose title or artist contains `text` (SQLite `LIKE`: case-blind for ASCII).
    public func searchTracks(_ text: String, limit: Int = 40) throws -> [Track] {
        let needle = "%" + text.replacingOccurrences(of: "%", with: "").replacingOccurrences(of: "_", with: "") + "%"
        return try db.rows(
            Self.trackSQL + " WHERE t.PROP7020 LIKE ? OR r.PROP7020 LIKE ? LIMIT ?",
            [.text(needle), .text(needle), .int(limit)]) { track($0) }
    }

    // MARK: The player's automatic lists, from the copy (instant)
    //
    // The player computes Newly Added, Most Played, Least Played and Recently
    // Played on request, over REST, and a cold request takes minutes on a large
    // library. The copy has what they are made of: the play count (`PROP3046`),
    // the play order (`PROPAA0E`, set with each play: the player's own history
    // statement is `UPDATE FT0002 SET PROP3046=PROP3046+1,PROPAA0E=? …`) and the
    // track id, which grows with each import (the schema has no date added).

    /// Most played first (played at least once).
    public func mostPlayed(limit: Int = 100) throws -> [Track] {
        try db.rows(Self.trackSQL + " WHERE t.PROP3046 > 0 ORDER BY t.PROP3046 DESC, t.PROPAA0E DESC LIMIT ?", [.int(limit)]) { track($0) }
    }

    /// The least played: never played first, newest imports first among equals
    /// (the player's own list is 100 unplayed tracks picked at random).
    public func leastPlayed(limit: Int = 200) throws -> [Track] {
        try db.rows(Self.trackSQL + " ORDER BY t.PROP3046 ASC, t.PROPB2BB DESC, t.PROP10A3, t.PROP2053 LIMIT ?", [.int(limit)]) { track($0) }
    }

    /// The newest imports first (track ids grow with each import).
    public func newlyAdded(limit: Int = 200) throws -> [Track] {
        try db.rows(Self.trackSQL + " ORDER BY t.PROP3601 DESC LIMIT ?", [.int(limit)]) { track($0) }
    }

    /// The most recently played first, from the play order the player records.
    /// Empty when the copy holds no play order (then ask the player).
    public func recentlyPlayed(limit: Int = 100) throws -> [Track] {
        try db.rows(Self.trackSQL + " WHERE t.PROPAA0E > 0 ORDER BY t.PROPAA0E DESC LIMIT ?", [.int(limit)]) { track($0) }
    }

    // MARK: Playlists

    /// The owner's playlists. The four automatic ones (-1…-4) are not in the file.
    public func playlists() throws -> [Playlist] {
        try db.rows("SELECT PROP3601, PROP7020, PROP106E, PROPAA70 FROM FTF003 ORDER BY PROP3601") {
            Playlist(id: $0.int(0), name: $0.text(1), trackCount: $0.int(2), version: $0.int(3))
        }
    }

    public func tracks(playlistID: Int) throws -> [Track] {
        try db.rows(
            Self.trackSQL + " JOIN FTF004 p ON p.PROP3601 = t.PROP3601 WHERE p.PROP3006 = ? ORDER BY p.PROP2053",
            [.int(playlistID)]) { track($0) }
    }
}
