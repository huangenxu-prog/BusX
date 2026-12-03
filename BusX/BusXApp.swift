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
    let distance: Int
    let walk: Int
    let arrival: Int
    let remaining: Int
    let next: Int
    let nextRemaining: Int
    let stops: [String]
}

struct BusRoute: Identifiable, Hashable {
    let id: String
    let directions: [Direction]
}

enum PreviewData {
    static let routes = [
        BusRoute(id: "8", directions: [
            Direction(id: "8-a", destination: "火车站", first: "06:00", last: "21:30", interval: "10–15", station: "鲁迅故里站", distance: 180, walk: 3, arrival: 6, remaining: 2, next: 18, nextRemaining: 8, stops: ["示例始发站", "鲁迅故里站", "火车站"]),
            Direction(id: "8-b", destination: "城东公交站", first: "06:20", last: "22:00", interval: "12–18", station: "鲁迅故里站", distance: 220, walk: 4, arrival: 3, remaining: 1, next: 15, nextRemaining: 6, stops: ["火车站", "鲁迅故里站", "城东公交站"])
        ]),
        BusRoute(id: "7", directions: [
            Direction(id: "7-a", destination: "客运中心", first: "06:10", last: "21:40", interval: "10–15", station: "城市广场站", distance: 260, walk: 4, arrival: 5, remaining: 2, next: 17, nextRemaining: 7, stops: ["示例始发站", "城市广场站", "客运中心"]),
            Direction(id: "7-b", destination: "人民医院", first: "06:30", last: "22:10", interval: "12–18", station: "城市广场站", distance: 300, walk: 5, arrival: 8, remaining: 3, next: 20, nextRemaining: 9, stops: ["客运中心", "城市广场站", "人民医院"])
        ])
    ]
}

// Preview source deliberately separate from any future live provider.
protocol BusDataSource {
    func routes() -> [BusRoute]
}
struct PreviewBusSource: BusDataSource {
    func routes() -> [BusRoute] { PreviewData.routes }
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
        status = locations.isEmpty ? "定位不可用" : "定位成功 · 站点数据待接入"
    }
    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) { status = "定位失败，请重试" }
}

struct RootView: View {
    @AppStorage("followedRoutes") private var stored = "8,7"
    @StateObject private var location = LocationService()
    @State private var selectedTab = 0
    private let routes = PreviewBusSource().routes()
    private var followed: Set<String> { Set(stored.split(separator: ",").map(String.init)) }
    private func toggle(_ id: String) {
        var ids = followed
        if ids.contains(id) { ids.remove(id) } else { ids.insert(id) }
        stored = ids.sorted().joined(separator: ",")
    }
    var body: some View {
        ZStack {
            NavigationStack {
                HomeView(routes: routes.filter { followed.contains($0.id) }, location: location, followed: followed, toggle: toggle)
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
        .preferredColorScheme(.light)
    }
}

struct HomeView: View {
    let routes: [BusRoute]
    @ObservedObject var location: LocationService
    let followed: Set<String>
    let toggle: (String) -> Void
    @State private var previewNotice = false
    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                MapPinGlyph().fill(orange, style: FillStyle(eoFill: true)).frame(width: 15, height: 21)
                Text("绍兴").font(.system(size: 21, weight: .semibold)).foregroundStyle(ink)
                Text("演示数据").font(.system(size: 10)).foregroundStyle(muted)
                Spacer()
                NavigationLink {
                    NearbyPage(location: location)
                } label: {
                    Text("附近站台").font(.system(size: 13)).foregroundStyle(muted)
                }
                Button { location.locate() } label: {
                    Image(systemName: "scope").font(.system(size: 23, weight: .medium)).foregroundStyle(ink).frame(width: 44, height: 44)
                }.accessibilityLabel("重新定位")
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 1)
            ScrollView {
                LazyVStack(spacing: 14) {
                    if routes.isEmpty {
                        ContentUnavailableView("暂无关注线路", systemImage: "bus", description: Text("在查询或关注页面添加常用公交。"))
                    }
                    ForEach(routes) { route in
                        VStack(spacing: 0) {
                            ForEach(Array(route.directions.enumerated()), id: \.element.id) { index, direction in
                                if index > 0 {
                                    Rectangle().fill(hairline).frame(height: 0.5).padding(.horizontal, 16)
                                }
                                DirectionRow(route: route, direction: direction, followed: followed, toggle: toggle) { previewNotice = true }
                                    .padding(.horizontal, 14)
                                    .padding(.vertical, 10)
                            }
                        }
                        .background(.white, in: RoundedRectangle(cornerRadius: 17))
                        .overlay { RoundedRectangle(cornerRadius: 17).strokeBorder(edge, lineWidth: 1) }
                        .shadow(color: .black.opacity(0.045), radius: 6, x: 0, y: 3)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.top, 5)
                .padding(.bottom, 12)
            }
            
        }
        .background { InkWashBackdrop().ignoresSafeArea() }
        .toolbar(.hidden, for: .navigationBar)
        .alert("实时提醒尚未接入", isPresented: $previewNotice) { Button("知道了", role: .cancel) {} } message: { Text("当前为界面演示，不会发送虚假的公交到站通知。") }
    }
}

struct DirectionRow: View {
    let route: BusRoute
    let direction: Direction
    let followed: Set<String>
    let toggle: (String) -> Void
    let reminder: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            NavigationLink {
                DetailPage(route: route, direction: direction, followed: followed.contains(route.id), toggle: { toggle(route.id) })
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    Image(systemName: "bus.fill").font(.system(size: 15)).foregroundStyle(muted)
                    Text(route.id).font(.system(size: 26, weight: .semibold, design: .default)).monospacedDigit().foregroundStyle(ink)
                    Text("路").font(.system(size: 14, weight: .medium)).foregroundStyle(ink)
                    Text("│").font(.system(size: 14)).foregroundStyle(edge).padding(.horizontal, 3)
                    Text("往 " + direction.destination).font(.system(size: 17, weight: .semibold)).foregroundStyle(orange)
                    Spacer(minLength: 4)
                    Image(systemName: "chevron.right").font(.system(size: 13, weight: .medium)).foregroundStyle(muted)
                }
            }.buttonStyle(.plain)
            HStack(spacing: 0) {
                Text("首班 " + direction.first).frame(maxWidth: .infinity)
                Rectangle().fill(edge.opacity(0.65)).frame(width: 0.5, height: 11)
                Text("末班 " + direction.last).frame(maxWidth: .infinity)
                Rectangle().fill(edge.opacity(0.65)).frame(width: 0.5, height: 11)
                Text("间隔 " + direction.interval + "分钟").frame(maxWidth: .infinity)
            }
            .font(.system(size: 11.5))
            .foregroundStyle(muted)
            .lineLimit(1).minimumScaleFactor(0.8)
            .padding(.vertical, 5)
            .background(Color(white: 0.967), in: RoundedRectangle(cornerRadius: 11))
            HStack(spacing: 5) {
                MapPinGlyph().fill(muted, style: FillStyle(eoFill: true)).frame(width: 11, height: 15)
                Text(direction.station).font(.system(size: 14, weight: .semibold)).foregroundStyle(ink)
                Spacer(minLength: 4)
                Text("\(direction.distance)米 · 步行\(direction.walk)分钟").font(.system(size: 12)).foregroundStyle(muted)
            }.lineLimit(1).minimumScaleFactor(0.75)
            HStack(alignment: .center, spacing: 12) {
                arrival(minutes: direction.arrival, label: "还有\(direction.remaining)站", color: arrivalRed)
                Rectangle().fill(edge.opacity(0.70)).frame(width: 0.6, height: 34)
                arrival(minutes: direction.next, label: "下一班 · 还有\(direction.nextRemaining)站", color: ink)
                Button(action: reminder) {
                    Image(systemName: "bell").font(.system(size: 21)).foregroundStyle(muted)
                        .frame(width: 44, height: 44)
                }.buttonStyle(.plain).accessibilityLabel("上车提醒")
            }
            .padding(.top, 2)
        }
    }
    private func arrival(minutes: Int, label: String, color: Color) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: 3) {
                Text("\(minutes)").font(.system(size: 30, weight: .semibold)).monospacedDigit()
                Text("分钟").font(.system(size: 14, weight: .medium))
            }.foregroundStyle(color)
            Text(label).font(.system(size: 12)).foregroundStyle(muted).lineLimit(1).minimumScaleFactor(0.75)
        }.frame(maxWidth: .infinity, alignment: .leading)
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
                        if active { Capsule().fill(orange.opacity(0.075)) }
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

struct InkWashBackdrop: View {
    var body: some View {
        GeometryReader { geo in
            ZStack {
                paper
                VStack(spacing: 0) {
                    if let top = Self.topImage {
                        Image(uiImage: top).resizable().scaledToFill()
                            .frame(width: geo.size.width, height: geo.size.width * 0.13)
                            .clipped()
                            .opacity(0.65)
                            .padding(.top, 56)
                    }
                    Spacer(minLength: 0)
                    if let bottom = Self.bottomImage {
                        Image(uiImage: bottom).resizable().scaledToFill()
                            .frame(width: geo.size.width, height: geo.size.width * 0.43)
                            .clipped()
                            .opacity(0.58)
                            .padding(.bottom, 46)
                    }
                }
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
    // Background-only crops from the approved concept, embedded to avoid network dependency.
    private static let topImage = Data(base64Encoded: topArt).flatMap { UIImage(data: $0) }
    private static let bottomImage = Data(base64Encoded: bottomArt).flatMap { UIImage(data: $0) }
    private static let topArt = "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABgREhUSDxgVFBUbGhgdJDwnJCEhJEo1OCw8WE1cW1ZNVVNhbYt2YWeDaFNVeaV6g4+UnJ2cXnSrt6mXtYuZnJX/2wBDARobGyQgJEcnJ0eVZFVklZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZWVlZX/wAARCAAdASwDASIAAhEBAxEB/8QAGAABAQEBAQAAAAAAAAAAAAAAAAECAwb/xAAgEAEBAQADAAEFAQAAAAAAAAAAARECEiFBMTJRYXGB/8QAFQEBAQAAAAAAAAAAAAAAAAAAAAH/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwD1OjBoNiaaCggKIoAgCpahgGrqGgqW4iWAzeVv08Z7cp8t4dVGZysLLyn3NdU6/wBBmcOW72dpyYskTZPkHU1z352p2l8tQdtHHZ9Na255QdCTGO1anLQVWOx2oNDGroNKzOS6CcuHDly48uXGXlx+22expDQURQZwxQEwUBk9UwGfV2rhgJtUAMMUBMMUBMMUBnquRQGesMaAYz9M9eUvmX+x1Ac5PzIZ75I6AMeSbZ6myfEbyGQHKcbutyWN4Az7+D/GgExMi4AmDRgMi4YAGLgP/9k="
    private static let bottomArt = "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"
}

struct NearbyPage: View {
    @ObservedObject var location: LocationService
    var body: some View {
        VStack(spacing: 16) {
            ContentUnavailableView("附近站台", systemImage: "mappin.and.ellipse", description: Text("实时站台坐标接口尚未接入。\n" + location.status))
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
            Section("演示线路") {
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
            Section("运营信息 · 演示") {
                LabeledContent("始发首班", value: direction.first)
                LabeledContent("始发末班", value: direction.last)
                LabeledContent("计划间隔", value: direction.interval + "分钟")
            }
            Section("经过站点 · 示意") {
                ForEach(direction.stops, id: \.self) { Text($0) }
            }
            Section("时刻表与行程预测") {
                Text("等待正式公交数据接口接入，暂不提供虚构时刻表或行程预测。").foregroundStyle(.secondary)
            }
            Section {
                Button(isFollowing ? "取消关注" : "关注线路") { toggle(); isFollowing.toggle() }
            }
        }
        .navigationTitle("\(route.id)路 · 往\(direction.destination)")
        .navigationBarTitleDisplayMode(.inline)
    }
}
