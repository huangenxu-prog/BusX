import SwiftUI

// Explicit diagnostic entry only. Never mix raw observations with production ETA.
struct OfficialTransitTestView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var secret = ""
    @State private var pageText = "1"
    @State private var filter = ""
    @State private var size = 10
    @State private var total: Int?
    @State private var result: OfficialTransitAPI.Page?
    @State private var previousLatest: Date?
    @State private var previousPage: Int?
    @State private var countMS: Int?
    @State private var error: String?
    @State private var running = false
    @State private var serial = 0
    @State private var wantsCount = false
    private var pageNumber: Int? { Int(pageText).flatMap { $0 > 0 ? $0 : nil } }
    private var ready: Bool { !secret.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !running }
    private var lastPage: Int? {
        guard let total, total > 0 else { return nil }
        return (total - 1) / size + 1
    }
    private var filtered: [OfficialTransitAPI.Vehicle] {
        let rows = result?.rows ?? []
        let key = filter.trimmingCharacters(in: .whitespacesAndNewlines)
        return key.isEmpty ? rows : rows.filter { $0.lineID == key }
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("官方接口 · 实验验证") {
                    Text("仅查询绍兴官方原始车辆记录，不计算到站时间，不改变原首页数据源。")
                        .foregroundStyle(ShaoxingTheme.secondary)
                    SecureField("输入 AppSecret", text: $secret)
                        .textContentType(.password)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Text("密钥仅在当前页面内存使用，关闭页面即清除；不保存、不上传至自建服务器。")
                        .font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
                }
                Section("查询控制") {
                    Picker("每页条数", selection: $size) {
                        Text("10").tag(10)
                        Text("20").tag(20)
                        Text("50").tag(50)
                    }
                    TextField("页码", text: $pageText).keyboardType(.numberPad)
                    Button("查询第一页") { pageText = "1"; start(count: false) }.disabled(!ready)
                    Button("查询指定页／刷新") { start(count: false) }.disabled(!ready || pageNumber == nil)
                    Button("查询数据总数") { start(count: true) }.disabled(!ready)
                    if let total {
                        Text("官方返回总记录数：\(total)")
                        if let lastPage {
                            Button("抽查最后一页（\(lastPage)）") { pageText = String(lastPage); start(count: false) }.disabled(!ready)
                        }
                    }
                    if let countMS { Text("总数查询耗时：\(countMS) ms") }
                    if running { ProgressView("正在请求官方接口") }
                    if let error { Text(error).foregroundStyle(ShaoxingTheme.cinnabar) }
                }
                if let result {
                    Section("实际返回") {
                        Text("第 \(result.page) 页 · \(result.rows.count) 条记录")
                        Text("验签 \(result.signMS) ms · 数据 \(result.dataMS) ms")
                        Text("请求完成：\(format(result.receivedAt))")
                        Text("本页最新采集：\(format(result.latest))")
                        Text("本页最早采集：\(format(result.oldest))")
                        if let latest = result.latest {
                            let delay = result.receivedAt.timeIntervalSince(latest)
                            Text(delay >= 0 ? "本页最新记录距请求完成约 \(Int(delay / 60)) 分 \(Int(delay) % 60) 秒" : "采集时间晚于设备时间，需检查时钟")
                                .foregroundStyle(ShaoxingTheme.green)
                        }
                        if previousPage == result.page, let previousLatest {
                            Text("上次同页最新采集：\(format(previousLatest))")
                        }
                        Text("仅为当前页统计；接口排序、全量最新时间及更新周期尚未核实。")
                            .font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
                    }
                    Section("车辆记录（本页筛选）") {
                        TextField("按官方 lineid 筛选", text: $filter).textInputAutocapitalization(.never)
                        Text("官方 lineid 不一定等于公交线路显示名称。")
                            .font(.footnote).foregroundStyle(ShaoxingTheme.secondary)
                        if filtered.isEmpty { Text("本页无符合条件的记录") }
                        ForEach(Array(filtered.enumerated()), id: \.offset) { _, row in
                            VStack(alignment: .leading, spacing: 5) {
                                Text("线路编号 \(row.lineID) · 车辆 \(row.vehicleID)").font(.headline)
                                Text("方向码 \(row.direction) · 速度原值 \(row.speed)")
                                Text("坐标 \(row.longitude), \(row.latitude)")
                                Text("采集 \(row.collected)")
                                Text("入库 \(row.stored)")
                                Text("下一站编号 \(row.nextID) · 距离原值 \(row.nextDistance)")
                                    .font(.footnote)
                            }.font(.subheadline)
                        }
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .background(ShaoxingPaperBackground())
            .tint(ShaoxingTheme.green)
            .navigationTitle("绍兴官方公交测试")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("关闭") { dismiss() } } }
            .task(id: serial) {
                guard serial > 0 else { return }
                await run()
            }
            .onDisappear { secret = "" }
        }
    }

    private func start(count: Bool) {
        wantsCount = count
        running = true
        error = nil
        serial += 1
    }

    @MainActor private func run() async {
        defer { running = false }
        let client = OfficialTransitAPI(secret: secret.trimmingCharacters(in: .whitespacesAndNewlines))
        do {
            if wantsCount {
                let (number, ms) = try await client.count()
                try Task.checkCancellation()
                total = number
                countMS = ms
            } else if let number = pageNumber {
                let response = try await client.page(number, size: size)
                try Task.checkCancellation()
                previousLatest = result?.latest
                previousPage = result?.page
                result = response
                if let reportedTotal = response.total { total = reportedTotal }
            }
        } catch is CancellationError {
        } catch let failure as OfficialTransitAPI.Failure {
            if !Task.isCancelled { error = failure.localizedDescription }
        } catch {
            if !Task.isCancelled { self.error = "请求未完成，请检查网络或接口授权。" }
        }
    }

    private func format(_ date: Date?) -> String {
        guard let date else { return "—" }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "Asia/Shanghai")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return f.string(from: date)
    }
}
