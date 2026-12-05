import Foundation

// Only static fields are written to disk. Live arrivals and vehicle positions never persist.
struct TransitStaticCache: Codable {
    struct Route: Codable {
        let line: TransitAPI.Line
        let stations: [TransitAPI.Station]
        let reverseDirection: TransitAPI.ReverseDirection?
        init?(_ detail: TransitAPI.Detail) {
            guard let line = detail.line, let stations = detail.stations, !stations.isEmpty else { return nil }
            self.line = line; self.stations = stations; self.reverseDirection = detail.reverseDirection
        }
        var detail: TransitAPI.Detail {
            TransitAPI.Detail(line: line, stations: stations, depDesc: nil, preArrivalTime: nil,
                              buses: nil, reverseDirection: reverseDirection, empty: false)
        }
    }
    var routes: [String: [Route]] = [:]
    var updated: [String: Double] = [:]
    var directory: [TransitAPI.SearchLine] = []
    var directoryUpdated: Double = 0

    static func file(fusion: Bool) -> URL? {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent(fusion ? "busx-fusion-static-v1.json" : "busx-shaoxing-static-v1.json")
    }

    static func read(_ url: URL?) -> Self? {
        guard let url, let bytes = try? Data(contentsOf: url), bytes.count <= 20_000_000 else { return nil }
        return try? JSONDecoder().decode(Self.self, from: bytes)
    }

    static func load(fusion: Bool = false) -> Self {
        if fusion { return read(file(fusion: true)) ?? Self() }
        let seed = read(Bundle.main.url(forResource: "TransitSeed", withExtension: "json")) ?? Self()
        guard var local = read(file(fusion: false)) else { return seed }
        for (key, rows) in seed.routes where (seed.updated[key] ?? 0) > (local.updated[key] ?? 0) {
            local.routes[key] = rows; local.updated[key] = seed.updated[key]
        }
        local.mergeDirectory(seed.directory)
        local.directoryUpdated = max(local.directoryUpdated, seed.directoryUpdated)
        return local
    }

    mutating func mergeDirectory(_ lines: [TransitAPI.SearchLine]) {
        var map = Dictionary(directory.map { ($0.lineId, $0) }, uniquingKeysWith: { a, _ in a })
        for line in lines where line.isSubway != true && !line.lineId.isEmpty && !line.name.isEmpty {
            if let old = map[line.lineId], (old.directions?.count ?? 0) > (line.directions?.count ?? 0) { continue }
            map[line.lineId] = line
        }
        directory = map.values.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    func save(fusion: Bool = false) {
        guard let url = Self.file(fusion: fusion), let data = try? JSONEncoder().encode(self) else { return }
        try? data.write(to: url, options: .atomic)
    }
}
