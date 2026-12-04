import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

// Experimental official open-data client. No credentials embedded or persisted.
// Raw vehicle observations are not ETA predictions or verified route membership.
struct OfficialTransitAPI {
    static let signURL = URL(string: "https://data.zjzwfw.gov.cn/jimp/sign/createsign.do")!
    static let gatewayURL = URL(string: "https://data.zjzwfw.gov.cn/interface/gateway.do")!
    static let pageID = "biz06003059iot07c1005attfy"
    static let countID = "biz06003059iot07c1005att"
    let secret: String

    enum Failure: LocalizedError {
        case http(Int), signature, response, rejected, missingCount, oversized
        var errorDescription: String? {
            switch self {
            case .http(let code): return "官方接口 HTTP \(code)"
            case .signature: return "未能识别验签返回值，请检查密钥及授权。"
            case .response: return "返回结构与已知接口样本不一致。"
            case .rejected: return "官方网关未返回成功状态，请检查接口授权。"
            case .missingCount: return "返回结果没有可识别的数据总数。"
            case .oversized: return "返回数据超过测试安全上限。"
            }
        }
    }

    struct Vehicle {
        let rowID: String
        let lineID: String
        let vehicleID: String
        let direction: String
        let longitude: String
        let latitude: String
        let speed: String
        let collected: String
        let stored: String
        let nextID: String
        let nextDistance: String
        let nextName: String
        let nextOrder: String
        let arrivalRaw: String
        let arrivalMessage: String

        init(_ object: [String: Any]) {
            func v(_ key: String) -> String { OfficialTransitAPI.string(object[key]) ?? "—" }
            rowID = v("rokey")
            lineID = v("lineid")
            vehicleID = v("vehicleid")
            direction = v("lineud")
            longitude = v("longitude")
            latitude = v("latitude")
            speed = v("vec")
            collected = v("collect_date")
            stored = v("storage_date")
            nextID = v("nextid")
            nextDistance = v("nextdistance")
            nextName = v("nextname")
            nextOrder = v("nextnum")
            arrivalRaw = v("arrivedate")
            arrivalMessage = v("realarrivemessage")
        }

        func arrivalMinutes(at now: Date = Date()) -> Int? {
            guard let collectedDate, (0...120).contains(now.timeIntervalSince(collectedDate)) else { return nil }
            let date: Date?
            if let n = Double(arrivalRaw), n > 0, n.isFinite {
                let divisor = n > 1e14 ? 1e6 : n > 1e11 ? 1e3 : 1.0
                date = Date(timeIntervalSince1970: n / divisor)
            } else {
                date = OfficialTransitAPI.chinaDate(arrivalRaw)
            }
            guard let date else { return nil }
            let delta = date.timeIntervalSince(now)
            guard (0...7200).contains(delta) else { return nil }
            return Int(ceil(delta / 60))
        }

        var collectedDate: Date? {
            OfficialTransitAPI.chinaDate(collected)
        }
    }

    struct Page {
        let rows: [Vehicle]
        let page: Int
        let total: Int?
        let signMS: Int
        let dataMS: Int
        let receivedAt: Date
        var latest: Date? { rows.compactMap { $0.collectedDate }.max() }
        var oldest: Date? { rows.compactMap { $0.collectedDate }.min() }
    }

    static func chinaDate(_ raw: String) -> Date? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "Asia/Shanghai")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return f.date(from: raw)
    }

    static func string(_ value: Any?) -> String? {
        if let text = value as? String { return text }
        if let number = value as? NSNumber { return number.stringValue }
        return nil
    }

    // Gateway sample has several JSON-encoded string layers.
    static func unwrap(_ value: Any) -> Any {
        var current = value
        for _ in 0..<6 {
            guard let s = current as? String else { break }
            let trimmed = s.trimmingCharacters(in: .whitespacesAndNewlines)
            guard let first = trimmed.first, "{[\"".contains(first),
                  let bytes = trimmed.data(using: .utf8),
                  let decoded = try? JSONSerialization.jsonObject(with: bytes, options: [.fragmentsAllowed]) else { break }
            current = decoded
        }
        return current
    }

    static func signature(_ value: Any, depth: Int = 0) -> String? {
        guard depth < 6 else { return nil }
        let decoded = unwrap(value)
        if let text = decoded as? String {
            let s = text.trimmingCharacters(in: .whitespacesAndNewlines)
            // Match the independently successful browser test's signature handling.
            guard !s.isEmpty, s.count < 4096,
                  s.rangeOfCharacter(from: CharacterSet(charactersIn: "<>\r\n")) == nil else { return nil }
            return s
        }
        guard let dict = decoded as? [String: Any] else { return nil }
        if let code = string(dict["code"]), !["1", "200"].contains(code) { return nil }
        if let status = string(dict["status"]), status == "0" { return nil }
        if let sign = dict["sign"], let s = signature(sign, depth: depth + 1) { return s }
        if let data = dict["data"] { return signature(data, depth: depth + 1) }
        return nil
    }

    static func payload(_ value: Any) throws -> Any {
        guard let outer = unwrap(value) as? [String: Any],
              let outerCode = string(outer["code"]), outerCode == "200",
              let innerValue = outer["data"],
              let inner = unwrap(innerValue) as? [String: Any] else { throw Failure.response }
        guard string(inner["code"]) == "1" || string(inner["status"]) == "1" else { throw Failure.rejected }
        guard let data = inner["data"] else { throw Failure.response }
        return unwrap(data)
    }

    static func total(_ value: Any, depth: Int = 0) -> Int? {
        guard depth < 5 else { return nil }
        let decoded = unwrap(value)
        if let dict = decoded as? [String: Any] {
            for key in ["total", "totalCount", "totalNum", "count", "recordsTotal"] {
                if let raw = string(dict[key]), let count = Int(raw), count >= 0 { return count }
            }
            if let nested = dict["data"] { return total(nested, depth: depth + 1) }
        } else if let raw = string(decoded), let count = Int(raw), count >= 0 {
            return count
        }
        return nil
    }

    static func parseRows(_ value: Any, depth: Int = 0) throws -> [Vehicle] {
        guard depth < 5 else { throw Failure.response }
        let decoded = unwrap(value)
        if let array = decoded as? [[String: Any]] {
            guard array.allSatisfy({ $0["vehicleid"] != nil && $0["collect_date"] != nil }) else { throw Failure.response }
            return array.map(Vehicle.init)
        }
        if let dict = decoded as? [String: Any], let data = dict["data"] {
            return try parseRows(data, depth: depth + 1)
        }
        throw Failure.response
    }

    private func post(_ url: URL, params: [String: String], session: URLSession) async throws -> (Any, Int) {
        let allowed = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        func encode(_ text: String) -> String { text.addingPercentEncoding(withAllowedCharacters: allowed) ?? "" }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 90
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("application/x-www-form-urlencoded; charset=utf-8", forHTTPHeaderField: "Content-Type")
        request.setValue("*/*", forHTTPHeaderField: "Accept")
        request.httpBody = params.keys.sorted().map { encode($0) + "=" + encode(params[$0] ?? "") }.joined(separator: "&").data(using: .utf8)
        let started = ProcessInfo.processInfo.systemUptime
        let (data, response) = try await session.data(for: request)
        let ms = Int((ProcessInfo.processInfo.systemUptime - started) * 1000)
        guard let http = response as? HTTPURLResponse else { throw Failure.response }
        guard (200..<300).contains(http.statusCode) else { throw Failure.http(http.statusCode) }
        guard data.count < 4_000_000 else { throw Failure.oversized }
        if let decoded = try? JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed]) {
            return (decoded, ms)
        }
        guard let text = String(data: data, encoding: .utf8) else { throw Failure.response }
        return (text, ms)
    }

    private func call(id: String, business: [String: String]) async throws -> (Any, Int, Int) {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpShouldSetCookies = false
        configuration.httpCookieStorage = nil
        configuration.urlCredentialStorage = nil
        let session = URLSession(configuration: configuration)
        defer { session.finishTasksAndInvalidate() }
        var biz = business
        biz["appsecret"] = secret
        let bytes = try JSONSerialization.data(withJSONObject: biz, options: [.sortedKeys])
        guard let content = String(data: bytes, encoding: .utf8) else { throw Failure.response }
        var params = [
            "app_id": "sxkfyy",
            "interface_id": id,
            "version": "1.0.1",
            "charset": "utf-8",
            "timestamp": String(Int64(Date().timeIntervalSince1970 * 1000)),
            "origin": "0",
            "biz_content": content
        ]
        let (rawSign, signMS) = try await post(Self.signURL, params: params, session: session)
        guard let sign = Self.signature(rawSign) else { throw Failure.signature }
        try Task.checkCancellation()
        params["sign"] = sign
        let (rawData, dataMS) = try await post(Self.gatewayURL, params: params, session: session)
        try Task.checkCancellation()
        return (try Self.payload(rawData), signMS, dataMS)
    }

    static func records(_ value: Any, depth: Int = 0) throws -> [[String: String]] {
        guard depth < 6 else { throw Failure.response }
        let decoded = unwrap(value)
        if let array = decoded as? [[String: Any]] {
            return array.map { $0.compactMapValues { string($0) } }
        }
        if let dict = decoded as? [String: Any], let data = dict["data"] {
            return try records(data, depth: depth + 1)
        }
        throw Failure.response
    }

    func records(id: String, page: Int, size: Int) async throws -> [[String: String]] {
        let (data, _, _) = try await call(id: id + "fy", business: ["pageNum": String(page), "pageSize": String(size)])
        return try Self.records(data)
    }

    func count(id: String) async throws -> Int {
        let (data, _, _) = try await call(id: id, business: [:])
        guard let count = Self.total(data) else { throw Failure.missingCount }
        return count
    }

    func page(_ number: Int, size: Int) async throws -> Page {
        let (data, signMS, dataMS) = try await call(id: Self.pageID, business: ["pageNum": String(number), "pageSize": String(size)])
        return Page(rows: try Self.parseRows(data), page: number, total: Self.total(data), signMS: signMS, dataMS: dataMS, receivedAt: Date())
    }

    func count() async throws -> (Int, Int) {
        let (data, signMS, dataMS) = try await call(id: Self.countID, business: [:])
        guard let count = Self.total(data) else { throw Failure.missingCount }
        return (count, signMS + dataMS)
    }
}
