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
    var referenceMinutes: [Int] = []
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
    @Published private(set) var status = "定位打开呀"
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
            status = "等待定位"
            manager.requestWhenInUseAuthorization()
        case .authorizedWhenInUse, .authorizedAlways:
            status = "正在定位"
            manager.startUpdatingLocation()
            manager.requestLocation()
        case .denied, .restricted:
            clear("要同意定位")
        @unknown default:
            clear("定位用勿来")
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
            clear("要同意定位")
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
        status = point.horizontalAccuracy > 100 ? "定位勿大准" : "定位成功"
    }
    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        if fix == nil { status = "定位失败啦！" }
    }
}


private struct SavedRide: Codable, Hashable, Identifiable {
    let lineID: String
    let label: String
    let stationID: String
    let order: Int
    let stationName: String
    let destination: String
    var id: String { "\(lineID)|\(stationID)|\(order)" }
    static func decode(_ raw: String) -> [SavedRide] {
        (try? JSONDecoder().decode([SavedRide].self, from: Data(raw.utf8))) ?? []
    }
    static func encode(_ values: [SavedRide]) -> String {
        guard let data = try? JSONEncoder().encode(values) else { return "[]" }
        return String(decoding: data, as: UTF8.self)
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
    @StateObject private var estimates = RemoteEstimateStore()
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
                        order: order)
        case let .stop(name, physicalID, namesakeID):
            StopPage(live: live, name: name, physicalID: physicalID, namesakeID: namesakeID)
        }
    }

    private var useEstimateMode: Bool {
        if estimates.outside(location.fix) { return true }
        if let fix = location.fix, let empty = board.noNearbyFix,
           fix.distance(from: empty) < 35 { return true }
        if location.fix == nil {
            return ["要同意定位", "定位用勿来", "定位失败啦！"].contains(location.status)
        }
        return false
    }

    var body: some View {
        Group {
            if useEstimateMode {
                RemoteEstimateHome(store: estimates, live: live, onRelocate: {
                    board.select(nil)
                    location.locate()
                })
            } else {
                localBody
            }
        }
        .task(id: scenePhase) {
            if scenePhase == .active { location.locate() } else { location.stop() }
        }
        .task(id: scenePhase) {
            if scenePhase == .active, let api = try? live.api() {
                while !Task.isCancelled {
                    await estimates.refreshCoverage(api: api)
                    do { try await Task.sleep(nanoseconds: 60_000_000_000) } catch { return }
                }
            }
        }
    }

    private var localBody: some View {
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
                SearchPage(live: live, active: selectedTab == 1 && searchPath.isEmpty)
                    .navigationDestination(for: Destination.self, destination: destination)
            }
            .opacity(selectedTab == 1 ? 1 : 0)
            .allowsHitTesting(selectedTab == 1)
            .accessibilityHidden(selectedTab != 1)
            NavigationStack(path: $followPath) {
                FollowPage(openSearch: { selectedTab = 1; searchPath = [] })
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
                    arrivalStatus: direction.arrivalStatus, referenceMinutes: direction.referenceMinutes)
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
                                    Text("大概\(Int(distance)) 米").font(.system(size: ShaoxingTheme.TypeSize.caption)).foregroundStyle(muted)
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
                        Button("关掉") { choosingStation = false }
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


 // Decorative, local-only Jiangnan motif for query screens. Never used on home.
private struct QueryPaper: View {
    var body: some View {
        ZStack(alignment: .bottom) {
            HomeCanvas()
            Canvas { context, size in
                let sx = size.width / 390, sy = size.height / 150
                func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x*sx, y: y*sy) }
                func fill(_ points: [CGPoint], _ opacity: Double) {
                    guard let first = points.first else { return }
                    var path = Path(); path.move(to: first)
                    for point in points.dropFirst() { path.addLine(to: point) }
                    path.closeSubpath()
                    context.fill(path, with: .color(orange.opacity(opacity)))
                }
                // A muted river-bank silhouette inspired by the approved query artwork.
                let tone = ShaoxingTheme.green
                func stroke(_ path: Path, _ alpha: Double, _ width: CGFloat = 1) {
                    context.stroke(path, with: .color(tone.opacity(alpha)), style: StrokeStyle(lineWidth: width, lineCap: .round, lineJoin: .round))
                }
                func tree(_ x: CGFloat, _ y: CGFloat, _ scale: CGFloat) {
                    var trunk = Path()
                    trunk.move(to: p(x,y)); trunk.addLine(to: p(x+2*scale,y-24*scale))
                    stroke(trunk,0.16,1.5)
                    for i in 0..<13 {
                        let angle = Double(i)*2.39996
                        let radius = CGFloat(3 + i%5)*scale
                        let xx = x + CGFloat(cos(angle))*radius*1.9
                        let yy = y-25*scale + CGFloat(sin(angle))*radius
                        let rect = CGRect(x:p(xx-5*scale,yy-4*scale).x,y:p(xx-5*scale,yy-4*scale).y,width:10*scale*sx,height:8*scale*sy)
                        context.fill(Path(ellipseIn:rect),with:.color(tone.opacity(0.11)))
                    }
                }
                for (x,y,k) in [(8.0,99.0,1.4),(26,99,1.1),(44,100,0.8),(66,100,1.2),(84,100,0.7),(378,99,1.4),(365,100,1.0)] {
                    tree(x,y,k)
                }
                // Stepped whitewashed houses with dark pitched roofs.
                for (x,w,h) in [(238.0,29.0,29.0),(263,35,38),(294,35,47),(325,36,38),(356,38,31)] {
                    fill([p(x,98-h),p(x+w,98-h),p(x+w,98),p(x,98)],0.035)
                    fill([p(x-4,99-h),p(x+w/2,86-h),p(x+w+4,99-h),p(x+w+1,102-h),p(x+w/2,91-h),p(x-1,102-h)],0.19)
                    for dx in [w*0.21,w*0.66] {
                        fill([p(x+dx,81-h*0.18),p(x+dx+4,81-h*0.18),p(x+dx+4,94),p(x+dx,94)],0.15)
                    }
                    var wall = Path(); wall.move(to:p(x,98-h)); wall.addLine(to:p(x,98)); wall.addLine(to:p(x+w,98))
                    stroke(wall,0.12)
                }
                // The bridge has an open arch and a continuous stone deck.
                var bridge = Path()
                bridge.move(to:p(87,99)); bridge.addQuadCurve(to:p(248,99),control:p(167,28))
                bridge.addLine(to:p(248,105)); bridge.addLine(to:p(201,105))
                bridge.addQuadCurve(to:p(134,105),control:p(167,40))
                bridge.addLine(to:p(87,105)); bridge.closeSubpath()
                context.fill(bridge,with:.color(tone.opacity(0.19)))
                var rail = Path()
                rail.move(to:p(87,91)); rail.addQuadCurve(to:p(248,91),control:p(167,20))
                stroke(rail,0.20,1.5)
                for i in 0...12 {
                    let x = CGFloat(87+i*13), t = (x-87)/161
                    let y = 99-142*t*(1-t)
                    var post = Path(); post.move(to:p(x,y)); post.addLine(to:p(x,y-9))
                    stroke(post,0.19,1.4)
                }
                for i in 0..<24 {
                    let y = 105 + CGFloat(i) * 1.8
                    let opacity = max(0.012,0.10-Double(i)*0.0038)
                    for j in 0..<5 {
                        let offset: Int = (i * 17 + j * 9) % 24
                        let startX: Int = j * 83 + offset - 10
                        let widthOffset: Int = (i * 13 + j * 19) % 54
                        let x: CGFloat = CGFloat(startX)
                        let w: CGFloat = CGFloat(30 + widthOffset)
                        let endX: CGFloat = min(CGFloat(390), x + w)
                        let controlX: CGFloat = x + w / 2
                        let endY: CGFloat = y + 0.4
                        let controlY: CGFloat = y - 0.9
                        var ripple = Path()
                        ripple.move(to: p(x, y))
                        ripple.addQuadCurve(to: p(endX, endY), control: p(controlX, controlY))
                        stroke(ripple, opacity, 0.8)
                    }
                }
            }.frame(height: 138).padding(.bottom, 12)
        }.ignoresSafeArea().allowsHitTesting(false).accessibilityHidden(true)
    }
}

private struct SearchPage: View {
    @ObservedObject var live: LiveSampleStore
    let active: Bool
    @AppStorage("busSearchHistory") private var historyStorage = ""
    @State private var query = ""
    @State private var mode = 0
    @State private var results: TransitAPI.SearchResponse?
    @State private var error: String?
    @State private var loading = false
    @FocusState private var focused: Bool

    private var keyword: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var history: [String] { historyStorage.split(separator: "\u{241F}").map(String.init) }
    private func hasMatches(_ response: TransitAPI.SearchResponse) -> Bool {
        let lines = response.lines.contains { $0.isSubway != true }
        let stops = (response.stations ?? []).contains { $0.isSubway != true }
        return (mode != 2 && lines) || (mode != 1 && stops)
    }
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
                TextField("搜索线路、站点（如：60路、沈村）", text: $query)
                    .font(.system(size: 16))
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
                        searchMode(1, title: "查线路", subtitle: "经过哪些地方", symbol: "bus.fill", tint: ShaoxingTheme.green)
                        searchMode(2, title: "查站点", subtitle: "哪些公交经过", symbol: "mappin.and.ellipse", tint: ShaoxingTheme.green)
                    }
                    if !keyword.isEmpty { resultContent }
                }.padding(.horizontal, ShaoxingTheme.Space.listInset).padding(.bottom, ShaoxingTheme.Space.listGap)
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .background { QueryPaper() }
        .toolbar(.hidden, for: .navigationBar)
        .task(id: "\(active)-\(mode)-\(keyword)") {
            guard active, !keyword.isEmpty else { return }
            let term = keyword
            let cached = live.localLookup(term)
            results = cached; error = nil; loading = !hasMatches(cached)
            do {
                try await Task.sleep(nanoseconds: 650_000_000)
                let value = try await live.lookup(term)
                try Task.checkCancellation()
                results = value; loading = false
            } catch is CancellationError {
            } catch {
                if !Task.isCancelled { self.error = !hasMatches(cached) ? "查不到，再试试看" : nil; loading = false }
            }
        }
    }

    private func searchMode(_ id: Int, title: String, subtitle: String, symbol: String, tint: Color) -> some View {
        Button {
            mode = mode == id ? 0 : id
            focused = true
        } label: {
            HStack(spacing: 8) {
                Image(systemName: symbol).font(.system(size: 28, weight: .semibold)).foregroundStyle(tint)
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.system(size: 19, weight: .bold)).foregroundStyle(ink)
                    Text(subtitle).font(.system(size: 13)).foregroundStyle(ink)
                }.fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.system(size: 12, weight: .medium)).foregroundStyle(muted)
            }.padding(12).frame(maxWidth: .infinity, minHeight: 76)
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
                ContentUnavailableView("查不到", systemImage: "magnifyingglass")
            }
        }
    }
}

private func routeColor(_ name: String) -> Color { ShaoxingTheme.green }


private struct FollowPage: View {
    @AppStorage("busxSavedRidesV2") private var storage = "[]"
    let openSearch: () -> Void
    private var rides: [SavedRide] { SavedRide.decode(storage) }
    var body: some View {
        VStack(spacing: 10) {
            HomeHeader(dataStatus: "", stationTitle: "我的关注", showsSchedule: false)
                .padding(.horizontal, 20)
            ScrollView {
                VStack(spacing: 10) {
                    if rides.isEmpty {
                        ContentUnavailableView("暂无关注公交", systemImage: "star", description: Text("选择乘车站和方向后添加关注"))
                    }
                    ForEach(rides) { ride in
                        Surface {
                            HStack(spacing: 10) {
                                NavigationLink(value: Destination.route(lineID: ride.lineID, label: ride.label, stationID: ride.stationID, order: ride.order)) {
                                    HStack(spacing: 10) {
                                        Text(presentationRouteName(ride.label))
                                            .font(ShaoxingTheme.serif(24, weight: .bold)).foregroundStyle(orange)
                                            .frame(minWidth: 68, alignment: .leading)
                                        Rectangle().fill(edge).frame(width: 1)
                                        VStack(alignment: .leading, spacing: 5) {
                                            Text("往 " + ride.destination).font(.system(size: 16, weight: .semibold)).foregroundStyle(ink)
                                            Label("乘车站：" + ride.stationName, systemImage: "mappin.and.ellipse").font(.system(size: 13)).foregroundStyle(muted)
                                        }.frame(maxWidth: .infinity, alignment: .leading)
                                    }
                                }.buttonStyle(.plain)
                                Button {
                                    storage = SavedRide.encode(rides.filter { $0.id != ride.id })
                                } label: {
                                    Text("取消关注").font(.system(size: 14, weight: .medium))
                                        .foregroundStyle(orange).padding(.horizontal, 10).padding(.vertical, 8)
                                        .background(orange.opacity(0.12), in: Capsule())
                                }.buttonStyle(.plain)
                            }
                        }
                    }
                    Button("查询并添加线路", action: openSearch)
                        .font(.system(size: 17, weight: .medium)).padding(.horizontal, 18).padding(.vertical, 10)
                        .foregroundStyle(.white).background(orange, in: Capsule()).buttonStyle(.plain)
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
        .background { QueryPaper() }
        .navigationTitle("站点详情").navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .topBarTrailing) { SealStamp().scaleEffect(0.7) } }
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
                            Text("共 \(Set(detail.stations.flatMap { ($0.lines ?? []).map(\.name) }).count) 条公交线路路过").foregroundStyle(muted)
                        }
                        Spacer()
                    }
                }
                ForEach(detail.stations.indices, id: \.self) { index in
                    StopPlatformCard(platform: detail.stations[index], index: index + 1)
                }
                if detail.stations.isEmpty {
                    ContentUnavailableView("没有站点数据", systemImage: "bus")
                }
            }.padding(12)
        } else if loadFailed {
            Button("查不到，再试试") { retry += 1 }.padding()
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
                Text(verbatim: destinationText).foregroundColor(ink)
                Spacer(minLength: 4)
                if let first = line.firstTime, let last = line.lastTime {
                    VStack(alignment: .trailing, spacing: 3) {
                        Text("首 " + first)
                        Text("末 " + last)
                    }.font(.system(size: 12, weight: .medium)).monospacedDigit().foregroundStyle(muted)
                }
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
                                    if index == d.stations.count - 1 {
                                        Text(station.sn).font(.system(size: 17, weight: .semibold)).foregroundStyle(orange)
                                    } else {
                                        NavigationLink(value: Destination.route(lineID: d.id, label: route.originalName ?? route.name, stationID: station.sId, order: station.order)) {
                                            Text(station.sn).font(.system(size: 17, weight: endpoint ? .semibold : .regular))
                                        }.buttonStyle(.plain).foregroundStyle(endpoint ? orange : ink)
                                    }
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
        .background { QueryPaper() }
        .navigationTitle("公交线路").navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .topBarTrailing) { SealStamp().scaleEffect(0.7) } }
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
    @State private var key: String?
    @State private var failure = false
    @State private var retry = 0
    var body: some View {
        Group {
            if let key {
                DetailPage(live: live, routeKey: key, lineID: lineID, stationID: stationID,
                           order: order)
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
    @AppStorage("busxSavedRidesV2") private var storage = "[]"
    @Environment(\.scenePhase) private var scenePhase
    @State private var lineID: String
    @State private var manual: [String: String] = [:]
    @State private var positions: [Int] = []
    @State private var realtime: TransitAPI.Realtime?
    @State private var observed: Date?
    @State private var now = Date()
    @State private var updateStatus = "正在更新"
    @State private var nonce = 0
    @State private var expanded = false
    @State private var positionObserved: Date?
    @State private var positionLineID: String?
    @State private var schedule: TransitAPI.DepartureReference?
    @State private var scheduleStatus = "正在更新"
    @State private var vehicleStatus = "正在更新"

    init(live: LiveSampleStore, routeKey: String, lineID: String, stationID: String?, order: Int?) {
        self.live = live; self.routeKey = routeKey; self.initialLineID = lineID
        self.initialStationID = stationID; self.initialOrder = order
        _lineID = State(initialValue: lineID)
    }
    private var route: BusRoute? { live.routes.first { $0.id == routeKey } }
    private var direction: Direction? { route?.directions.first { $0.id == lineID } }
    private var stop: TransitAPI.Station? {
        guard let d = direction else { return nil }
        if let id = manual[d.id], let found = d.stations.first(where: { $0.id == id }) { return found }
        if d.id == initialLineID, let initialStationID,
           let found = d.stations.first(where: { $0.sId == initialStationID && (initialOrder == nil || $0.order == initialOrder) }) { return found }
        if d.id == initialLineID { return nil }
        guard let initial = route?.directions.first(where: { $0.id == initialLineID })?.stations.first(where: { $0.sId == initialStationID && (initialOrder == nil || $0.order == initialOrder) }) else { return nil }
        let matches = d.stations.filter { $0.sn == initial.sn && initial.namesakeStId != nil && $0.namesakeStId == initial.namesakeStId }
        return matches.count == 1 ? matches.first : nil
    }
    private struct Arrival {
        let minutes: Int?
        let remainingStops: Int?
        let distance: Double?
        var historical: Bool = false
    }
    private var arrivals: [Arrival] {
        guard let realtime, let observed,
              now.timeIntervalSince(observed) <= 90, let stop,
              realtime.targetOrder == stop.order, realtime.line?.lineId == direction?.id,
              realtime.targetStationID == nil || realtime.targetStationID == stop.sId else { return [] }
        if !realtime.realData {
            return TransitAPI.referenceMinutes(realtime.historicalReference ?? [], at: now).map {
                Arrival(minutes: $0, remainingStops: nil, distance: nil, historical: true)
            }
        }
        return realtime.buses.compactMap { bus -> Arrival? in
            guard let eta = bus.eta else { return nil }
            let seconds: Double
            if let t = eta.arrivalTime, t >= 0 {
                guard let value = eta.secondsRemaining(at: now) else { return nil }
                seconds = Double(value)
            } else if let t = eta.travelTime, t >= 0 {
                seconds = Double(t) - max(0, now.timeIntervalSince(observed))
            } else { return nil }
            guard seconds >= 0, seconds <= 86400 else { return nil }
            let count = bus.order.flatMap { $0 > 0 && $0 <= stop.order ? stop.order - $0 : nil }
            let distance = bus.distanceToWaitStn.flatMap { $0.isFinite && $0 >= 0 ? $0 : nil }
            return Arrival(minutes: Int(ceil(seconds / 60)), remainingStops: count, distance: distance)
        }.sorted { ($0.minutes ?? Int.max) < ($1.minutes ?? Int.max) }
    }
    private var taskKey: String {
        "\(scenePhase)-\(direction?.id ?? "")-\(stop?.id ?? "")-\(nonce)"
    }

    private var ride: SavedRide? {
        guard let route, let d = direction, let stop, stop.id != d.stations.last?.id else { return nil }
        return SavedRide(lineID: d.id, label: route.originalName ?? route.name, stationID: stop.sId,
                         order: stop.order, stationName: stop.sn, destination: d.destination)
    }
    private var following: Bool {
        guard let ride else { return false }
        return SavedRide.decode(storage).contains { $0.id == ride.id }
    }
    private func toggleRide() {
        guard let ride else { expanded = true; return }
        var values = SavedRide.decode(storage)
        if values.contains(where: { $0.id == ride.id }) { values.removeAll { $0.id == ride.id } }
        else { values.append(ride) }
        storage = SavedRide.encode(values)
    }
    private var validPositions: [Int] {
        guard positionLineID == direction?.id, let positionObserved, now.timeIntervalSince(positionObserved) <= 90 else { return [] }
        return positions
    }
    var body: some View {
        VStack(spacing: 8) {
            if let route, let d = direction {
                ScrollView {
                    VStack(spacing: 10) {
                        Surface {
                            VStack(alignment: .leading, spacing: 7) {
                                Label(presentationRouteName(route.originalName ?? route.name), systemImage: "bus.fill")
                                    .font(.system(size: 28, weight: .bold)).foregroundStyle(ink)
                                HStack(alignment: .top) {
                                    Label("往 " + d.destination, systemImage: "arrow.right").font(.system(size: 17, weight: .semibold))
                                    Spacer(minLength: 4)
                                    Text("票价：" + d.fare).font(.system(size: 13)).foregroundStyle(ShaoxingTheme.goldText)
                                        .padding(.horizontal, 9).padding(.vertical, 4).background(ShaoxingTheme.gold, in: Capsule())
                                }
                                Label("乘车站：" + (stop?.sn ?? "请选择站点"), systemImage: "mappin.and.ellipse")
                                    .font(.system(size: 17, weight: .semibold)).foregroundStyle(orange)
                                    .frame(maxWidth: .infinity, alignment: .leading).padding(9)
                                    .background(ShaoxingTheme.strip, in: RoundedRectangle(cornerRadius: 12))
                            }
                        }
                        HStack(spacing: 14) {
                            arrivalColumn(TransitAPI.arrivalLabel(minutes: arrivals.first?.minutes, historical: arrivals.first?.historical ?? false), value: arrivals.first, primary: true)
                            Rectangle().fill(.white.opacity(0.25)).frame(width: 1, height: 64)
                            arrivalColumn("下一趟", value: arrivals.dropFirst().first, primary: false)
                        }.padding(18)
                            .background(LinearGradient(colors: [ShaoxingTheme.green, ShaoxingTheme.green.opacity(0.84)], startPoint: .topLeading, endPoint: .bottomTrailing), in: RoundedRectangle(cornerRadius: 20))
                        Surface {
                            HStack {
                                serviceMetric("头班", value: d.first, icon: "clock")
                                Divider()
                                serviceMetric("末班", value: d.last, icon: "clock")
                                Divider()
                                serviceMetric("票价", value: d.fare, icon: "circle.stack")
                            }
                        }
                        Surface {
                            VStack(alignment: .leading, spacing: 10) {
                                HStack {
                                    Label(schedule?.source == "shaoxing_yesterday_observations" ? "昨日发车时间参考" : "近期发车时间参考", systemImage: "calendar").font(.system(size: 19, weight: .bold))
                                    Spacer(minLength: 0)
                                }
                                Divider()
                                VStack(alignment: .leading, spacing: 4) {
                                    Text("始发站：" + (d.stations.first?.sn ?? "—"))
                                    Text("往 " + d.destination).foregroundStyle(orange)
                                }.font(.system(size: 14)).foregroundStyle(muted)
                                if let schedule, schedule.line_id == d.id,
                                   schedule.origin == d.stations.first?.sn, schedule.destination == d.destination,
                                   schedule.service_date == Self.serviceDay(now) {
                                    let groups = ["早上", "上午", "下午", "晚上"]
                                    ForEach(groups.indices, id: \.self) { index in
                                        let times = schedule.departures.sorted().filter { value in
                                            let hour = Int(value.prefix(2)) ?? -1
                                            return index == 0 ? hour < 8 : index == 1 ? (8..<12).contains(hour) : index == 2 ? (12..<17).contains(hour) : hour >= 17
                                        }
                                        if !times.isEmpty {
                                            HStack(alignment: .top, spacing: 8) {
                                                Text(groups[index]).font(.system(size: 13, weight: .medium)).fixedSize()
                                                    .foregroundStyle(orange).padding(6).background(ShaoxingTheme.strip, in: Capsule())
                                                LazyVGrid(columns: Array(repeating: GridItem(.flexible(minimum: 44), spacing: 8), count: 4), alignment: .leading, spacing: 8) {
                                                    ForEach(Array(times.enumerated()), id: \.offset) { _, time in
                                                        Text(time)
                                                            .font(.system(size: 15))
                                                            .monospacedDigit()
                                                            .lineLimit(1)
                                                            .minimumScaleFactor(0.8)
                                                            .fixedSize(horizontal: true, vertical: false)
                                                            .frame(maxWidth: .infinity, alignment: .leading)
                                                            .foregroundStyle(ink)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Text(departureReferenceNote(schedule))
                                        .font(.system(size: 12)).foregroundStyle(muted)
                                } else {
                                    Text(scheduleStatus).font(.system(size: 15)).foregroundStyle(muted)
                                }
                            }
                        }
                        Surface {
                            VStack(alignment: .leading, spacing: 10) {
                                Label("车辆运行", systemImage: "steeringwheel").font(.system(size: 19, weight: .bold))
                                if let stop, let order = validPositions.filter({ $0 <= stop.order }).max(),
                                   let vehicleStation = d.stations.first(where: { $0.order == order }) {
                                    HStack {
                                        Text("车辆位置参考").font(.system(size: 13)).foregroundStyle(muted)
                                        Spacer()
                                        Text(vehicleStation.sn).font(.system(size: 13, weight: .semibold)).foregroundStyle(orange)
                                    }
                                    let nearby = d.stations.filter { $0.order >= max(d.stations.first?.order ?? 0, order - 1) && $0.order <= min(stop.order + 1, order + 3) }
                                    Text("还有 \(max(0, stop.order-order)) 站").font(.system(size: 13, weight: .semibold)).foregroundStyle(orange)
                                        .padding(.horizontal, 12).padding(.vertical, 5)
                                        .background(ShaoxingTheme.strip, in: Capsule())
                                        .frame(maxWidth: .infinity)
                                    HStack(alignment: .top, spacing: 0) {
                                        ForEach(nearby) { station in
                                            VStack(spacing: 4) {
                                                Image(systemName: "bus.fill")
                                                    .font(.system(size: 19)).foregroundStyle(orange)
                                                    .opacity(station.order == order ? 1 : 0)
                                                    .frame(height: 22)
                                                ZStack {
                                                    Rectangle().fill(station.order <= order ? orange : edge).frame(height: 2)
                                                    Circle().fill(ShaoxingTheme.card).frame(width: 11, height: 11)
                                                        .overlay { Circle().stroke(station.id == stop.id ? orange : muted, lineWidth: station.id == stop.id ? 3 : 1.5) }
                                                }.frame(height: 13)
                                                Text(station.sn).font(.system(size: 12, weight: station.id == stop.id ? .bold : .regular))
                                                    .foregroundStyle(station.id == stop.id ? orange : ink)
                                                    .multilineTextAlignment(.center)
                                                    .fixedSize(horizontal: false, vertical: true)
                                            }.frame(maxWidth: .infinity)
                                        }
                                    }
                                } else {
                                    Text(vehicleStatus).font(.system(size: 15)).foregroundStyle(muted)
                                }
                            }
                        }
                        Surface {
                            VStack(alignment: .leading, spacing: 0) {
                                Button {
                                    expanded.toggle()
                                } label: {
                                    HStack {
                                        Label("线路站点", systemImage: "list.bullet").font(.system(size: 19, weight: .bold))
                                        Text("（共 \(d.stations.count) 站）").font(.system(size: 15))
                                        Spacer()
                                        Image(systemName: expanded ? "chevron.down" : "chevron.right")
                                    }.foregroundStyle(ink)
                                }.buttonStyle(.plain)
                                if expanded {
                                    ForEach(d.stations) { station in
                                        Button { manual[d.id] = station.id } label: {
                                            HStack(spacing: 10) {
                                                Circle().fill(station.id == stop?.id ? orange : .white).frame(width: 12, height: 12)
                                                    .overlay { Circle().stroke(orange, lineWidth: 1.5) }
                                                Text(station.sn).foregroundStyle(station.id == stop?.id ? orange : ink)
                                                Spacer()
                                                if validPositions.contains(station.order) { Image(systemName: "bus.fill").foregroundStyle(orange) }
                                            }.padding(9).background(station.id == stop?.id ? ShaoxingTheme.strip : .clear, in: RoundedRectangle(cornerRadius: 8))
                                        }.buttonStyle(.plain).disabled(station.id == d.stations.last?.id)
                                    }
                                }
                            }
                        }
                    }.padding(.horizontal, ShaoxingTheme.Space.listInset).padding(.bottom, 6)
                }
                HStack {
                    detailAction("刷新", "arrow.clockwise") { nonce += 1 }
                    if route.directions.count > 1 {
                        Divider().frame(height: 30)
                        detailAction("换个方向", "arrow.left.arrow.right") {
                            if let index = route.directions.firstIndex(where: { $0.id == lineID }) {
                                lineID = route.directions[(index + 1) % route.directions.count].id
                                positions = []; positionObserved = nil; positionLineID = nil
                                realtime = nil; observed = nil; expanded = true
                            }
                        }
                    }
                    Divider().frame(height: 30)
                    detailAction(following ? "取消关注" : "关注", following ? "star.fill" : "star") { toggleRide() }
                }.padding(6).background(.white, in: Capsule())
                    .overlay { Capsule().strokeBorder(edge, lineWidth: 1) }
                    .padding(.horizontal, ShaoxingTheme.Space.tabInset).padding(.bottom, 3)
            } else {
                ContentUnavailableView("线路数据暂不可用", systemImage: "bus")
            }
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .navigationTitle(presentationRouteName(route?.name ?? LiveSampleStore.name(routeKey)))
        .navigationBarTitleDisplayMode(.inline)
        .task(id: "\(scenePhase)-\(direction?.id ?? "")-\(direction?.stations.first?.id ?? "")-\(direction?.destination ?? "")-\(nonce)") {
            schedule = nil
            scheduleStatus = "正在更新"
            guard scenePhase == .active, let d = direction, let route,
                  let origin = d.stations.first else { return }
            // Re-read the stable API periodically, including across midnight.
            while !Task.isCancelled {
                do {
                    let api = try live.api()
                    let result = try await api.originReference(lineID: d.id, name: route.originalName ?? route.name,
                                                               origin: origin, destination: d.destination)
                    try Task.checkCancellation()
                    schedule = result
                    scheduleStatus = "暂无可靠发车时间参考"
                } catch {
                    if Task.isCancelled { return }
                    schedule = nil; scheduleStatus = "更新失败"
                }
                do { try await Task.sleep(nanoseconds: 120_000_000_000) }
                catch { return }
            }
        }
        .task(id: taskKey) { await poll() }
    }
    private static func serviceDay(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = Calendar(identifier: .gregorian)
        f.timeZone = TimeZone(identifier: "Asia/Shanghai")
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: date)
    }
    private func departureReferenceNote(_ reference: TransitAPI.DepartureReference) -> String {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "Asia/Shanghai")
        formatter.dateFormat = "yyyy-MM-dd"
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = formatter.timeZone
        if let day = formatter.date(from: reference.service_date),
           let yesterday = calendar.date(byAdding: .day, value: -1, to: day),
           reference.sample_dates == [formatter.string(from: yesterday)] {
            return "昨日实际记录，可能不完整，不是公交公司时间表。"
        }
        return "根据\(reference.sample_dates.max() ?? "近期")时间估算，不是公交公司时间表。"
    }
    private func arrivalColumn(_ title: String, value: Arrival?, primary: Bool) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 15, weight: .medium)).foregroundStyle(.white)
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                Text(value?.minutes.map { String($0) } ?? "—").font(.system(size: primary ? 43 : 36, weight: .bold, design: .rounded)).monospacedDigit().lineLimit(1).minimumScaleFactor(0.75)
                if value?.minutes != nil { Text("分钟").font(.system(size: 17, weight: .semibold)) }
            }.foregroundStyle(primary ? ShaoxingTheme.gold : .white)
            // Preserve the approved card height without extra arrival-status labels.
            Text(" ").font(.system(size: 12)).accessibilityHidden(true)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
    private func serviceMetric(_ title: String, value: String, icon: String) -> some View {
        VStack(spacing: 5) {
            Label(title, systemImage: icon).font(.system(size: 15)).foregroundStyle(orange)
            Text(value).font(.system(size: 18, weight: .semibold)).foregroundStyle(ink)
        }.frame(maxWidth: .infinity)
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
        positions = []; positionObserved = nil; realtime = nil; observed = nil
        updateStatus = "正在更新"; vehicleStatus = "正在更新"
        let target = stop
        while !Task.isCancelled {
            do {
                let detail = try await live.currentDetail(lineID: d.id)
                try Task.checkCancellation()
                positions = detail.line?.lineId == d.id ? Array(Set((detail.buses ?? []).compactMap { $0.order })).sorted() : []
                positionLineID = detail.line?.lineId
                positionObserved = Date()
                switch detail.vehicleStatus {
                case "fresh", "empty": vehicleStatus = "暂无可靠车辆位置"
                case "not_verified": vehicleStatus = "暂无可靠车辆位置"
                case "stale", "unavailable": vehicleStatus = "车辆位置暂不可用"
                case nil: vehicleStatus = detail.buses == nil ? "车辆位置暂不可用" : "暂无可靠车辆位置"
                default: vehicleStatus = "更新失败"
                }
            } catch { if Task.isCancelled { return }; positions = []; positionObserved = nil; vehicleStatus = "更新失败" }
            if let target {
                do {
                    let rt = try await live.refreshDirection(lineID: d.id, station: target)
                    try Task.checkCancellation()
                    realtime = rt; observed = Date(); now = Date()
                    updateStatus = rt.note == "refresh_pending" ? "正在更新" : "暂无到站参考"
                } catch {
                    if Task.isCancelled { return }
                    realtime = nil; observed = nil; updateStatus = "更新失败"
                }
            }
            for _ in 0..<6 {
                do { try await Task.sleep(nanoseconds: 10_000_000_000) }
                catch { return }
                now = Date()
                if let positionObserved, now.timeIntervalSince(positionObserved) > 90 {
                    positions = []; vehicleStatus = "车辆位置暂不可用"
                }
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
