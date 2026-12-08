import SwiftUI
import CoreLocation

struct RemoteEstimateCoverage: Codable {
    struct Bounds: Codable {
        let south: Double
        let north: Double
        let west: Double
        let east: Double
        var valid: Bool {
            [south,north,west,east].allSatisfy { $0.isFinite } &&
            29 <= south && south <= north && north <= 31 &&
            119 <= west && west <= east && east <= 122
        }
        func outside(_ fix: CLLocation) -> Bool {
            guard valid, fix.horizontalAccuracy >= 0, fix.horizontalAccuracy <= 1500 else { return false }
            let p = fix.coordinate
            if (south...north).contains(p.latitude) && (west...east).contains(p.longitude) { return false }
            // Conservative enclosing rectangle, not city centre distance.
            if p.longitude < west || p.longitude > east {
                let nearest = CLLocation(latitude: min(max(p.latitude,south),north),
                                         longitude: p.longitude < west ? west : east)
                return fix.distance(from: nearest) - fix.horizontalAccuracy > 30_000
            }
            return fix.distance(from: CLLocation(latitude: min(max(p.latitude,south),north), longitude:p.longitude)) - fix.horizontalAccuracy > 30_000
        }
    }
    let schema: Int
    let service_date: String
    let bounds: Bounds
    // Last deployed official catalogue bounds; refreshed from the service when available.
    static let fallback = Bounds(south:29.707731,north:30.331244,west:120.288903,east:121.08942)
}

struct RemoteEstimateSnapshot: Codable {
    struct Stop: Codable, Identifiable {
        let position: Int
        let station_id: String
        let name: String
        var id: Int { position }
    }
    struct Item: Codable, Identifiable {
        let id: String
        let line_id: String
        let name: String
        let origin: String
        let destination: String
        let stops: [Stop]
        let source_date: String?
        let day_type_match: Bool?
        let trips: [[Int]]
        func times(position: Int) -> [Int] {
            guard position > 0 else { return [] }
            return Array(Set(trips.compactMap { $0.indices.contains(position-1) ? $0[position-1] : nil })).sorted()
        }
    }
    let schema: Int
    let service_date: String
    let timezone: String
    let source: String
    let is_realtime: Bool
    let bounds: RemoteEstimateCoverage.Bounds
    let items: [Item]

    var valid: Bool {
        guard schema == 1, timezone == "Asia/Shanghai", source == "matched_historical_observations",
              !is_realtime, bounds.valid, !items.isEmpty, items.count <= 5000,
              Set(items.map(\.id)).count == items.count,
              let target = RemoteEstimateClock.parse(service_date) else { return false }
        return items.allSatisfy { item in
            guard !item.id.isEmpty, !item.line_id.isEmpty, !item.name.isEmpty,
                  item.stops.map(\.position) == item.stops.indices.map({ $0 + 1 }) else { return false }
            if item.trips.isEmpty { return item.source_date == nil }
            guard item.stops.count >= 2, item.trips.count <= 5000,
                  let day = item.source_date.flatMap(RemoteEstimateClock.parse),
                  let age = RemoteEstimateClock.calendar.dateComponents([.day], from: day, to: target).day,
                  (1...7).contains(age) else { return false }
            return item.trips.allSatisfy { t in
                t.count == item.stops.count && t.allSatisfy { (0..<86400).contains($0) } &&
                zip(t,t.dropFirst()).allSatisfy { $0.0 < $0.1 } && (t.last ?? 0)-(t.first ?? 0) <= 14400
            }
        }
    }
}

enum RemoteEstimateClock {
    static var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier:"Asia/Shanghai")!
        return c
    }
    static func formatter() -> DateFormatter {
        let f = DateFormatter()
        f.calendar = calendar; f.timeZone = calendar.timeZone
        f.locale = Locale(identifier:"en_US_POSIX"); f.dateFormat = "yyyy-MM-dd"; f.isLenient = false
        return f
    }
    static func day(_ date: Date = Date()) -> String { formatter().string(from:date) }
    static func parse(_ s: String) -> Date? {
        let f=formatter()
        guard let d=f.date(from:s),f.string(from:d)==s else { return nil }
        return d
    }
    static func seconds(_ date: Date) -> Int {
        let c=calendar.dateComponents([.hour,.minute,.second],from:date)
        return (c.hour ?? 0)*3600+(c.minute ?? 0)*60+(c.second ?? 0)
    }
    static func clock(_ seconds: Int) -> String { String(format:"%02d:%02d",seconds/3600,(seconds%3600)/60) }
    static func minutes(_ times: [Int], now: Date) -> [Int] {
        let s=seconds(now)
        return times.filter { $0 >= s }.prefix(2).map { Int(ceil(Double($0-s)/60)) }
    }
}

@MainActor
final class RemoteEstimateStore: ObservableObject {
    @Published private(set) var coverage: RemoteEstimateCoverage?
    @Published private(set) var snapshot: RemoteEstimateSnapshot?
    @Published private(set) var status = "正在读取历史估算"
    private var coverageAttempt: String?
    private var coverageRetryAt = Date.distantPast
    private var snapshotAttempt: String?
    private var snapshotRetryAt = Date.distantPast
    private var busy = false
    private var cache: URL? { FileManager.default.urls(for:.cachesDirectory,in:.userDomainMask).first }
    init() {
        if let url=cache?.appendingPathComponent("busx-estimate-coverage-v1.json"),
           let data=try? Data(contentsOf:url),
           let value=try? JSONDecoder().decode(RemoteEstimateCoverage.self,from:data),
           value.schema==1,value.bounds.valid { coverage=value }
    }
    func outside(_ fix: CLLocation?) -> Bool {
        guard let fix else { return false }
        return (coverage?.bounds ?? RemoteEstimateCoverage.fallback).outside(fix)
    }
    func refreshCoverage(api: TransitAPI) async {
        let day=RemoteEstimateClock.day()
        guard coverageAttempt != day, Date() >= coverageRetryAt else { return }
        coverageRetryAt=Date().addingTimeInterval(300)
        guard let value=try? await api.remoteEstimateCoverage(), !Task.isCancelled,
              value.schema==1,value.bounds.valid else { return }
        coverageAttempt=day
        coverage=value
        if let url=cache?.appendingPathComponent("busx-estimate-coverage-v1.json"),
           let data=try? JSONEncoder().encode(value) { try? data.write(to:url,options:.atomic) }
    }
    func refresh(api: TransitAPI, force: Bool = false) async {
        let day=RemoteEstimateClock.day()
        if snapshot==nil, let url=cache?.appendingPathComponent("busx-estimates-v1.json"),
           let data=try? Data(contentsOf:url),data.count<=12_000_000,
           let value=try? JSONDecoder().decode(RemoteEstimateSnapshot.self,from:data),value.valid {
            snapshot=value
        }
        guard !busy else { return }
        if !force,snapshot?.service_date==day { status="历史估算 · 今日已缓存";return }
        guard force || snapshotAttempt != day || Date() >= snapshotRetryAt else { return }
        snapshotAttempt=day;snapshotRetryAt=Date().addingTimeInterval(300);busy=true
        defer { busy=false }
        do {
            let value=try await api.remoteEstimates()
            try Task.checkCancellation()
            guard value.valid,value.service_date==RemoteEstimateClock.day() else { throw TransitAPI.Failure.invalidResponse }
            snapshot=value; status="历史估算 · 今日已缓存"
            if let url=cache?.appendingPathComponent("busx-estimates-v1.json"),
               let data=try? JSONEncoder().encode(value) { try? data.write(to:url,options:.atomic) }
        } catch {
            if Task.isCancelled { snapshotAttempt=nil;return }
            status="今日估算不可用，下拉重试"
        }
    }
}

// Same persisted identity and shape as the existing boarding-stop favourites.
private struct EstimateRide: Codable {
    let lineID: String
    let label: String
    let stationID: String
    let order: Int
    let stationName: String
    let destination: String
}

struct RemoteEstimateHome: View {
    @ObservedObject var store: RemoteEstimateStore
    @ObservedObject var live: LiveSampleStore
    let onRelocate: () -> Void
    @Environment(\.scenePhase) private var phase
    @AppStorage("busxSavedRidesV2") private var ridesRaw="[]"
    @State private var tab=0
    @State private var path:[String]=[]
    @State private var search=""
    private var rides:[EstimateRide] { (try? JSONDecoder().decode([EstimateRide].self,from:Data(ridesRaw.utf8))) ?? [] }
    private var visible:[RemoteEstimateSnapshot.Item] {
        let rows=store.snapshot?.items ?? []
        return rows.filter { item in
            if tab==2 { return rides.contains { $0.lineID==item.id } }
            if tab==1 && !search.isEmpty {
                return item.name.localizedCaseInsensitiveContains(search) || item.stops.contains { $0.name.localizedCaseInsensitiveContains(search) }
            }
            return true
        }.sorted {
            let c=$0.name.localizedStandardCompare($1.name)
            return c == .orderedSame ? $0.id < $1.id : c == .orderedAscending
        }
    }
    var body: some View {
        VStack(spacing:0) {
            NavigationStack(path:$path) {
                TimelineView(.periodic(from:.now,by:60)) { tick in
                    VStack(alignment:.leading,spacing:8) {
                        HStack {
                            Text("全市线路 · 历史估算").font(.system(size:14,weight:.medium)).foregroundStyle(ShaoxingTheme.green)
                            Spacer()
                            Button("重新定位", action:onRelocate).font(.system(size:14,weight:.medium)).foregroundStyle(ShaoxingTheme.green)
                        }
                        Text(tab==0 ? "绍兴公交" : tab==1 ? "线路与站点" : "关注线路")
                            .font(.system(size:36,weight:.bold,design:.serif)).foregroundStyle(ShaoxingTheme.ink)
                        Capsule().fill(ShaoxingTheme.cinnabar).frame(width:36,height:4)
                        Text(store.status).font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
                        if tab==1 {
                            TextField("搜索线路、站点",text:$search).padding(12).background(.white,in:Capsule())
                        }
                        ScrollView {
                            LazyVStack(spacing:14) {
                                if visible.isEmpty { Text(tab==2 ? "暂无可匹配的关注线路" : store.status).padding(28) }
                                ForEach(visible) { item in
                                    let today=store.snapshot?.service_date==RemoteEstimateClock.day(tick.date)
                                    let times=today ? item.times(position:1) : []
                                    let minutes=RemoteEstimateClock.minutes(times,now:tick.date)
                                    NavigationLink(value:item.id) {
                                        RouteCardView(route:.init(id:item.id,routeName:item.name,destination:item.destination,
                                            arrival:nil,next:nil,first:times.first.map(RemoteEstimateClock.clock) ?? "—",
                                            last:times.last.map(RemoteEstimateClock.clock) ?? "—",fare:"—",
                                            arrivalStatus:minutes.isEmpty ? (times.isEmpty ? "暂无估算" : "今日无剩余估算") : "估算发车",
                                            referenceMinutes:minutes,estimateOrigin:true))
                                    }.buttonStyle(.plain)
                                }
                            }
                        }.refreshable { if let api=try? live.api() { await store.refresh(api:api,force:true) } }
                    }.padding(.horizontal,20).padding(.top,8)
                }
                .toolbar(.hidden,for:.navigationBar)
                .navigationDestination(for:String.self) { id in
                    if let item=store.snapshot?.items.first(where:{$0.id==id}) {
                        RemoteEstimateDetail(item:item, serviceDate:store.snapshot?.service_date ?? "")
                    } else { Text("线路资料暂不可用") }
                }
            }
            if path.isEmpty {
                ShaoxingTabBar(selection:$tab).padding(.horizontal,ShaoxingTheme.Space.tabInset)
                    .padding(.top,ShaoxingTheme.Space.tabTopGap).padding(.bottom,3)
            }
        }
        .background { ShaoxingPaperBackground() }
        .preferredColorScheme(.light)
        .task(id:phase) {
            guard phase == .active,let api=try? live.api() else {return}
            while !Task.isCancelled {
                await store.refresh(api:api)
                do { try await Task.sleep(nanoseconds:60_000_000_000) } catch {return}
            }
        }
    }
}

private struct RemoteEstimateDetail: View {
    let item: RemoteEstimateSnapshot.Item
    let serviceDate: String
    @AppStorage("busxSavedRidesV2") private var ridesRaw="[]"
    @State private var position=1
    private var selected: RemoteEstimateSnapshot.Stop? { item.stops.first { $0.position==position } }
    private var rides:[EstimateRide] { (try? JSONDecoder().decode([EstimateRide].self,from:Data(ridesRaw.utf8))) ?? [] }
    private var following:Bool { rides.contains { $0.lineID==item.id && $0.order==position && $0.stationID==selected?.station_id } }
    private func toggle() {
        guard let stop=selected else {return}
        var values=rides.filter { !($0.lineID==item.id && $0.order==position && $0.stationID==stop.station_id) }
        if !following { values.append(.init(lineID:item.id,label:item.name,stationID:stop.station_id,order:position,stationName:stop.name,destination:item.destination)) }
        if let data=try? JSONEncoder().encode(values) { ridesRaw=String(decoding:data,as:UTF8.self) }
    }
    var body: some View {
        TimelineView(.periodic(from:.now,by:60)) { tick in
            let today=serviceDate==RemoteEstimateClock.day(tick.date)
            let times=today ? item.times(position:position) : []
            let minutes=RemoteEstimateClock.minutes(times,now:tick.date)
            List {
                Section("历史估算 · 非实时") {
                    Text(item.origin+" → "+item.destination)
                    if today,let source=item.source_date {
                        Text("参考日期："+source+(item.day_type_match==false ? "（不同日型）" : ""))
                        Text("历史观测可能不完整，不是官方时刻表")
                    }
                    Text(selected?.name ?? "始发站")
                    Text(minutes.isEmpty ? (times.isEmpty ? "暂无估算" : "今日无剩余估算") : "预计 "+minutes.map { "\($0) 分钟" }.joined(separator:"、"))
                    if selected != nil { Button(following ? "取消关注" : "关注本站",action:toggle) }
                }
                Section("途经站台") {
                    if item.stops.isEmpty { Text("完整站序待确认") }
                    ForEach(item.stops) { stop in
                        Button { position=stop.position } label: {
                            HStack {
                                Text(stop.name); Spacer()
                                if position==stop.position { Image(systemName:"checkmark") }
                                if today,let m=RemoteEstimateClock.minutes(item.times(position:stop.position),now:tick.date).first { Text("\(m) 分钟").foregroundStyle(ShaoxingTheme.secondary) }
                            }
                        }
                    }
                }
                if !times.isEmpty {
                    Section("当日历史时间参考（北京时间）") {
                        ForEach(times,id:\.self) { Text(RemoteEstimateClock.clock($0)) }
                    }
                }
                if today,!item.trips.isEmpty {
                    let second=RemoteEstimateClock.seconds(tick.date)
                    let active=item.trips.filter { ($0.first ?? 86400)<=second && ($0.last ?? 0)>second }
                    Section("估算运行班次（不是实际车辆）") {
                        Text("\(active.count) 趟")
                        ForEach(Array(active.enumerated()),id:\.offset) { _,trip in
                            if let i=trip.lastIndex(where:{$0<=second}),item.stops.indices.contains(i+1) {
                                Text(item.stops[i].name+" → "+item.stops[i+1].name)
                            }
                        }
                    }
                }
            }.scrollContentBackground(.hidden)
        }
        .background { ShaoxingPaperBackground() }
        .navigationTitle(item.name).navigationBarTitleDisplayMode(.inline)
    }
}

// Keep platform-independent API smoke builds free of SwiftUI model dependencies.
extension TransitAPI {
    func remoteEstimateCoverage() async throws -> RemoteEstimateCoverage {
        guard fusionMode else { throw Failure.invalidEndpoint }
        return try await get("v1/app/estimate-coverage", [:])
    }
    func remoteEstimates() async throws -> RemoteEstimateSnapshot {
        guard fusionMode else { throw Failure.invalidEndpoint }
        return try await get("v1/app/estimates/daily", [:], maxBytes: 12_000_000)
    }
}
