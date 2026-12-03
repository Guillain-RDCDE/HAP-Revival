// A read-only live check of HAPKit against a real player or tools/mock_hap.py.
//
//   swift run hap-smoke 192.168.1.28            # fast calls only
//   swift run hap-smoke 127.0.0.1 --port 60200 --roots   # also the slow root listings
//
// It asserts that values come back *populated*, not merely that nothing threw
// (docs/16-gotchas.md, "the green-tests problem"). It never changes playback,
// volume, settings or playlists.
import Foundation
import HAPKit

var args = Array(CommandLine.arguments.dropFirst())
guard let host = args.first, !host.hasPrefix("-") else {
    print("usage: hap-smoke <host> [--port N] [--roots] [--discover]")
    exit(2)
}
var port = HAPPort.api
if let i = args.firstIndex(of: "--port"), i + 1 < args.count, let p = Int(args[i + 1]) { port = p }
let withRoots = args.contains("--roots")
let withDiscovery = args.contains("--discover")

let connection = HAPConnection(host: host, port: port)
let client = HAPClient(connection: connection)
let library = HAPLibrary(connection: connection)
var failures = 0

@MainActor func check(_ label: String, _ ok: Bool, _ detail: String) {
    print("\(ok ? "ok  " : "FAIL") \(label): \(detail)")
    if !ok { failures += 1 }
}

func timed<T>(_ body: () async throws -> T) async throws -> (T, Double) {
    let start = Date()
    let value = try await body()
    return (value, Date().timeIntervalSince(start))
}

do {
    let (info, t0) = try await timed { try await client.systemInfo() }
    check("systemInfo", info.isHAP && !info.firmware.isEmpty, "\(info.model) \(info.firmware) (\(String(format: "%.2f", t0)) s)")

    let power = try await client.powerStatus()
    check("powerStatus", !power.isEmpty, power)

    let np = try await client.nowPlaying()
    check("nowPlaying", np.state != .unknown, "\(np.state) \(np.title) — \(np.artist) [\(np.format.badge)] \(Int(np.positionSec))/\(Int(np.durationSec)) s")

    let sound = try await client.soundSettings()
    check("soundSettings", !sound.isEmpty && sound.allSatisfy { !$0.currentValue.isEmpty },
          sound.map { "\($0.target)=\($0.currentValue)" }.joined(separator: " "))

    let volume = try await client.volumeInfo()
    check("volumeInfo", true, volume.isAdjustable ? "volume \(volume.volume)/\(volume.maxVolume)" : "no amplifier (fixed output)")

    let sleep = try await client.sleepTimer()
    check("sleepTimer", !sleep.choicesSec.isEmpty, sleep.isOn ? "on, \(sleep.remainingSec) s left" : "off; choices \(sleep.choicesSec)")

    let (favs, t1) = try await timed { try await library.favorites() }
    check("favorites", true, "\(favs.count) tracks (\(String(format: "%.2f", t1)) s)" + (favs.first.map { ", e.g. \($0.format.badge)" } ?? ""))

    if let albumID = np.albumID {
        do {
            let (tracks, t2) = try await timed { try await library.albumTracks(albumID) }
            check("albumTracks(\(albumID))", !tracks.isEmpty && tracks.allSatisfy { !$0.name.isEmpty },
                  "\(tracks.count) tracks (\(String(format: "%.2f", t2)) s), first: \(tracks.first?.name ?? "-") [\(tracks.first?.format.badge ?? "")]")
        } catch {
            // tools/mock_hap.py reports the track id as the album id; a real player does not.
            print("note albumTracks(\(albumID)): \(error.localizedDescription)")
        }
    }

    if let cover = np.coverArtURL {
        let (data, t3) = try await timed { try await connection.getData(connection.localize(cover)) }
        check("cover art", data.count > 100, "\(data.count) bytes (\(String(format: "%.2f", t3)) s)")
    }

    if withRoots {
        print("… root listings: each can take minutes on a large library")
        let (pls, t4) = try await timed { try await library.playlists() }
        check("playlists", pls.contains { $0.id == -1 }, "\(pls.count) incl. automatic (\(String(format: "%.1f", t4)) s)")
        let (albums, t5) = try await timed { try await library.allAlbums() }
        check("albums", !albums.isEmpty, "\(albums.count) (\(String(format: "%.1f", t5)) s)")
        let (artists, t6) = try await timed { try await library.allArtists() }
        check("artists", !artists.isEmpty, "\(artists.count) (\(String(format: "%.1f", t6)) s)")
    }

    if withDiscovery {
        let bonjour = await PlayerDiscovery.bonjourHosts()
        print("bonjour candidates: \(bonjour)")
        let ssdp = await PlayerDiscovery.ssdpSearch()
        print("ssdp HAPs: \(ssdp)")
        print("subnets: \(PlayerDiscovery.localSubnetPrefixes())")
    }

    let peak = await connection.gate.peakInFlight
    check("serialised", peak == 1, "peak requests in flight: \(peak)")
} catch {
    check("call", false, "\(error.localizedDescription)")
}

print(failures == 0 ? "all good" : "\(failures) failure(s)")
exit(failures == 0 ? 0 : 1)
