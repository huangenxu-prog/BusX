import Foundation
import SwiftUI
import CoreLocation

// A station board is derived only from platform membership returned by the
// stop-detail endpoint. The directory is used for grouping, never membership.
struct StationBoardEntry: Codable, Hashable {
    let lineID: String
    let name: String
    let direction: Int?
    let start: String?
    let destination: String
    let first: String
    let last: String
    let fare: String
    let station: String
    let stationID: String?
    let order: Int?
    let lat: Double?
    let lng: Double?
    var catalogID: String? = nil
    var target: TransitAPI.Station? {
        guard let stationID, !stationID.isEmpty, let order, order > 0 else { return nil }
        return .init(order: order, sId: stationID, sn: station, wgsLat: lat, wgsLng: lng,
                     physicalStId: nil, namesakeStId: nil)
    }

    static func entries(_ detail: TransitAPI.StopDetail, selectedID: String) -> [Self] {
        var unique: [String: Self] = [:]
        var ambiguous = Set<String>()
        // Prefer the selected physical platform if a direction appears twice.
        let platforms = detail.stations.filter { $0.sId == selectedID }
        for platform in platforms {
            for line in platform.lines ?? [] {
                guard !line.lineId.isEmpty, !line.name.isEmpty else { continue }
                let targetID = line.targetStationId.flatMap { $0.isEmpty ? nil : $0 }
                    ?? (platform.sId.isEmpty ? nil : platform.sId)
                let entry = Self(lineID: line.lineId, name: line.name, direction: line.direction,
                    start: line.startSn, destination: line.endSn ?? "终点待确认",
                    first: line.firstTime ?? "—", last: line.lastTime ?? "—", fare: line.price ?? "—",
                    station: platform.sn, stationID: targetID, order: line.targetOrder,
                    lat: platform.lat, lng: platform.lng, catalogID: line.catalogId)
                if line.catalogId != nil, let old = unique[line.lineId],
                   old.order != entry.order || old.stationID != entry.stationID {
                    ambiguous.insert(line.lineId)
                }
                if unique[line.lineId] == nil || (unique[line.lineId]?.target == nil && entry.target != nil) {
                    unique[line.lineId] = entry
                }
            }
        }
        return unique.values.map { entry in
            guard ambiguous.contains(entry.lineID) else { return entry }
            return Self(lineID: entry.lineID, name: entry.name, direction: entry.direction,
                        start: entry.start, destination: entry.destination, first: entry.first, last: entry.last,
                        fare: entry.fare, station: entry.station, stationID: nil, order: nil,
                        lat: entry.lat, lng: entry.lng, catalogID: entry.catalogID)
        }.sorted { $0.lineID < $1.lineID }
    }

    static func groupKey(_ entry: Self, directory: [TransitAPI.SearchLine]) -> String {
        let label = entry.name.hasSuffix("路") ? String(entry.name.dropLast()) : entry.name
        if let group = entry.catalogID { return label + "|" + group }
        if let line = directory.first(where: { line in
            line.lineId == entry.lineID || (line.directions ?? []).contains { $0.lineId == entry.lineID }
        }) {
            return label + "|" + line.lineId
        }
        // Only pair reverse endpoints if the directory lacks a canonical group.
        if let start = entry.start, !start.isEmpty, !entry.destination.isEmpty,
           entry.destination != "终点待确认", start != entry.destination {
            return label + "|" + [start, entry.destination].sorted().joined(separator: "↔")
        }
        return label + "|" + entry.lineID
    }
}

@MainActor
final class StationBoardStore: ObservableObject {
    private struct Cached: Codable {
        let physicalID: String
        let selectedID: String
        let name: String
        let rows: [StationBoardEntry]
        let timestamp: Date
    }
    private struct Snapshot {
        let time: Date
        let stationID: String
        let order: Int
        let buses: [TransitAPI.Vehicle]
        let historicalReference: [Date]?
        let arrivalStatus: String?
    }
    @Published private(set) var routes: [BusRoute] = []
    @Published private(set) var stationTitle = "正在定位"
    @Published private(set) var status = "等一下下"
    @Published private(set) var nearby: [TransitAPI.NearbyStop] = []
    @Published private(set) var selectedID: String?
    @Published private(set) var revision = 0
    private var manualID: String?
    private var platformChoices: [TransitAPI.NearbyStop] = []
    private var oppositeIDs = Set<String>()
    var distanceText: String {
        guard let d = nearby.first(where: { $0.id == selectedID })?.distance, d.isFinite, d >= 0 else { return "等等噶" }
        return "离侬大概 \(Int(d.rounded())) 米"
    }
    func isOpposite(_ stop: TransitAPI.NearbyStop) -> Bool {
        oppositeIDs.contains(stop.id)
    }
    // Expand only the server-returned platforms for the selected stop group.
    // More than two platforms: do not guess which is across the road.
    static func expandedPlatforms(_ detail: TransitAPI.StopDetail, anchor: TransitAPI.NearbyStop,
                                  location: CLLocation) -> [TransitAPI.NearbyStop] {
        var seen = Set<String>()
        return detail.stations.compactMap { p in
            guard !p.sId.isEmpty, p.sn == anchor.sn, seen.insert(p.sId).inserted else { return nil }
            let distance: Double?
            if let lat = p.lat, let lng = p.lng, lat.isFinite, lng.isFinite,
               (-90...90).contains(lat), (-180...180).contains(lng) {
                distance = location.distance(from: CLLocation(latitude: lat, longitude: lng))
            } else { distance = p.sId == anchor.sId ? anchor.distance : nil }
            return TransitAPI.NearbyStop(sId: p.sId, sn: p.sn, distance: distance,
                isSubway: false, physicalStId: anchor.physicalStId,
                namesakeStId: anchor.namesakeStId, lines: p.lines)
        }
    }
    // A shared sId does not identify a physical boarding platform.
    static func oppositeStation(in detail: TransitAPI.Detail, anchor: TransitAPI.NearbyStop,
                                location: CLLocation) -> TransitAPI.Station? {
        guard let physical = anchor.physicalStId, let namesake = anchor.namesakeStId,
              !physical.isEmpty, !namesake.isEmpty else { return nil }
        let matches = (detail.stations ?? []).filter { station in
            guard station.sn == anchor.sn, station.namesakeStId == namesake,
                  let other = station.physicalStId, !other.isEmpty, other != physical,
                  let lat = station.wgsLat, let lng = station.wgsLng,
                  lat.isFinite, lng.isFinite, (-90...90).contains(lat), (-180...180).contains(lng)
            else { return false }
            return location.distance(from: CLLocation(latitude: lat, longitude: lng)) <= 1500
        }
        return matches.count == 1 ? matches.first : nil
    }

    private func discoverOpposite(_ anchor: TransitAPI.NearbyStop, detail: TransitAPI.StopDetail,
                                  api: TransitAPI, location: CLLocation) async throws -> [TransitAPI.NearbyStop] {
        guard !api.fusionMode, anchor.namesakeStId != nil else { return [] }
        let lines = detail.stations.filter { $0.sId == anchor.sId }.flatMap { $0.lines ?? [] }
        var found: [TransitAPI.NearbyStop] = []
        var seen = Set<String>()
        for line in lines.prefix(4) {
            try Task.checkCancellation()
            do {
                let forward = try await api.detail(lineID: line.lineId)
                try Task.checkCancellation()
                guard let original = forward.line,
                      let source = forward.stations?.first(where: { $0.order == line.targetOrder && $0.sId == anchor.sId }),
                      source.physicalStId == anchor.physicalStId else { continue }
                var reverseID = forward.reverseDirection?.lineId
                if reverseID == nil || reverseID == original.lineId {
                    let search = try await api.search(line.name)
                    reverseID = search.lines.first(where: { item in
                        item.lineId == original.lineId || (item.directions ?? []).contains { $0.lineId == original.lineId }
                    })?.directions?.first(where: {
                        $0.lineId != original.lineId && $0.startSn == original.endSn && $0.endSn == original.startSn
                    })?.lineId
                }
                guard let reverseID, reverseID != original.lineId else { continue }
                let reverse = try await api.detail(lineID: reverseID)
                try Task.checkCancellation()
                guard let r = reverse.line, r.name == original.name,
                      original.startSn != nil, original.endSn != nil, original.startSn != original.endSn,
                      r.startSn == original.endSn, r.endSn == original.startSn,
                      let station = Self.oppositeStation(in: reverse, anchor: anchor, location: location),
                      let physical = station.physicalStId, let lat = station.wgsLat, let lng = station.wgsLng,
                      seen.insert(physical).inserted else { continue }
                // Request the distinct physical platform, not the shared sId.
                let opposite = try await api.stopDetail(physicalID: physical, namesakeID: nil)
                try Task.checkCancellation()
                guard let platform = opposite.stations.first(where: { p in
                    p.sId == station.sId && p.sn == station.sn &&
                    (p.lines ?? []).contains { $0.lineId == reverseID && $0.targetOrder == station.order }
                }) else { continue }
                let candidate = TransitAPI.NearbyStop(sId: station.sId, sn: station.sn,
                    distance: location.distance(from: CLLocation(latitude: lat, longitude: lng)),
                    isSubway: false, physicalStId: physical, namesakeStId: station.namesakeStId,
                    lines: platform.lines)
                found.append(candidate)
                if found.count == 1 { break }
            } catch is CancellationError { throw CancellationError() }
            catch { continue }
        }
        return found
    }
    static func hasReverseEvidence(_ a: TransitAPI.NearbyStop, _ b: TransitAPI.NearbyStop) -> Bool {
        let left = a.lines ?? [], right = b.lines ?? []
        guard Set(left.map(\.lineId)).isDisjoint(with: Set(right.map(\.lineId))) else { return false }
        return left.contains { x in
            right.contains { y in
                x.name == y.name && x.lineId != y.lineId &&
                x.startSn != nil && x.endSn != nil && x.startSn != x.endSn &&
                x.startSn == y.endSn && x.endSn == y.startSn
            }
        }
    }
    private var rows: [StationBoardEntry] = []
    private var snapshots: [String: Snapshot] = [:]
    private var failures = Set<String>()
    private var token = UUID()
    private var directory: [TransitAPI.SearchLine] = []
    private var groups: [String: [StationBoardEntry]] = [:]

    private var fusionMode = false
    private var cacheURL: URL? {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent(fusionMode ? "busx-fusion-station-v1.json" : "busx-chelaile-station-v3.json")
    }

    func select(_ id: String?) {
        manualID = id
        revision += 1
    }

    func resetForLocation() {
        manualID = nil
    }

    private func readCache(for candidate: TransitAPI.NearbyStop) -> Cached? {
        guard let url = cacheURL, let data = try? Data(contentsOf: url), data.count < 2_000_000,
              let cached = try? JSONDecoder().decode(Cached.self, from: data),
              cached.physicalID == candidate.physicalStId, cached.selectedID == candidate.id,
              Date().timeIntervalSince(cached.timestamp) < 86400 else { return nil }
        return cached
    }

    private func saveCache(_ candidate: TransitAPI.NearbyStop) {
        guard let physical = candidate.physicalStId, let url = cacheURL,
              let data = try? JSONEncoder().encode(Cached(physicalID: physical, selectedID: candidate.id,
                   name: candidate.sn, rows: rows, timestamp: Date())) else { return }
        try? data.write(to: url, options: .atomic)
    }

    private func setRows(_ values: [StationBoardEntry]) {
        // Cache may contain old duplicate rows. Never trap or retain ambiguous targets.
        func identities(_ entries: [StationBoardEntry]) -> [String: String] {
            Dictionary(grouping: entries, by: { $0.lineID }).compactMapValues { group in
                guard group.count == 1 else { return nil }
                return group.first?.target?.id
            }
        }
        let targets = identities(values)
        let oldTargets = identities(rows)
        snapshots = snapshots.filter { key, value in
            targets[key] == value.stationID + ":" + String(value.order)
        }
        failures = failures.filter { targets[$0] != nil && targets[$0] == oldTargets[$0] }
        rows = values
        groups = Dictionary(grouping: values) { StationBoardEntry.groupKey($0, directory: directory) }
    }

    private func publish(_ now: Date) {
        routes = groups.keys.sorted {
            $0.localizedStandardCompare($1) == .orderedAscending
        }.map { key in
            let entries = (groups[key] ?? []).sorted {
                if ($0.direction ?? 0) != ($1.direction ?? 0) { return ($0.direction ?? 0) < ($1.direction ?? 0) }
                return $0.lineID < $1.lineID
            }
            let directions = entries.map { entry -> Direction in
                let snapshot = snapshots[entry.lineID].flatMap { value in
                    value.stationID == entry.stationID && value.order == entry.order ? value : nil
                }
                let fresh = snapshot.map { now.timeIntervalSince($0.time) <= 60 } ?? false
                let buses = fresh ? snapshot?.buses ?? [] : []
                let estimates = buses.compactMap { bus -> Int? in
                    guard let eta = bus.eta, let snapshot else { return nil }
                    if let timestamp = eta.arrivalTime, timestamp >= 0 {
                        return eta.secondsRemaining(at: now)
                    }
                    guard let seconds = eta.travelTime, (0...86400).contains(seconds) else { return nil }
                    let remaining = Double(seconds) - max(0, now.timeIntervalSince(snapshot.time))
                    return remaining >= 0 ? Int(ceil(remaining)) : nil
                }.sorted()
                let references = fresh ? TransitAPI.referenceMinutes(snapshot?.historicalReference ?? [], at: now) : []
                let useReference = estimates.isEmpty && !references.isEmpty
                func minutes(_ index: Int) -> Int? {
                    estimates.indices.contains(index) ? Int(ceil(Double(estimates[index]) / 60)) : nil
                }
                let message = entry.target == nil ? "缺少站台编号" :
                    failures.contains(entry.lineID) ? "更新失败" :
                    (!fresh || snapshot?.arrivalStatus == "refresh_pending") ? "等待实时数据" : useReference ? "昨日参考" : estimates.isEmpty ? "暂无到站预测" : "预计到站"
                return Direction(id: entry.lineID, destination: entry.destination, first: entry.first,
                    last: entry.last, fare: entry.fare, station: entry.station, stationID: entry.stationID,
                    stationOrder: entry.order, distance: nil, arrival: minutes(0), next: minutes(1),
                    stations: [], vehicleOrders: [], arrivalStatus: message, referenceMinutes: useReference ? Array(references.prefix(2)) : [])
            }
            return BusRoute(id: key, directions: directions, originalName: entries.first?.name)
        }
    }

    private func refresh(_ api: TransitAPI, id: UUID) async {
        let pairs: [(lineID: String, stop: TransitAPI.Station)] = rows.compactMap { row in
            guard let stop = row.target else { return nil }
            return (lineID: row.lineID, stop: stop)
        }
        for start in stride(from: 0, to: pairs.count, by: 5) {
            guard !Task.isCancelled, token == id else { return }
            let batch = Array(pairs[start..<min(start + 5, pairs.count)])
            do {
                // Publish direct source arrivals first; missing-time history
                // must not delay already available Chelaile predictions.
                let result = try await api.refresh(pairs: batch, includeReference: api.fusionMode)
                try Task.checkCancellation()
                guard token == id else { return }
                for pair in batch {
                    if let line = result.lines.first(where: { $0.line.lineId == pair.lineID }) {
                        snapshots[pair.lineID] = Snapshot(time: Date(), stationID: pair.stop.sId, order: pair.stop.order, buses: line.buses ?? [], historicalReference: line.historicalReference, arrivalStatus: line.arrivalStatus)
                        failures.remove(pair.lineID)
                    } else {
                        snapshots.removeValue(forKey: pair.lineID); failures.insert(pair.lineID)
                    }
                }
                publish(Date())
                if api.hasHistoricalFallback {
                    let enriched = await api.addHistoricalReferences(result, pairs: batch)
                    try Task.checkCancellation()
                    guard token == id else { return }
                    for pair in batch {
                        guard let line = enriched.lines.first(where: { $0.line.lineId == pair.lineID }),
                              let history = line.historicalReference, !history.isEmpty else { continue }
                        let old = snapshots[pair.lineID]
                        snapshots[pair.lineID] = Snapshot(time: old?.time ?? Date(),
                            stationID: pair.stop.sId, order: pair.stop.order,
                            buses: old?.buses ?? [], historicalReference: history,
                            arrivalStatus: old?.arrivalStatus ?? line.arrivalStatus)
                        failures.remove(pair.lineID)
                    }
                }
            } catch {
                guard !Task.isCancelled, token == id else { return }
                for pair in batch { snapshots.removeValue(forKey: pair.lineID); failures.insert(pair.lineID) }
            }
            publish(Date())
            if start + 5 < pairs.count { try? await Task.sleep(nanoseconds: 300_000_000) }
        }
    }

    func run(location: CLLocation?, live: LiveSampleStore) async {
        let id = UUID()
        token = id
        publish(Date())
        guard let location, location.horizontalAccuracy >= 0, location.horizontalAccuracy <= 1500 else {
            nearby = []; selectedID = nil; stationTitle = "等定位"
            status = "定位不到你"; return
        }
        guard let api = try? live.api() else {
            status = "公交服务未配置"; return
        }
        fusionMode = api.fusionMode
        if rows.isEmpty { stationTitle = "正在看附近站台"; status = "稍微等些，马上就好！" }
        do {
            // Approximate coordinates are sent to the configured transit service.
            let lat = (location.coordinate.latitude * 10000).rounded() / 10000
            let lng = (location.coordinate.longitude * 10000).rounded() / 10000
            let response = try await api.nearby(latitude: lat, longitude: lng, limit: 10)
            try Task.checkCancellation()
            guard token == id else { return }
            let candidates = response.stops.filter {
                $0.isSubway != true && !($0.physicalStId ?? "").isEmpty &&
                ($0.distance.map { $0 >= 0 && $0 <= 1500 } ?? true)
            }.sorted { ($0.distance ?? .greatestFiniteMagnitude) < ($1.distance ?? .greatestFiniteMagnitude) }
            guard let anchor = candidates.first(where: { $0.id == manualID }) ??
                    platformChoices.first(where: { $0.id == manualID }) ?? candidates.first,
                  let physical = anchor.physicalStId else {
                stationTitle = "旁边没公交站"; status = "哈哈哈，查不到"; selectedID = nil; return
            }
            let detail = try await api.stopDetail(physicalID: physical, namesakeID: api.fusionMode ? anchor.namesakeStId : nil)
            try Task.checkCancellation()
            guard token == id else { return }
            var platforms = Self.expandedPlatforms(detail, anchor: anchor, location: location)
            let selected = platforms.first(where: { $0.id == manualID }) ??
                (manualID == nil ? platforms.min(by: { ($0.distance ?? .greatestFiniteMagnitude) < ($1.distance ?? .greatestFiniteMagnitude) }) : nil) ??
                platforms.first(where: { $0.sId == anchor.sId }) ?? anchor
            if platforms.count == 1 {
                let discovered = try await discoverOpposite(selected, detail: detail, api: api, location: location)
                try Task.checkCancellation()
                guard token == id else { return }
                platforms.append(contentsOf: discovered.filter { item in !platforms.contains { $0.id == item.id } })
            }
            platformChoices = platforms
            let others = platforms.filter { $0.id != selected.id }
            oppositeIDs = []
            // A two-platform same-name group with disjoint lines and opposite shared
            // route endpoints is evidence of opposing directions, not just proximity.
            if platforms.count == 2, let other = others.first,
               Self.hasReverseEvidence(selected, other) {
                oppositeIDs.insert(other.id)
            }
            let used = Set(platforms.map { $0.id } + [anchor.id, selected.id])
            nearby = [selected] + others + candidates.filter { !used.contains($0.id) }
            if selectedID != selected.id { setRows([]); snapshots = [:]; failures = []; routes = [] }
            selectedID = selected.id
            stationTitle = selected.sn
            directory = live.directory
            if let cached = readCache(for: selected) {
                setRows(cached.rows); publish(Date()); status = "本站缓存 · 正在核实"
            }
            let actual = StationBoardEntry.entries(detail, selectedID: selected.sId)
            guard detail.stations.contains(where: { $0.sId == selected.sId }) else { throw TransitAPI.Failure.invalidStop }
            setRows(actual); publish(Date()); saveCache(selected)
            if actual.isEmpty { status = fusionMode ? "本站线路尚未覆盖" : "本站暂无公交线路"; return }
            while !Task.isCancelled && token == id {
                await refresh(api, id: id)
                guard token == id, !Task.isCancelled else { return }
                status = routes.contains(where: { $0.directions.contains(where: { $0.arrivalStatus == "昨日参考" }) }) ? "本站 \(routes.count) 条线路 · 含昨日参考" : failures.isEmpty ? (fusionMode ? "本站 \(routes.count) 条线路 · 公交到站参考" : "本站 \(routes.count) 条线路 · 实时公交") :
                    (fusionMode ? "本站 \(routes.count) 条线路 · 部分实时数据不可用" : "本站 \(routes.count) 条线路 · 部分更新失败")
                for _ in 0..<4 {
                    try await Task.sleep(nanoseconds: 5_000_000_000)
                    guard token == id else { return }
                    publish(Date())
                }
            }
        } catch is CancellationError {
        } catch {
            if !Task.isCancelled && token == id {
                status = rows.isEmpty ? "哎呀，出问题哉，等些再试！" : "本站缓存 · 更新失败"
            }
        }
    }
}
