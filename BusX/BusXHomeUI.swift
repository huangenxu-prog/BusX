import SwiftUI
import UIKit

// MARK: - Design tokens (iOS 16+)
enum ShaoxingTheme {
    static let paper = Color(rgb: 0xF7F2E8)
    static let headerTint = Color(rgb: 0xEEF3EA)
    static let green = Color(rgb: 0x1F6B57)
    static let cinnabar = Color(rgb: 0xB3261E)
    static let ink = Color(rgb: 0x1F2A27)
    static let secondary = Color(rgb: 0x5E6B66)
    static let paleGreen = Color(rgb: 0xE4F1EC)
    static let stationBorder = Color(rgb: 0xEBE3D1)
    static let cardBorder = Color(rgb: 0xEBE3D1)
    static let white = Color.white
    static let card = Color(rgb: 0xFFFDF8)
    static let strip = Color(rgb: 0xEEF4EE)
    static let gold = Color(rgb: 0xF6E9C6)
    static let goldText = Color(rgb: 0x7A5A12)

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
        static let cardRadius: CGFloat = 20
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
        static let tabHeight: CGFloat = 68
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
    var referenceMinutes: [Int] = []
}

// MARK: - Background: native vector, no external image asset needed
struct ShaoxingPaperBackground: View {
    var body: some View {
        ZStack(alignment: .topTrailing) {
            LinearGradient(colors: [ShaoxingTheme.headerTint, ShaoxingTheme.paper],
                           startPoint: .top, endPoint: .init(x: 0.5, y: 0.32))
                .background(ShaoxingTheme.paper)
            HillsDecoration().frame(width: 230, height: 150)
        }.ignoresSafeArea().allowsHitTesting(false).accessibilityHidden(true)
    }
}
struct HillsDecoration: View {
    var body: some View {
        Canvas { ctx, size in
            let sx = size.width / 230, sy = size.height / 150
            var a = Path()
            a.move(to: .init(x: 0, y: 120 * sy))
            a.addCurve(to: .init(x: 110 * sx, y: 85 * sy), control1: .init(x: 40 * sx, y: 70 * sy), control2: .init(x: 70 * sx, y: 60 * sy))
            a.addCurve(to: .init(x: 230 * sx, y: 70 * sy), control1: .init(x: 140 * sx, y: 40 * sy), control2: .init(x: 190 * sx, y: 30 * sy))
            a.addLine(to: .init(x: 230 * sx, y: 0)); a.addLine(to: .init(x: 60 * sx, y: 0)); a.closeSubpath()
            ctx.fill(a, with: .color(Color(rgb: 0xCFE0D3).opacity(0.55)))
            var b = Path()
            b.move(to: .init(x: 80 * sx, y: 130 * sy))
            b.addCurve(to: .init(x: 230 * sx, y: 120 * sy), control1: .init(x: 120 * sx, y: 95 * sy), control2: .init(x: 160 * sx, y: 90 * sy))
            b.addLine(to: .init(x: 230 * sx, y: 40 * sy))
            b.addCurve(to: .init(x: 80 * sx, y: 130 * sy), control1: .init(x: 190 * sx, y: 60 * sy), control2: .init(x: 150 * sx, y: 80 * sy))
            b.closeSubpath()
            ctx.fill(b, with: .color(Color(rgb: 0xB9D2C4).opacity(0.5)))
        }
    }
}
struct SealStamp: View {
    var body: some View {
        Text("绍\n兴").font(.system(size: 17, weight: .bold, design: .serif))
            .multilineTextAlignment(.center).lineSpacing(0)
            .foregroundStyle(Color(rgb: 0xFBEFE6)).frame(width: 44, height: 44)
            .background(ShaoxingTheme.cinnabar, in: RoundedRectangle(cornerRadius: 9))
            .shadow(color: ShaoxingTheme.cinnabar.opacity(0.25), radius: 5, y: 4)
            .rotationEffect(.degrees(6)).accessibilityHidden(true)
    }
}

// MARK: - Header
struct ShaoxingHomeHeader: View {
    let stationTitle: String
    let routeCount: Int
    let onSelectStation: () -> Void
    var officialSource = false
    var distanceText = "等等噶"
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Image(systemName: "mappin").font(.system(size: 13, weight: .bold))
                Text("本站").font(.system(size: 14, weight: .medium))
            }.foregroundStyle(ShaoxingTheme.green)
            Text(stationTitle).font(.system(size: 36, weight: .bold, design: .serif))
                .tracking(1).foregroundStyle(ShaoxingTheme.ink)
                .fixedSize(horizontal: false, vertical: true).padding(.top, 4)
                .padding(.trailing, 46)
            Capsule().fill(ShaoxingTheme.cinnabar).frame(width: 36, height: 4).padding(.top, 8)
            HStack {
                Text(distanceText).font(.system(size: 13)).foregroundStyle(Color(rgb: 0x3F4B46))
                    .padding(.horizontal, 12).padding(.vertical, 6)
                    .background(Color.white, in: Capsule())
                    .shadow(color: .black.opacity(0.05), radius: 4, y: 2)
                Spacer()
                Button(action: onSelectStation) {
                    HStack(spacing: 2) {
                        Text("换个车站")
                        Image(systemName: "chevron.right").font(.system(size: 13, weight: .bold))
                    }.font(.system(size: 14, weight: .medium))
                        .foregroundStyle(ShaoxingTheme.green).frame(minHeight: 44)
                }.padding(.vertical, -8)
            }.padding(.top, 8)
        }.overlay(alignment: .topTrailing) { SealStamp().offset(x: -2, y: -6) }
            .padding(.horizontal, 20).padding(.top, 8).padding(.bottom, 10)
    }
}

// MARK: - Route card
struct RouteCardView: View {
    let route: ShaoxingRouteItem
    var minimumHeight: CGFloat = 0
    private var fareText: String {
        let value = route.fare.trimmingCharacters(in: .whitespacesAndNewlines)
        if value.isEmpty || value == "—" { return "票价：勿接头" }
        return "票价：" + value.replacingOccurrences(of: "元", with: "块")
    }
    private var status: String {
        if route.arrival == nil && !route.referenceMinutes.isEmpty { return "参考到站" }
        return TransitAPI.arrivalLabel(minutes: route.arrival, historical: false)
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(route.routeName).font(.system(size: 26, weight: .bold, design: .serif))
                .foregroundStyle(ShaoxingTheme.ink).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 6) {
                Image(systemName: "arrow.right").font(.system(size: 13, weight: .bold)).foregroundStyle(ShaoxingTheme.green)
                Text("开往 " + route.destination).font(.system(size: 16, weight: .medium))
                    .foregroundStyle(ShaoxingTheme.ink).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 6)
                Text(fareText).font(.system(size: 12, weight: .medium)).foregroundStyle(ShaoxingTheme.goldText)
                    .padding(.horizontal, 10).padding(.vertical, 3)
                    .background(ShaoxingTheme.gold, in: Capsule()).fixedSize(horizontal: false, vertical: true)
            }.padding(.horizontal, 10).padding(.vertical, 7)
                .background(ShaoxingTheme.strip, in: RoundedRectangle(cornerRadius: 10)).padding(.top, 10)
            HStack(alignment: .bottom, spacing: 0) {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 6) {
                        Circle().fill(route.arrival == nil ? Color(rgb: 0x6B7570) : ShaoxingTheme.cinnabar)
                            .frame(width: 8, height: 8)
                            .overlay(Circle().stroke(route.arrival == nil ? .clear : ShaoxingTheme.cinnabar.opacity(0.15), lineWidth: 3))
                        Text(status).font(.system(size: 15)).foregroundStyle(ShaoxingTheme.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }.frame(minHeight: 20, alignment: .leading)
                    metric(route.arrival ?? route.referenceMinutes.first, historical: route.arrival == nil && !route.referenceMinutes.isEmpty, big: true)
                }.frame(width: 118, alignment: .leading)
                VStack(alignment: .leading, spacing: 0) {
                    Text(route.next == nil && route.referenceMinutes.count > 1 ? "参考下趟" : "下一趟")
                        .font(.system(size: 15)).foregroundStyle(ShaoxingTheme.secondary).frame(height: 20, alignment: .leading)
                    metric(route.next ?? route.referenceMinutes.dropFirst().first, historical: route.next == nil && !route.referenceMinutes.isEmpty, big: false)
                }.frame(maxWidth: .infinity, alignment: .leading)
                HStack(spacing: 14) {
                    Rectangle().fill(ShaoxingTheme.cardBorder).frame(width: 1)
                    VStack(alignment: .leading, spacing: 4) {
                        schedule("头班", route.first); schedule("末班", route.last)
                    }
                }.fixedSize()
            }.padding(.top, 12)
        }.padding(EdgeInsets(top: 16, leading: 16, bottom: 14, trailing: 16))
            .frame(maxWidth: .infinity, minHeight: minimumHeight, alignment: .leading)
            .background(ShaoxingTheme.card, in: RoundedRectangle(cornerRadius: 20))
            .overlay(RoundedRectangle(cornerRadius: 20).stroke(ShaoxingTheme.cardBorder, lineWidth: 1))
            .shadow(color: Color(rgb: 0x3C3214).opacity(0.06), radius: 9, y: 6)
            .contentShape(RoundedRectangle(cornerRadius: 20))
            .accessibilityElement(children: .combine)
    }
    @ViewBuilder private func metric(_ minutes: Int?, historical: Bool, big: Bool) -> some View {
        if let minutes {
            HStack(alignment: .lastTextBaseline, spacing: 4) {
                Text(String(minutes)).font(.system(size: big ? 46 : 30, weight: .bold, design: .serif))
                    .foregroundStyle(big && !historical ? ShaoxingTheme.cinnabar : ShaoxingTheme.ink)
                Text("分钟").font(.system(size: 12)).foregroundStyle(ShaoxingTheme.secondary)
            }.frame(height: 48, alignment: .bottomLeading)
        } else {
            Capsule().fill(Color(rgb: 0xB9BDB5)).frame(width: 30, height: 3)
                .frame(height: 48, alignment: .bottom).padding(.bottom, 12)
        }
    }
    private func schedule(_ label: String, _ time: String) -> some View {
        HStack(spacing: 10) {
            Text(label).foregroundStyle(ShaoxingTheme.green)
            Text(time).foregroundStyle(ShaoxingTheme.ink).monospacedDigit()
        }.font(.system(size: 14, weight: .medium))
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
    var distanceText = "等等噶"

    var body: some View {
        VStack(spacing: 0) {
            ShaoxingHomeHeader(stationTitle: stationTitle, routeCount: routeCount,
                               onSelectStation: onSelectStation, officialSource: officialSource, distanceText: distanceText)
            GeometryReader { proxy in
                let gap: CGFloat = 14
                // Two full direction cards fill the available list viewport.
                // Long destinations and accessibility sizes can expand naturally.
                let cardHeight = max(ShaoxingTheme.Space.cardMinimumHeight,
                                     (proxy.size.height - gap - 8 - bottomInset) / 2)
                ScrollView {
                    LazyVStack(spacing: gap) {
                        if routes.isEmpty {
                            VStack(spacing: 12) {
                                Image(systemName: "bus").font(.system(size: 28))
                                Text(emptyStatus).multilineTextAlignment(.center)
                                Button("重新定位", action: onRetry)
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
        HStack(spacing: 4) {
            ForEach(labels.indices, id: \.self) { index in
                Button { selection = index } label: {
                    VStack(spacing: 2) {
                        Image(systemName: selection == 0 && index == 0 ? "house.fill" : symbols[index])
                            .font(.system(size: ShaoxingTheme.TypeSize.tabIcon, weight: .medium))
                        Text(labels[index])
                            .font(.system(size: 12, weight: .medium))
                    }
                    .foregroundStyle(selection == index ? ShaoxingTheme.green : ShaoxingTheme.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background {
                        if selection == index { RoundedRectangle(cornerRadius: 28).fill(ShaoxingTheme.paleGreen) }
                    }
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(selection == index ? .isSelected : [])
            }
        }
        .padding(ShaoxingTheme.Space.tabInnerInset)
        .frame(height: ShaoxingTheme.Space.tabHeight)
        .background(Color.white, in: Capsule())
        .shadow(color: Color(rgb: 0x283228).opacity(0.12), radius: 12, y: 8)
    }
}
