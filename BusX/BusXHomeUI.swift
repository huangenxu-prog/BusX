import SwiftUI
import UIKit

// MARK: - Design tokens (iOS 16+)
enum ShaoxingTheme {
    static let paper = Color(rgb: 0xF6F2E9)
    static let headerTint = Color(rgb: 0xE6EEEA)
    static let green = Color(rgb: 0x1F5C52)
    static let cinnabar = Color(rgb: 0xB3261E)
    static let ink = Color(rgb: 0x1F2A27)
    static let secondary = Color(rgb: 0x55605B)
    static let paleGreen = Color(rgb: 0xE3EFEA)
    static let stationBorder = Color(rgb: 0xDAD3C3)
    static let cardBorder = Color(rgb: 0xE3DCCB)
    static let white = Color.white

    enum Space {
        static let headerHeight: CGFloat = 196
        static let headerInset: CGFloat = 20
        static let headerTop: CGFloat = 10
        static let headerGap: CGFloat = 12
        static let stationHeight: CGFloat = 44
        static let stationHorizontal: CGFloat = 12
        static let listInset: CGFloat = 16
        static let listGap: CGFloat = 12
        static let cardInset: CGFloat = 16
        static let cardRadius: CGFloat = 18
        static let cardGap: CGFloat = 7
        static let cardMinimumHeight: CGFloat = 124
        static let cardVerticalInset: CGFloat = 9
        static let titleGap: CGFloat = 8
        static let columnGap: CGFloat = 8
        static let metricGap: CGFloat = 4
        static let fareRadius: CGFloat = 10
        static let fareHorizontal: CGFloat = 9
        static let fareVertical: CGFloat = 6
        static let tabInset: CGFloat = 20
        static let tabBottom: CGFloat = 24
        static let tabHeight: CGFloat = 62
        static let tabRadius: CGFloat = 31
        static let tabInnerInset: CGFloat = 6
        static let tabTopGap: CGFloat = 8
        static let borderWidth: CGFloat = 1
    }
    enum TypeSize {
        static let brand: CGFloat = 34
        static let brandTracking: CGFloat = 4
        static let seal: CGFloat = 11
        static let station: CGFloat = 17
        static let caption: CGFloat = 14
        static let route: CGFloat = 26
        static let destination: CGFloat = 16
        static let fare: CGFloat = 14
        static let minutes: CGFloat = 38
        static let unit: CGFloat = 12
        static let schedule: CGFloat = 14
        static let tabIcon: CGFloat = 20
        static let tabLabel: CGFloat = 13
        // Shared readable text sizes for secondary screens.
        static let body: CGFloat = 19
        static let headline: CGFloat = 19
        static let subheadline: CGFloat = 17
        static let footnote: CGFloat = 13
        static let directionButton: CGFloat = 15
        static let resultTitle: CGFloat = 22
        static let stationRow: CGFloat = 18
        // Keep the previously approved sizes of these display elements.
        static let routeRemark: CGFloat = 12
        static let frequentRoute: CGFloat = 16
        static let followedRoute: CGFloat = 24
    }
    static func serif(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        // Use only installed/bundled fonts. No runtime font downloads.
        let names = weight == .bold
            ? ["NotoSerifSC-Bold", "NotoSerifSC-SemiBold"]
            : ["NotoSerifSC-Regular", "NotoSerifSC"]
        for name in names where UIFont(name: name, size: size) != nil {
            return .custom(name, size: size, relativeTo: .body)
        }
        return .system(size: size, weight: weight, design: .serif)
    }
}

private extension Color {
    init(rgb: UInt32) {
        self.init(red: Double((rgb >> 16) & 255) / 255,
                  green: Double((rgb >> 8) & 255) / 255,
                  blue: Double(rgb & 255) / 255)
    }
}

// MARK: - Presentation model ONLY (no polling, location or ETA calculation)
struct ShaoxingRouteItem: Identifiable, Equatable {
    let id: String             // Stable direction/line identifier, not route name.
    let routeName: String      // Exact display label from existing data.
    let destination: String
    let arrival: Int?          // Existing ETA in minutes; nil means unavailable.
    let next: Int?
    let first: String
    let last: String
    let fare: String
    let arrivalStatus: String
}

// MARK: - Background: native vector, no external image asset needed
struct ShaoxingPaperBackground: View {
    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .topTrailing) {
                ShaoxingTheme.paper
                LinearGradient(colors: [ShaoxingTheme.headerTint, ShaoxingTheme.paper],
                               startPoint: .top, endPoint: .bottom)
                    .frame(height: ShaoxingTheme.Space.headerHeight)
                JiangnanSilhouette()
                    .frame(width: min(proxy.size.width * 0.46, 200), height: 90)
                    .padding(.top, 56)
                    .opacity(0.22)
            }
        }
        .ignoresSafeArea()
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

private struct JiangnanSilhouette: View {
    var body: some View {
        Canvas { context, size in
            let sx = size.width / 180
            let sy = size.height / 90
            func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x * sx, y: y * sy) }
            func polygon(_ points: [(CGFloat, CGFloat)], color: Color) {
                guard let first = points.first else { return }
                var path = Path()
                path.move(to: p(first.0, first.1))
                for point in points.dropFirst() { path.addLine(to: p(point.0, point.1)) }
                path.closeSubpath()
                context.fill(path, with: .color(color))
            }
            let ink = ShaoxingTheme.green
            var bridge = Path()
            bridge.move(to: p(0, 67))
            bridge.addQuadCurve(to: p(91, 67), control: p(45, 1))
            bridge.addLine(to: p(91, 77))
            bridge.addLine(to: p(0, 77))
            bridge.closeSubpath()
            context.fill(bridge, with: .color(ink))
            var arch = Path()
            arch.move(to: p(23, 77))
            arch.addQuadCurve(to: p(69, 77), control: p(46, 31))
            arch.closeSubpath()
            context.fill(arch, with: .color(ShaoxingTheme.headerTint))
            // Roof silhouettes and pale walls.
            polygon([(99, 47), (99, 78), (136, 78), (136, 47)], color: ink.opacity(0.55))
            polygon([(94, 48), (117, 27), (142, 48)], color: ink)
            polygon([(145, 34), (145, 78), (178, 78), (178, 34)], color: ink.opacity(0.55))
            polygon([(139, 35), (161, 12), (184, 35)], color: ink)
            for y in [80.0, 86.0] {
                var water = Path(); water.move(to: p(0, y)); water.addLine(to: p(180, y))
                context.stroke(water, with: .color(ink.opacity(0.5)), lineWidth: 1)
            }
        }
    }
}

// MARK: - Header
struct ShaoxingHomeHeader: View {
    let stationTitle: String
    let routeCount: Int
    let onSelectStation: () -> Void
    var officialSource = false

    var body: some View {
        VStack(alignment: .leading, spacing: ShaoxingTheme.Space.headerGap) {
            HStack(spacing: ShaoxingTheme.Space.titleGap) {
                Text("我爱绍兴")
                    .font(ShaoxingTheme.serif(ShaoxingTheme.TypeSize.brand, weight: .bold))
                    .tracking(ShaoxingTheme.TypeSize.brandTracking)
                    .foregroundStyle(ShaoxingTheme.ink)
                    .fixedSize(horizontal: true, vertical: false)
                VStack(spacing: 0) {
                    Text("绍"); Text("兴")
                }
                .font(.system(size: ShaoxingTheme.TypeSize.seal, weight: .semibold))
                .foregroundStyle(.white)
                .padding(.horizontal, 5)
                .padding(.vertical, 5)
                .background(ShaoxingTheme.cinnabar, in: RoundedRectangle(cornerRadius: 3))
                .accessibilityHidden(true)
                Spacer(minLength: 0)
            }
            Button(action: onSelectStation) {
                HStack(spacing: 6) {
                    Image(systemName: "mappin.and.ellipse")
                        .foregroundStyle(ShaoxingTheme.green)
                        .accessibilityHidden(true)
                    Text(stationTitle)
                        .font(.system(size: ShaoxingTheme.TypeSize.station, weight: .semibold))
                        .foregroundStyle(ShaoxingTheme.ink)
                        .lineLimit(2)
                        .minimumScaleFactor(0.8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Text("\(routeCount) 条线路")
                        .font(.system(size: ShaoxingTheme.TypeSize.caption))
                        .foregroundStyle(ShaoxingTheme.secondary)
                        .fixedSize()
                    Image(systemName: "chevron.down")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(ShaoxingTheme.secondary)
                        .accessibilityHidden(true)
                }
                .padding(.horizontal, ShaoxingTheme.Space.stationHorizontal)
                .frame(height: ShaoxingTheme.Space.stationHeight)
                .background(.white, in: Capsule())
                .overlay { Capsule().strokeBorder(ShaoxingTheme.stationBorder, lineWidth: 1) }
                .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityHint("切换乘车站")
            Text(officialSource ? "官方车辆记录 · 未验证实时性" : "实时公交 · 首末班为始发时刻")
                .font(.system(size: ShaoxingTheme.TypeSize.caption))
                .foregroundStyle(ShaoxingTheme.secondary)
        }
        .padding(.horizontal, ShaoxingTheme.Space.headerInset)
        .padding(.top, ShaoxingTheme.Space.headerTop)
        .padding(.bottom, ShaoxingTheme.Space.headerGap)
    }
}

// MARK: - Route card
struct RouteCardView: View {
    let route: ShaoxingRouteItem
    var minimumHeight: CGFloat = ShaoxingTheme.Space.cardMinimumHeight
    private var destinationLabel: String {
        // The existing display mapping may already append “方向”.
        if route.destination == "终点未知" { return route.destination }
        if route.destination.hasPrefix("开往") { return route.destination }
        if route.destination.hasSuffix("方向") { return "开往 " + String(route.destination.dropLast(2)) }
        return "开往 " + route.destination
    }

    /// Splits "专0106路（绍兴大学附属医院就医专线）" into main name + remark.
    /// Names without brackets are returned unchanged.
    private var nameParts: (main: String, remark: String?) {
        let name = route.routeName
        guard let idx = name.firstIndex(where: { "（(".contains($0) }) else { return (name, nil) }
        let main = String(name[..<idx]).trimmingCharacters(in: .whitespaces)
        let remark = String(name[idx...])
            .trimmingCharacters(in: CharacterSet(charactersIn: "（）() "))
        guard !main.isEmpty else { return (name, nil) }
        return (main, remark.isEmpty ? nil : remark)
    }

    private func remarkTag(_ text: String) -> some View {
        Text(verbatim: text)
            .font(.system(size: ShaoxingTheme.TypeSize.routeRemark))
            .foregroundStyle(ShaoxingTheme.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .overlay {
                RoundedRectangle(cornerRadius: ShaoxingTheme.Space.fareRadius)
                    .strokeBorder(ShaoxingTheme.stationBorder, lineWidth: 1)
            }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: ShaoxingTheme.Space.cardGap) {
            titleRow
            if let remark = nameParts.remark { remarkTag(remark) }
            DashedRule()
            HStack(alignment: .bottom, spacing: ShaoxingTheme.Space.columnGap) {
                arrivalMetric(title: route.arrival == nil ? route.arrivalStatus : "即将进站",
                              value: route.arrival, urgent: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                arrivalMetric(title: "下一趟", value: route.next, urgent: false)
                    .frame(maxWidth: .infinity, alignment: .leading)
                VStack(alignment: .trailing, spacing: 5) {
                    scheduleRow("首", time: route.first)
                    scheduleRow("末", time: route.last)
                }
                .fixedSize(horizontal: true, vertical: false)
                .frame(minWidth: 70, alignment: .trailing)
                .padding(.bottom, 3)
            }
        }
        .padding(.horizontal, ShaoxingTheme.Space.cardInset)
        .padding(.vertical, ShaoxingTheme.Space.cardVerticalInset)
        .frame(maxWidth: .infinity, minHeight: minimumHeight, alignment: .center)
        .background(.white, in: RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius))
        .overlay {
            RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius)
                .strokeBorder(ShaoxingTheme.cardBorder, lineWidth: ShaoxingTheme.Space.borderWidth)
        }
        .shadow(color: ShaoxingTheme.ink.opacity(0.045), radius: 6, x: 0, y: 3)
        .contentShape(RoundedRectangle(cornerRadius: ShaoxingTheme.Space.cardRadius))
        .accessibilityElement(children: .combine)
    }

    private var routeName: some View {
        Text(verbatim: nameParts.main)
            // Consistent system glyph metrics for mixed digits, Latin letters and Chinese.
            .font(.system(size: ShaoxingTheme.TypeSize.route, weight: .bold))
            .monospacedDigit()
            .foregroundStyle(ShaoxingTheme.green)
    }
    private var direction: some View {
        Text(verbatim: destinationLabel)
            .font(.system(size: ShaoxingTheme.TypeSize.destination))
            .foregroundStyle(ShaoxingTheme.ink)
    }
    private var fare: some View {
        Text(verbatim: route.fare)
            .font(.system(size: ShaoxingTheme.TypeSize.fare, weight: .semibold))
            .foregroundStyle(ShaoxingTheme.green)
            .padding(.horizontal, ShaoxingTheme.Space.fareHorizontal)
            .padding(.vertical, ShaoxingTheme.Space.fareVertical)
            .background(ShaoxingTheme.paleGreen,
                        in: RoundedRectangle(cornerRadius: ShaoxingTheme.Space.fareRadius))
            .fixedSize()
            .accessibilityLabel("票价 \(route.fare)")
    }

    // One line ("60路 开往 平水公交站 [1元]") when everything fits;
    // otherwise "开往 …" drops to its own row under the route name.
    private var titleRow: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .firstTextBaseline, spacing: ShaoxingTheme.Space.titleGap) {
                routeName.fixedSize(horizontal: true, vertical: false)
                direction.fixedSize(horizontal: true, vertical: false)
                Spacer(minLength: 0)
                fare
            }
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .top, spacing: ShaoxingTheme.Space.titleGap) {
                    routeName.fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    fare
                }
                direction.fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func arrivalMetric(title: String, value: Int?, urgent: Bool) -> some View {
        VStack(alignment: .leading, spacing: ShaoxingTheme.Space.metricGap) {
            HStack(spacing: 5) {
                if urgent {
                    Circle()
                        .fill(value == nil ? ShaoxingTheme.secondary : ShaoxingTheme.cinnabar)
                        .frame(width: 7, height: 7)
                        .accessibilityHidden(true)
                }
                Text(verbatim: title)
                    .font(.system(size: ShaoxingTheme.TypeSize.caption))
                    .foregroundStyle(ShaoxingTheme.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(alignment: .firstTextBaseline, spacing: 3) {
                Text(value.map { String($0) } ?? "—")
                    .font(ShaoxingTheme.serif(ShaoxingTheme.TypeSize.minutes, weight: .bold))
                    .monospacedDigit()
                    .foregroundStyle(value == nil ? ShaoxingTheme.secondary :
                                     (urgent ? ShaoxingTheme.cinnabar : ShaoxingTheme.ink))
                    .lineLimit(1)
                    .minimumScaleFactor(0.55)
                if value != nil {
                    Text("分钟")
                        .font(.system(size: ShaoxingTheme.TypeSize.unit))
                        .foregroundStyle(ShaoxingTheme.secondary)
                        .fixedSize()
                }
            }
        }
    }

    private func scheduleRow(_ label: String, time: String) -> some View {
        HStack(spacing: 6) {
            Text(label).foregroundStyle(ShaoxingTheme.green)
            Text(verbatim: time).foregroundStyle(ShaoxingTheme.secondary).monospacedDigit()
        }
        .font(.system(size: ShaoxingTheme.TypeSize.schedule))
    }
}

private struct DashedRule: View {
    var body: some View {
        GeometryReader { proxy in
            Path { p in
                p.move(to: CGPoint(x: 0, y: 0.5))
                p.addLine(to: CGPoint(x: proxy.size.width, y: 0.5))
            }
            .stroke(ShaoxingTheme.stationBorder, style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
        }
        .frame(height: 1)
        .accessibilityHidden(true)
    }
}

// MARK: - Homepage. The caller owns existing navigation and station selection.
struct ShaoxingHomeView: View {
    let stationTitle: String
    let routeCount: Int
    let routes: [ShaoxingRouteItem]
    let emptyStatus: String
    /// Extra space at the end of the list so the last card clears a floating tab bar.
    var bottomInset: CGFloat = 0
    let onSelectStation: () -> Void
    let onRefresh: () async -> Void
    let onRetry: () -> Void
    let onOpenRoute: (ShaoxingRouteItem) -> Void
    var officialSource = false

    var body: some View {
        VStack(spacing: 0) {
            ShaoxingHomeHeader(stationTitle: stationTitle, routeCount: routeCount,
                               onSelectStation: onSelectStation, officialSource: officialSource)
            GeometryReader { proxy in
                let gap = ShaoxingTheme.Space.listGap
                let visibleCards: CGFloat = 3   // 一屏显示几张卡片
                let visibleHeight = proxy.size.height - bottomInset   // 扣掉悬浮 TabBar 占的位置
                let cardHeight = max(ShaoxingTheme.Space.cardMinimumHeight,
                                     (visibleHeight - (visibleCards - 1) * gap - 8) / visibleCards)
                ScrollView {
                    LazyVStack(spacing: gap) {
                        if routes.isEmpty {
                            VStack(spacing: 12) {
                                Image(systemName: "bus").font(.system(size: 28))
                                Text(emptyStatus).multilineTextAlignment(.center)
                                Button("重新定位并刷新", action: onRetry)
                                    .font(.system(size: ShaoxingTheme.TypeSize.destination, weight: .semibold))
                            }
                            .foregroundStyle(ShaoxingTheme.secondary)
                            .frame(maxWidth: .infinity)
                            .padding(28)
                        } else {
                            ForEach(routes) { route in
                                Button { onOpenRoute(route) } label: {
                                    RouteCardView(route: route, minimumHeight: cardHeight)
                                }
                                .buttonStyle(.plain)
                                .accessibilityHint("查看线路详情")
                            }
                        }
                    }
                    .padding(.horizontal, ShaoxingTheme.Space.listInset)
                    .padding(.top, 4)
                    .padding(.bottom, 4 + bottomInset)
                }
                .scrollIndicators(.hidden)
                .refreshable { await onRefresh() }
            }
        }
        .background { ShaoxingPaperBackground() }
    }
}

// MARK: - Shared root tab bar. Keep the existing selection binding.
struct ShaoxingTabBar: View {
    @Binding var selection: Int
    private let labels = ["首页", "查询", "关注"]
    private let symbols = ["house", "magnifyingglass", "star"]

    var body: some View {
        HStack(spacing: 0) {
            ForEach(labels.indices, id: \.self) { index in
                Button { selection = index } label: {
                    VStack(spacing: 4) {
                        Image(systemName: symbols[index])
                            .font(.system(size: ShaoxingTheme.TypeSize.tabIcon, weight: .medium))
                        Text(labels[index])
                            .font(.system(size: ShaoxingTheme.TypeSize.tabLabel,
                                          weight: selection == index ? .semibold : .regular))
                    }
                    .foregroundStyle(selection == index ? ShaoxingTheme.green : ShaoxingTheme.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background {
                        if selection == index { Capsule().fill(ShaoxingTheme.paleGreen) }
                    }
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(selection == index ? .isSelected : [])
            }
        }
        .padding(ShaoxingTheme.Space.tabInnerInset)
        .frame(height: ShaoxingTheme.Space.tabHeight)
        .background(Color.white.opacity(0.92), in: Capsule())
        .overlay { Capsule().strokeBorder(ShaoxingTheme.stationBorder, lineWidth: 1) }
        .shadow(color: ShaoxingTheme.ink.opacity(0.12), radius: 12, x: 0, y: 6)
    }
}
