import SwiftUI
import CoreLocation
import MapKit
import UIKit

@main
struct BusXApp: App {
    var body: some Scene { WindowGroup { RootView() } }
}

struct Direction: Identifiable, Hashable {
    let id: String
    let destination: String
    let first: String
    let last: String
    let fare: String
    let station: String
    let stationID: String?
    let stationOrder: Int?
    let distance: Int?
    let arrival: Int?
    let next: Int?
    let stations: [TransitAPI.Station]
    let vehicleOrders: [Int]
    let arrivalStatus: String
}

struct BusRoute: Identifiable, Hashable {
    let id: String
    let directions: [Direction]
    var originalName: String? = nil
    var name: String { String(id.split(separator: "|", maxSplits: 1).first ?? Substring(id)) }
}

private let ink = ShaoxingTheme.ink
private let muted = ShaoxingTheme.secondary
private let orange = ShaoxingTheme.green
private let arrivalRed = ShaoxingTheme.cinnabar
private let edge = ShaoxingTheme.cardBorder

final class LocationService: NSObject, ObservableObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var active = false
    @Published private(set) var fix: CLLocation?
    @Published private(set) var revision = 0
    @Published private(set) var status = "定位未启用"
    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyNearestTenMeters
        manager.distanceFilter = 35
    }
    func locate() {
        active = true
        switch manager.authorizationStatus {
        case .notDetermined:
            status = "等待定位授权"
            manager.requestWhenInUseAuthorization()
        case .authorizedWhenInUse, .authorizedAlways:
            status = "正在定位"
            manager.startUpdatingLocation()
            manager.requestLocation()
        case .denied, .restricted:
            clear("定位权限未开启")
        @unknown default:
            clear("定位不可用")
        }
    }
    func stop() {
        active = false
        manager.stopUpdatingLocation()
    }
    private func clear(_ message: String) {
        if fix != nil { fix = nil; revision += 1 }
        status = message
    }
    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if manager.authorizationStatus == .denied || manager.authorizationStatus == .restricted {
            clear("定位权限未开启")
        } else if active && (manager.authorizationStatus == .authorizedWhenInUse || manager.authorizationStatus == .authorizedAlways) {
            locate()
        }
    }
    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard active, let point = locations.last(where: {
            $0.horizontalAccuracy >= 0 && CLLocationCoordinate2DIsValid($0.coordinate)
                && abs($0.timestamp.timeIntervalSinceNow) < 180
        }) else { return }
        let changed = fix.map { old in
            old.distance(from: point) >= 35 || abs(old.horizontalAccuracy - point.horizontalAccuracy) >= 50
        } ?? true
        if changed { fix = point; revision += 1 }
        status = point.horizontalAccuracy > 100 ? "定位精度较低" : "定位成功"
    }
    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        if fix == nil { status = "定位失败，请重试" }
    }
}

private enum Destination: Hashable {
    case directory
    case route(lineID: String, label: String, stationID: String?, order: Int?)
    case stop(name: String, physicalID: String, namesakeID: String?)
}

struct RootView: View {
    @AppStorage("pingshuiSampleFollowedRoutes") private var stored = "60,61,63,101,D1001"
    @StateObject private var live = LiveSampleStore()
    @StateObject private var board = StationBoardStore()
    @StateObject private var location = LocationService()
    @Environment(\.scenePhase) private var scenePhase
    @State private var selectedTab = 0
    @State private var homePath: [Destination] = []
    @State private var searchPath: [Destination] = []
    @State private var followPath: [Destination] = []
    private var followed: Set<String> { Set(stored.split(separator: ",").map(String.init)) }
    private var atRoot: Bool {
        selectedTab == 0 ? homePath.isEmpty : selectedTab == 1 ? searchPath.isEmpty : followPath.isEmpty
    }
    private func toggle(_ id: String) {
        var ids = followed
        if ids.contains(id) { ids.remove(id) } else { ids.insert(id) }
        stored = ids.sorted().joined(separator: ",")
    }

    @ViewBuilder private func destination(_ target: Destination) -> some View {
        switch target {
        case .directory:
            CityDirectoryPage(live: live)
        case let .route(lineID, label, stationID, order):
            RouteLoader(live: live, lineID: lineID, label: label, stationID: stationID,
                        order: order, followed: followed, toggle: toggle)
        case let .stop(name, physicalID, namesakeID):
            StopPage(live: live, name: name, physicalID: physicalID, namesakeID: namesakeID)
        }
    }

    var body: some View {
        VStack(spacing: 0) {
        ZStack {
            NavigationStack(path: $homePath) {
                HomeView(board: board, location: location, onOpenRoute: { homePath.append($0) })
                    .navigationDestination(for: Destination.self, destination: destination)
            }
            .opacity(selectedTab == 0 ? 1 : 0)
            .allowsHitTesting(selectedTab == 0)
            .accessibilityHidden(selectedTab != 0)
            NavigationStack(path: $searchPath) {
                SearchPage(live: live, location: location, active: selectedTab == 1 && searchPath.isEmpty,
                           followed: followed)
                    .navigationDestination(for: Destination.self, destination: destination)
            }
            .opacity(selectedTab == 1 ? 1 : 0)
            .allowsHitTesting(selectedTab == 1)
            .accessibilityHidden(selectedTab != 1)
            NavigationStack(path: $followPath) {
                FollowPage(live: live, followed: followed, toggle: toggle, openSearch: { selectedTab = 1 })
                    .navigationDestination(for: Destination.self, destination: destination)
            }
            .opacity(selectedTab == 2 ? 1 : 0)
            .allowsHitTesting(selectedTab == 2)
            .accessibilityHidden(selectedTab != 2)
        }
            if atRoot {
                ShaoxingTabBar(selection: $selectedTab)
                    .padding(.horizontal, ShaoxingTheme.Space.tabInset)
                    .padding(.top, ShaoxingTheme.Space.tabTopGap)
                    .padding(.bottom, 3)
            }
        }
        .font(.system(size: ShaoxingTheme.TypeSize.body))
        .tint(orange)
        .background { HomeCanvas().ignoresSafeArea() }
        .preferredColorScheme(.light)
        .task(id: scenePhase) {
            if scenePhase == .active { location.locate() } else { location.stop() }
        }
        .task(id: "\(scenePhase)-\(stored)") {
            if scenePhase == .active {
                while !Task.isCancelled {
                    await live.warm(followed: followed)
                    do { try await Task.sleep(nanoseconds: 180_000_000_000) } catch { return }
                }
            }
        }
        .onChange(of: location.revision) { _, _ in
            board.resetForLocation()
            live.updateLocation(location.fix)
        }
        .task(id: "\(scenePhase)-\(location.revision)-\(board.revision)") {
            if scenePhase == .active {
                live.updateLocation(location.fix)
                await board.run(location: location.fix, live: live)
            }
        }
    }
}

private struct HomeView: View {
    @ObservedObject var board: StationBoardStore
    @ObservedObject var location: LocationService
    @State private var choosingStation = false
    let onOpenRoute: (Destination) -> Void

    private var items: [ShaoxingRouteItem] {
        board.routes.flatMap { route in
            route.directions.map { direction in
                ShaoxingRouteItem(id: direction.id,
                    routeName: presentationRouteName(route.originalName ?? route.name),
                    destination: direction.displayDestination(routeName: route.name),
                    arrival: direction.arrival, next: direction.next,
                    first: direction.first, last: direction.last, fare: direction.fare,
                    arrivalStatus: direction.arrivalStatus)
            }
        }
    }

    var body: some View {
        ShaoxingHomeView(stationTitle: board.stationTitle, routeCount: board.routes.count,
                         routes: items, emptyStatus: board.status,
                         onSelectStation: { choosingStation = true },
                         onRefresh: { board.select(board.selectedID) },
                         onRetry: { location.locate(); board.select(nil) },
                         onOpenRoute: { item in
                             for route in board.routes {
                                 if let direction = route.directions.first(where: { $0.id == item.id }) {
                                     onOpenRoute(.route(lineID: direction.id, label: route.name,
                                                        stationID: direction.stationID, order: direction.stationOrder))
                                     return
                                 }
                             }
                         })
        .toolbar(.hidden, for: .navigationBar)
        .sheet(isPresented: $choosingStation) {
            NavigationStack {
                List {
                    Button("自动选择最近站台") { board.select(nil); choosingStation = false }
                    ForEach(board.nearby) { stop in
                        Button {
                            board.select(stop.id); choosingStation = false
                        } label: {
                            HStack {
                                Text(stop.sn).foregroundStyle(ink)
                                Spacer()
                                if let distance = stop.distance, distance.isFinite {
                                    Text("约 \(Int(distance)) 米").font(.system(size: ShaoxingTheme.TypeSize.caption)).foregroundStyle(muted)
                                }
                                if board.selectedID == stop.id { Image(systemName: "checkmark").foregroundStyle(orange) }
                            }
                        }
                    }
                }
                .scrollContentBackground(.hidden)
                .background(ShaoxingTheme.paper)
                .navigationTitle("选择当前站台")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("关闭") { choosingStation = false }
                    }
                }
            }
        }
    }
}

// Presentation only: retain the original route identifiers and API names.
private func presentationRouteName(_ name: String) -> String {
    let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
    let bracket = trimmed.firstIndex(where: { "（(".contains($0) }) ?? trimmed.endIndex
    let main = String(trimmed[..<bracket]).trimmingCharacters(in: .whitespaces)
    let suffix = String(trimmed[bracket...])
    if main.range(of: "^[A-Za-z]*[0-9]+[A-Za-z]*$", options: .regularExpression) != nil {
        return main + "路" + suffix
    }
    return trimmed
}

private struct HomeCanvas: View {
    var body: some View { ShaoxingPaperBackground() }
}

// Read-only section headers; no station-selector affordance on other tabs.
private struct HomeHeader: View {
    let dataStatus: String
    var stationTitle: String
    var showsSchedule: Bool = false
    var body: some View {
        VStack(alignment: .leading, spacing: ShaoxingTheme.Space.titleGap) {
            HStack(spacing: ShaoxingTheme.Space.titleGap) {
                Text("我爱绍兴")
                    .font(ShaoxingTheme.serif(ShaoxingTheme.TypeSize.brand, weight: .bold))
                    .tracking(ShaoxingTheme.TypeSize.brandTracking)
                    .foregroundStyle(ink)
                VStack(spacing: 0) {
                    Text("绍")
                    Text("兴")
                }
                .font(.system(size: ShaoxingTheme.TypeSize.seal, weight: .semibold))
                .foregroundStyle(.white)
                .padding(5)
                .background(ShaoxingTheme.cinnabar, in: RoundedRectangle(cornerRadius: 3))
                .accessibilityHidden(true)
                Spacer(minLength: 0)
            }
            Text(stationTitle)
                .font(.system(size: ShaoxingTheme.TypeSize.station, weight: .semibold))
                .foregroundStyle(ink)
            Text(dataStatus)
                .font(.system(size: ShaoxingTheme.TypeSize.caption))
                .foregroundStyle(muted)
            if showsSchedule {
                Text("首末班为始发时刻")
                    .font(.system(size: ShaoxingTheme.TypeSize.caption))
                    .foregroundStyle(muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, ShaoxingTheme.Space.headerTop)
        .padding(.bottom, ShaoxingTheme.Space.titleGap)
    }
}

private extension Direction {
    func displayDestination(routeName: String) -> String {
        if routeName == "D1001" && destination.contains("鉴湖街道办事处") {
            return "地铁栖湖站方向"
        }
        return destination
    }
}

private struct Surface<Content: View>: View {
    let content: Content
    init(@ViewBuilder content: () -> Content) { self.content = content() }
    var body: some View {
        content.padding(ShaoxingTheme.Space.cardInset)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.white, in: RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius))
            .overlay {
                RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius)
                    .strokeBorder(edge, lineWidth: ShaoxingTheme.Space.borderWidth)
            }
            .shadow(color: ink.opacity(0.045), radius: 6, x: 0, y: 3)
    }
}

private struct SearchPage: View {
    @ObservedObject var live: LiveSampleStore
    @ObservedObject var location: LocationService
    let active: Bool
    let followed: Set<String>
    @AppStorage("busSearchHistory") private var historyStorage = ""
    @State private var query = ""
    @State private var mode = 0
    @State private var results: TransitAPI.SearchResponse?
    @State private var error: String?
    @State private var loading = false
    @State private var nearby: [TransitAPI.NearbyStop] = []
    @State private var nearbyState = "定位后查询附近站点"
    @State private var nearbyNonce = 0
    @State private var officialTestVisible = false
    @FocusState private var focused: Bool

    private var keyword: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var history: [String] { historyStorage.split(separator: "\u{241F}").map(String.init) }
    private func remember() {
        guard !keyword.isEmpty, !keyword.contains("\u{241F}") else { return }
        historyStorage = ([keyword] + history.filter { $0 != keyword }).prefix(6).joined(separator: "\u{241F}")
    }

    var body: some View {
        VStack(spacing: 8) {
            HomeHeader(dataStatus: "实时公交查询", stationTitle: "线路与站点", showsSchedule: false)
                .padding(.horizontal, 20)
            HStack(spacing: 9) {
                Image(systemName: "magnifyingglass").foregroundStyle(muted)
                TextField("搜索线路、站点（如：60路）", text: $query)
                    .focused($focused).submitLabel(.search)
                    .onSubmit { remember(); focused = false }
                if !query.isEmpty {
                    Button { query = ""; results = nil } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(muted)
                    }.accessibilityLabel("清空搜索")
                }
            }
            .padding(14).background(.white, in: Capsule())
            .overlay { Capsule().strokeBorder(ShaoxingTheme.stationBorder, lineWidth: 1) }
            .padding(.horizontal, ShaoxingTheme.Space.listInset)

            ScrollView {
                VStack(spacing: 12) {
                    HStack(spacing: 10) {
                        searchMode(1, title: "查线路", subtitle: "站点、首末时间", symbol: "bus.fill", tint: orange)
                        searchMode(2, title: "查站点", subtitle: "途经线路、到站", symbol: "mappin.and.ellipse", tint: ShaoxingTheme.green)
                    }
                    if keyword.isEmpty {
                        Surface {
                            Button { officialTestVisible = true } label: {
                                HStack {
                                    Label("绍兴官方数据测试", systemImage: "network")
                                        .font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                                        .foregroundStyle(ink)
                                    Spacer()
                                    Image(systemName: "chevron.right").foregroundStyle(muted)
                                }
                            }.buttonStyle(.plain)
                        }
                        if !history.isEmpty {
                            Surface {
                                VStack(alignment: .leading, spacing: 12) {
                                    HStack {
                                        Label("最近查询", systemImage: "clock").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                                        Spacer()
                                        Button("清空") { historyStorage = "" }.font(.system(size: ShaoxingTheme.TypeSize.subheadline))
                                    }
                                    ForEach(history, id: \.self) { value in
                                        Button { query = value; mode = 0 } label: {
                                            HStack { Text(value); Spacer(); Image(systemName: "arrow.up.left") }
                                                .font(.system(size: ShaoxingTheme.TypeSize.subheadline)).foregroundStyle(ink)
                                        }.buttonStyle(.plain)
                                    }
                                }
                            }
                        }
                        Surface {
                            NavigationLink(value: Destination.directory) {
                                HStack {
                                    Label("全市公交线路", systemImage: "list.bullet.rectangle").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold)).foregroundStyle(ink)
                                    Spacer()
                                    Text("已缓存 \(live.directory.count) 条").font(.system(size: ShaoxingTheme.TypeSize.caption)).foregroundStyle(muted)
                                    Image(systemName: "chevron.right").foregroundStyle(muted)
                                }
                            }.buttonStyle(.plain)
                        }
                        Surface {
                            VStack(alignment: .leading, spacing: 12) {
                                Label("常用线路", systemImage: "star").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                                LazyVGrid(columns: [GridItem(.adaptive(minimum: 70), spacing: 8)], spacing: 8) {
                                    ForEach(live.routes.filter { followed.contains($0.id) }) { route in
                                        if let direction = route.directions.first {
                                            NavigationLink(value: Destination.route(lineID: direction.id, label: route.name, stationID: nil, order: nil)) {
                                                Text(presentationRouteName(route.name)).font(ShaoxingTheme.serif(ShaoxingTheme.TypeSize.frequentRoute, weight: .bold))
                                                    .multilineTextAlignment(.center)
                                                    .fixedSize(horizontal: false, vertical: true)
                                                    .foregroundStyle(ShaoxingTheme.green).frame(maxWidth: .infinity).padding(.vertical, 10)
                                                    .background(ShaoxingTheme.paleGreen, in: RoundedRectangle(cornerRadius: 9))
                                            }.buttonStyle(.plain)
                                        }
                                    }
                                }
                            }
                        }
                        Surface {
                            VStack(alignment: .leading, spacing: 12) {
                                HStack {
                                    Label("附近站点", systemImage: "mappin.circle").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                                    Spacer()
                                    Button("重新定位") { location.locate(); nearbyNonce += 1 }.font(.system(size: ShaoxingTheme.TypeSize.subheadline))
                                }
                                if nearby.isEmpty {
                                    Text(nearbyState).font(.system(size: ShaoxingTheme.TypeSize.subheadline)).foregroundStyle(muted)
                                }
                                ForEach(Array(nearby.enumerated()), id: \.offset) { _, stop in
                                    if let physical = stop.physicalStId, !physical.isEmpty {
                                        NavigationLink(value: Destination.stop(name: stop.sn, physicalID: physical, namesakeID: stop.namesakeStId)) {
                                            HStack {
                                                Image(systemName: "bus.fill").foregroundStyle(ShaoxingTheme.green)
                                                Text(stop.sn).foregroundStyle(ink)
                                                Spacer()
                                                if let distance = stop.distance { Text("约 \(Int(distance)) 米").font(.system(size: ShaoxingTheme.TypeSize.subheadline)).foregroundStyle(muted) }
                                                Image(systemName: "chevron.right").font(.system(size: ShaoxingTheme.TypeSize.caption)).foregroundStyle(muted)
                                            }.padding(.vertical, 6)
                                        }.buttonStyle(.plain)
                                    }
                                }
                                Text("附近距离根据近似位置计算").font(.system(size: ShaoxingTheme.TypeSize.footnote)).foregroundStyle(muted)
                            }
                        }
                    } else {
                        resultContent
                    }
                }.padding(.horizontal, ShaoxingTheme.Space.listInset).padding(.bottom, ShaoxingTheme.Space.listGap)
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .toolbar(.hidden, for: .navigationBar)
        .sheet(isPresented: $officialTestVisible) { OfficialTransitTestView() }
        .task(id: "\(active)-\(keyword)") {
            guard active, !keyword.isEmpty else { return }
            let term = keyword
            let cached = live.localLookup(term)
            results = cached; error = nil; loading = cached.lines.isEmpty
            do {
                try await Task.sleep(nanoseconds: 650_000_000)
                let value = try await live.lookup(term)
                try Task.checkCancellation()
                results = value; loading = false
            } catch is CancellationError {
            } catch {
                if !Task.isCancelled { self.error = cached.lines.isEmpty ? "查询失败，请重试" : nil; loading = false }
            }
        }
        .task(id: "\(active)-\(location.revision)-\(nearbyNonce)") {
            guard active else { return }
            guard let point = location.fix, point.horizontalAccuracy <= 1500 else {
                nearby = []; nearbyState = location.status; return
            }
            do {
                nearbyState = "正在查询"
                let value = try await live.nearby(point)
                try Task.checkCancellation()
                nearby = value; nearbyState = "附近暂无公交站点"
            } catch is CancellationError {
            } catch {
                if !Task.isCancelled { nearby = []; nearbyState = "附近站点查询失败" }
            }
        }
    }

    private func searchMode(_ id: Int, title: String, subtitle: String, symbol: String, tint: Color) -> some View {
        Button {
            mode = mode == id ? 0 : id
            focused = true
        } label: {
            HStack(spacing: 8) {
                Image(systemName: symbol).font(.system(size: 24, weight: .semibold)).foregroundStyle(tint)
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold)).foregroundStyle(ink)
                    Text(subtitle).font(.system(size: ShaoxingTheme.TypeSize.footnote)).foregroundStyle(ink)
                }
                Spacer(minLength: 0)
            }.padding(12).frame(maxWidth: .infinity)
                .background(tint.opacity(mode == id ? 0.22 : 0.10), in: RoundedRectangle(cornerRadius: 14))
                .overlay { RoundedRectangle(cornerRadius: 14).strokeBorder(.white, lineWidth: 2) }
        }.buttonStyle(.plain)
    }

    @ViewBuilder private var resultContent: some View {
        if loading { ProgressView("正在查询").padding() }
        else if let error { Text(error).foregroundStyle(muted).padding() }
        else if let results {
            let lines = results.lines.filter { $0.isSubway != true }
            let stops = (results.stations ?? []).filter { $0.isSubway != true }
            if mode != 2 && !lines.isEmpty {
                Surface {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("公交线路").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                        ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                            VStack(alignment: .leading, spacing: 7) {
                                Text(verbatim: presentationRouteName(line.name)).font(.system(size: ShaoxingTheme.TypeSize.resultTitle, weight: .bold)).foregroundStyle(ink)
                                if let directions = line.directions, !directions.isEmpty {
                                    ForEach(directions, id: \.lineId) { d in
                                        NavigationLink(value: Destination.route(lineID: d.lineId, label: line.name, stationID: nil, order: nil)) {
                                            HStack {
                                                Text("往 " + d.endSn).foregroundStyle(orange)
                                                Spacer()
                                                Image(systemName: "chevron.right").foregroundStyle(muted)
                                            }.padding(.vertical, 4)
                                        }.buttonStyle(.plain).simultaneousGesture(TapGesture().onEnded { remember() })
                                    }
                                } else {
                                    NavigationLink("查看线路", value: Destination.route(lineID: line.lineId, label: line.name, stationID: nil, order: nil))
                                        .simultaneousGesture(TapGesture().onEnded { remember() })
                                }
                                Divider()
                            }
                        }
                    }
                }
            }
            if mode != 1 && !stops.isEmpty {
                Surface {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("公交站点").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                        ForEach(Array(stops.enumerated()), id: \.offset) { _, stop in
                            if let physical = stop.physicalStId, !physical.isEmpty {
                                NavigationLink(value: Destination.stop(name: stop.sn, physicalID: physical, namesakeID: stop.namesakeStId)) {
                                    HStack {
                                        Image(systemName: "mappin.circle").foregroundStyle(orange)
                                        Text(stop.sn).foregroundStyle(ink)
                                        Spacer()
                                        Image(systemName: "chevron.right").foregroundStyle(muted)
                                    }.padding(.vertical, 5)
                                }.buttonStyle(.plain).simultaneousGesture(TapGesture().onEnded { remember() })
                            } else {
                                Text(stop.sn + "（暂无站台详情）").foregroundStyle(muted)
                            }
                        }
                    }
                }
            }
            if (mode == 2 || lines.isEmpty) && (mode == 1 || stops.isEmpty) {
                ContentUnavailableView("没有匹配结果", systemImage: "magnifyingglass")
            }
        }
    }
}

private func routeColor(_ name: String) -> Color { ShaoxingTheme.green }

private struct FollowPage: View {
    @ObservedObject var live: LiveSampleStore
    let followed: Set<String>
    let toggle: (String) -> Void
    let openSearch: () -> Void
    var body: some View {
        VStack(spacing: 10) {
            HomeHeader(dataStatus: "我的关注", stationTitle: "常用公交", showsSchedule: false)
                .padding(.horizontal, 20)
            ScrollView {
                VStack(spacing: 10) {
                    if followed.isEmpty {
                        ContentUnavailableView("暂无关注线路", systemImage: "star")
                    }
                    ForEach(LiveSampleStore.sampleRoutes.filter { followed.contains($0) } + followed.subtracting(LiveSampleStore.sampleRoutes).sorted(), id: \.self) { id in
                        Surface {
                            HStack(spacing: 12) {
                                Text(presentationRouteName(LiveSampleStore.name(id)))
                                    .font(ShaoxingTheme.serif(ShaoxingTheme.TypeSize.followedRoute, weight: .bold)).foregroundStyle(ShaoxingTheme.green)
                                if let route = live.routes.first(where: { $0.id == id }), let d = route.directions.first {
                                    NavigationLink(value: Destination.route(lineID: d.id, label: route.name, stationID: nil, order: nil)) {
                                        VStack(alignment: .leading) {
                                            ForEach(route.directions) { dir in Text("往 " + dir.destination).font(.system(size: ShaoxingTheme.TypeSize.caption)).foregroundStyle(ink) }
                                        }
                                    }.buttonStyle(.plain)
                                }
                                Spacer()
                                Button("取消关注") { toggle(id) }.font(.system(size: ShaoxingTheme.TypeSize.subheadline)).buttonStyle(.bordered)
                            }
                        }
                    }
                    Button("查询并添加线路", action: openSearch).buttonStyle(.borderedProminent)
                }.padding(.horizontal, ShaoxingTheme.Space.listInset)
            }
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .toolbar(.hidden, for: .navigationBar)
    }
}

private struct StopPage: View {
    @ObservedObject var live: LiveSampleStore
    let name: String
    let physicalID: String
    let namesakeID: String?
    @State private var detail: TransitAPI.StopDetail?
    @State private var loadFailed = false
    @State private var retry = 0

    var body: some View {
        ScrollView {
            pageContent
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .navigationTitle(name).navigationBarTitleDisplayMode(.inline)
        .task(id: retry) {
            loadFailed = false
            do { detail = try await live.platforms(physicalID: physicalID, namesakeID: namesakeID) }
            catch { if !Task.isCancelled { self.loadFailed = true } }
        }
    }

    @ViewBuilder private var pageContent: some View {
        if let detail {
            VStack(spacing: 12) {
                ForEach(detail.stations.indices, id: \.self) { index in
                    StopPlatformCard(platform: detail.stations[index])
                }
                if detail.stations.isEmpty {
                    ContentUnavailableView("暂无站点数据", systemImage: "bus")
                }
            }.padding(12)
        } else if loadFailed {
            Button("查询失败，重新加载") { retry += 1 }.padding()
        } else {
            ProgressView("正在加载站台").padding()
        }
    }
}

private struct StopPlatformCard: View {
    let platform: TransitAPI.StopPlatform
    private var lines: [TransitAPI.NearbyLine] { platform.lines ?? [] }

    var body: some View {
        Surface {
            VStack(alignment: .leading, spacing: 10) {
                Label(platform.sn, systemImage: "mappin.circle").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                ForEach(lines.indices, id: \.self) { index in
                    StopLineLink(line: lines[index], platformID: platform.sId)
                }
            }
        }
    }
}

private struct StopLineLink: View {
    let line: TransitAPI.NearbyLine
    let platformID: String

    private var target: Destination {
        let stationID: String = line.targetStationId ?? platformID
        return .route(lineID: line.lineId, label: line.name,
                      stationID: stationID, order: line.targetOrder)
    }

    private var destinationText: String {
        let name: String = line.endSn ?? "—"
        return "往 \(name)"
    }

    var body: some View {
        NavigationLink(value: target) {
            HStack {
                Text(verbatim: presentationRouteName(line.name)).font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold)).foregroundColor(ink)
                Text(verbatim: destinationText).foregroundColor(orange)
                Spacer()
                Image(systemName: "chevron.right").foregroundColor(muted)
            }.padding(.vertical, 6)
        }.buttonStyle(.plain)
    }
}

private struct RouteLoader: View {
    @ObservedObject var live: LiveSampleStore
    let lineID: String
    let label: String
    let stationID: String?
    let order: Int?
    let followed: Set<String>
    let toggle: (String) -> Void
    @State private var key: String?
    @State private var failure = false
    @State private var retry = 0
    var body: some View {
        Group {
            if let key {
                DetailPage(live: live, routeKey: key, lineID: lineID, stationID: stationID,
                           order: order, followed: followed.contains(key), toggle: { toggle(key) })
            } else if failure {
                Button("线路加载失败，重试") { retry += 1 }.padding()
            } else { ProgressView("正在加载线路") }
        }
        .task(id: retry) {
            failure = false
            do { key = try await live.loadRoute(lineID: lineID, label: label) }
            catch { if !Task.isCancelled { failure = true } }
        }
    }
}

private struct DetailPage: View {
    @ObservedObject var live: LiveSampleStore
    let routeKey: String
    let initialLineID: String
    let initialStationID: String?
    let initialOrder: Int?
    let toggle: () -> Void
    @Environment(\.scenePhase) private var scenePhase
    @State private var lineID: String
    @State private var following: Bool
    @State private var manual: [String: String] = [:]
    @State private var positions: [Int] = []
    @State private var realtime: TransitAPI.Realtime?
    @State private var observed: Date?
    @State private var now = Date()
    @State private var updateStatus = "正在更新"
    @State private var nonce = 0
    @State private var mapVisible = false

    init(live: LiveSampleStore, routeKey: String, lineID: String, stationID: String?, order: Int?,
         followed: Bool, toggle: @escaping () -> Void) {
        self.live = live; self.routeKey = routeKey; self.initialLineID = lineID
        self.initialStationID = stationID; self.initialOrder = order; self.toggle = toggle
        _lineID = State(initialValue: lineID); _following = State(initialValue: followed)
    }
    private var route: BusRoute? { live.routes.first { $0.id == routeKey } }
    private var direction: Direction? { route?.directions.first { $0.id == lineID } ?? route?.directions.first }
    private var stop: TransitAPI.Station? {
        guard let d = direction else { return nil }
        if let id = manual[d.id], let found = d.stations.first(where: { $0.id == id }) { return found }
        if d.id == initialLineID, let initialStationID,
           let found = d.stations.first(where: { $0.sId == initialStationID && (initialOrder == nil || $0.order == initialOrder) }) { return found }
        return live.selectedStop(lineID: d.id)
    }
    private var arrivals: [Int] {
        guard let realtime, realtime.realData, let observed,
              now.timeIntervalSince(observed) <= 90, realtime.targetOrder == stop?.order,
              realtime.line?.lineId == direction?.id else { return [] }
        return realtime.buses.compactMap { bus -> Int? in
            guard let eta = bus.eta else { return nil }
            if let t = eta.arrivalTime, t >= 0 {
                return eta.secondsRemaining(at: now).map { Int(ceil(Double($0) / 60)) }
            }
            guard let t = eta.travelTime, t >= 0 else { return nil }
            let remaining = Double(t) - max(0, now.timeIntervalSince(observed))
            return remaining >= 0 && remaining <= 86400 ? Int(ceil(remaining / 60)) : nil
        }.sorted()
    }
    private var taskKey: String {
        "\(scenePhase)-\(direction?.id ?? "")-\(stop?.id ?? "")-\(nonce)"
    }
    var body: some View {
        VStack(spacing: 9) {
            if let route, let d = direction {
                VStack(alignment: .leading, spacing: 6) {
                    RouteCardView(route: ShaoxingRouteItem(
                        id: d.id, routeName: presentationRouteName(route.originalName ?? route.name),
                        destination: d.displayDestination(routeName: route.name),
                        arrival: arrivals.first, next: arrivals.dropFirst().first,
                        first: d.first, last: d.last, fare: d.fare,
                        arrivalStatus: stop == nil ? "请选择站点" : updateStatus))
                    HStack(spacing: 5) {
                        Image(systemName: "mappin.and.ellipse").foregroundStyle(ShaoxingTheme.green)
                        Text("乘车站：" + (stop?.sn ?? "未匹配，请选择站点"))
                            .font(.system(size: ShaoxingTheme.TypeSize.subheadline)).foregroundStyle(ink)
                        Spacer(minLength: 0)
                    }
                    Text("首末班为始发时刻").font(.system(size: ShaoxingTheme.TypeSize.footnote)).foregroundStyle(muted)
                }.padding(.horizontal, ShaoxingTheme.Space.listInset)
                HStack(spacing: 5) {
                    ForEach(route.directions) { dir in
                        Button { lineID = dir.id } label: {
                            Text("往 " + dir.displayDestination(routeName: route.name))
                                .font(.system(size: ShaoxingTheme.TypeSize.directionButton, weight: .semibold))
                                .lineLimit(2).minimumScaleFactor(0.8)
                                .foregroundStyle(lineID == dir.id ? orange : ink)
                                .frame(maxWidth: .infinity, minHeight: 42)
                                .background(lineID == dir.id ? orange.opacity(0.10) : .clear, in: Capsule())
                        }.buttonStyle(.plain)
                    }
                }.padding(4).background(.white, in: Capsule()).padding(.horizontal, 8)
                VStack(spacing: 0) {
                    HStack {
                        Text("线路站点").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold))
                        Text("（共 \(d.stations.count) 站）").font(.system(size: ShaoxingTheme.TypeSize.subheadline))
                        Spacer(minLength: 4)
                        Button { mapVisible = true } label: { Label("线路地图", systemImage: "map").font(.system(size: ShaoxingTheme.TypeSize.subheadline)) }
                    }.padding(14)
                    Text("点击站点查看到站预测 · 公交图标为接口返回位置")
                        .font(.system(size: ShaoxingTheme.TypeSize.footnote)).foregroundStyle(muted).frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 14)
                    ScrollViewReader { proxy in
                        ScrollView {
                            LazyVStack(spacing: 0) {
                                ForEach(d.stations) { station in
                                    let selected = station.id == stop?.id
                                    Button { manual[d.id] = station.id } label: {
                                        HStack(spacing: 12) {
                                            ZStack {
                                                Rectangle().fill(edge).frame(width: 2)
                                                Circle().fill(selected ? orange : .white).frame(width: 12, height: 12)
                                                    .overlay { Circle().stroke(selected ? orange : muted, lineWidth: 2) }
                                            }.frame(width: 23, height: 44)
                                            Text(station.sn).font(.system(size: ShaoxingTheme.TypeSize.stationRow, weight: selected ? .bold : .regular))
                                                .foregroundStyle(selected ? orange : ink)
                                            Spacer(minLength: 2)
                                            if positions.contains(station.order) {
                                                Image(systemName: "bus.fill").foregroundStyle(ShaoxingTheme.green)
                                            }
                                        }
                                        .padding(.horizontal, 9)
                                        .background(selected ? orange.opacity(0.09) : Color.clear, in: RoundedRectangle(cornerRadius: 8))
                                        .contentShape(Rectangle())
                                    }
                                    .buttonStyle(.plain)
                                    .id(station.id)
                                    .contextMenu {
                                        Button("恢复默认乘车站") { manual[d.id] = nil; nonce += 1 }
                                    }
                                }
                            }.padding(.horizontal, 8)
                        }
                        .task(id: d.id) {
                            if let id = stop?.id {
                                try? await Task.sleep(nanoseconds: 120_000_000)
                                if !Task.isCancelled { proxy.scrollTo(id, anchor: .center) }
                            }
                        }
                    }
                }
                .background(.white, in: RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius))
                .overlay {
                    RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius)
                        .strokeBorder(edge, lineWidth: 1)
                }
                .padding(.horizontal, ShaoxingTheme.Space.listInset)
                HStack {
                    detailAction("刷新", "arrow.clockwise") { nonce += 1 }
                    detailAction("切换方向", "arrow.left.arrow.right") {
                        if let next = route.directions.first(where: { $0.id != lineID }) { lineID = next.id }
                    }
                    detailAction(following ? "已关注" : "关注", following ? "star.fill" : "star") {
                        toggle(); following.toggle()
                    }
                }.padding(6)
                    .background(.white, in: Capsule())
                    .overlay { Capsule().strokeBorder(ShaoxingTheme.stationBorder, lineWidth: 1) }
                    .padding(.horizontal, ShaoxingTheme.Space.tabInset)
                    .padding(.bottom, 3)
            } else {
                ContentUnavailableView("线路数据暂不可用", systemImage: "bus")
            }
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .navigationTitle(presentationRouteName(route?.name ?? LiveSampleStore.name(routeKey)))
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $mapVisible) {
            if let d = direction { StationMap(stations: d.stations, selected: stop?.id) }
        }
        .task(id: taskKey) { await poll() }
    }
    private func detailAction(_ title: String, _ icon: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 4) {
                Image(systemName: icon).font(.system(size: 21, weight: .medium))
                Text(title).font(.system(size: ShaoxingTheme.TypeSize.caption))
            }.foregroundStyle(ink).frame(maxWidth: .infinity, minHeight: 44)
        }.buttonStyle(.plain)
    }
    private func poll() async {
        positions = []; realtime = nil; observed = nil; updateStatus = "正在更新"
        guard scenePhase == .active, let d = direction else { return }
        let target = stop
        while !Task.isCancelled {
            do {
                let detail = try await live.currentDetail(lineID: d.id)
                try Task.checkCancellation()
                positions = Array(Set((detail.buses ?? []).compactMap { $0.order })).sorted()
            } catch { if Task.isCancelled { return }; positions = [] }
            if let target {
                do {
                    let rt = try await live.refreshDirection(lineID: d.id, station: target)
                    try Task.checkCancellation()
                    realtime = rt; observed = Date(); now = Date()
                    updateStatus = "暂无到站预测"
                } catch {
                    if Task.isCancelled { return }
                    realtime = nil; observed = nil; updateStatus = "更新失败"
                }
            }
            for _ in 0..<6 {
                do { try await Task.sleep(nanoseconds: 10_000_000_000) }
                catch { return }
                now = Date()
                if let observed, now.timeIntervalSince(observed) > 90 { positions = [] }
            }
        }
    }
}

private struct StationMap: View {
    let stations: [TransitAPI.Station]
    let selected: String?
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        NavigationStack {
            Map {
                ForEach(stations) { station in
                    if let lat = station.wgsLat, let lng = station.wgsLng,
                       CLLocationCoordinate2DIsValid(CLLocationCoordinate2D(latitude: lat, longitude: lng)) {
                        Marker(station.sn, coordinate: CLLocationCoordinate2D(latitude: lat, longitude: lng))
                            .tint(station.id == selected ? orange : muted)
                    }
                }
            }
            .safeAreaInset(edge: .bottom) {
                Text("显示接口站点坐标，不代表实际行驶轨迹")
                    .font(.system(size: ShaoxingTheme.TypeSize.caption)).padding(10).frame(maxWidth: .infinity).background(.regularMaterial)
            }
            .navigationTitle("线路站点地图").navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("关闭") { dismiss() } } }
        }
    }
}

private struct CityDirectoryPage: View {
    @ObservedObject var live: LiveSampleStore
    @State private var query = ""
    private var filtered: [TransitAPI.SearchLine] {
        query.isEmpty ? live.directory : live.localLookup(query).lines
    }
    var body: some View {
        List {
            Section {
                Text("已缓存 \(live.directory.count) 条接口返回线路；全市覆盖率尚未核实。其他线路请在查询页在线搜索。")
                    .font(.system(size: ShaoxingTheme.TypeSize.caption)).foregroundStyle(muted)
            }
            ForEach(filtered) { line in
                NavigationLink(value: Destination.route(lineID: line.lineId, label: line.name, stationID: nil, order: nil)) {
                    HStack {
                        Text(verbatim: presentationRouteName(line.name)).font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold)).foregroundStyle(routeColor(line.name))
                        Spacer()
                        if let d = line.directions?.first {
                            Text(d.startSn + " — " + d.endSn).font(.system(size: ShaoxingTheme.TypeSize.caption)).foregroundStyle(muted)
                        }
                    }
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(ShaoxingTheme.paper)
        .navigationTitle("绍兴公交线路")
        .searchable(text: $query, prompt: "搜索已缓存线路")
    }
}
