import SwiftUI
import CoreLocation
import UIKit

@main
struct BusXApp: App {
    var body: some Scene {
        WindowGroup {
            RootView()
        }
    }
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
    case queryRoute(lineID: String, label: String)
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
        case let .queryRoute(lineID, label):
            QueryRoutePage(live: live, lineID: lineID, label: label)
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
                         }, distanceText: board.distanceText)
        .toolbar(.hidden, for: .navigationBar)
        .sheet(isPresented: $choosingStation) {
            NavigationStack {
                List {
                    Button("自动选择最近车站") { board.select(nil); choosingStation = false }
                    ForEach(board.nearby) { stop in
                        Button {
                            board.select(stop.id); choosingStation = false
                        } label: {
                            HStack {
                                Text(board.isOpposite(stop) ? stop.sn + "（对面车站）" : (stop.sn == board.stationTitle && stop.id != board.selectedID ? stop.sn + "（其他站台）" : stop.sn)).foregroundStyle(ink)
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
                .navigationTitle("换个车站")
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
        VStack(alignment: .leading, spacing: 8) {
            if !dataStatus.isEmpty { Text(dataStatus).font(.system(size: 14, weight: .medium)).foregroundStyle(orange) }
            Text(stationTitle).font(.system(size: 36, weight: .bold, design: .serif))
                .foregroundStyle(ink).padding(.trailing, 46)
            Capsule().fill(arrivalRed).frame(width: 36, height: 4)
        }.frame(maxWidth: .infinity, alignment: .leading)
            .overlay(alignment: .topTrailing) { SealStamp().offset(x: -2, y: -6) }
            .padding(.top, 8).padding(.bottom, 10)
    }
}

private extension Direction {
    func displayDestination(routeName: String) -> String { destination }
}

private struct Surface<Content: View>: View {
    let content: Content
    init(@ViewBuilder content: () -> Content) { self.content = content() }
    var body: some View {
        content.padding(ShaoxingTheme.Space.cardInset)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(ShaoxingTheme.card, in: RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius))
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
    @FocusState private var focused: Bool

    private var keyword: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var history: [String] { historyStorage.split(separator: "\u{241F}").map(String.init) }
    private func remember() {
        guard !keyword.isEmpty, !keyword.contains("\u{241F}") else { return }
        historyStorage = ([keyword] + history.filter { $0 != keyword }).prefix(6).joined(separator: "\u{241F}")
    }

    var body: some View {
        VStack(spacing: 8) {
            HomeHeader(dataStatus: "", stationTitle: "线路与站点", showsSchedule: false)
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
                        searchMode(1, title: "查线路", subtitle: "经过哪些地方", symbol: "bus.fill", tint: orange)
                        searchMode(2, title: "查站点", subtitle: "哪些公交经过", symbol: "mappin.and.ellipse", tint: ShaoxingTheme.green)
                    }
                    if !keyword.isEmpty { resultContent }
                }.padding(.horizontal, ShaoxingTheme.Space.listInset).padding(.bottom, ShaoxingTheme.Space.listGap)
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .toolbar(.hidden, for: .navigationBar)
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
                                        NavigationLink(value: Destination.queryRoute(lineID: d.lineId, label: line.name)) {
                                            HStack {
                                                Text("往 " + d.endSn).foregroundStyle(orange)
                                                Spacer()
                                                Image(systemName: "chevron.right").foregroundStyle(muted)
                                            }.padding(.vertical, 4)
                                        }.buttonStyle(.plain).simultaneousGesture(TapGesture().onEnded { remember() })
                                    }
                                } else {
                                    NavigationLink("查看线路", value: Destination.queryRoute(lineID: line.lineId, label: line.name))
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
            HomeHeader(dataStatus: "关注", stationTitle: "我的关注", showsSchedule: false)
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
        .navigationTitle("站点详情").navigationBarTitleDisplayMode(.inline)
        .task(id: retry) {
            loadFailed = false
            do { detail = try await live.platforms(physicalID: physicalID, namesakeID: namesakeID) }
            catch { if !Task.isCancelled { self.loadFailed = true } }
        }
    }

    @ViewBuilder private var pageContent: some View {
        if let detail {
            VStack(spacing: 12) {
                Surface {
                    HStack(spacing: 12) {
                        Image(systemName: "mappin.and.ellipse").font(.system(size: 30)).foregroundStyle(orange)
                        VStack(alignment: .leading, spacing: 5) {
                            Text(name).font(.system(size: 30, weight: .bold)).foregroundStyle(ink)
                            Text("共 \(Set(detail.stations.flatMap { ($0.lines ?? []).map(\.name) }).count) 条公交线路经停").foregroundStyle(muted)
                        }
                        Spacer()
                    }
                }
                ForEach(detail.stations.indices, id: \.self) { index in
                    StopPlatformCard(platform: detail.stations[index], index: index + 1)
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
    let index: Int
    private var lines: [TransitAPI.NearbyLine] { platform.lines ?? [] }

    var body: some View {
        Surface {
            VStack(alignment: .leading, spacing: 10) {
                Label("站台 \(index) · " + platform.sn, systemImage: "bus").font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold)).foregroundStyle(orange).frame(maxWidth: .infinity, alignment: .leading).padding(10).background(orange.opacity(0.09), in: RoundedRectangle(cornerRadius: 10))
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
        return .queryRoute(lineID: line.lineId, label: line.name)
    }

    private var destinationText: String {
        let name: String = line.endSn ?? "—"
        return "往 \(name)"
    }

    var body: some View {
        NavigationLink(value: target) {
            HStack {
                Text(verbatim: presentationRouteName(line.name)).font(.system(size: ShaoxingTheme.TypeSize.headline, weight: .semibold)).foregroundColor(orange).padding(.horizontal, 10).padding(.vertical, 6).background(orange.opacity(0.09), in: Capsule())
                Text(verbatim: destinationText).foregroundColor(orange)
                Spacer()
                Image(systemName: "chevron.right").foregroundColor(muted)
            }.padding(.vertical, 6)
        }.buttonStyle(.plain)
    }
}


private struct QueryRoutePage: View {
    @ObservedObject var live: LiveSampleStore
    let lineID: String
    let label: String
    @State private var key: String?
    @State private var selectedID: String?
    @State private var failed = false
    @State private var retry = 0

    var body: some View {
        ScrollView {
            if let key, let route = live.routes.first(where: { $0.id == key }),
               let d = route.directions.first(where: { $0.id == (selectedID ?? lineID) }) {
                VStack(spacing: 12) {
                    Surface {
                        VStack(alignment: .leading, spacing: 10) {
                            Label(presentationRouteName(route.originalName ?? route.name), systemImage: "bus.fill")
                                .font(.system(size: 30, weight: .bold)).foregroundStyle(ink)
                            Text((d.stations.first?.sn ?? "—") + " → " + d.destination)
                                .font(.system(size: 17, weight: .medium)).foregroundStyle(ink)
                            HStack {
                                Text("票价：" + d.fare)
                                Spacer()
                                Text("头班 " + d.first)
                                Spacer()
                                Text("末班 " + d.last)
                            }.font(.system(size: 13, weight: .medium)).foregroundStyle(orange)
                        }
                    }
                    HStack(spacing: 4) {
                        ForEach(route.directions) { dir in
                            Button { selectedID = dir.id } label: {
                                Text("往 " + dir.destination)
                                    .font(.system(size: 15, weight: .semibold))
                                    .foregroundStyle(d.id == dir.id ? orange : ink)
                                    .frame(maxWidth: .infinity, minHeight: 44)
                                    .background(d.id == dir.id ? orange.opacity(0.10) : .clear, in: Capsule())
                            }.buttonStyle(.plain)
                        }
                    }.padding(4).background(.white, in: Capsule())
                    Surface {
                        VStack(alignment: .leading, spacing: 0) {
                            Label("沿途站点（共 \(d.stations.count) 站）", systemImage: "list.bullet")
                                .font(.system(size: 19, weight: .semibold)).padding(.bottom, 12)
                            ForEach(Array(d.stations.enumerated()), id: \.offset) { index, station in
                                let endpoint = index == 0 || index == d.stations.count - 1
                                HStack(spacing: 12) {
                                    ZStack {
                                        Rectangle().fill(edge).frame(width: 2)
                                        Circle().fill(endpoint ? orange : .white).frame(width: 12, height: 12)
                                            .overlay { Circle().stroke(orange, lineWidth: 1.5) }
                                    }.frame(width: 20, height: 40)
                                    Text(station.sn).font(.system(size: 17, weight: endpoint ? .semibold : .regular))
                                        .foregroundStyle(endpoint ? orange : ink)
                                    Spacer()
                                    if endpoint {
                                        Text(index == 0 ? "起点" : "终点").font(.system(size: 12)).foregroundStyle(orange)
                                    }
                                }.padding(.horizontal, 6)
                                    .background(endpoint ? orange.opacity(0.08) : .clear, in: RoundedRectangle(cornerRadius: 8))
                            }
                        }
                    }
                }.padding(.horizontal, ShaoxingTheme.Space.listInset)
            } else if failed || key != nil {
                Button("线路加载失败，重试") { retry += 1 }.padding()
            } else {
                ProgressView("正在加载线路").padding()
            }
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .navigationTitle("公交线路").navigationBarTitleDisplayMode(.inline)
        .task(id: retry) {
            failed = false
            do { key = try await live.loadRoute(lineID: lineID, label: label) }
            catch { if !Task.isCancelled { failed = true } }
        }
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
            catch {
                if !Task.isCancelled {
                    NSLog("BusX route load failed [%@]: %@", lineID, String(describing: error))
                    failure = true
                }
            }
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
                    }.padding(14)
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
        guard scenePhase == .active, let d = direction else { return }
        now = Date()
        if realtime?.line?.lineId != d.id || realtime?.targetOrder != stop?.order { positions = []; realtime = nil; observed = nil }
        updateStatus = "正在更新"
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
                NavigationLink(value: Destination.queryRoute(lineID: line.lineId, label: line.name)) {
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
