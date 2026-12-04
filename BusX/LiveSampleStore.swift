import Foundation
import SwiftUI

@MainActor
final class LiveSampleStore: ObservableObject {
    static let sampleRoutes = ["60", "61", "63", "101", "D1001"]
    static let sampleStop = "平水开发区"
    // Verified forward direction IDs. Reverse IDs are resolved from the live API.
    private static let seeds = [
        ("60", "57597861532"),
        ("61", "57597861536"),
        ("63", "57597861540"),
        ("101", "57597861866"),
        ("D1001", "0575169646716")
    ]

    private struct Entry {
        let route: String
        let line: TransitAPI.Line
        let stations: [TransitAPI.Station]
        let stop: TransitAPI.Station
    }

    @Published private(set) var routes: [BusRoute] = []
    @Published private(set) var status = "正在连接"
    private var entries: [Entry] = []
    private var vehicles: [String: [TransitAPI.Vehicle]] = [:]
    private var refreshedAt: Date?
    private var unavailable = Set<String>()

    private func api() throws -> TransitAPI {
        // Only the explicitly marked private sample build supplies the demo URL.
        guard let resource = Bundle.main.url(forResource: "SampleEndpoint", withExtension: "plist"),
              let data = try? Data(contentsOf: resource),
              let config = (try? PropertyListSerialization.propertyList(from: data, options: [], format: nil)) as? [String: String],
              let value = config["endpoint"], let url = URL(string: value), !value.isEmpty else {
            throw TransitAPI.Failure.invalidEndpoint
        }
        return try TransitAPI(baseURL: url)
    }

    private func entry(_ detail: TransitAPI.Detail, route: String) -> Entry? {
        guard let line = detail.line, let stations = detail.stations,
              let stop = stations.first(where: { $0.sn == Self.sampleStop }),
              stop.order > 0, !stop.sId.isEmpty else { return nil }
        return Entry(route: route, line: line, stations: stations, stop: stop)
    }

    private func loadMissing(using api: TransitAPI) async {
        for (name, forwardID) in Self.seeds {
            if Task.isCancelled { return }
            if entries.filter({ $0.route == name }).count == 2 { continue }
            do {
                let forward = try await api.detail(lineID: forwardID)
                try Task.checkCancellation()
                if let first = entry(forward, route: name) { insert(first) }
                if let reverseID = forward.reverseDirection?.lineId, reverseID != forwardID {
                    try await Task.sleep(nanoseconds: 700_000_000)
                    let reverse = try await api.detail(lineID: reverseID)
                    try Task.checkCancellation()
                    if let second = entry(reverse, route: name) { insert(second) }
                }
            } catch {
                if Task.isCancelled { return }
            }
            publish(now: Date())
            try? await Task.sleep(nanoseconds: 700_000_000)
        }
    }

    private func insert(_ entry: Entry) {
        entries.removeAll { $0.line.lineId == entry.line.lineId }
        entries.append(entry)
    }

    private func refresh(using api: TransitAPI) async {
        var newVehicles: [String: [TransitAPI.Vehicle]] = [:]
        var errors = Set(entries.map { $0.line.lineId })
        // Two bounded batches rather than one request per direction.
        for start in stride(from: 0, to: entries.count, by: 5) {
            if Task.isCancelled { return }
            let group = Array(entries[start..<min(start + 5, entries.count)])
            do {
                let result = try await api.refresh(pairs: group.map { (lineID: $0.line.lineId, stop: $0.stop) })
                try Task.checkCancellation()
                let allowed = Set(group.map { $0.line.lineId })
                for line in result.lines where allowed.contains(line.line.lineId) {
                    newVehicles[line.line.lineId] = line.buses ?? []
                    errors.remove(line.line.lineId)
                }
            } catch {
                if Task.isCancelled { return }
            }
            if start + 5 < entries.count { try? await Task.sleep(nanoseconds: 700_000_000) }
        }
        if Task.isCancelled { return }
        vehicles = newVehicles
        unavailable = errors
        refreshedAt = Date()
        status = entries.isEmpty ? "线路加载失败" :
            (errors.isEmpty && entries.count == 10 ? "实时样例" : "部分数据不可用")
        publish(now: Date())
    }

    private func publish(now: Date) {
        let fresh = refreshedAt.map { now.timeIntervalSince($0) <= 90 } ?? false
        routes = Self.sampleRoutes.compactMap { name in
            let directions = entries.filter { $0.route == name }.sorted {
                ($0.line.direction ?? 0) < ($1.line.direction ?? 0)
            }.map { entry in
                let id = entry.line.lineId
                let estimates = fresh ? (vehicles[id] ?? []).compactMap { bus -> Int? in
                    guard let eta = bus.eta else { return nil }
                    // Absolute timestamps allow expiry and countdown between refreshes.
                    guard eta.arrivalTime != nil, eta.arrivalTime != -1 else { return nil }
                    return eta.secondsRemaining(at: now)
                }.sorted() : []
                let state: String
                if unavailable.contains(id) { state = "更新失败" }
                else if !fresh { state = "等待实时数据" }
                else if estimates.isEmpty { state = "暂无到站预测" }
                else { state = "预计到站" }
                func minutes(_ index: Int) -> Int? {
                    guard estimates.indices.contains(index) else { return nil }
                    return Int(ceil(Double(estimates[index]) / 60))
                }
                return Direction(id: id, destination: entry.line.endSn ?? "终点待确认",
                    first: entry.line.firstTime ?? "—", last: entry.line.lastTime ?? "—",
                    interval: "—", station: entry.stop.sn, distance: nil, walk: nil,
                    arrival: minutes(0), remaining: nil, next: minutes(1), nextRemaining: nil,
                    stops: entry.stations.map { $0.sn }, arrivalStatus: state)
            }
            return directions.isEmpty ? nil : BusRoute(id: name, directions: directions)
        }
    }

    func run() async {
        // A restarted foreground task must not reuse a countdown from the background.
        vehicles = [:]
        refreshedAt = nil
        unavailable = []
        publish(now: Date())
        status = "正在更新"
        do {
            let api = try api()
            while !Task.isCancelled {
                if entries.count < 10 {
                    status = "加载线路"
                    await loadMissing(using: api)
                }
                if Task.isCancelled { return }
                await refresh(using: api)
                for _ in 0..<6 {
                    try await Task.sleep(nanoseconds: 10_000_000_000)
                    publish(now: Date())
                }
            }
        } catch is CancellationError {
            // The scene is inactive; no background polling.
        } catch {
            if Task.isCancelled { return }
            status = "连接未配置"
            vehicles = [:]
            refreshedAt = nil
            publish(now: Date())
        }
    }
}
