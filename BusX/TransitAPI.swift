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

    init(baseURL: URL, cityID: String = "044", session: URLSession = .shared) throws {
        guard baseURL.scheme?.lowercased() == "https",
              baseURL.host != nil, baseURL.user == nil, baseURL.password == nil,
              baseURL.query == nil, baseURL.fragment == nil else {
            throw Failure.invalidEndpoint
        }
        self.baseURL = baseURL
        self.cityID = cityID
        self.session = session
    }

    enum Failure: Error {
        case invalidEndpoint, invalidResponse, http(Int), oversizedResponse
        case invalidStop, emptyLine, mismatchedLine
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
        let direction: Int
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
    }
    struct ReverseDirection: Codable { let lineId: String }
    struct RefreshResponse: Decodable { let lines: [RefreshedLine] }
    struct RefreshedLine: Decodable { let line: Line; let buses: [Vehicle]? }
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

    private func get<T: Decodable>(_ path: String, _ params: [String: String]) async throws -> T {
        guard var url = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false) else {
            throw Failure.invalidEndpoint
        }
        var query = params
        query["city_id"] = cityID
        url.queryItems = query.sorted(by: { $0.key < $1.key }).map { URLQueryItem(name: $0.key, value: $0.value) }
        guard let target = url.url else { throw Failure.invalidEndpoint }
        var request = URLRequest(url: target)
        request.timeoutInterval = 20
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw Failure.invalidResponse }
        guard (200..<300).contains(http.statusCode) else { throw Failure.http(http.statusCode) }
        guard data.count <= 4_000_000 else { throw Failure.oversizedResponse }
        return try JSONDecoder().decode(T.self, from: data)
    }

    func search(_ keyword: String) async throws -> SearchResponse {
        try await get("v1/search", ["keyword": keyword])
    }

    func stopDetail(physicalID: String, namesakeID: String?) async throws -> StopDetail {
        var params = ["physical_st_id": physicalID]
        if let namesakeID, !namesakeID.isEmpty { params["namesake_st_id"] = namesakeID }
        return try await get("v1/stops/detail", params)
    }

    func searchMore(_ keyword: String) async throws -> SearchResponse {
        try await get("v1/search/more", ["keyword": keyword, "type": "1"])
    }

    func detail(lineID: String) async throws -> Detail {
        let result: Detail = try await get("v1/lines/detail", ["line_id": lineID])
        guard result.empty != true, let line = result.line,
              let stations = result.stations, !stations.isEmpty else { throw Failure.emptyLine }
        guard line.lineId == lineID else { throw Failure.mismatchedLine }
        return result
    }

    // Queries public station coordinates, not the user's exact position.
    func realtime(lineID: String, stop: Station) async throws -> Realtime {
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

    func refresh(pairs: [(lineID: String, stop: Station)]) async throws -> RefreshResponse {
        guard !pairs.isEmpty, pairs.count <= 10, pairs.allSatisfy({ pair in
            !pair.lineID.isEmpty && !pair.stop.sId.isEmpty && pair.stop.order > 0 &&
            !pair.lineID.contains(",") && !pair.lineID.contains(";") &&
            !pair.stop.sId.contains(",") && !pair.stop.sId.contains(";")
        }) else { throw Failure.invalidStop }
        let tuples = pairs.map { "\($0.lineID),\($0.stop.sId),,\($0.stop.order)" }.joined(separator: ";")
        return try await get("v1/lines/refresh", ["line_stn": tuples])
    }

    // Caller must obtain location permission and disclose the endpoint before
    // transmitting coordinates. All coordinates are WGS-84.
    func nearby(latitude: Double, longitude: Double, limit: Int = 5) async throws -> NearbyResponse {
        guard (-90...90).contains(latitude), (-180...180).contains(longitude),
              (1...20).contains(limit) else { throw Failure.invalidStop }
        return try await get("v1/stops/nearby", [
            "lat": String(latitude), "lng": String(longitude), "limit": String(limit)
        ])
    }
}
