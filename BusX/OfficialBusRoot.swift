import SwiftUI
import CoreLocation
import Security

private enum OfficialKey {
    static let key = "com.huangenxu.busx.official"
    static func load() -> String {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: key, kSecAttrAccount as String: "gateway", kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        var result: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &result) == errSecSuccess, let data = result as? Data else { return "" }
        return String(data: data, encoding: .utf8) ?? ""
    }
    static func save(_ value: String) {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: key, kSecAttrAccount as String: "gateway"]
        SecItemDelete(q as CFDictionary)
        guard !value.isEmpty else { return }
        var add = q
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(add as CFDictionary, nil)
    }
}

private struct OfficialStop: Identifiable, Hashable {
    let id: String
    let name: String
    let lat: Double
    let lon: Double
    let direction: String
    let status: String
    init?(_ row: [String: String]) {
        guard let id = row["station_id"], !id.isEmpty, let name = row["station_name"], !name.isEmpty,
              let lat = Double(row["station_lat"] ?? ""), let lon = Double(row["station_lon"] ?? ""),
              (29...31).contains(lat), (119...122).contains(lon) else { return nil }
        self.id = id; self.name = name; self.lat = lat; self.lon = lon
        direction = row["station_direction"] ?? "—"; status = row["biz_status"] ?? "—"
    }
    func distance(to point: CLLocation) -> Double {
        point.distance(from: CLLocation(latitude: lat, longitude: lon))
    }
}

private struct OfficialRoute: Identifiable {
    let id: String
    let lineID: String
    let name: String
    let direction: String
    let variants: [[String: String]]
    let endpoints: Set<String>
    var first: String { uniqueTime("start") }
    var last: String { uniqueTime("end") }
    var fare: String {
        let values = Set(variants.compactMap { Double($0["fares"] ?? "") }.filter { $0 >= 0 && $0 != 999 })
        guard values.count == 1, let v = values.first else { return "—" }
        return v == 0 ? "0元" : String(format: "%.2f元", v)
    }
    private func uniqueTime(_ kind: String) -> String {
        let key = (direction == "2" ? "down_" : "up_") + kind + "_time"
        let values = Set(variants.compactMap { row -> String? in
            guard let raw = row[key], raw.count >= 16 else { return nil }
            let value = String(raw.dropFirst(11).prefix(5))
            return value == "00:00" ? nil : value
        })
        return values.count == 1 ? (values.first ?? "—") : "—"
    }
    var destination: String {
        let values = Set(variants.compactMap { $0["line_up"]?.components(separatedBy: "-").last }.filter { !$0.isEmpty })
        return values.count == 1 ? (values.first ?? "终点待核实") : "终点待核实"
    }
    static func make(_ records: [[String: String]]) -> [OfficialRoute] {
        let valid = records.filter { !($0["line_id"] ?? "").isEmpty && !($0["line_name"] ?? "").isEmpty && ["1","2"].contains($0["line_type"] ?? "") }
        let groups = Dictionary(grouping: valid) { ($0["line_id"] ?? "") + "|" + ($0["line_type"] ?? "") }
        return groups.compactMap { key, rows in
            guard let row = rows.first, let line = row["line_id"], let name = row["line_name"], let direction = row["line_type"] else { return nil }
            let prefix = direction == "2" ? "down_" : "up_"
            let endpoints = Set(rows.flatMap { [$0[prefix+"start_no"], $0[prefix+"end_no"]].compactMap { $0 }.filter { !$0.isEmpty && $0 != "0" && $0 != "999" } })
            return OfficialRoute(id: key, lineID: line, name: name, direction: direction, variants: rows, endpoints: endpoints)
        }.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }
}

@MainActor
private final class OfficialBusStore: ObservableObject {
    @Published var secret = OfficialKey.load()
    @Published var routes: [OfficialRoute] = []
    @Published var stops: [OfficialStop] = []
    @Published var rows: [OfficialTransitAPI.Vehicle] = []
    @Published var relations: [[String: String]] = []
    @Published var schedules: [[String: String]] = []
    @Published var events: [[String: String]] = []
    @Published var status = "正在准备官方数据"
    @Published var dynamicStatus = "尚未获取车辆记录"
    @Published var revision = 0
    @Published var selected: String?
    @Published var stationComplete = false
    @Published var routesComplete = false
    @Published var received: Date?
    private var generation = UUID()
    private var busy = false

    func configure(_ key: String) {
        generation = UUID(); busy = false; routes = []; stops = []; rows = []; relations = []; schedules = []; events = []
        selected = nil; routesComplete = false; stationComplete = false; received = nil
        secret = key.trimmingCharacters(in: .whitespacesAndNewlines); OfficialKey.save(secret)
        status = "正在连接官方接口"; revision += 1
    }
    func nearby(_ fix: CLLocation?) -> [OfficialStop] {
        guard let fix else { return [] }
        return Array(stops.filter { $0.status == "1" }.map { ($0, $0.distance(to: fix)) }.filter { $0.1 <= 1500 }.sorted { $0.1 < $1.1 }.prefix(20).map { $0.0 })
    }
    func station(_ fix: CLLocation?) -> OfficialStop? {
        if let selected, let item = stops.first(where: { $0.id == selected }) { return item }
        return nearby(fix).first
    }
    func matching(_ stop: OfficialStop?) -> [OfficialRoute] {
        guard let stop else { return [] }
        return routes.filter { route in
            route.endpoints.contains(stop.id) || relations.contains {
                ($0["Routeid"] == route.lineID || $0["Subrouteid"] == route.lineID) &&
                $0["Stationno"] == stop.id &&
                // Relation rows lack an explicit verified direction mapping.
                route.endpoints.contains(stop.id)
            }
        }
    }
    func vehicles(_ route: OfficialRoute) -> [OfficialTransitAPI.Vehicle] {
        var latest: [String: OfficialTransitAPI.Vehicle] = [:]
        for row in rows where row.lineID == route.lineID && row.direction == route.direction && !["","999","—"].contains(row.vehicleID) {
            if let old = latest[row.vehicleID], old.collected >= row.collected { continue }
            latest[row.vehicleID] = row
        }
        return latest.values.sorted { $0.collected > $1.collected }
    }
    func card(_ route: OfficialRoute, station: OfficialStop?) -> ShaoxingRouteItem {
        let bus = vehicles(route)
        let now = Date()
        let predictions = bus.filter { row in
            guard let station else { return false }
            return row.nextID == station.id && !["","999","—"].contains(row.nextID)
        }.compactMap { $0.arrivalMinutes(at: now) }.sorted()
        let status: String
        if !predictions.isEmpty { status = "官方预计到站" }
        else if bus.contains(where: { $0.collectedDate.map { (0...120).contains(now.timeIntervalSince($0)) } ?? false }) { status = "暂无本站预测" }
        else { status = "暂无有效实时数据" }
        let endKey = (route.direction == "2" ? "down_" : "up_") + "end_no"
        let endIDs = Set(route.variants.compactMap { $0[endKey] }.filter { !$0.isEmpty })
        let endName = endIDs.count == 1 ? stops.first(where: { $0.id == endIDs.first })?.name : nil
        return .init(id: route.id, routeName: route.name, destination: endName ?? route.destination, arrival: predictions.first, next: predictions.dropFirst().first, first: route.first, last: route.last, fare: route.fare, arrivalStatus: status)
    }
    func run() async {
        guard !secret.isEmpty else { status = "请配置官方接口"; return }
        let token = generation
        let api = OfficialTransitAPI(secret: secret)
        if !routesComplete {
            do {
                let total = try await api.count(id: "biz06003059gjcxlxx")
                var all: [[String: String]] = []
                var size = 500
                var page = 1
                while all.count < total && page <= 200 {
                    let batch = try await api.records(id: "biz06003059gjcxlxx", page: page, size: size)
                    try Task.checkCancellation(); guard token == generation else { return }
                    if page == 1 && batch.count < min(size,total) && !batch.isEmpty { size = batch.count }
                    if batch.isEmpty { break }
                    all += batch
                    routes = OfficialRoute.make(all)
                    status = "官方线路 \(all.count)/\(total)"
                    page += 1
                }
                routesComplete = all.count == total
            } catch { if Task.isCancelled { return }; status = "线路查询失败，可刷新重试" }
        }
        await refresh()
        if !stationComplete {
            do {
                let total = try await api.count(id: "biz06003059gjczdxx")
                var all: [String: OfficialStop] = [:]
                var count = 0; var size = 500; var page = 1
                while count < total && page <= 500 {
                    let batch = try await api.records(id: "biz06003059gjczdxx", page: page, size: size)
                    try Task.checkCancellation(); guard token == generation else { return }
                    if page == 1 && batch.count < min(size,total) && !batch.isEmpty { size = batch.count }
                    if batch.isEmpty { break }
                    count += batch.count
                    for row in batch { if let stop = OfficialStop(row) { all[stop.id] = stop } }
                    stops = Array(all.values)
                    status = "官方站点 \(count)/\(total)"
                    page += 1
                }
                stationComplete = count == total
            } catch { if Task.isCancelled { return }; status = "站点查询未完成，可刷新重试" }
        }
        // Bounded samples only; not an assertion of current-year coverage.
        do {
            let sample = try await api.records(id: "biz06003059gjxlzdgx", page: 1, size: 100)
            try Task.checkCancellation(); guard token == generation else { return }
            relations = sample.filter { ($0["rundate"] ?? "") >= "2026-01-01" }
        } catch { if Task.isCancelled { return } }
        do {
            let sample = try await api.records(id: "biz06003059FCSK", page: 1, size: 500)
            try Task.checkCancellation(); guard token == generation else { return }
            schedules = sample.filter { ($0["up_go_time"] ?? "") >= "2026-01-01" || ($0["down_go_time"] ?? "") >= "2026-01-01" }
        } catch { if Task.isCancelled { return } }
        status = "官方站点 \(stops.count) · 线路 \(routes.count) 个方向；途经站关联未完整"
        while !Task.isCancelled && token == generation {
            await refresh()
            do { try await Task.sleep(nanoseconds: 30_000_000_000) } catch { return }
        }
    }
    func refresh() async {
        guard !secret.isEmpty, !busy else { return }
        busy = true
        let token = generation
        defer { if token == generation { busy = false } }
        let api = OfficialTransitAPI(secret: secret)
        do {
            let first = try await api.page(1, size: 500)
            try Task.checkCancellation(); guard token == generation else { return }
            rows = first.rows
            received = first.receivedAt
            if first.rows.count == 500 {
                if let second = try? await api.page(2, size: 500), token == generation, !Task.isCancelled { rows += second.rows }
            }
            dynamicStatus = "车辆抽查 \(rows.count) 条 · 最新采集 " + (rows.map(\.collected).max() ?? "—")
        } catch { if token == generation && !Task.isCancelled { dynamicStatus = "官方车辆刷新失败" } }
        do {
            let sample = try await api.records(id: "biz06003059iot07c1005evtrealtimebusarrivaldeparture", page: 1, size: 100)
            try Task.checkCancellation(); guard token == generation else { return }
            events = sample
        } catch { }
    }
}

struct OfficialBusRoot: View {
    let onLegacy: () -> Void
    @StateObject private var store = OfficialBusStore()
    @StateObject private var location = LocationService()
    @Environment(\.scenePhase) private var phase
    @State private var tab = 0
    @State private var path: [String] = []
    @State private var config = false
    @State private var choose = false
    @State private var draft = ""
    @State private var query = ""
    @AppStorage("officialFollowedLineIDs") private var saved = ""
    private var followed: Set<String> { Set(saved.split(separator: ",").map(String.init)) }
    private var station: OfficialStop? { store.station(location.fix) }
    private var visible: [OfficialRoute] {
        if tab == 2 { return store.routes.filter { followed.contains($0.lineID) } }
        return store.routes.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) || $0.lineID.contains(query) }
    }
    var body: some View {
        VStack(spacing: 0) {
            NavigationStack(path: $path) {
                Group {
                    if tab == 0 {
                        let matches = store.matching(station)
                        ShaoxingHomeView(stationTitle: station?.name ?? (store.secret.isEmpty ? "配置官方接口" : location.status),
                            routeCount: matches.count, routes: matches.map { store.card($0, station: station) },
                            emptyStatus: store.status + " · 当前仅确认站点ID完全匹配的端点线路",
                            onSelectStation: { if store.secret.isEmpty { config = true } else { choose = true } },
                            onRefresh: { await store.refresh() },
                            onRetry: { if store.secret.isEmpty { config = true } else { store.revision += 1; location.locate() } },
                            onOpenRoute: { path.append($0.id) }, officialSource: true)
                    } else {
                        VStack(spacing: 12) {
                            ShaoxingHomeHeader(stationTitle: tab == 1 ? "线路查询" : "关注线路", routeCount: visible.count, onSelectStation: { config = true }, officialSource: true)
                            if tab == 1 {
                                TextField("搜索公交名称或线路ID", text: $query).padding(12).background(.white, in: Capsule()).padding(.horizontal, 16)
                            }
                            Text(store.status).font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
                            ScrollView {
                                LazyVStack(spacing: 12) {
                                    ForEach(visible) { route in
                                        Button { path.append(route.id) } label: { RouteCardView(route: store.card(route, station: station)) }.buttonStyle(.plain)
                                    }
                                }.padding(16)
                            }.refreshable { await store.refresh() }
                        }.background { ShaoxingPaperBackground() }
                    }
                }.toolbar(.hidden, for: .navigationBar)
                .navigationDestination(for: String.self) { id in
                    if let route = store.routes.first(where: { $0.id == id }) {
                        let card = store.card(route, station: station)
                        List {
                            Section(route.name + " · " + route.direction) {
                                Text(card.destination)
                                Text("首末班 \(card.first) — \(card.last) · 票价 \(card.fare)")
                                Text("官方线路ID " + route.lineID)
                                Button(followed.contains(route.lineID) ? "取消关注" : "关注线路") {
                                    var ids = followed
                                    if ids.contains(route.lineID) { ids.remove(route.lineID) } else { ids.insert(route.lineID) }
                                    saved = ids.sorted().joined(separator: ",")
                                }
                            }
                            Section("站点") {
                                ForEach(store.stops.filter { route.endpoints.contains($0.id) }) { stop in Text(stop.name) }
                                Text("当前仅显示已确认端点，完整途经站待年度关系数据验证").font(.footnote)
                            }
                            Section("2026发车时刻（抽查）") {
                                let sample = store.schedules.filter { $0["line_id"] == route.lineID && $0["line_type"] == route.direction }
                                if sample.isEmpty { Text("抽查范围暂无匹配") }
                                ForEach(Array(sample.enumerated()), id: \.offset) { _, row in
                                    Text(row["up_go_time"] ?? row["down_go_time"] ?? "—")
                                }
                            }
                            Section("官方车辆记录") {
                                Text(store.dynamicStatus).font(.footnote)
                                ForEach(Array(store.vehicles(route).enumerated()), id: \.offset) { _, row in
                                    VStack(alignment: .leading, spacing: 5) {
                                        Text("车辆 " + row.vehicleID)
                                        Text("采集 " + row.collected)
                                        Text("GPS " + row.longitude + ", " + row.latitude)
                                        Text("下一站 " + row.nextName + " · 序号 " + row.nextOrder)
                                        Text(row.arrivalMinutes().map { "官方下一站预计 \($0) 分钟" } ?? "暂无有效预测")
                                    }.font(.subheadline)
                                }
                            }
                            Section("到离站记录（抽查）") {
                                let sample = store.events.filter { $0["line_id"] == route.lineID && $0["up_downgoing"] == route.direction }
                                if sample.isEmpty { Text("抽查范围暂无匹配") }
                                ForEach(Array(sample.enumerated()), id: \.offset) { _, row in
                                    let eventTime = row["leave_stationtime"] ?? "—"
                                    let stationID = row["station_id"] ?? "—"
                                    let eventID = row["leave_uniquelogo"] ?? "—"
                                    let label = "\(eventTime) · 站点 \(stationID) · 标识 \(eventID)"
                                    Text(label)
                                }
                            }
                        }.navigationTitle(route.name).navigationBarTitleDisplayMode(.inline)
                        .refreshable { await store.refresh() }
                    } else { Text("未找到该官方线路") }
                }
            }
            if path.isEmpty { ShaoxingTabBar(selection: $tab).padding(.horizontal, ShaoxingTheme.Space.tabInset).padding(.top, ShaoxingTheme.Space.tabTopGap).padding(.bottom, 3) }
        }.background { ShaoxingPaperBackground().ignoresSafeArea() }
        .preferredColorScheme(.light).tint(ShaoxingTheme.green)
        .sheet(isPresented: $config) {
            NavigationStack {
                Form {
                    Section("绍兴官方接口") {
                        SecureField("AppSecret", text: $draft).autocorrectionDisabled().textInputAutocapitalization(.never)
                        Button("连接官方接口") { store.configure(draft); draft = ""; config = false }.disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        Text("密钥保存在本机钥匙串，不写入代码。").font(.footnote)
                    }
                }.navigationTitle("数据源").navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("关闭") { draft = ""; config = false } } }
            }
        }
        .sheet(isPresented: $choose) {
            NavigationStack {
                List {
                    Button("自动选择最近站台") { store.selected = nil; choose = false }
                    ForEach(store.nearby(location.fix)) { stop in
                        Button { store.selected = stop.id; choose = false } label: {
                            VStack(alignment: .leading) {
                                Text(stop.name)
                                Text("方向 \(stop.direction) · 约 \(Int(location.fix.map { stop.distance(to: $0) } ?? 0)) 米").font(.footnote)
                            }
                        }
                    }
                    Button("配置官方接口") { choose = false; config = true }
                }.navigationTitle("选择当前站台")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("关闭") { choose = false } } }
            }
        }
        .task(id: phase) { if phase == .active { location.locate() } else { location.stop() } }
        .task(id: "\(phase)-\(store.revision)") { if phase == .active { if store.secret.isEmpty { config = true }; await store.run() } }
    }
}
