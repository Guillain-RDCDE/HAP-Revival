import Darwin
import Foundation
import os

/// Timing marks for the timed scenarios (`Tools/time_scenario.sh`).
///
/// Off unless the app is launched with `-HAPPerf`: then every mark is printed
/// as `PERF <ms since launch> <what>` on stdout, and the memory footprint is
/// sampled every second (`PERF … mem <MB> peak <MB>`). Nothing is kept.
enum Perf {
    static let enabled = ProcessInfo.processInfo.arguments.contains("-HAPPerf")
    private static let start = ContinuousClock.now
    private static let state = OSAllocatedUnfairLock(initialState: (marks: Set<String>(), peak: 0.0, covers: 0))

    static var elapsedMS: Int {
        let d = ContinuousClock.now - start
        return Int(d.components.seconds * 1000 + d.components.attoseconds / 1_000_000_000_000_000)
    }

    static func mark(_ what: @autoclosure () -> String) {
        guard enabled else { return }
        print("PERF \(elapsedMS) \(what())")
        fflush(stdout)
    }

    /// Only the first time `key` is seen.
    static func once(_ key: String, _ what: @autoclosure () -> String = "") {
        guard enabled else { return }
        let first = state.withLock { $0.marks.insert(key).inserted }
        if first { mark(what().isEmpty ? key : "\(key) \(what())") }
    }

    /// Covers that reached the screen, counted: marks the 1st, 10th and 50th.
    static func coverShown(fromNetwork: Bool) {
        guard enabled else { return }
        let n = state.withLock { s -> Int in s.covers += 1; return s.covers }
        if [1, 10, 50].contains(n) { mark("covers.shown \(n)") }
    }

    /// Albums whose real cover reached the screen (for the scroll scenario).
    @MainActor static var shownAlbums = Set<Int>()

    static func startMemorySampler() {
        guard enabled else { return }
        mark("launch")
        Thread.detachNewThread {
            while true {
                let mb = footprintMB()
                let peak = state.withLock { s -> Double in s.peak = max(s.peak, mb); return s.peak }
                print("PERF \(elapsedMS) mem \(Int(mb)) peak \(Int(peak))")
                fflush(stdout)
                Thread.sleep(forTimeInterval: 1)
            }
        }
    }

    static func footprintMB() -> Double {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
            }
        }
        return kr == KERN_SUCCESS ? Double(info.phys_footprint) / 1_048_576 : 0
    }
}
