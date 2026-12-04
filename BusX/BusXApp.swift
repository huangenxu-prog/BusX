import SwiftUI
import CoreLocation
import UIKit

@main
struct BusXApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

struct Direction: Identifiable, Hashable {
    let id: String
    let destination: String
    let first: String
    let last: String
    let interval: String
    let station: String
    let distance: Int?
    let walk: Int?
    let arrival: Int?
    let remaining: Int?
    let next: Int?
    let nextRemaining: Int?
    let stops: [String]
    let arrivalStatus: String
}

struct BusRoute: Identifiable, Hashable {
    let id: String
    let directions: [Direction]
}

private let ink = Color(red: 0.10, green: 0.13, blue: 0.17)
private let muted = Color(red: 0.40, green: 0.42, blue: 0.45)
private let orange = Color(red: 0.94, green: 0.32, blue: 0.025)
private let arrivalRed = Color(red: 0.91, green: 0.06, blue: 0.07)
private let paper = Color(white: 0.987)
private let edge = Color(red: 0.81, green: 0.82, blue: 0.83)
private let hairline = Color(red: 0.92, green: 0.92, blue: 0.92)

final class LocationService: NSObject, ObservableObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    @Published var status = "定位未启用"
    init(autoStart: Bool = false) {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
        if autoStart { locate() }
    }
    func locate() {
        switch manager.authorizationStatus {
        case .notDetermined: manager.requestWhenInUseAuthorization()
        case .authorizedWhenInUse, .authorizedAlways:
            status = "正在定位"
            manager.requestLocation()
        case .denied, .restricted: status = "定位权限未开启"
        @unknown default: status = "定位不可用"
        }
    }
    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if manager.authorizationStatus == .authorizedWhenInUse || manager.authorizationStatus == .authorizedAlways { locate() }
        else if manager.authorizationStatus == .denied || manager.authorizationStatus == .restricted { status = "定位权限未开启" }
    }
    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        status = locations.isEmpty ? "定位不可用" : "定位成功 · 样例使用固定站台"
    }
    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) { status = "定位失败，请重试" }
}

struct RootView: View {
    @AppStorage("pingshuiSampleFollowedRoutes") private var stored = "60,61,63,101,D1001"
    @StateObject private var live = LiveSampleStore()
    @Environment(\.scenePhase) private var scenePhase
    @StateObject private var location = LocationService()
    @State private var selectedTab = 0
    private var routes: [BusRoute] { live.routes }
    private var followed: Set<String> { Set(stored.split(separator: ",").map(String.init)) }
    private func toggle(_ id: String) {
        var ids = followed
        if ids.contains(id) { ids.remove(id) } else { ids.insert(id) }
        stored = ids.sorted().joined(separator: ",")
    }
    var body: some View {
        ZStack {
            NavigationStack {
                HomeView(routes: routes.filter { followed.contains($0.id) }, location: location, followed: followed, toggle: toggle, dataStatus: live.status)
            }
            .opacity(selectedTab == 0 ? 1 : 0)
            .allowsHitTesting(selectedTab == 0)
            .accessibilityHidden(selectedTab != 0)
            NavigationStack {
                SearchPage(routes: routes, followed: followed, toggle: toggle)
            }
            .opacity(selectedTab == 1 ? 1 : 0)
            .allowsHitTesting(selectedTab == 1)
            .accessibilityHidden(selectedTab != 1)
            NavigationStack {
                FollowPage(routes: routes, followed: followed, toggle: toggle)
            }
            .opacity(selectedTab == 2 ? 1 : 0)
            .allowsHitTesting(selectedTab == 2)
            .accessibilityHidden(selectedTab != 2)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            BusTabBar(selection: $selectedTab)
                .padding(.horizontal, 14)
                .padding(.top, 6)
                .padding(.bottom, 3)
        }
        .tint(orange)
        .background { HomeCanvas().ignoresSafeArea() }
        .preferredColorScheme(.light)
        .task(id: scenePhase) {
            if scenePhase == .active { await live.run() }
        }
    }
}

// Compact five-line dashboard: one colored route tile, two directional rows.
struct HomeView: View {
    let routes: [BusRoute]
    @ObservedObject var location: LocationService
    let followed: Set<String>
    let toggle: (String) -> Void
    let dataStatus: String

    var body: some View {
        VStack(spacing: 0) {
            HomeHeader(dataStatus: dataStatus)
                .padding(.horizontal, 20)
                .padding(.top, 2)
                .padding(.bottom, 8)
            GeometryReader { geo in
                let height = max(96, min(124, (geo.size.height - 48) / 5))
                let width = max(280, geo.size.width - 16)
                ScrollView {
                    LazyVStack(spacing: 10) {
                        if followed.isEmpty {
                            ContentUnavailableView("暂无关注线路", systemImage: "bus",
                                description: Text("在关注页面添加常用公交。"))
                        } else {
                            ForEach(["60", "101", "D1001", "61", "63"].filter { followed.contains($0) }, id: \.self) { id in
                                CompactRouteCard(
                                    routeID: id,
                                    route: routes.first(where: { $0.id == id }),
                                    followed: followed, toggle: toggle,
                                    dataStatus: dataStatus, cardWidth: width, cardHeight: height
                                )
                            }
                        }
                    }
                    .padding(.horizontal, 8)
                    .padding(.top, 3)
                    .padding(.bottom, 5)
                }
                .scrollIndicators(.hidden)
            }
        }
        .background { HomeCanvas().ignoresSafeArea() }
        .toolbar(.hidden, for: .navigationBar)
    }
}

private enum HomeArtwork {
    static func load(_ name: String) -> UIImage? {
        Bundle.main.url(forResource: name, withExtension: "png")
            .flatMap { UIImage(contentsOfFile: $0.path) }
    }
    static let scene = load("HomeHeaderScene")
    static let title = load("HomeTitle")
    static let water = load("HomeWater")
    static let panels: [String: UIImage] = Dictionary(uniqueKeysWithValues:
        ["60", "101", "D1001", "61", "63"].compactMap { id in
            load("Route" + id).map { (id, $0) }
        })
}

private struct HomeCanvas: View {
    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .topTrailing) {
                LinearGradient(colors: [
                    Color(red: 0.94, green: 0.96, blue: 0.98),
                    Color(red: 0.90, green: 0.93, blue: 0.96),
                    Color(red: 0.85, green: 0.91, blue: 0.94)
                ], startPoint: .top, endPoint: .bottom)
                if let scene = HomeArtwork.scene {
                    Image(uiImage: scene)
                        .resizable()
                        .scaledToFill()
                        .frame(width: geo.size.width * 0.57, height: geo.size.width * 0.17)
                        .clipped()
                        .mask(LinearGradient(stops: [
                            .init(color: .clear, location: 0),
                            .init(color: .black, location: 0.14),
                            .init(color: .black, location: 1)
                        ], startPoint: .leading, endPoint: .trailing))
                        .padding(.top, 38)
                }
                if let water = HomeArtwork.water {
                    VStack {
                        Spacer(minLength: 0)
                        Image(uiImage: water).resizable()
                            .frame(width: geo.size.width, height: 48)
                            .opacity(0.7)
                            .mask(LinearGradient(colors: [.clear, .black], startPoint: .top, endPoint: .bottom))
                    }
                }
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

private struct HomeHeader: View {
    let dataStatus: String
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack {
                if let title = HomeArtwork.title {
                    Image(uiImage: title)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 130, alignment: .leading)
                        .accessibilityLabel("我爱绍兴")
                } else {
                    Text("我爱绍兴")
                        .font(.system(size: 30, weight: .bold, design: .serif))
                        .foregroundStyle(.black)
                }
                Spacer()
            }
            HStack(spacing: 8) {
                HStack(spacing: 3) {
                    Image(systemName: "mappin.circle.fill").foregroundStyle(muted)
                    Text("绍兴").foregroundStyle(ink)
                }
                Rectangle().fill(muted.opacity(0.4)).frame(width: 1, height: 12)
                Image(systemName: "bus.fill").foregroundStyle(muted)
                Text("平水开发区站").fontWeight(.semibold).foregroundStyle(ink)
                Spacer(minLength: 0)
            }
            .font(.system(size: 13))
            .lineLimit(1)
            HStack(spacing: 5) {
                Text(dataStatus)
                Text("· 首末班为始发时刻")
            }
            .font(.system(size: 9.5))
            .foregroundStyle(muted)
            .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

private struct RouteTile: View {
    let routeID: String
    let width: CGFloat
    let height: CGFloat

    var body: some View {
        Group {
            if let art = HomeArtwork.panels[routeID] {
                Image(uiImage: art)
                    .resizable()
                    .interpolation(.high)
                    .frame(width: width, height: height)
            } else {
                // Explicit failure state; the build verifies every original resource.
                RoundedRectangle(cornerRadius: 10)
                    .fill(Color.gray.opacity(0.25))
                    .overlay {
                        Text(routeID).font(.system(size: 22, weight: .bold))
                            .foregroundStyle(ink)
                    }
            }
        }
        .frame(width: width, height: height)
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .accessibilityLabel(routeID + "路")
    }
}

private struct CompactRouteCard: View {
    let routeID: String
    let route: BusRoute?
    let followed: Set<String>
    let toggle: (String) -> Void
    let dataStatus: String
    let cardWidth: CGFloat
    let cardHeight: CGFloat

    var body: some View {
        let tileWidth = min(84, max(61, cardWidth * 0.205))
        let contentWidth = max(180, cardWidth - tileWidth - 24)
        let rowHeight = (cardHeight - 17) / 2
        HStack(spacing: 8) {
            RouteTile(routeID: routeID, width: tileWidth, height: cardHeight - 14)
            VStack(spacing: 0) {
                row(at: 0, width: contentWidth).frame(height: rowHeight)
                Rectangle().fill(Color(red: 0.86, green: 0.88, blue: 0.90)).frame(height: 0.6)
                row(at: 1, width: contentWidth).frame(height: rowHeight)
            }
            .frame(width: contentWidth)
        }
        .padding(7)
        .frame(width: cardWidth, height: cardHeight)
        .background(.white.opacity(0.94), in: RoundedRectangle(cornerRadius: 15))
        .overlay {
            RoundedRectangle(cornerRadius: 15).strokeBorder(.white.opacity(0.95), lineWidth: 1)
        }
        .shadow(color: Color(red: 0.23, green: 0.30, blue: 0.37).opacity(0.16), radius: 5, x: 0, y: 3)
    }

    @ViewBuilder private func row(at index: Int, width: CGFloat) -> some View {
        if let route, route.directions.indices.contains(index) {
            let direction = route.directions[index]
            NavigationLink {
                DetailPage(route: route, direction: direction, followed: followed.contains(routeID),
                           toggle: { toggle(routeID) })
            } label: {
                CompactDirectionRow(routeID: routeID, direction: direction, index: index, width: width)
            }
            .buttonStyle(.plain)
        } else {
            HStack(spacing: 4) {
                Image(systemName: index == 0 ? "arrow.right.circle.fill" : "arrow.left.circle.fill")
                    .foregroundStyle(orange)
                Text(dataStatus == "实时样例" ? "方向数据暂缺" : "方向加载中")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(muted)
                Spacer()
                Text("—").font(.system(size: 23, weight: .semibold)).foregroundStyle(muted)
                Spacer(minLength: 4)
            }
            .accessibilityElement(children: .combine)
        }
    }
}

private struct CompactDirectionRow: View {
    let routeID: String
    let direction: Direction
    let index: Int
    let width: CGFloat

    private var destination: String {
        if routeID == "D1001" && direction.destination.contains("鉴湖街道办事处") {
            return "地铁栖湖站方向"
        }
        return direction.destination
    }

    var body: some View {
        let directionWidth = width * 0.46
        let etaWidth = width * 0.27
        let lastWidth = max(45, width - directionWidth - etaWidth - 10)
        HStack(spacing: 3) {
            HStack(alignment: .top, spacing: 4) {
                Image(systemName: index == 0 ? "arrow.right.circle.fill" : "arrow.left.circle.fill")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(Color(red: 0.99, green: 0.53, blue: 0.13))
                VStack(alignment: .leading, spacing: 1) {
                    Text("往 " + destination)
                        .font(.system(size: 13.5, weight: .bold))
                        .foregroundStyle(orange)
                        .lineLimit(1)
                        .minimumScaleFactor(0.58)
                    Text("当前站：" + direction.station + "站")
                        .font(.system(size: 9.5))
                        .foregroundStyle(ink.opacity(0.85))
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                    Text("首班 " + direction.first)
                        .font(.system(size: 10))
                        .foregroundStyle(ink.opacity(0.85))
                        .monospacedDigit()
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(width: directionWidth, alignment: .leading)
            Rectangle().fill(edge.opacity(0.8)).frame(width: 0.6, height: 29)
            VStack(alignment: .leading, spacing: 1) {
                HStack(alignment: .firstTextBaseline, spacing: 2) {
                    Text(direction.arrival.map { String($0) } ?? "—")
                        .font(.system(size: 25, weight: .bold))
                        .monospacedDigit()
                    if direction.arrival != nil {
                        Text("分钟").font(.system(size: 10.5, weight: .semibold))
                    }
                }
                .lineLimit(1)
                .minimumScaleFactor(0.65)
                .foregroundStyle(direction.arrival == nil ? muted : arrivalRed)
                Text(direction.next.map { "下一班 \($0)分钟" } ?? (direction.arrival == nil ? direction.arrivalStatus : "下一班 —"))
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundStyle(ink)
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
            }
            .frame(width: etaWidth, alignment: .leading)
            Text("末班 " + direction.last)
                .font(.system(size: 10.5, weight: .medium))
                .monospacedDigit()
                .foregroundStyle(ink)
                .lineLimit(1)
                .minimumScaleFactor(0.67)
                .padding(.horizontal, 4)
                .padding(.vertical, 5)
                .frame(width: lastWidth)
                .background(Color(red: 0.92, green: 0.93, blue: 0.94), in: Capsule())
        }
        .frame(width: width, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityLabel("往\(direction.destination)，当前站\(direction.station)，\(direction.arrival.map { "\($0)分钟到站" } ?? direction.arrivalStatus)，下一班\(direction.next.map { "\($0)分钟" } ?? "暂无预测")，始发首班\(direction.first)，始发末班\(direction.last)")
    }
}

private struct MapPinGlyph: Shape {
    func path(in rect: CGRect) -> Path {
        let w = rect.width, h = rect.height
        var p = Path()
        p.move(to: CGPoint(x: w * 0.5, y: h))
        p.addQuadCurve(to: CGPoint(x: 0, y: h * 0.36), control: CGPoint(x: 0, y: h * 0.62))
        p.addCurve(to: CGPoint(x: w, y: h * 0.36), control1: CGPoint(x: 0, y: -h * 0.12), control2: CGPoint(x: w, y: -h * 0.12))
        p.addQuadCurve(to: CGPoint(x: w * 0.5, y: h), control: CGPoint(x: w, y: h * 0.62))
        p.closeSubpath()
        p.addEllipse(in: CGRect(x: w * 0.34, y: h * 0.20, width: w * 0.32, height: w * 0.32))
        return p
    }
}

private struct BusTabBar: View {
    @Binding var selection: Int
    private let labels = ["首页", "查询", "关注"]
    private let symbols = ["house", "magnifyingglass", "star"]
    var body: some View {
        if #available(iOS 26.0, *) {
            buttons.glassEffect(.regular, in: Capsule())
        } else {
            buttons.background(.regularMaterial, in: Capsule())
                .overlay { Capsule().strokeBorder(.white.opacity(0.9), lineWidth: 1) }
                .shadow(color: .black.opacity(0.06), radius: 8, x: 0, y: 3)
        }
    }
    private var buttons: some View {
        HStack(spacing: 3) {
            ForEach(0..<3, id: \.self) { index in
                let active = selection == index
                Button {
                    withAnimation(.easeInOut(duration: 0.18)) { selection = index }
                } label: {
                    VStack(spacing: 3) {
                        Image(systemName: active && index != 1 ? symbols[index] + ".fill" : symbols[index])
                            .font(.system(size: 23, weight: .medium))
                        Text(labels[index]).font(.system(size: 11, weight: .medium))
                    }
                    .foregroundStyle(active ? orange : muted)
                    .frame(maxWidth: .infinity)
                    .frame(height: 51)
                    .background {
                        if active { Capsule().fill(Color(red: 1.0, green: 0.88, blue: 0.78).opacity(0.62)) }
                    }
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(active ? .isSelected : [])
            }
        }
        .padding(5)
    }
}

struct NearbyPage: View {
    @ObservedObject var location: LocationService
    var body: some View {
        VStack(spacing: 16) {
            ContentUnavailableView("附近站台", systemImage: "mappin.and.ellipse", description: Text("此样例固定使用平水开发区站，附近站台功能尚未接入。\n" + location.status))
            Button("重新定位") { location.locate() }.buttonStyle(.bordered)
            Spacer()
        }.navigationTitle("附近站台").navigationBarTitleDisplayMode(.inline)
    }
}

struct SearchPage: View {
    let routes: [BusRoute]
    let followed: Set<String>
    let toggle: (String) -> Void
    @State private var query = ""
    var body: some View {
        List {
            Section("平水实时样例线路") {
                ForEach(routes.filter { route in
                    query.isEmpty || (route.id + "路").contains(query) || route.directions.contains { ($0.destination + $0.station).contains(query) }
                }) { route in
                    ForEach(route.directions) { direction in
                        NavigationLink("\(route.id)路 · 往\(direction.destination)") {
                            DetailPage(route: route, direction: direction, followed: followed.contains(route.id), toggle: { toggle(route.id) })
                        }
                    }
                }
            }
        }.navigationTitle("查询").searchable(text: $query, prompt: "线路或站点")
    }
}

struct FollowPage: View {
    let routes: [BusRoute]
    let followed: Set<String>
    let toggle: (String) -> Void
    var body: some View {
        List(routes) { route in
            HStack {
                Text(route.id + "路").font(.headline)
                Spacer()
                Button(followed.contains(route.id) ? "取消关注" : "关注") { toggle(route.id) }
                    .buttonStyle(.bordered)
            }
        }.navigationTitle("关注")
    }
}

struct DetailPage: View {
    let route: BusRoute
    let direction: Direction
    let followed: Bool
    let toggle: () -> Void
    @State private var isFollowing: Bool
    init(route: BusRoute, direction: Direction, followed: Bool, toggle: @escaping () -> Void) {
        self.route = route
        self.direction = direction
        self.followed = followed
        self.toggle = toggle
        _isFollowing = State(initialValue: followed)
    }
    var body: some View {
        List {
            Section("运营信息") {
                LabeledContent("始发首班", value: direction.first)
                LabeledContent("始发末班", value: direction.last)
                LabeledContent("计划间隔", value: direction.interval == "—" ? "暂无数据" : direction.interval + "分钟")
            }
            Section("经过站点") {
                ForEach(Array(direction.stops.enumerated()), id: \.offset) { item in Text(item.element) }
            }
            Section("时刻表与行程预测") {
                Text("详细时刻表与行程预测尚未接入。").foregroundStyle(.secondary)
            }
            Section {
                Button(isFollowing ? "取消关注" : "关注线路") { toggle(); isFollowing.toggle() }
            }
        }
        .navigationTitle("\(route.id)路 · 往\(direction.destination)")
        .navigationBarTitleDisplayMode(.inline)
    }
}
