import Foundation
@main struct OfficialSmoke {
    static func main() throws {
        let sample: [[String: Any]] = [["lineid":383,"vehicleid":77145904,"lineud":1,"collect_date":"2026-12-04 06:29:58","longitude":120.6,"latitude":30.0]]
        func json(_ value: Any) throws -> String {
            String(decoding: try JSONSerialization.data(withJSONObject: value, options: [.fragmentsAllowed]), as: UTF8.self)
        }
        let inner = try json(["code":1,"data":["data":try json(sample)]])
        let raw = ["code":200,"data":inner] as [String: Any]
        let rows = try OfficialTransitAPI.parseRows(OfficialTransitAPI.payload(raw))
        precondition(rows.count == 1 && rows[0].lineID == "383" && rows[0].vehicleID == "77145904")
        precondition(rows[0].collectedDate != nil)
        precondition(OfficialTransitAPI.signature(["code":200,"data":["sign":"test-sign"]]) == "test-sign")
        let stations = [["station_id":"00251216102729206000","station_name":"建功中学北门"]]
        let parsed = try OfficialTransitAPI.records(["data":try json(stations)])
        precondition(parsed.first?["station_id"] == "00251216102729206000")
        let now = OfficialTransitAPI.chinaDate("2026-12-04 06:29:59")!
        let future = Int64(now.addingTimeInterval(90).timeIntervalSince1970 * 1_000_000)
        let bus = OfficialTransitAPI.Vehicle(["collect_date":"2026-12-04 06:29:58","arrivedate":String(future)])
        precondition(bus.arrivalMinutes(at: now) == 2)
        precondition(bus.arrivalMinutes(at: now.addingTimeInterval(300)) == nil)
        let invalid = OfficialTransitAPI.Vehicle(["collect_date":"2026-12-04 06:29:58","arrivedate":"631123200000000"])
        precondition(invalid.arrivalMinutes(at: now) == nil)
        print("Official nested payload, ID preservation, ETA freshness and sentinel fixtures OK")
    }
}
