import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

final class FusionFixtureProtocol: URLProtocol, @unchecked Sendable {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}
    override func startLoading() {
        guard let url = request.url,
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL)); return
        }
        let q = components.queryItems ?? []
        func value(_ name: String) -> String? { q.first(where: { $0.name == name })?.value }
        let now = Date().timeIntervalSince1970
        var status = 200
        let data: String
        switch url.path {
        case "/v1/lines":
            precondition(value("include_segments") == "1")
            data = #"{"items":[{"id":"20261","name":"8路","segments":[{"id":"202610","line_id":"20261","start_name":"甲","end_name":"乙","station_count":2}]}]}"#
        case "/v1/stations":
            data = #"{"items":[{"id":"2026101","name":"甲","latitude":29.9,"longitude":120.6}]}"#
        case "/v1/segments/resolve":
            precondition(value("source_id") == "old-source")
            data = #"{"segment_id":"202610"}"#
        case "/v1/lines/20261":
            data = #"{"line":{"id":"20261","name":"8路"},"segments":[{"id":"202610","start_name":"甲","end_name":"乙","station_count":2}]}"#
        case "/v1/segments/202610":
            data = #"{"segment":{"id":"202610","line_id":"20261","line_name":"8路","start_name":"甲","end_name":"乙","station_count":2,"first_time":"06:20","last_time":"18:10","fare":"1","legacy_source_id":"old-source"},"stations":[{"position":1,"station_id":"2026101","name":"甲"},{"position":2,"station_id":"2026102","name":"乙"}],"official_retirement":false}"#
        case "/v1/segments/202610/live":
            data = #"{"status":"fresh","vehicles":[{"bus_id":"bus","order":1},{"bus_id":"bad","order":999}]}"#
        case "/v1/segments/202610/arrivals":
            precondition(value("position") == "1")
            let stop = value("station_id") ?? ""
            if stop == "2026101" {
                data = """
                {"segment_id":"202610","position":1,"station_id":"2026101","status":"predicted","received_at":\(now),"arrivals":[{"bus_id":"bus","arrival_epoch":\(now+90),"travel_seconds":90},{"bus_id":"old","arrival_epoch":\(now-20),"travel_seconds":20}]}
                """
            } else {
                data = """
                {"segment_id":"202610","position":1,"station_id":"\(stop)","status":"target_changed","arrivals":null}
                """
            }
        case "/v1/app/arrivals/batch":
            let requested = q.filter { $0.name == "target" }.map { $0.value ?? "" }
            let day = DateFormatter()
            day.calendar = Calendar(identifier: .gregorian)
            day.locale = Locale(identifier: "en_US_POSIX")
            day.timeZone = TimeZone(identifier: "Asia/Shanghai")!
            day.dateFormat = "yyyy-MM-dd"
            let stamp = DateFormatter()
            stamp.calendar = day.calendar
            stamp.locale = day.locale
            stamp.timeZone = day.timeZone
            stamp.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
            let reference = Date(timeIntervalSince1970: now + 120)
            let observed = reference.addingTimeInterval(-86400)
            let items: [[String: Any]] = requested.map { target in
                let id = String(target.split(separator: ",")[0])
                let clock = DateFormatter()
                clock.timeZone = day.timeZone
                clock.locale = day.locale
                clock.dateFormat = "HH:mm"
                let hist: [String: Any] = [
                    "segment_id": id, "position": 1,
                    "station_id": id == "202612" ? "2026102" : "2026101",
                    "date": day.string(from: reference), "source_date": day.string(from: observed),
                    "status": "candidate_only", "is_realtime": false, "publication": "disabled",
                    "reference_epochs": [reference.timeIntervalSince1970], "departure_clocks": [clock.string(from: reference)],
                    "samples": [["reference_at": stamp.string(from: reference), "observed_at": stamp.string(from: observed), "event_type": "2"]]
                ]
                var item: [String: Any] = ["segment_id": id, "position": 1, "station_id": "2026101",
                    "status": id == "202613" ? "target_changed" : "not_verified",
                    "arrivals": NSNull(), "reference_mode": "historical_candidate", "historical_reference": hist]
                if id == "202610" {
                    item["status"] = "predicted"; item["received_at"] = now
                    item["reference_mode"] = "realtime"; item["historical_reference"] = NSNull()
                    item["arrivals"] = [["bus_id": "bus", "arrival_epoch": now+90, "travel_seconds": 90]]
                }
                if id == "202613" || id == "202614" { item["reference_mode"] = "unavailable"; item["historical_reference"] = NSNull() }
                if id == "202617" { item["reference_mode"] = "error"; item["status"] = "source_error"; item["historical_reference"] = NSNull() }
                if id == "202615" { item["reference_mode"] = "pending"; item["status"] = "refresh_pending"; item["historical_reference"] = NSNull() }
                return item
            }
            if requested.contains("202616,1,2026101") { status = 503; data = "{}"; break }
            let output: [[String: Any]]
            if value("scope") == "origin_day" {
                output = items.map { $0["historical_reference"] as! [String: Any] }
            } else { output = items }
            data = String(decoding: try! JSONSerialization.data(withJSONObject: ["items":output]), as: UTF8.self)
        case "/v1/arrivals/batch":
            precondition(q.filter { $0.name == "target" }.map { $0.value ?? "" } ==
                ["202610,1,2026101","202611,1,2026101"])
            data = """
            {"items":[{"segment_id":"202610","position":1,"station_id":"2026101","status":"predicted","received_at":\(now),"arrivals":[{"bus_id":"bus","arrival_epoch":\(now+90),"travel_seconds":90}]},{"segment_id":"202611","position":1,"station_id":"2026101","status":"not_verified","arrivals":null}]}
            """
        case "/v1/stations/2026101/routes":
            data = #"{"station":{"id":"2026101","name":"甲","latitude":29.9,"longitude":120.6},"items":[{"segment_id":"202610","line_id":"20261","name":"8路","position":1,"start_name":"甲","end_name":"乙","fare":"1"}]}"#
        case "/v1/stops/nearby":
            data = #"{"items":[{"id":"2026101","name":"甲","distance_m":12.0}]}"#
        default:
            status = 404; data = "{}"
        }
        let response = HTTPURLResponse(url: url, statusCode: status,
            httpVersion: "HTTP/1.1", headerFields: ["Content-Type":"application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(data.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

@main
struct FusionAPISmoke {
    static func main() async throws {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [FusionFixtureProtocol.self]
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let api = try TransitAPI(baseURL: URL(string:"https://example.invalid")!,
                                 session: session, fusionMode: true)
        let search = try await api.search("8")
        precondition(search.lines.first?.lineId == "line:20261")
        precondition(search.lines.first?.directions?.first?.lineId == "202610")
        precondition(search.stations?.first?.physicalStId == "2026101")
        let directory = try await api.fusionDirectory()
        precondition(directory.count == 1)
        let group = try await api.detail(lineID:"line:20261")
        let old = try await api.detail(lineID:"old-source", legacy:true)
        precondition(group.line?.lineId == old.line?.lineId)
        precondition(old.line?.firstTime == "06:20")
        precondition(old.buses == nil)
        let detail = try await api.detail(lineID:"202610", includeLive:true)
        precondition(detail.buses?.count == 1 && detail.buses?.first?.order == 1 && detail.vehicleStatus == "fresh")
        let stop = old.stations![0]
        let realtime = try await api.realtime(lineID:"202610",stop:stop)
        precondition(realtime.predictedSeconds(at:Date()).count == 1)
        let wrong = TransitAPI.Station(order:1,sId:"2026102",sn:"乙",wgsLat:nil,wgsLng:nil,
                                       physicalStId:nil,namesakeStId:nil)
        do {
            _ = try await api.realtime(lineID:"202610",stop:wrong)
            fatalError("wrong station accepted")
        } catch TransitAPI.Failure.realtimeUnavailable {}
        let batch = try await api.refresh(pairs:[("202610",stop),("202611",stop)], includeReference:false)
        precondition(batch.lines.map { $0.line.lineId } == ["202610"])
        let combined = try await api.refresh(pairs:[("202610",stop),("202611",stop),("202612",stop),("202613",stop)], includeReference:true)
        let live = combined.lines.first(where: { $0.line.lineId == "202610" })
        precondition(live?.buses?.count == 1 && live?.historicalReference == nil)
        var shanghai = Calendar(identifier: .gregorian)
        shanghai.timeZone = TimeZone(identifier: "Asia/Shanghai")!
        if shanghai.isDate(Date(), inSameDayAs: Date().addingTimeInterval(120)) {
            let history = combined.lines.first(where: { $0.line.lineId == "202611" })
            precondition(history?.buses?.isEmpty == true && history?.historicalReference?.count == 1)
        }
        precondition(combined.lines.first(where: { $0.line.lineId == "202612" })?.historicalReference == nil)
        precondition(!combined.lines.contains { $0.line.lineId == "202613" })
        let empty = try await api.refresh(pairs:[("202614",stop),("202615",stop),("202617",stop)], includeReference:true)
        precondition(empty.lines.count == 2 && empty.lines.allSatisfy { $0.buses?.isEmpty == true })
        precondition(empty.lines.last?.arrivalStatus == "refresh_pending")
        do {
            _ = try await api.refresh(pairs:[("202616",stop)], includeReference:true)
            fatalError("HTTP failure must not silently fall back")
        } catch TransitAPI.Failure.http(503) {}
        let boarding = try await api.boardingReference(lineID:"202611",stop:stop)
        precondition(!boarding.realData && boarding.buses.isEmpty && boarding.targetStationID == stop.sId)
        let origin = try await api.originReference(lineID:"202611",name:"8路",origin:stop,destination:"乙")
        if shanghai.isDate(Date(), inSameDayAs: Date().addingTimeInterval(120)) {
            precondition(boarding.historicalReference?.count == 1)
            precondition(origin?.departures.count == 1 && origin?.source == "shaoxing_yesterday_observations")
        }
        let platform = try await api.stopDetail(physicalID:"2026101",namesakeID:nil)
        precondition(platform.stations.first?.lines?.first?.catalogId == "line:20261")
        let nearby = try await api.nearby(latitude:29.9,longitude:120.6)
        precondition(nearby.stops.first?.physicalStId == "2026101")
        let clock = ISO8601DateFormatter()
        let morning = clock.date(from: "2026-12-07T11:49:00+08:00")!
        let evening = clock.date(from: "2026-12-07T20:15:22+08:00")!
        let later = clock.date(from: "2026-12-07T20:48:38+08:00")!
        precondition(TransitAPI.referenceClocks([later, evening, evening, morning.addingTimeInterval(-1)], at: morning) == ["20:15", "20:48"])
        let current = clock.date(from: "2026-12-07T17:43:00+08:00")!
        let first = clock.date(from: "2026-12-07T17:50:00+08:00")!
        let second = clock.date(from: "2026-12-07T18:00:00+08:00")!
        let refs = [second, first, first.addingTimeInterval(10), current.addingTimeInterval(-1)]
        precondition(TransitAPI.referenceMinutes(refs, at: current) == [7, 17])
        precondition(TransitAPI.referenceMinutes(refs, at: current.addingTimeInterval(60)) == [6, 16])
        precondition(TransitAPI.referenceMinutes([first, second], at: first.addingTimeInterval(1)) == [10])
        precondition(TransitAPI.referenceMinutes([first], at: first) == [0])
        precondition(TransitAPI.referenceMinutes([], at: current).isEmpty)
        precondition(TransitAPI.arrivalLabel(minutes: 0, historical: false) == "马上进站")
        precondition(TransitAPI.arrivalLabel(minutes: 10, historical: false) == "马上进站")
        precondition(TransitAPI.arrivalLabel(minutes: 11, historical: false) == "预估到站")
        precondition(TransitAPI.arrivalLabel(minutes: 7, historical: true) == "预估到站")
        precondition(TransitAPI.arrivalLabel(minutes: nil, historical: false) == "勿晓得")
        precondition(TransitAPI.arrivalLabel(minutes: -1, historical: true) == "勿晓得")
        print("REALTIME_TEN_MINUTE_THRESHOLD_OK")
        print("HISTORICAL_COUNTDOWN_OK")
        print("FUSION_SWIFT_SMOKE_OK")
    }
}
