import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

// Contract: Justintunsday/chelaile-api-server, docs/API.md.
// The endpoint is provided by the operator; never hard-code a public demo
// server in the distributed app. The code license does not authorize data use.
struct TransitAPI {
    let baseURL: URL
    let cityID: String
    private let session: URLSession
    let fusionMode: Bool
    // Direct Chelaile is authoritative for membership and vehicles. This
    // separate endpoint is used only for exact-target historical references.
    private let referenceBaseURL: URL?
    private let requestTimeout: TimeInterval
    var hasHistoricalFallback: Bool { !fusionMode && referenceBaseURL != nil }

    init(baseURL: URL, cityID: String = "044", session: URLSession = .shared, fusionMode: Bool = false,
         referenceBaseURL: URL? = nil, requestTimeout: TimeInterval = 20) throws {
        guard baseURL.scheme?.lowercased() == "https",
              baseURL.host != nil, baseURL.user == nil, baseURL.password == nil,
              baseURL.query == nil, baseURL.fragment == nil else {
            throw Failure.invalidEndpoint
        }
        self.baseURL = baseURL
        self.cityID = cityID
        self.session = session
        self.fusionMode = fusionMode
        self.referenceBaseURL = referenceBaseURL
        self.requestTimeout = requestTimeout
    }

    enum Failure: Error {
        case invalidEndpoint, invalidResponse, http(Int), oversizedResponse
        case invalidStop, emptyLine, mismatchedLine, incompleteCoverage, realtimeUnavailable
    }


    // Observed historical departures, never a planned timetable or realtime ETA.
    struct DepartureReference: Decodable {
        let line_id: String
        let name: String
        let origin: String
        let destination: String
        let service_date: String
        let day_type: String
        let sample_dates: [String]
        let departures: [String]
        let source: String

        func isValid(lineID: String, name: String, origin: String, destination: String,
                     day: String) -> Bool {
            let formatter = DateFormatter()
            formatter.calendar = Calendar(identifier: .gregorian)
            formatter.locale = Locale(identifier: "en_US_POSIX")
            formatter.timeZone = TimeZone(identifier: "Asia/Shanghai")
            formatter.dateFormat = "yyyy-MM-dd"
            formatter.isLenient = false
            var calendar = Calendar(identifier: .gregorian)
            calendar.timeZone = formatter.timeZone
            guard let requested = formatter.date(from: day),
                  formatter.string(from: requested) == day,
                  let earliest = calendar.date(byAdding: .day, value: -14, to: requested)
            else { return false }
            func kind(_ date: Date) -> String {
                calendar.isDateInWeekend(date) ? "weekend" : "weekday"
            }
            return line_id == lineID && self.name == name && self.origin == origin &&
                self.destination == destination && source == "shaoxing_observed_departures" &&
                service_date == day && ["weekday", "weekend"].contains(day_type) &&
                Set(sample_dates).count == sample_dates.count && sample_dates.count >= 1 &&
                sample_dates.count <= 14 &&
                sample_dates.allSatisfy { value in
                    guard let date = formatter.date(from: value),
                          formatter.string(from: date) == value else { return false }
                    return date >= earliest && date < requested && kind(date) == day_type
                } &&
                !departures.isEmpty && departures.count <= 1500 &&
                Set(departures).count == departures.count &&
                departures.allSatisfy {
                    $0.range(of: #"^([01][0-9]|2[0-3]):[0-5][0-9]$"#, options: .regularExpression) != nil
                }
        }
    }

    static func validDepartureID(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 128 &&
        id.range(of: #"^[A-Za-z0-9_.-]+$"#, options: .regularExpression) != nil &&
        id != "." && id != ".."
    }

    func departureReference(lineID: String, name: String, origin: String, destination: String,
                            at date: Date = Date()) async throws -> DepartureReference? {
        guard Self.validDepartureID(lineID) else { throw Failure.invalidStop }
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "Asia/Shanghai")
        formatter.dateFormat = "yyyy-MM-dd"
        let day = formatter.string(from: date)
        let response: DepartureReference
        do {
            response = try await get("v1/departure-references/" + lineID, ["date": day])
        } catch Failure.http(404) { return nil }
        guard response.isValid(lineID: lineID, name: name, origin: origin,
                               destination: destination, day: day)
        else { throw Failure.invalidResponse }
        return response
    }

    struct SearchResponse: Codable {
        let lines: [SearchLine]
        let stations: [SearchStop]?
    }
    struct SearchLine: Codable, Hashable, Identifiable {
        var id: String { lineId }
        let name: String
        let lineId: String
        let isSubway: Bool?
        let directions: [SearchDirection]?
    }
    struct SearchDirection: Codable, Hashable {
        let direction: Int?
        let lineId: String
        let startSn: String
        let endSn: String
    }
    struct Line: Codable {
        let lineId: String
        let name: String
        let direction: Int?
        let startSn: String?
        let endSn: String?
        let firstTime: String?
        let lastTime: String?
        let price: String?
        let stationsNum: Int?
        var catalogId: String? = nil
        var legacySourceId: String? = nil
    }
    struct Station: Codable, Identifiable, Hashable {
        let order: Int
        let sId: String
        let sn: String
        let wgsLat: Double?
        let wgsLng: Double?
        let physicalStId: String?
        let namesakeStId: String?
        var id: String { sId + ":" + String(order) }
    }
    struct Detail: Decodable {
        let line: Line?
        let stations: [Station]?
        let depDesc: String?
        let preArrivalTime: String?
        let buses: [Vehicle]?
        let reverseDirection: ReverseDirection?
        let empty: Bool?
        var vehicleStatus: String? = nil
        var realData: Bool? = nil
    }
    struct ReverseDirection: Codable { let lineId: String }
    struct RefreshResponse: Decodable { let lines: [RefreshedLine] }
    struct RefreshedLine: Decodable {
        let line: Line
        let buses: [Vehicle]?
        // Reference times never become Vehicle or ETA instances.
        var historicalReference: [Date]? = nil
        var arrivalStatus: String? = nil
        var realData: Bool? = nil
    }
    // Historical observations are server-projected absolute times, never live vehicle ETAs.
    // Deduplicate by projected clock minute; discard elapsed or out-of-range timestamps.
    static func arrivalLabel(minutes: Int?, historical: Bool) -> String {
        guard let minutes, minutes >= 0 else { return "勿晓得" }
        return !historical && minutes <= 10 ? "马上进站" : "预估到站"
    }

    static func referenceMinutes(_ values: [Date], at now: Date) -> [Int] {
        var seen = Set<Double>()
        return values.filter {
            let delta = $0.timeIntervalSince(now)
            return delta.isFinite && (0...86400).contains(delta)
        }.sorted().compactMap { date in
            let minute = floor(date.timeIntervalSince1970 / 60)
            guard seen.insert(minute).inserted else { return nil }
            return Int(ceil(date.timeIntervalSince(now) / 60))
        }
    }

    static func referenceClocks(_ values: [Date], at now: Date) -> [String] {
        let clock = DateFormatter()
        clock.locale = Locale(identifier: "en_US_POSIX")
        clock.calendar = Calendar(identifier: .gregorian)
        clock.timeZone = TimeZone(identifier: "Asia/Shanghai")
        clock.dateFormat = "HH:mm"
        var seen = Set<String>()
        return values.filter { $0 >= now }.sorted().map { clock.string(from: $0) }
            .filter { seen.insert($0).inserted }
    }

    struct ETA: Decodable {
        let travelTime: Int?
        let arrivalTime: Int64?
        let displayTime: String?
        // Unknown or expired values are not zero-minute arrivals.
        func secondsRemaining(at now: Date) -> Int? {
            if let arrivalTime, arrivalTime >= 0 {
                let delta = Double(arrivalTime) / 1000 - now.timeIntervalSince1970
                guard delta >= 0, delta <= 86_400 else { return nil }
                return Int(ceil(delta))
            }
            guard let travelTime, (0...86_400).contains(travelTime) else { return nil }
            return travelTime
        }
    }
    struct Vehicle: Decodable {
        let busId: String?
        let order: Int?
        let eta: ETA?
        let distanceToWaitStn: Double?
    }
    struct Realtime: Decodable {
        let line: Line?
        let targetOrder: Int
        let realData: Bool
        let buses: [Vehicle]
        let note: String?
        var historicalReference: [Date]? = nil
        var targetStationID: String? = nil
        func predictedSeconds(at now: Date) -> [Int] {
            guard realData else { return [] }
            return buses.compactMap { $0.eta?.secondsRemaining(at: now) }.sorted()
        }
    }
    struct NearbyResponse: Decodable {
        let stops: [NearbyStop]
    }
    struct NearbyStop: Decodable, Identifiable {
        var id: String { sId + ":" + (physicalStId ?? "") }
        let sId: String
        let sn: String
        let distance: Double?
        let isSubway: Bool?
        let physicalStId: String?
        let namesakeStId: String?
        let lines: [NearbyLine]?
    }
    struct NearbyLine: Decodable, Hashable, Identifiable {
        var id: String { lineId + ":" + (targetStationId ?? "") }
        let lineId: String
        let name: String
        let direction: Int?
        let endSn: String?
        let targetOrder: Int?
        let targetStationId: String?
        let preArrivalTime: String?
        let startSn: String?
        let firstTime: String?
        let lastTime: String?
        let price: String?
        var catalogId: String? = nil
    }
    struct SearchStop: Codable, Hashable, Identifiable {
        let sId: String
        let sn: String
        let lat: Double?
        let lng: Double?
        let physicalStId: String?
        let namesakeStId: String?
        let isSubway: Bool?
        var id: String { sId + ":" + (physicalStId ?? "") }
    }
    struct StopDetail: Decodable { let stations: [StopPlatform] }
    struct StopPlatform: Decodable, Identifiable {
        let sId: String
        let sn: String
        let lat: Double?
        let lng: Double?
        let lines: [NearbyLine]?
        var id: String { sId }
    }

    private func get<T: Decodable>(_ path: String, _ params: [String: String], repeated: [URLQueryItem] = []) async throws -> T {
        guard var url = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false) else {
            throw Failure.invalidEndpoint
        }
        var query = params
        if !fusionMode { query["city_id"] = cityID }
        url.queryItems = query.sorted(by: { $0.key < $1.key }).map { URLQueryItem(name: $0.key, value: $0.value) } + repeated
        guard let target = url.url else { throw Failure.invalidEndpoint }
        var request = URLRequest(url: target)
        request.timeoutInterval = requestTimeout
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw Failure.invalidResponse }
        guard (200..<300).contains(http.statusCode) else { throw Failure.http(http.statusCode) }
        guard data.count <= 4_000_000 else { throw Failure.oversizedResponse }
        return try JSONDecoder().decode(T.self, from: data)
    }

    func search(_ keyword: String) async throws -> SearchResponse {
        if fusionMode { return try await fusionSearch(keyword) }
        return try await get("v1/search", ["keyword": keyword])
    }

    func stopDetail(physicalID: String, namesakeID: String?) async throws -> StopDetail {
        if fusionMode { return try await fusionStop(physicalID) }
        var params = ["physical_st_id": physicalID]
        if let namesakeID, !namesakeID.isEmpty { params["namesake_st_id"] = namesakeID }
        return try await get("v1/stops/detail", params)
    }

    func searchMore(_ keyword: String) async throws -> SearchResponse {
        if fusionMode { return try await fusionSearch(keyword) }
        return try await get("v1/search/more", ["keyword": keyword, "type": "1"])
    }

    func detail(lineID: String, includeLive: Bool = false, legacy: Bool = false) async throws -> Detail {
        if fusionMode { return try await fusionDetail(lineID, includeLive: includeLive, legacy: legacy) }
        let result: Detail = try await get("v1/lines/detail", ["line_id": lineID])
        guard result.empty != true, let line = result.line,
              let stations = result.stations, !stations.isEmpty else { throw Failure.emptyLine }
        guard line.lineId == lineID else { throw Failure.mismatchedLine }
        return result
    }

    // Queries public station coordinates, not the user's exact position.
    func realtime(lineID: String, stop: Station) async throws -> Realtime {
        if fusionMode { return try await fusionRealtime(lineID, stop: stop) }
        guard let lat = stop.wgsLat, let lng = stop.wgsLng,
              (-90...90).contains(lat), (-180...180).contains(lng), stop.order > 0,
              !stop.sId.isEmpty else { throw Failure.invalidStop }
        let result: Realtime = try await get("v1/lines/realtime", [
            "line_id": lineID, "station_id": stop.sId, "target_order": String(stop.order),
            "lat": String(lat), "lng": String(lng)
        ])
        guard result.targetOrder == stop.order, result.line?.lineId == lineID else {
            throw Failure.mismatchedLine
        }
        return result
    }

    // Production always uses the combined contract. Direct live-only access must be explicit.
    func refresh(pairs: [(lineID: String, stop: Station)], includeReference: Bool = true) async throws -> RefreshResponse {
        if fusionMode { return try await fusionRefresh(pairs, includeReference: includeReference) }
        guard !pairs.isEmpty, pairs.count <= 10, pairs.allSatisfy({ pair in
            !pair.lineID.isEmpty && !pair.stop.sId.isEmpty && pair.stop.order > 0 &&
            !pair.lineID.contains(",") && !pair.lineID.contains(";") &&
            !pair.stop.sId.contains(",") && !pair.stop.sId.contains(";")
        }) else { throw Failure.invalidStop }
        let tuples = pairs.map { "\($0.lineID),\($0.stop.sId),,\($0.stop.order)" }.joined(separator: ";")
        let response: RefreshResponse = try await get("v1/lines/refresh", ["line_stn": tuples])
        let requested = Set(pairs.map { $0.lineID })
        guard Set(response.lines.map { $0.line.lineId }).count == response.lines.count,
              response.lines.allSatisfy({ requested.contains($0.line.lineId) }) else {
            throw Failure.mismatchedLine
        }
        let direct = RefreshResponse(lines: response.lines.map { row in
            RefreshedLine(line: row.line, buses: Self.uniqueLiveBuses(row.buses ?? [], realData: row.realData),
                          historicalReference: nil, arrivalStatus: row.arrivalStatus, realData: row.realData)
        })
        return includeReference ? await addHistoricalReferences(direct, pairs: pairs) : direct
    }

    static func uniqueLiveBuses(_ buses: [Vehicle], realData: Bool? = nil, at now: Date = Date()) -> [Vehicle] {
        guard realData != false else { return [] }
        var positions: [String: Int] = [:]
        var result: [Vehicle] = []
        for bus in buses {
            guard let id = bus.busId, !id.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { continue }
            if let index = positions[id] {
                if result[index].eta?.secondsRemaining(at: now) == nil,
                   bus.eta?.secondsRemaining(at: now) != nil {
                    result[index] = bus
                }
            } else {
                positions[id] = result.count
                result.append(bus)
            }
        }
        return result
    }

    // A history lookup cannot change the source roster or produce Vehicle
    // instances. Live times take precedence; one real ETA is never padded
    // with an unrelated predicted bus.
    func addHistoricalReferences(_ response: RefreshResponse,
                                 pairs: [(lineID: String, stop: Station)]) async -> RefreshResponse {
        guard hasHistoricalFallback else { return response }
        let rows = Dictionary(uniqueKeysWithValues: response.lines.map { ($0.line.lineId, $0) })
        let missing = pairs.filter { pair in
            !(rows[pair.lineID]?.buses ?? []).contains { $0.eta?.secondsRemaining(at: Date()) != nil }
        }
        guard !missing.isEmpty else { return response }
        var references: [String: [Date]] = [:]
        await withTaskGroup(of: (String, [Date]?).self) { group in
            // The station board already limits a batch to five directions.
            for pair in missing {
                group.addTask {
                    let dates = try? await historicalForDirect(lineID: pair.lineID, stop: pair.stop)
                    return (pair.lineID, dates)
                }
            }
            for await (id, dates) in group {
                if let dates, !dates.isEmpty { references[id] = dates }
            }
        }
        var result = response.lines.map { row in
            var value = row
            if let dates = references[row.line.lineId] { value.historicalReference = dates }
            return value
        }
        for pair in missing where rows[pair.lineID] == nil {
            if let dates = references[pair.lineID] {
                result.append(RefreshedLine(line: stubLine(pair.lineID), buses: [],
                    historicalReference: dates, arrivalStatus: "no_prediction", realData: false))
            }
        }
        return RefreshResponse(lines: result)
    }

    private func historicalForDirect(lineID: String, stop: Station) async throws -> [Date]? {
        guard let referenceBaseURL, !fusionMode else { return nil }
        try Task.checkCancellation()
        let direct = try TransitAPI(baseURL: baseURL, cityID: cityID, session: session, requestTimeout: 6)
        let official = try TransitAPI(baseURL: referenceBaseURL, cityID: cityID, session: session,
                                      fusionMode: true, requestTimeout: 6)
        // Resolve through the existing verified source-ID mapping. Do not
        // match by route number or station name alone.
        async let current = direct.detail(lineID: lineID)
        async let mapped = official.detail(lineID: lineID, legacy: true)
        let (source, destination) = try await (current, mapped)
        try Task.checkCancellation()
        guard let target = Self.exactReferenceTarget(source: source, mapped: destination,
                                                     lineID: lineID, stop: stop),
              let mappedID = destination.line?.lineId else { return nil }
        let result = try await official.refresh(pairs: [(mappedID, target)], includeReference: true)
        return result.lines.first(where: { $0.line.lineId == mappedID })?.historicalReference
    }

    static func exactReferenceTarget(source: Detail, mapped: Detail, lineID: String, stop: Station) -> Station? {
        guard source.line?.lineId == lineID, mapped.line?.legacySourceId == lineID,
              let live = source.stations?.filter({ $0.order != 999 }), let official = mapped.stations,
              !live.isEmpty, live.count == official.count,
              live.enumerated().allSatisfy({ $0.element.order == $0.offset + 1 }),
              official.enumerated().allSatisfy({ $0.element.order == $0.offset + 1 }) else { return nil }
        func name(_ s: String) -> String {
            s.precomposedStringWithCompatibilityMapping.filter { !$0.isWhitespace }
        }
        guard zip(live, official).allSatisfy({ pair in
            !name(pair.0.sn).isEmpty && name(pair.0.sn) == name(pair.1.sn)
        }), let current = live.first(where: { $0.order == stop.order && $0.sId == stop.sId }),
            name(current.sn) == name(stop.sn),
            let target = official.first(where: { $0.order == stop.order }) else { return nil }
        // Same-name platforms must not be mapped only by their names.
        // Coordinates corroborate the exact resolved direction and stop.
        guard let a = current.wgsLat, let b = current.wgsLng,
              let c = target.wgsLat, let d = target.wgsLng,
              a.isFinite, b.isFinite, c.isFinite, d.isFinite,
              (-90...90).contains(a), (-90...90).contains(c),
              (-180...180).contains(b), (-180...180).contains(d),
              hypot((a-c)*111_000, (b-d)*111_000*cos(a * .pi / 180)) <= 80 else { return nil }
        return target
    }

    // Caller must obtain location permission and disclose the endpoint before
    // transmitting coordinates. All coordinates are WGS-84.
    func nearby(latitude: Double, longitude: Double, limit: Int = 5) async throws -> NearbyResponse {
        guard (-90...90).contains(latitude), (-180...180).contains(longitude),
              (1...20).contains(limit) else { throw Failure.invalidStop }
        if fusionMode {
            let response: FusionItems<FusionStop> = try await get("v1/stops/nearby", [
                "lat": String(latitude), "lng": String(longitude), "limit": String(limit), "radius": "1500"
            ])
            return NearbyResponse(stops: response.items.map {
                NearbyStop(sId: $0.id, sn: $0.name, distance: $0.distance_m, isSubway: false,
                           physicalStId: $0.id, namesakeStId: nil, lines: nil)
            })
        }
        return try await get("v1/stops/nearby", [
            "lat": String(latitude), "lng": String(longitude), "limit": String(limit)
        ])
    }
}


// The compatibility layer keeps the view-facing model unchanged. IDs returned
// by the fusion API are BusX IDs, not upstream query or physical-platform IDs.
extension TransitAPI {
    private struct FusionItems<T: Decodable>: Decodable { let items: [T] }
    private struct FusionLine: Decodable {
        let id: String
        let name: String
        let segments: [FusionSegment]?
    }
    private struct FusionSegment: Decodable {
        let id: String
        let line_id: String?
        let line_name: String?
        let start_name: String
        let end_name: String
        let first_time: String?
        let last_time: String?
        let fare: String?
        let direction: Int?
        let reverse_segment_id: String?
        let legacy_source_id: String?
        let station_count: Int?
    }
    private struct FusionGroup: Decodable {
        let line: FusionLine
        let segments: [FusionSegment]
    }
    private struct FusionStop: Decodable {
        let id: String
        let name: String
        let latitude: Double?
        let longitude: Double?
        let distance_m: Double?
    }
    private struct FusionOccurrence: Decodable {
        let position: Int
        let station_id: String
        let name: String
        let latitude: Double?
        let longitude: Double?
    }
    private struct FusionDetail: Decodable {
        let segment: FusionSegment
        let stations: [FusionOccurrence]
        let official_retirement: Bool
    }
    private struct FusionStopRoute: Decodable {
        let segment_id: String
        let line_id: String
        let name: String
        let position: Int
        let start_name: String
        let end_name: String
        let first_time: String?
        let last_time: String?
        let fare: String?
        let direction: Int?
    }
    private struct FusionPlatform: Decodable {
        let station: FusionStop
        let items: [FusionStopRoute]
    }
    private struct FusionResolved: Decodable { let segment_id: String }
    private struct FusionVehicle: Decodable { let bus_id: String; let order: Int? }
    private struct FusionLive: Decodable {
        let status: String
        let vehicles: [FusionVehicle]?
    }
    private struct FusionPrediction: Decodable {
        let bus_id: String
        let arrival_epoch: Double
        let travel_seconds: Double
    }
    // Server selects and prepares historical references.
    private struct HistoricalReference: Decodable {
        let segment_id: String
        let position: Int
        let station_id: String
        let date: String
        let source_date: String
        let status: String
        let is_realtime: Bool
        let publication: String
        let reference_epochs: [Double]
        let departure_clocks: [String]

        func times(id: String, stop: Station) -> [Date]? {
            guard segment_id == id, station_id == stop.sId, position == stop.order,
                  status == "candidate_only", !is_realtime, publication == "disabled",
                  !reference_epochs.isEmpty, reference_epochs.allSatisfy({ $0.isFinite })
            else { return nil }
            return reference_epochs.map { Date(timeIntervalSince1970: $0) }
        }
    }
    private struct FusionArrival: Decodable {
        let segment_id: String
        let position: Int
        let station_id: String
        let status: String
        let received_at: Double?
        let arrivals: [FusionPrediction]?
        let reference_mode: String?
        let historical_reference: HistoricalReference?
    }

    private func validID(_ id: String) -> Bool {
        id.hasPrefix("2026") && id.count <= 120 &&
            id.range(of: #"^2026[A-Za-z0-9_-]+$"#, options: .regularExpression) != nil
    }
    private func requireID(_ id: String) throws {
        guard validID(id) else { throw Failure.invalidStop }
    }
    private func fusionSearch(_ keyword: String) async throws -> SearchResponse {
        async let lineResponse: FusionItems<FusionLine> = get("v1/lines", [
            "q": keyword, "limit": "50", "include_segments": "1"
        ])
        async let stopResponse: FusionItems<FusionStop> = get("v1/stations", [
            "q": keyword, "limit": "100"
        ])
        let (lines, stops) = try await (lineResponse, stopResponse)
        return SearchResponse(lines: lines.items.filter { validID($0.id) }.map { line in
            let directions = (line.segments ?? []).filter { validID($0.id) }.map {
                SearchDirection(direction: $0.direction, lineId: $0.id,
                                startSn: $0.start_name, endSn: $0.end_name)
            }
            return SearchLine(name: line.name, lineId: "line:" + line.id,
                              isSubway: false, directions: directions)
        }, stations: stops.items.filter { validID($0.id) }.map {
            SearchStop(sId: $0.id, sn: $0.name, lat: $0.latitude, lng: $0.longitude,
                       physicalStId: $0.id, namesakeStId: nil, isSubway: false)
        })
    }
    func fusionDirectory() async throws -> [SearchLine] {
        guard fusionMode else { return [] }
        var all: [SearchLine] = []
        for offset in stride(from: 0, to: 2000, by: 100) {
            try Task.checkCancellation()
            let r: FusionItems<FusionLine> = try await get("v1/lines", [
                "limit": "100", "offset": String(offset), "include_segments": "1"
            ])
            all += r.items.filter { validID($0.id) }.map { line in
                SearchLine(name: line.name, lineId: "line:" + line.id, isSubway: false,
                           directions: (line.segments ?? []).filter { validID($0.id) }.map {
                    SearchDirection(direction: $0.direction, lineId: $0.id,
                                    startSn: $0.start_name, endSn: $0.end_name)
                })
            }
            if r.items.count < 100 { return all }
        }
        throw Failure.oversizedResponse
    }
    private func fusionStop(_ id: String) async throws -> StopDetail {
        try requireID(id)
        var routes: [FusionStopRoute] = []
        var station: FusionStop?
        for offset in stride(from: 0, to: 1000, by: 100) {
            let r: FusionPlatform = try await get("v1/stations/" + id + "/routes",
                                                  ["limit": "100", "offset": String(offset)])
            guard r.station.id == id else { throw Failure.mismatchedLine }
            station = r.station
            routes += r.items
            if r.items.count < 100 { break }
            if offset == 900 { throw Failure.oversizedResponse }
        }
        guard let station, !routes.isEmpty else { throw Failure.incompleteCoverage }
        let lines = routes.filter { validID($0.segment_id) && validID($0.line_id) }.map {
            NearbyLine(lineId: $0.segment_id, name: $0.name, direction: $0.direction,
                       endSn: $0.end_name, targetOrder: $0.position, targetStationId: id,
                       preArrivalTime: nil, startSn: $0.start_name, firstTime: $0.first_time,
                       lastTime: $0.last_time, price: $0.fare, catalogId: "line:" + $0.line_id)
        }
        return StopDetail(stations: [StopPlatform(sId: id, sn: station.name,
                           lat: station.latitude, lng: station.longitude, lines: lines)])
    }
    private func fusionDetail(_ input: String, includeLive: Bool, legacy: Bool) async throws -> Detail {
        let id: String
        if legacy {
            let r: FusionResolved = try await get("v1/segments/resolve", ["source_id": input])
            id = r.segment_id
        } else if input.hasPrefix("line:") {
            let group = String(input.dropFirst(5))
            try requireID(group)
            let r: FusionGroup = try await get("v1/lines/" + group, [:])
            guard r.line.id == group, let first = r.segments.first(where: { ($0.station_count ?? 0) > 0 }) else {
                throw Failure.emptyLine
            }
            id = first.id
        } else { id = input }
        try requireID(id)
        let r: FusionDetail = try await get("v1/segments/" + id, [:])
        let s = r.segment
        guard !r.official_retirement, s.id == id, let group = s.line_id, validID(group),
              let name = s.line_name, !name.isEmpty, !r.stations.isEmpty,
              s.station_count == r.stations.count,
              r.stations.enumerated().allSatisfy({ $0.element.position == $0.offset + 1 &&
                  validID($0.element.station_id) }) else { throw Failure.emptyLine }
        let line = Line(lineId: id, name: name, direction: s.direction, startSn: s.start_name,
                        endSn: s.end_name, firstTime: s.first_time, lastTime: s.last_time,
                        price: s.fare, stationsNum: r.stations.count,
                        catalogId: "line:" + group, legacySourceId: s.legacy_source_id)
        let stops = r.stations.map {
            Station(order: $0.position, sId: $0.station_id, sn: $0.name,
                    wgsLat: $0.latitude, wgsLng: $0.longitude,
                    physicalStId: $0.station_id, namesakeStId: nil)
        }
        var buses: [Vehicle]? = nil
        var vehicleStatus: String? = nil
        if includeLive {
            let live: FusionLive = try await get("v1/segments/" + id + "/live", [:])
            vehicleStatus = live.status
            if live.status == "fresh" || live.status == "empty" {
                buses = (live.vehicles ?? []).filter { v in
                    v.order.map { (1...stops.count).contains($0) } ?? false
                }.map { Vehicle(busId: $0.bus_id, order: $0.order, eta: nil, distanceToWaitStn: nil) }
            }
        }
        let reverse = s.reverse_segment_id.flatMap { validID($0) && $0 != id ? ReverseDirection(lineId: $0) : nil }
        return Detail(line: line, stations: stops, depDesc: nil, preArrivalTime: nil,
                      buses: buses, reverseDirection: reverse, empty: false, vehicleStatus: vehicleStatus)
    }
    private func checkTarget(_ id: String, _ stop: Station) throws {
        try requireID(id); try requireID(stop.sId)
        guard (1...998).contains(stop.order) else { throw Failure.invalidStop }
    }
    private func converted(_ r: FusionArrival, id: String, stop: Station) throws -> [Vehicle] {
        guard r.segment_id == id, r.position == stop.order, r.station_id == stop.sId else {
            throw Failure.mismatchedLine
        }
        guard ["predicted", "no_prediction", "empty"].contains(r.status) else {
            throw Failure.realtimeUnavailable
        }
        guard r.status == "predicted" else { return [] }
        let now = Date().timeIntervalSince1970
        guard let received = r.received_at, received.isFinite,
              now - received >= -5, now - received <= 60 else { throw Failure.realtimeUnavailable }
        return (r.arrivals ?? []).compactMap { p in
            guard !p.bus_id.isEmpty, p.arrival_epoch.isFinite, p.travel_seconds.isFinite,
                  p.travel_seconds >= 0, p.travel_seconds <= 86400,
                  p.arrival_epoch >= now, p.arrival_epoch - now <= 86400 else { return nil }
            return Vehicle(busId: p.bus_id, order: nil,
                           eta: ETA(travelTime: nil, arrivalTime: Int64((p.arrival_epoch * 1000).rounded()),
                                    displayTime: nil), distanceToWaitStn: nil)
        }
    }
    private func stubLine(_ id: String) -> Line {
        Line(lineId: id, name: "", direction: nil, startSn: nil, endSn: nil,
             firstTime: nil, lastTime: nil, price: nil, stationsNum: nil)
    }
    // The detail page uses the same exact-target adapter as the station board.
    func boardingReference(lineID: String, stop: Station) async throws -> Realtime {
        if !fusionMode {
            let row = try await realtime(lineID: lineID, stop: stop)
            let buses = Self.uniqueLiveBuses(row.buses, realData: row.realData)
            let valid = buses.contains { $0.eta?.secondsRemaining(at: Date()) != nil }
            if valid || !hasHistoricalFallback {
                return Realtime(line: row.line, targetOrder: row.targetOrder, realData: row.realData,
                                buses: buses, note: row.note, targetStationID: stop.sId)
            }
            let references = try? await historicalForDirect(lineID: lineID, stop: stop)
            return Realtime(line: row.line, targetOrder: row.targetOrder, realData: false,
                            buses: buses, note: row.note, historicalReference: references,
                            targetStationID: stop.sId)
        }
        let result = try await fusionRefresh([(lineID,stop)], includeReference: true)
        guard let row = result.lines.first else { throw Failure.realtimeUnavailable }
        return Realtime(line: row.line, targetOrder: stop.order,
                        realData: row.arrivalStatus == "predicted", buses: row.buses ?? [],
                        note: row.arrivalStatus, historicalReference: row.historicalReference,
                        targetStationID: stop.sId)
    }

    // Full-day observations at the exact origin, not a schedule or live ETA.
    func originReference(lineID: String, name: String, origin: Station, destination: String,
                         at now: Date = Date()) async throws -> DepartureReference? {
        if !fusionMode {
            return try await departureReference(lineID: lineID, name: name, origin: origin.sn,
                                                destination: destination, at: now)
        }
        try checkTarget(lineID, origin)
        guard origin.order == 1 else { throw Failure.invalidStop }
        let response: FusionItems<HistoricalReference> = try await get("v1/app/arrivals/batch",
            ["scope":"origin_day"], repeated: [URLQueryItem(name: "target", value: "\(lineID),1,\(origin.sId)")])
        guard response.items.count == 1, let row = response.items.first,
              row.segment_id == lineID, row.position == 1, row.station_id == origin.sId
        else { throw Failure.mismatchedLine }
        guard !row.is_realtime, row.publication == "disabled" else { throw Failure.invalidResponse }
        if row.status == "no_reference", row.departure_clocks.isEmpty { return nil }
        guard row.status == "candidate_only", !row.departure_clocks.isEmpty else { throw Failure.invalidResponse }
        return DepartureReference(line_id: lineID, name: name, origin: origin.sn,
            destination: destination, service_date: row.date, day_type: "yesterday",
            sample_dates: [row.source_date], departures: row.departure_clocks,
            source: "shaoxing_yesterday_observations")
    }

    // Compatibility-only direct adapter, not used by the production station board or detail.
    private func fusionRealtime(_ id: String, stop: Station) async throws -> Realtime {
        try checkTarget(id, stop)
        let r: FusionArrival = try await get("v1/segments/" + id + "/arrivals",
                                            ["position": String(stop.order), "station_id": stop.sId])
        let buses = try converted(r, id: id, stop: stop)
        return Realtime(line: stubLine(id), targetOrder: stop.order, realData: true, buses: buses, note: r.status)
    }
    private func fusionRefresh(_ pairs: [(lineID: String, stop: Station)], includeReference: Bool) async throws -> RefreshResponse {
        guard !pairs.isEmpty, pairs.count <= 10,
              Set(pairs.map { $0.lineID }).count == pairs.count else { throw Failure.invalidStop }
        for pair in pairs { try checkTarget(pair.lineID, pair.stop) }
        let targets = pairs.map { URLQueryItem(name: "target",
            value: "\($0.lineID),\($0.stop.order),\($0.stop.sId)") }
        let r: FusionItems<FusionArrival>
        if includeReference {
            r = try await get("v1/app/arrivals/batch", [:], repeated: targets)
        } else {
            r = try await get("v1/arrivals/batch", [:], repeated: targets)
        }
        guard r.items.count == pairs.count else { throw Failure.invalidResponse }
        var lines: [RefreshedLine] = []
        for (item, pair) in zip(r.items, pairs) {
            guard item.segment_id == pair.lineID, item.position == pair.stop.order,
                  item.station_id == pair.stop.sId else { throw Failure.mismatchedLine }
            if includeReference {
                // Render the server-selected mode; no secondary endpoint or
                // raw-event selection. Preserve exact target validation.
                switch item.reference_mode {
                case "realtime":
                    guard item.status == "predicted", let predictions = item.arrivals else { continue }
                    let buses = predictions.compactMap { prediction -> Vehicle? in
                        guard prediction.arrival_epoch.isFinite, (0...253402300799).contains(prediction.arrival_epoch) else { return nil }
                        return Vehicle(busId: prediction.bus_id, order: nil,
                            eta: ETA(travelTime: nil, arrivalTime: Int64((prediction.arrival_epoch * 1000).rounded()),
                                     displayTime: nil), distanceToWaitStn: nil)
                    }
                    lines.append(RefreshedLine(line: stubLine(pair.lineID), buses: buses,
                                              arrivalStatus: item.status))
                case "historical_candidate":
                    guard let reference = item.historical_reference?.times(id: pair.lineID, stop: pair.stop) else { continue }
                    lines.append(RefreshedLine(line: stubLine(pair.lineID), buses: [],
                                              historicalReference: reference, arrivalStatus: item.status))
                case "pending":
                    lines.append(RefreshedLine(line: stubLine(pair.lineID), buses: [], arrivalStatus: "refresh_pending"))
                case "unavailable":
                    guard ["not_verified","unavailable","no_prediction","empty"].contains(item.status) else { continue }
                    lines.append(RefreshedLine(line: stubLine(pair.lineID), buses: [], arrivalStatus: item.status))
                case "error": continue
                default: continue
                }
            } else if let buses = try? converted(item, id: pair.lineID, stop: pair.stop) {
                lines.append(RefreshedLine(line: stubLine(pair.lineID), buses: buses, arrivalStatus: item.status))
            }
        }
        return RefreshResponse(lines: lines)
    }
}
