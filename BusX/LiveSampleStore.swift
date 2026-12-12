import Foundation
import SwiftUI
import CoreLocation

@MainActor
final class LiveSampleStore: ObservableObject {
    static let sampleRoutes = ["60", "101", "D1001", "61", "63"]
    static let sampleStop = "平水开发区"
    private static let seeds = [
        "60": "57597861532", "61": "57597861536", "63": "57597861540",
        "101": "57597861866", "D1001": "0575169646716"
    ]
    private struct Snapshot {
        let station: String
        let order: Int
        let time: Date
        let buses: [TransitAPI.Vehicle]
        let historicalReference: [Date]?
        let arrivalStatus: String?
    }
    @Published private(set) var routes: [BusRoute] = []
    @Published private(set) var status = "正在连接"
    @Published private(set) var stationTitle = "平水开发区站（样例）"
    @Published private(set) var directory: [TransitAPI.SearchLine] = []
    @Published private(set) var catalogRevision = 0
    private let fusionMode: Bool
    private let preferChelaile: Bool
    var usesFusionCatalogue: Bool { fusionMode }
    private var overrideKey: String { fusionMode ? "busx-fusion-station-overrides-v1" : "busx-station-overrides-v1" }
    private var cache: TransitStaticCache
    private var catalog: [String: [TransitAPI.Detail]] = [:]
    private var warmFailures: [String: Date] = [:]
    private var activeKeys: Set<String> = []

    init(preferChelaile: Bool = false) {
        self.preferChelaile = preferChelaile
        fusionMode = !preferChelaile && !(Self.configuration()["fusion_endpoint"] ?? "").isEmpty
        let loaded = TransitStaticCache.load(fusion: fusionMode)
        cache = loaded
        directory = loaded.directory
        catalog = loaded.routes.mapValues { $0.map { $0.detail } }
        overrides = UserDefaults.standard.dictionary(forKey: overrideKey) as? [String: String] ?? [:]
        publish(now: Date())
    }

    private func record(_ pair: [TransitAPI.Detail], key: String) {
        let rows = pair.compactMap(TransitStaticCache.Route.init)
        guard !rows.isEmpty else { return }
        catalog[key] = rows.map { $0.detail }
        cache.routes[key] = rows
        cache.updated[key] = Date().timeIntervalSince1970
        cache.save(fusion: fusionMode)
        publish(now: Date())
        catalogRevision += 1
    }

    func warm(followed: Set<String>) async {
        guard let api = try? api() else { return }
        let now = Date()
        if fusionMode && (directory.isEmpty || now.timeIntervalSince1970 - cache.directoryUpdated > 86400) {
            if let lines = try? await api.fusionDirectory(), !Task.isCancelled {
                cache.directory = lines
                cache.directoryUpdated = now.timeIntervalSince1970
                directory = lines
                cache.save(fusion: true)
            }
        }
        let keys = Self.sampleRoutes.filter { followed.contains($0) } + followed.subtracting(Self.sampleRoutes).sorted()
        for key in keys {
            if Task.isCancelled { return }
            let age = now.timeIntervalSince1970 - (cache.updated[key] ?? 0)
            if catalog[key] != nil && age < 86400 { continue }
            if let failure = warmFailures[key], now.timeIntervalSince(failure) < 180 { continue }
            guard let id = Self.seeds[key] ?? key.split(separator: "|", maxSplits: 1).last.map(String.init) else { continue }
            do {
                let pair = try await details(for: id, using: api, legacy: fusionMode && !id.hasPrefix("line:"))
                try Task.checkCancellation()
                record(pair, key: key)
                warmFailures.removeValue(forKey: key)
            } catch {
                if Task.isCancelled { return }
                warmFailures[key] = Date()
            }
            try? await Task.sleep(nanoseconds: 500_000_000)
        }
    }

    func localLookup(_ keyword: String) -> TransitAPI.SearchResponse {
        let term = Self.normalized(keyword).lowercased()
        let lines = directory.filter { line in
            line.name.lowercased().contains(term) ||
            (line.directions ?? []).contains { ($0.startSn + $0.endSn).lowercased().contains(term) }
        }
        return TransitAPI.SearchResponse(lines: lines, stations: nil)
    }

    private func rememberDirectory(_ lines: [TransitAPI.SearchLine]) {
        cache.mergeDirectory(lines)
        directory = cache.directory
        cache.save(fusion: fusionMode)
    }
    private var snapshots: [String: Snapshot] = [:]
    private var errors = Set<String>()
    private var fix: CLLocation?
    private var overrides: [String: String] = [:]
    private var generation = UUID()

    private static func configuration() -> [String: String] {
        guard let resource = Bundle.main.url(forResource: "SampleEndpoint", withExtension: "plist"),
              let data = try? Data(contentsOf: resource),
              let config = (try? PropertyListSerialization.propertyList(from: data, options: [], format: nil)) as? [String: String] else { return [:] }
        return config
    }

    func api() throws -> TransitAPI {
        let config = Self.configuration()
        guard let value = config[fusionMode ? "fusion_endpoint" : "endpoint"],
              let url = URL(string: value), !value.isEmpty else {
            throw TransitAPI.Failure.invalidEndpoint
        }
        let historyURL = preferChelaile ? config["fusion_endpoint"].flatMap(URL.init(string:)) : nil
        return try TransitAPI(baseURL: url, fusionMode: fusionMode, referenceBaseURL: historyURL)
    }

    static func name(_ key: String) -> String {
        String(key.split(separator: "|", maxSplits: 1).first ?? Substring(key))
    }

    private func details(for lineID: String, using api: TransitAPI, legacy: Bool = false) async throws -> [TransitAPI.Detail] {
        let forward = try await api.detail(lineID: lineID, legacy: legacy)
        try Task.checkCancellation()
        var pair = [forward]
        if let reverse = forward.reverseDirection?.lineId, reverse != forward.line?.lineId {
            try await Task.sleep(nanoseconds: 400_000_000)
            do {
                let other = try await api.detail(lineID: reverse)
                try Task.checkCancellation()
                if !api.fusionMode || other.line?.catalogId == forward.line?.catalogId {
                    pair.append(other)
                }
            } catch {
                try Task.checkCancellation()
                // A missing reverse direction must not invalidate a verified forward route.
                NSLog("BusX reverse direction unavailable: %@", String(describing: error))
            }
        }
        return pair
    }

    func loadRoute(lineID: String, label: String) async throws -> String {
        if let key = catalog.first(where: { $0.value.contains { $0.line?.lineId == lineID } })?.key {
            return key
        }
        let pair = try await details(for: lineID, using: api())
        let ids = pair.compactMap { $0.line?.lineId }.sorted()
        guard let first = ids.first else { throw TransitAPI.Failure.emptyLine }
        let key: String
        if fusionMode {
            let sourceIDs = Set(pair.compactMap { $0.line?.legacySourceId })
            let group = pair.first?.line?.catalogId
            let stored = UserDefaults.standard.string(forKey: "pingshuiSampleFollowedRoutes") ?? Self.sampleRoutes.joined(separator: ",")
            let oldKeys = stored.split(separator: ",").map(String.init).sorted()
            let existing = oldKeys.first { old in
                let id = Self.seeds[old] ?? old.split(separator: "|", maxSplits: 1).last.map(String.init)
                return id.map { sourceIDs.contains($0) || $0 == group } ?? false
            }
            key = existing ?? (Self.normalized(label) + "|" + (group ?? first))
        } else {
            key = Self.seeds.first(where: { ids.contains($0.value) })?.key ??
                Self.normalized(label) + "|" + first
        }
        // Retain previously loaded directions in the same route group.
        let prior = (catalog[key] ?? []).filter { old in
            guard let id = old.line?.lineId else { return false }
            return !ids.contains(id) && (fusionMode
                ? old.line?.catalogId == pair.first?.line?.catalogId
                : id == pair.first?.reverseDirection?.lineId)
        }
        record(pair + prior, key: key)
        return key
    }

    static func normalized(_ value: String) -> String {
        let s = value.trimmingCharacters(in: .whitespacesAndNewlines)
        return s.hasSuffix("路") ? String(s.dropLast()) : s
    }

    private func restore(_ key: String, using api: TransitAPI) async throws {
        if catalog[key] != nil { return }
        let id = Self.seeds[key] ?? key.split(separator: "|", maxSplits: 1).last.map(String.init)
        guard let id, !id.isEmpty else { throw TransitAPI.Failure.emptyLine }
        let pair = try await details(for: id, using: api, legacy: fusionMode && !id.hasPrefix("line:"))
        try Task.checkCancellation()
        catalog[key] = pair
    }

    static func distance(_ station: TransitAPI.Station, from fix: CLLocation) -> Double? {
        guard let lat = station.wgsLat, let lng = station.wgsLng,
              lat.isFinite, lng.isFinite, (-90...90).contains(lat), (-180...180).contains(lng) else { return nil }
        return fix.distance(from: CLLocation(latitude: lat, longitude: lng))
    }

    // The two directions are matched independently using their own station ID and order.
    // Never infer the road side or pair by identical station names.
    static func nearest(_ stations: [TransitAPI.Station], from fix: CLLocation, maximum: Double = 1500) -> TransitAPI.Station? {
        guard fix.horizontalAccuracy >= 0, fix.horizontalAccuracy <= 1500,
              CLLocationCoordinate2DIsValid(fix.coordinate) else { return nil }
        return stations.compactMap { s -> (TransitAPI.Station, Double)? in
            guard s.order > 0, !s.sId.isEmpty, let meters = distance(s, from: fix), meters <= maximum else { return nil }
            return (s, meters)
        }.min { a, b in a.1 == b.1 ? a.0.order < b.0.order : a.1 < b.1 }?.0
    }

    private func stop(for detail: TransitAPI.Detail) -> TransitAPI.Station? {
        let stations = detail.stations ?? []
        if let id = detail.line?.lineId, let selected = overrides[id],
           let station = stations.first(where: { $0.id == selected }) { return station }
        if let fix { return Self.nearest(stations, from: fix) }
        return stations.first { $0.sn == Self.sampleStop && $0.order > 0 && !$0.sId.isEmpty }
    }

    func selectedStop(lineID: String) -> TransitAPI.Station? {
        guard let detail = catalog.values.flatMap({ $0 }).first(where: { $0.line?.lineId == lineID }) else { return nil }
        return stop(for: detail)
    }

    func chooseStation(lineID: String, station: TransitAPI.Station?) {
        overrides[lineID] = station?.id
        UserDefaults.standard.set(overrides, forKey: overrideKey)
        snapshots.removeValue(forKey: lineID)
        errors.remove(lineID)
        publish(now: Date())
    }

    private func seconds(_ eta: TransitAPI.ETA, observed: Date, now: Date) -> Int? {
        if let timestamp = eta.arrivalTime, timestamp >= 0 {
            return eta.secondsRemaining(at: now)
        }
        guard let travel = eta.travelTime, (0...86400).contains(travel) else { return nil }
        let value = Double(travel) - max(0, now.timeIntervalSince(observed))
        return value >= 0 ? Int(ceil(value)) : nil
    }

    private func direction(_ detail: TransitAPI.Detail, now: Date) -> Direction? {
        guard let line = detail.line else { return nil }
        let stop = stop(for: detail)
        let snapshot = snapshots[line.lineId]
        let fresh = snapshot.map { value in
            now.timeIntervalSince(value.time) <= 60 && value.station == stop?.sId && value.order == stop?.order
        } ?? false
        let buses = fresh ? (snapshot?.buses ?? []) : []
        let estimates = buses.compactMap { bus -> Int? in
            guard let eta = bus.eta, let snapshot else { return nil }
            return seconds(eta, observed: snapshot.time, now: now)
        }.sorted()
        let refs = fresh ? TransitAPI.referenceMinutes(snapshot?.historicalReference ?? [], at: now) : []
        let useReference = estimates.isEmpty && !refs.isEmpty
                func minutes(_ i: Int) -> Int? {
            estimates.indices.contains(i) ? Int(ceil(Double(estimates[i]) / 60)) : nil
        }
        let state = stop == nil ? "未匹配站台" :
            (errors.contains(line.lineId) ? "更新失败" :
                (!fresh || snapshot?.arrivalStatus == "refresh_pending" ? "等待实时数据" : useReference ? "昨日参考" : (estimates.isEmpty ? "暂无到站预测" : "预计到站")))
        let distance = fix.flatMap { point in stop.flatMap { Self.distance($0, from: point) } }.map { Int($0.rounded()) }
        return Direction(id: line.lineId, destination: line.endSn ?? "终点待确认",
            first: line.firstTime ?? "—", last: line.lastTime ?? "—", fare: line.price ?? "—",
            station: stop?.sn ?? "未匹配站台", stationID: stop?.sId, stationOrder: stop?.order,
            distance: distance, arrival: minutes(0), next: minutes(1), stations: detail.stations ?? [],
            vehicleOrders: Array(Set(buses.compactMap { $0.order })).sorted(), arrivalStatus: state, referenceMinutes: useReference ? Array(refs.prefix(2)) : [])
    }

    private func publish(now: Date) {
        let keys = Self.sampleRoutes.filter { catalog[$0] != nil } + catalog.keys.filter { !Self.sampleRoutes.contains($0) }.sorted()
        routes = keys.compactMap { key in
            let directions = (catalog[key] ?? []).sorted {
                ($0.line?.direction ?? 0) < ($1.line?.direction ?? 0)
            }.compactMap { direction($0, now: now) }
            return directions.isEmpty ? nil : BusRoute(id: key, directions: directions,
                originalName: catalog[key]?.first?.line?.name)
        }
    }

    private func refresh(using api: TransitAPI, keys: Set<String>, token: UUID) async {
        let pairs: [(lineID: String, stop: TransitAPI.Station)] = keys.sorted().flatMap { key in
            (catalog[key] ?? []).compactMap { detail in
                guard let id = detail.line?.lineId, let stop = stop(for: detail) else { return nil }
                return (lineID: id, stop: stop)
            }
        }
        for start in stride(from: 0, to: pairs.count, by: 5) {
            if Task.isCancelled || generation != token { return }
            let group = Array(pairs[start..<min(start + 5, pairs.count)])
            do {
                let response = try await api.refresh(pairs: group, includeReference: true)
                try Task.checkCancellation()
                guard generation == token else { return }
                let received = Date()
                for pair in group {
                    // A manually selected stop may have changed while the request was in flight.
                    guard selectedStop(lineID: pair.lineID)?.id == pair.stop.id else { continue }
                    if let row = response.lines.first(where: { $0.line.lineId == pair.lineID }) {
                        snapshots[pair.lineID] = Snapshot(station: pair.stop.sId, order: pair.stop.order, time: received, buses: row.buses ?? [], historicalReference: row.historicalReference, arrivalStatus: row.arrivalStatus)
                        errors.remove(pair.lineID)
                    } else {
                        snapshots.removeValue(forKey: pair.lineID)
                        errors.insert(pair.lineID)
                    }
                }
            } catch {
                if Task.isCancelled || generation != token { return }
                for pair in group {
                    snapshots.removeValue(forKey: pair.lineID)
                    errors.insert(pair.lineID)
                }
            }
            publish(now: Date())
            if start + 5 < pairs.count { try? await Task.sleep(nanoseconds: 700_000_000) }
        }
        guard !Task.isCancelled, generation == token else { return }
        status = keys.isEmpty ? "暂无关注线路" : pairs.isEmpty ? "附近无匹配站台" :
            (keys.allSatisfy { catalog[$0] != nil } && errors.intersection(Set(pairs.map { $0.lineID })).isEmpty ? (fusionMode ? "公交到站参考" : "实时公交") : "部分数据暂不可用")
    }

    func updateLocation(_ location: CLLocation?) {
        fix = location
        publish(now: Date())
    }

    func run(location: CLLocation?, followed: Set<String>) async {
        let token = UUID()
        generation = token
        fix = location
        activeKeys = followed
        snapshots = snapshots.filter { Date().timeIntervalSince($0.value.time) <= 60 }
        errors = []
        stationTitle = location == nil ? "平水开发区站（样例）" : "按方向匹配站台"
        status = "正在更新"
        publish(now: Date())
        do {
            let api = try api()
            while !Task.isCancelled && generation == token {
                await refresh(using: api, keys: followed, token: token)
                for _ in 0..<4 {
                    try await Task.sleep(nanoseconds: 5_000_000_000)
                    guard generation == token else { return }
                    publish(now: Date())
                }
            }
        } catch is CancellationError {
        } catch {
            if generation == token && !Task.isCancelled { status = "连接未配置" }
        }
    }

    // A detail page can refresh its own selected station without polling all unrelated routes.
    func refreshDirection(lineID: String, station: TransitAPI.Station) async throws -> TransitAPI.Realtime {
        let api = try api()
        return try await api.boardingReference(lineID: lineID, stop: station)
    }

    func currentDetail(lineID: String) async throws -> TransitAPI.Detail {
        let api = try api()
        let detail = try await api.detail(lineID: lineID, includeLive: true)
        if fusionMode, let old = catalog.values.flatMap({ $0 }).first(where: { $0.line?.lineId == lineID }) {
            guard old.stations?.map({ $0.id }) == detail.stations?.map({ $0.id }) else {
                throw TransitAPI.Failure.mismatchedLine
            }
        }
        return detail
    }

    func lookup(_ keyword: String) async throws -> TransitAPI.SearchResponse {
        let service = try api()
        let primary = try await service.search(keyword)
        try Task.checkCancellation()
        rememberDirectory(primary.lines)
        return primary
    }

    func nearby(_ point: CLLocation) async throws -> [TransitAPI.NearbyStop] {
        // Send a coarsened position only for the explicitly requested nearby-stop feature.
        let lat = (point.coordinate.latitude * 1000).rounded() / 1000
        let lng = (point.coordinate.longitude * 1000).rounded() / 1000
        return try await api().nearby(latitude: lat, longitude: lng, limit: 10).stops.filter { $0.isSubway != true }
    }

    func platforms(physicalID: String, namesakeID: String?) async throws -> TransitAPI.StopDetail {
        try await api().stopDetail(physicalID: physicalID, namesakeID: namesakeID)
    }
}
