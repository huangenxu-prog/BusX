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
                let height = max(96, min(144, (geo.size.height - 48) / 5))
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
    static let atlas: UIImage? = Bundle.main.url(forResource: "RouteArtwork", withExtension: "jpg")
        .flatMap { UIImage(contentsOfFile: $0.path) }
    static func crop(_ rect: CGRect) -> UIImage? {
        guard let cg = atlas?.cgImage?.cropping(to: rect) else { return nil }
        return UIImage(cgImage: cg)
    }
    static let scene = crop(CGRect(x: 0, y: 0, width: 250, height: 83))
    static let water = crop(CGRect(x: 0, y: 67, width: 250, height: 16))
    static let panels: [UIImage?] = (0..<5).map { index in
        crop(CGRect(x: index * 50, y: 83, width: 50, height: 56))
    }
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
                        .frame(width: geo.size.width * 0.68, height: 112)
                        .clipped()
                        .mask(LinearGradient(stops: [
                            .init(color: .clear, location: 0),
                            .init(color: .black, location: 0.36),
                            .init(color: .black, location: 1)
                        ], startPoint: .leading, endPoint: .trailing))
                        .padding(.top, 24)
                }
                if let water = HomeArtwork.water {
                    VStack {
                        Spacer(minLength: 0)
                        Image(uiImage: water).resizable()
                            .frame(width: geo.size.width, height: 102)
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
    private var titleFont: Font {
        if UIFont(name: "STKaiti", size: 31) != nil {
            return .custom("STKaiti", size: 31)
        }
        return .system(size: 30, weight: .bold, design: .serif)
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 5) {
                Text("我爱绍兴").font(titleFont).fontWeight(.bold).foregroundStyle(.black)
                VStack(spacing: 0) {
                    Text("绍")
                    Text("兴")
                }
                .font(.system(size: 8, weight: .medium, design: .serif))
                .foregroundStyle(.white)
                .padding(.horizontal, 3)
                .padding(.vertical, 3)
                .background(Color(red: 0.67, green: 0.16, blue: 0.16), in: RoundedRectangle(cornerRadius: 3))
                .accessibilityHidden(true)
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

private struct RoutePalette {
    let start: Color
    let end: Color
    let index: Int

    static func forRoute(_ id: String) -> Self {
        switch id {
        case "60": return .init(start: Color(red: 0.74, green: 0.23, blue: 0.21), end: Color(red: 0.83, green: 0.38, blue: 0.30), index: 0)
        case "101": return .init(start: Color(red: 0.18, green: 0.39, blue: 0.66), end: Color(red: 0.30, green: 0.56, blue: 0.76), index: 1)
        case "D1001": return .init(start: Color(red: 0.43, green: 0.24, blue: 0.65), end: Color(red: 0.60, green: 0.40, blue: 0.79), index: 2)
        case "61": return .init(start: Color(red: 0.31, green: 0.48, blue: 0.28), end: Color(red: 0.52, green: 0.65, blue: 0.40), index: 3)
        default: return .init(start: Color(red: 0.13, green: 0.44, blue: 0.51), end: Color(red: 0.28, green: 0.59, blue: 0.65), index: 4)
        }
    }
}

private struct RouteTile: View {
    let routeID: String
    let width: CGFloat
    let height: CGFloat

    var body: some View {
        let palette = RoutePalette.forRoute(routeID)
        ZStack(alignment: .bottom) {
            LinearGradient(colors: [palette.start, palette.end], startPoint: .topLeading, endPoint: .bottomTrailing)
            if let art = HomeArtwork.panels[palette.index] {
                Image(uiImage: art).resizable().scaledToFill()
                    .frame(width: width, height: height * 0.35)
                    .clipped()
                    .mask(LinearGradient(stops: [
                        .init(color: .clear, location: 0),
                        .init(color: .white, location: 0.42),
                        .init(color: .white, location: 1)
                    ], startPoint: .top, endPoint: .bottom))
            }
            VStack(spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 1) {
                    Text(routeID)
                        .font(.system(size: routeID == "D1001" ? 22 : 29, weight: .semibold, design: .default))
                        .tracking(-1.0)
                        .monospacedDigit()
                    if routeID != "D1001" {
                        Text("路").font(.system(size: 14, weight: .semibold))
                    }
                }
                .lineLimit(1)
                .minimumScaleFactor(0.6)
                Image(systemName: "bus.fill")
                    .font(.system(size: 19, weight: .regular))
                    .padding(.top, 1)
                Spacer(minLength: 0)
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 3)
            .padding(.top, 6)
        }
        .frame(width: width, height: height)
        .clipShape(RoundedRectangle(cornerRadius: 11))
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
