import SwiftUI

// Official-only trial: no legacy network calls, no inferred route IDs, no fabricated ETA.
struct OfficialTransitTrialView: View {
    let onReturn: () -> Void
    @State private var secret = ""
    @State private var line = ""
    @State private var startPage = "1"
    @State private var size = 50
    @State private var pages: [OfficialTransitAPI.Page] = []
    @State private var total: Int?
    @State private var status = "请输入密钥后查询"
    @State private var running = false
    @State private var serial = 0
    @State private var action = 0

    private var validPage: Int? {
        Int(startPage).flatMap { (1...1_000_000_000).contains($0) ? $0 : nil }
    }
    private var ready: Bool {
        !running && !secret.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && validPage != nil
    }
    private var candidates: [OfficialTransitAPI.Vehicle] {
        let key = line.trimmingCharacters(in: .whitespacesAndNewlines)
        let rows = pages.flatMap { $0.rows }.filter { key.isEmpty || $0.lineID == key }
        var unique: [String: OfficialTransitAPI.Vehicle] = [:]
        for row in rows {
            let vehicleKey = row.lineID + ":" + row.vehicleID
            if let old = unique[vehicleKey], old.collected >= row.collected { continue }
            unique[vehicleKey] = row
        }
        return unique.values.sorted { $0.collected > $1.collected }
    }

    var body: some View {
        NavigationStack {
            Form {
                configuration
                commands
                summary
                observations
            }
            .scrollContentBackground(.hidden)
            .background(ShaoxingPaperBackground())
            .tint(ShaoxingTheme.green)
            .navigationTitle("官方公交 · 试验版")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("原接口") { secret = ""; onReturn() }
                }
            }
            .task(id: serial) {
                if serial > 0 { await query() }
            }
            .onDisappear { secret = "" }
        }
        .preferredColorScheme(.light)
    }

    private var configuration: some View {
        Section("绍兴市公共数据开放平台") {
            Text("当前仅使用官方车辆定位接口。原接口已保留，点击右上角可切回。重新打开 App 默认进入官方试验版。")
                .font(.footnote)
            SecureField("AppSecret", text: $secret)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            TextField("官方线路 ID（留空显示全部）", text: $line)
                .textInputAutocapitalization(.never)
            Text("默认显示全部官方线路，不猜测线路编号。输入已确认的官方线路 ID 可筛选。密钥仅用于当前会话。")
                .font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
        }
    }

    private var commands: some View {
        Section("数据查询") {
            Picker("每页条数", selection: $size) {
                Text("10").tag(10)
                Text("20").tag(20)
                Text("50").tag(50)
            }
            TextField("起始页码", text: $startPage).keyboardType(.numberPad)
            Button("查询当前页") { begin(0) }.disabled(!ready)
            Button("查询连续5页") { begin(1) }.disabled(!ready)
            Button("查询总数") { begin(2) }.disabled(!ready)
            if let total = total {
                Text("总记录数：\(total)")
                if total > 0 {
                    Button("抽查最后一页") {
                        startPage = String((total - 1) / size + 1)
                        begin(0)
                    }.disabled(!ready)
                }
            }
            if running { ProgressView() }
            Text(status).font(.subheadline)
        }
        .disabled(running)
    }

    private var summary: some View {
        Section("实际返回结果") {
            Text("已成功查询 \(pages.count) 页，\(pages.reduce(0) { $0 + $1.rows.count }) 条记录")
            if let latest = pages.compactMap({ $0.latest }).max() {
                Text("抽查范围内最新采集：\(format(latest))")
            }
            if let page = pages.last {
                Text("末次请求：验签 \(page.signMS) ms · 数据 \(page.dataMS) ms")
                Text("请求完成：\(format(page.receivedAt))")
            }
            Text("分页顺序及全量最新时间尚未核实。没有直接的实时到站预测字段。")
                .font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
        }
    }

    private var observations: some View {
        Section("官方车辆记录") {
            Text("显示 \(candidates.count) 条（按线路和车辆ID保留最新记录）")
            if candidates.isEmpty {
                Text("抽查范围没有匹配记录，不代表该线路停运或不存在。")
                    .foregroundStyle(ShaoxingTheme.secondary)
            }
            ForEach(Array(candidates.enumerated()), id: \.offset) { _, row in
                VStack(alignment: .leading, spacing: 6) {
                    Text("线路ID \(row.lineID) · 车辆 \(row.vehicleID)").font(.headline)
                    Text("采集：\(row.collected)")
                    Text(age(row))
                        .foregroundStyle(ShaoxingTheme.cinnabar)
                    Text("GPS：\(row.longitude), \(row.latitude)")
                    Text("方向码 \(row.direction) · 速度原值 \(row.speed)")
                    Text("下一站ID \(row.nextID) · 距离原值 \(row.nextDistance)")
                    Text("预计到站：暂无有效预测")
                        .foregroundStyle(ShaoxingTheme.secondary)
                }.font(.subheadline)
            }
        }
    }

    private func begin(_ kind: Int) {
        action = kind
        running = true
        status = "正在请求官方接口"
        serial += 1
    }

    @MainActor private func query() async {
        defer { running = false }
        let client = OfficialTransitAPI(secret: secret.trimmingCharacters(in: .whitespacesAndNewlines))
        guard let first = validPage else { return }
        do {
            if action == 2 {
                let (n, ms) = try await client.count()
                try Task.checkCancellation()
                total = n
                status = "总数查询成功 · \(ms) ms"
                return
            }
            pages = []
            let limit = action == 1 ? 5 : 1
            for offset in 0..<limit {
                try Task.checkCancellation()
                let n = first + offset
                status = "查询第 \(n) 页（\(offset + 1)/\(limit)）"
                let response = try await client.page(n, size: size)
                try Task.checkCancellation()
                pages.append(response)
                if let n = response.total { total = n }
                if response.rows.isEmpty || response.rows.count < size { break }
            }
            status = "抽查完成；不代表已检索全部数据。"
        } catch is CancellationError {
        } catch let failure as OfficialTransitAPI.Failure {
            status = failure.localizedDescription
        } catch {
            status = "查询未完成，请检查网络或接口授权。"
        }
    }

    private func format(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "Asia/Shanghai")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return f.string(from: date)
    }

    private func age(_ row: OfficialTransitAPI.Vehicle) -> String {
        guard let date = row.collectedDate else { return "采集时间无法解析" }
        let seconds = Date().timeIntervalSince(date)
        guard seconds >= 0 else { return "采集时间晚于当前设备时间" }
        return "距当前查询约 \(Int(seconds / 60)) 分 \(Int(seconds) % 60) 秒"
    }
}
