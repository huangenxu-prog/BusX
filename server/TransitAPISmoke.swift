import Foundation

@main
struct TransitAPISmoke {
    static func main() throws {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let raw = """
        {"line":{"lineId":"test","name":"8"},"targetOrder":2,"realData":true,
         "buses":[{"busId":"a","eta":{"travelTime":90,"arrivalTime":1800000090000}},
                  {"busId":"b","eta":null},
                  {"busId":"c","eta":{"travelTime":-1,"arrivalTime":-1}},
                  {"busId":"d","eta":{"travelTime":2,"arrivalTime":1799999999000}}]}
        """
        let data = try JSONDecoder().decode(TransitAPI.Realtime.self, from: Data(raw.utf8))
        precondition(data.predictedSeconds(at: now) == [90])
        let unavailable = raw.replacingOccurrences(of: "\"realData\":true", with: "\"realData\":false")
        let other = try JSONDecoder().decode(TransitAPI.Realtime.self, from: Data(unavailable.utf8))
        precondition(other.predictedSeconds(at: now).isEmpty)
        do {
            _ = try TransitAPI(baseURL: URL(string: "http://example.com")!)
            fatalError("insecure URL accepted")
        } catch TransitAPI.Failure.invalidEndpoint {}
        precondition(TransitAPI.validDepartureID("57597861532"))
        precondition(TransitAPI.validDepartureID("0575169646716"))
        precondition(TransitAPI.validDepartureID("312000-1051101-0"))
        precondition(!TransitAPI.validDepartureID("../bad"))
        precondition(!TransitAPI.validDepartureID(".."))
        let reference = TransitAPI.DepartureReference(line_id: "test", name: "8", origin: "A", destination: "B", service_date: "2026-12-07", day_type: "weekday", sample_dates: ["2026-12-04"], departures: ["08:10"], source: "shaoxing_observed_departures")
        precondition(reference.isValid(lineID: "test", name: "8", origin: "A", destination: "B", day: "2026-12-07"))
        precondition(!reference.isValid(lineID: "test", name: "8", origin: "B", destination: "A", day: "2026-12-07"))
        precondition(!reference.isValid(lineID: "test", name: "8", origin: "A", destination: "B", day: "2026-12-08"))
        print("Swift adapter synthetic tests passed: missing/expired ETA, non-realtime response, HTTPS-only")
    }
}
