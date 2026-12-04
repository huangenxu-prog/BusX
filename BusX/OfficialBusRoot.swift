import SwiftUI

@MainActor
private final class OfficialBusStore: ObservableObject {
    @Published var secret = ""
    @Published var rows: [OfficialTransitAPI.Vehicle] = []
    @Published var status = "点击上方配置官方接口"
    @Published var revision = 0
    @Published var received: Date?
    @Published var signMS: Int?
    @Published var dataMS: Int?
    private var busy = false
    private var generation = UUID()
    var ids: [String] {
        Array(Set(rows.map(\.lineID).filter { !$0.isEmpty && $0 != "—" && $0 != "999" })).sorted()
    }
    func vehicles(_ id: String) -> [OfficialTransitAPI.Vehicle] {
        var latest: [String: OfficialTransitAPI.Vehicle] = [:]
        for r in rows where r.lineID == id {
            if let old = latest[r.vehicleID], old.collected >= r.collected { continue }
            latest[r.vehicleID] = r
        }
        return latest.values.sorted { $0.collected > $1.collected }
    }
    func card(_ id: String) -> ShaoxingRouteItem {
        let state = vehicles(id).first?.collectedDate.map { Date().timeIntervalSince($0) > 120 ? "历史车辆记录" : "暂无到站预测" } ?? "暂无数据"
        return .init(id: id, routeName: "ID " + id, destination: "终点未知", arrival: nil, next: nil, first: "—", last: "—", fare: "—", arrivalStatus: state)
    }
    func configure(_ key: String) {
        generation = UUID(); busy = false; rows = []; received = nil; signMS = nil; dataMS = nil
        secret = key.trimmingCharacters(in: .whitespacesAndNewlines)
        status = "正在查询官方车辆"; revision += 1
    }
    func run() async {
        guard !secret.isEmpty else { return }
        while !Task.isCancelled {
            await refresh()
            do { try await Task.sleep(nanoseconds: 30_000_000_000) } catch { return }
        }
    }
    func refresh() async {
        guard !secret.isEmpty, !busy else { return }
        busy = true
        let token = UUID(); generation = token
        defer { if generation == token { busy = false } }
        do {
            // Start with the exact page size used by the successful web probe.
            let page = try await OfficialTransitAPI(secret: secret).page(1, size: 10)
            try Task.checkCancellation()
            guard generation == token else { return }
            rows = page.rows
            received = page.receivedAt
            signMS = page.signMS
            dataMS = page.dataMS
            status = "官方第1页返回 \(rows.count) 条记录 · 验签 \(page.signMS)ms · 数据 \(page.dataMS)ms"
        } catch is CancellationError {
        } catch {
            if generation == token && !Task.isCancelled {
                let reason = (error as? OfficialTransitAPI.Failure)?.localizedDescription ?? "官方接口查询失败"
                status = rows.isEmpty ? reason : "刷新失败，保留上次车辆记录：" + reason
            }
        }
    }
}

struct OfficialBusRoot: View {
    let onLegacy: () -> Void
    @StateObject private var store = OfficialBusStore()
    @Environment(\.scenePhase) private var phase
    @State private var tab = 0
    @State private var path: [String] = []
    @State private var config = false
    @State private var draft = ""
    @State private var query = ""
    @AppStorage("officialFollowedLineIDs") private var saved = ""
    private var followed: Set<String> { Set(saved.split(separator: ",").map(String.init)) }
    private var visibleIDs: [String] {
        if tab == 2 { return followed.sorted() }
        return store.ids.filter { query.isEmpty || $0.contains(query) }
    }
    var body: some View {
        VStack(spacing: 0) {
            NavigationStack(path: $path) {
                Group {
                    if tab == 0 {
                        ShaoxingHomeView(stationTitle: "官方车辆定位（未匹配站台）", routeCount: store.ids.count,
                            routes: store.ids.map { store.card($0) }, emptyStatus: store.status,
                            onSelectStation: { config = true }, onRefresh: { await store.refresh() },
                            onRetry: { config = true }, onOpenRoute: { path.append($0.id) }, officialSource: true)
                    } else {
                        VStack(spacing: 12) {
                            ShaoxingHomeHeader(stationTitle: tab == 1 ? "线路查询" : "关注线路", routeCount: visibleIDs.count, onSelectStation: { config = true }, officialSource: true)
                            if tab == 1 {
                                TextField("搜索官方线路 ID", text: $query).padding(12).background(.white, in: Capsule()).padding(.horizontal, 16)
                            }
                            Text(store.status).font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
                            if let received = store.received {
                                Text("上次成功请求：" + received.formatted(date: .omitted, time: .standard)).font(.footnote)
                            }
                            Text("线路名称与ID尚未建立官方对应关系").font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
                            ScrollView {
                                LazyVStack(spacing: 12) {
                                    if visibleIDs.isEmpty { Text(store.status) }
                                    ForEach(visibleIDs, id: \.self) { id in
                                        Button { path.append(id) } label: { RouteCardView(route: store.card(id)) }.buttonStyle(.plain)
                                    }
                                }.padding(16)
                            }.refreshable { await store.refresh() }
                        }.background { ShaoxingPaperBackground() }
                    }
                }.toolbar(.hidden, for: .navigationBar)
                .navigationDestination(for: String.self) { id in
                    List {
                        Section("官方线路 ID " + id) {
                            Text("线路名称、站台及到站预测尚未提供。")
                            Button(followed.contains(id) ? "取消关注" : "关注线路") {
                                var ids = followed
                                if ids.contains(id) { ids.remove(id) } else { ids.insert(id) }
                                saved = ids.sorted().joined(separator: ",")
                            }
                        }
                        ForEach(Array(store.vehicles(id).enumerated()), id: \.offset) { _, row in
                            VStack(alignment: .leading, spacing: 6) {
                                Text("车辆 " + row.vehicleID).font(.headline)
                                Text("采集时间：" + row.collected)
                                Text("GPS：" + row.longitude + ", " + row.latitude)
                                Text("方向码：" + row.direction + " · 速度原值：" + row.speed)
                            }.font(.subheadline)
                        }
                    }.navigationTitle("官方车辆记录").navigationBarTitleDisplayMode(.inline)
                    .refreshable { await store.refresh() }
                }
            }
            if path.isEmpty {
                ShaoxingTabBar(selection: $tab).padding(.horizontal, ShaoxingTheme.Space.tabInset).padding(.top, ShaoxingTheme.Space.tabTopGap).padding(.bottom, 3)
            }
        }.background { ShaoxingPaperBackground().ignoresSafeArea() }
        .preferredColorScheme(.light).tint(ShaoxingTheme.green)
        .sheet(isPresented: $config) {
            NavigationStack {
                Form {
                    Section("绍兴官方接口") {
                        SecureField("AppSecret", text: $draft).autocorrectionDisabled().textInputAutocapitalization(.never)
                        Button("连接官方接口") { store.configure(draft); draft = ""; config = false }
                            .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        Text("仅在内存中使用密钥。").font(.footnote)
                    }
                    Button("切回原接口") { draft = ""; store.configure(""); config = false; onLegacy() }
                }.navigationTitle("数据源").navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("关闭") { draft = ""; config = false } } }
            }
        }.task(id: "\(phase)-\(store.revision)") {
            if phase == .active { await store.run() }
        }
    }
}
