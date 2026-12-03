import HAPKit
import UIKit
import UserNotifications

/// "Download all now", continued while the app is closed.
///
/// In front, covers come through the app's own request line (`ArtworkPrefetcher`),
/// so a tap always goes first. When the app leaves the screen, the rest is
/// handed to a background `URLSession`: the system's transfer daemon goes on
/// downloading while the app is suspended or the iPhone locked.
///
/// - One request at a time for the player: `httpMaximumConnectionsPerHost = 1`,
///   and the work is handed over in small batches (`batchSize`). When a batch
///   is done the system wakes the app for a moment; the originals are
///   downsampled to the stored sizes (180, 400, 1400 px) and deleted, and the
///   next batch is handed over.
/// - Originals wait in a staging folder only until processed (at the wake-up,
///   at the next launch or return to the front); none is kept after.
/// - Back in front, nothing new is handed to the daemon: the in-app line takes
///   over, after the few downloads already given to the daemon have finished,
///   so the player is never asked twice at once for long, nor twice for a cover.
/// Debug builds only: what the background session did, in a file (the system
/// relaunches the app for it without a console).
nonisolated func coversTrace(_ text: String) {
    #if DEBUG
    let url = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        .appendingPathComponent("covers-trace.txt")
    let line = "\(Date().formatted(date: .omitted, time: .standard)) \(UIApplication.shared.applicationState.rawValue) \(text)\n"
    if let h = try? FileHandle(forWritingTo: url) {
        h.seekToEndOfFile(); h.write(Data(line.utf8)); try? h.close()
    } else {
        try? line.write(to: url, atomically: true, encoding: .utf8)
    }
    #endif
}

@MainActor
final class BackgroundCovers: NSObject {
    static let shared = BackgroundCovers()
    static let sessionID = "us.poulpe.haprevival.covers.background"
    /// While the app is awake in the background: small batches, chained at once.
    static let batchSize = 12
    /// When the app is about to be suspended: a longer batch for the daemon
    /// alone (it sends them one by one; iOS wakes the app at its end).
    static let suspendedBatchSize = 120
    private static let wantedKey = "covers.downloadAll"

    /// Set by the app delegate when the system wakes the app for this session.
    var eventsCompletion: (() -> Void)?

    /// The person asked for every cover (kept across launches until done).
    var isWanted: Bool {
        get { UserDefaults.standard.bool(forKey: Self.wantedKey) }
        set { UserDefaults.standard.set(newValue, forKey: Self.wantedKey) }
    }

    private(set) var inFlight = 0
    private var observing = false
    private lazy var session: URLSession = {
        let config = URLSessionConfiguration.background(withIdentifier: Self.sessionID)
        config.isDiscretionary = false
        config.sessionSendsLaunchEvents = true
        config.httpMaximumConnectionsPerHost = 1
        config.allowsCellularAccess = false
        // A dead host must not keep tasks waiting for hours.
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 15 * 60
        return URLSession(configuration: config, delegate: self, delegateQueue: nil)
    }()

    let staging: URL = {
        let url = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("HAPCovers-staging", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }()

    /// Reconnect to the session (a relaunch for its events, or a normal launch),
    /// and take the covers back in hand whenever the app comes to the front.
    func reconnect() {
        if !observing {
            observing = true
            NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
                MainActor.assumeIsolated {
                    // Back in front: the app's own line takes over. What the daemon has not
                    // sent yet is cancelled, so the player is not asked by two at once.
                    Task {
                        await BackgroundCovers.shared.cancelAll()
                        AppModel.shared.catalog.startCoverPrefetch()
                    }
                }
            }
        }
        session.getAllTasks { tasks in
            Task { @MainActor in self.inFlight = tasks.count }
        }
    }

    // MARK: Handing over

    /// The app leaves the screen: give the daemon the next batch of missing covers.
    func handOver(_ urls: [URL]) async {
        let size = UIApplication.shared.backgroundTimeRemaining < 15 ? Self.suspendedBatchSize : Self.batchSize
        guard isWanted, await !ArtworkStore.shared.availability.isPaused else { return }
        let tasks = await session.allTasks.filter { $0.state == .running }
        inFlight = tasks.count
        guard tasks.isEmpty else { return }  // a batch is still running: its end hands over the next
        let pending = Set(stagedNames())
        var batch: [URL] = []
        for url in urls where batch.count < size {
            if pending.contains(Self.stagedName(url)) { continue }
            if await ArtworkStore.shared.cache.isOnDisk(url, .grid) { continue }
            batch.append(url)
        }
        guard !batch.isEmpty else { return }
        for url in batch {
            let task = session.downloadTask(with: url)
            task.taskDescription = url.absoluteString
            task.resume()
        }
        inFlight = batch.count
        Perf.mark("covers.background handed over \(batch.count)")
        coversTrace("handed over \(batch.count)")
    }

    /// The player went away: cancel what the daemon still has (only one at most is on the wire).
    func cancelAll() async {
        let tasks = await session.allTasks
        for t in tasks { t.cancel() }
        if !tasks.isEmpty { coversTrace("cancelled \(tasks.count)") }
        inFlight = 0
    }

    /// Back in front: is the daemon still busy with a batch?
    func daemonIsBusy() async -> Bool { (await session.allTasks).contains { $0.state == .running } }

    // MARK: Processing

    nonisolated static func stagedName(_ url: URL) -> String { ArtworkCache.key(for: url) + ".cover" }

    private func stagedNames() -> [String] {
        (try? FileManager.default.contentsOfDirectory(atPath: staging.path)) ?? []
    }

    /// Downsample every staged original into the cache, then delete it.
    @discardableResult
    func processStaged() async -> Int {
        let files = (try? FileManager.default.contentsOfDirectory(at: staging, includingPropertiesForKeys: nil)) ?? []
        var done = 0
        for file in files where file.pathExtension == "cover" {
            let urlFile = file.appendingPathExtension("url")
            defer {
                try? FileManager.default.removeItem(at: file)
                try? FileManager.default.removeItem(at: urlFile)
            }
            guard let text = try? String(contentsOf: urlFile, encoding: .utf8), let url = URL(string: text),
                  let data = try? Data(contentsOf: file) else { continue }
            if await ArtworkStore.shared.cache.ingest(data, for: url) { done += 1 }
        }
        if done > 0 { Perf.mark("covers.background processed \(done)") }
        coversTrace("processed \(done) of \(files.count / 2)")
        return done
    }

    // MARK: The end

    /// Ask, at the moment the person starts the download, whether they want to
    /// be told when it is over (never at launch).
    func askForNotificationPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    func notifyAllReady() {
        guard isWanted else { return }
        isWanted = false
        let content = UNMutableNotificationContent()
        content.title = String(localized: "covers.ready.title")
        content.body = String(localized: "covers.ready.body")
        let request = UNNotificationRequest(identifier: "covers.ready", content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
    }
}

extension BackgroundCovers: URLSessionDownloadDelegate {
    /// The file must be moved before this returns: into staging, with its URL beside it.
    nonisolated func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        guard let text = downloadTask.taskDescription, let url = URL(string: text),
              (downloadTask.response as? HTTPURLResponse)?.statusCode == 200 else { return }
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("HAPCovers-staging", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let dest = dir.appendingPathComponent(BackgroundCovers.stagedName(url))
        try? FileManager.default.removeItem(at: dest)
        try? FileManager.default.moveItem(at: location, to: dest)
        try? text.write(to: dest.appendingPathExtension("url"), atomically: true, encoding: .utf8)
        Task { @MainActor in coversTrace("downloaded \(url.lastPathComponent)") }
    }

    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let error {
            let unreachable = (error as? URLError).map {
                [.timedOut, .cannotConnectToHost, .networkConnectionLost, .notConnectedToInternet, .cannotFindHost].contains($0.code)
            } ?? false
            Task { @MainActor in
                coversTrace("error \(error.localizedDescription)")
                if unreachable { await ArtworkStore.shared.availability.unreachable() }
            }
        } else {
            Task { await ArtworkStore.shared.availability.answered() }
        }
        session.getAllTasks { all in
            // The task completing is still listed: count the others still running.
            let remaining = all.filter { $0.taskIdentifier != task.taskIdentifier && $0.state == .running }
            Task { @MainActor in
                self.inFlight = remaining.count
                // The batch is over while the app is still running (in front, or
                // not yet suspended): process it and hand over the next one now.
                // When the app was suspended, urlSessionDidFinishEvents does this.
                guard remaining.isEmpty, self.eventsCompletion == nil else { return }
                await self.batchOver()
            }
        }
    }

    /// Process the batch's originals, then (if the app is still away) hand over the next.
    func batchOver() async {
        let token = UIApplication.shared.beginBackgroundTask(withName: "covers") {}
        await processStaged()
        await AppModel.shared.catalog.coverBatchFinished()
        await stayAwakeForTheBatch()
        UIApplication.shared.endBackgroundTask(token)
    }

    /// While iOS grants a little background time, stay awake until the batch
    /// handed over is done, so its end chains straight to the next one. Once
    /// the time is up the app is suspended; the daemon goes on, and iOS wakes
    /// the app when the batch is over (`handleEventsForBackgroundURLSession`).
    func stayAwakeForTheBatch() async {
        guard UIApplication.shared.applicationState == .background else { return }
        while await daemonIsBusy(), UIApplication.shared.backgroundTimeRemaining > 5 {
            try? await Task.sleep(for: .milliseconds(500))
        }
    }

    /// The batch is over (the app was woken for it): process, hand over the next, then let iOS suspend us.
    nonisolated func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        Task { @MainActor in
            coversTrace("events finished")
            await self.batchOver()
            let completion = self.eventsCompletion
            self.eventsCompletion = nil
            completion?()
        }
    }
}

/// The system's wake-up for the background session's events.
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(
        _ application: UIApplication, handleEventsForBackgroundURLSession identifier: String,
        completionHandler: @escaping () -> Void
    ) {
        guard identifier == BackgroundCovers.sessionID else { completionHandler(); return }
        MainActor.assumeIsolated {
            coversTrace("woken for session events")
            BackgroundCovers.shared.eventsCompletion = completionHandler
            BackgroundCovers.shared.reconnect()
        }
    }
}
