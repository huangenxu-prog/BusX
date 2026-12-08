import Foundation
import CoreLocation

@main
struct LocationSmoke {
    @MainActor static func main() throws {
        let json = """
        [
          {"order":3,"sId":"a","sn":"东侧站","wgsLat":30.0,"wgsLng":120.0},
          {"order":4,"sId":"b","sn":"远端站","wgsLat":30.02,"wgsLng":120.0}
        ]
        """
        let opposite = """
        [
          {"order":17,"sId":"c","sn":"西侧站","wgsLat":30.00015,"wgsLng":120.0001},
          {"order":18,"sId":"d","sn":"另一站","wgsLat":30.03,"wgsLng":120.0}
        ]
        """
        let decoder = JSONDecoder()
        let forward = try decoder.decode([TransitAPI.Station].self, from: Data(json.utf8))
        let reverse = try decoder.decode([TransitAPI.Station].self, from: Data(opposite.utf8))
        let point = CLLocation(coordinate: CLLocationCoordinate2D(latitude: 30, longitude: 120), altitude: 0,
                               horizontalAccuracy: 25, verticalAccuracy: -1, timestamp: Date())
        precondition(LiveSampleStore.nearest(forward, from: point)?.sId == "a")
        precondition(LiveSampleStore.nearest(reverse, from: point)?.sId == "c")
        precondition(LiveSampleStore.nearest(reverse, from: point)?.order == 17)
        precondition(LiveSampleStore.nearest(reverse, from: point)?.sn == "西侧站")
        let far = CLLocation(coordinate: CLLocationCoordinate2D(latitude: 31, longitude: 121), altitude: 0,
                             horizontalAccuracy: 30, verticalAccuracy: -1, timestamp: Date())
        precondition(LiveSampleStore.nearest(forward, from: far) == nil)
        precondition(StationBoardStore.estimateFallback(fix: point, emptyFix: point, locationStatus: "定位成功"))
        precondition(!StationBoardStore.estimateFallback(fix: far, emptyFix: point, locationStatus: "定位成功"))
        precondition(!StationBoardStore.estimateFallback(fix: point, emptyFix: nil, locationStatus: "定位成功"))
        precondition(StationBoardStore.estimateFallback(fix: nil, emptyFix: nil, locationStatus: "定位失败啦！"))
        precondition(!StationBoardStore.estimateFallback(fix: nil, emptyFix: nil, locationStatus: "正在定位"))
        print("PASS: no-station estimate fallback, relocation recovery, denied/failed location and pending fix")
        let inaccurate = CLLocation(coordinate: point.coordinate, altitude: 0, horizontalAccuracy: 2000,
                                    verticalAccuracy: -1, timestamp: Date())
        precondition(LiveSampleStore.nearest(forward, from: inaccurate) == nil)
        let search = """
        {"lines":[{"lineId":"r1","name":"60","isSubway":false,"directions":[{"direction":0,"lineId":"r1","startSn":"甲","endSn":"乙"}]}],
         "stations":[{"sId":"c","sn":"西侧站","lat":30.00015,"lng":120.0001,"physicalStId":"p","namesakeStId":"n","isSubway":false}]}
        """
        let result = try decoder.decode(TransitAPI.SearchResponse.self, from: Data(search.utf8))
        precondition(result.lines.first?.directions?.first?.lineId == "r1")
        precondition(result.stations?.first?.physicalStId == "p")
        let platforms = """
        {"stations":[{"sId":"c","sn":"西侧站","lines":[{"lineId":"r1","name":"60","targetOrder":17,"endSn":"乙"}]}]}
        """
        let stops = try decoder.decode(TransitAPI.StopDetail.self, from: Data(platforms.utf8))
        precondition(stops.stations.first?.lines?.first?.targetOrder == 17)
        let detail = """
        {"line":{"lineId":"r1","name":"D1001","firstTime":"06:20","lastTime":"18:10","price":"1元"},
         "stations":[{"order":3,"sId":"a","sn":"东侧站","wgsLat":30.0,"wgsLng":120.0}],
         "buses":[{"busId":"bus1","order":3}]}
        """
        let line = try decoder.decode(TransitAPI.Detail.self, from: Data(detail.utf8))
        precondition(line.line?.price == "1元")
        precondition(line.buses?.first?.order == 3)
        let boardJSON = """
        {"stations":[
          {"sId":"a","sn":"东侧站","lat":30.0,"lng":120.0,"lines":[
            {"lineId":"r1","name":"60","direction":0,"startSn":"甲","endSn":"乙","targetOrder":3,"targetStationId":"a","price":"2元"},
            {"lineId":"new","name":"99","direction":0,"endSn":"终点","targetOrder":4}]},
          {"sId":"c","sn":"西侧站","lat":30.00015,"lng":120.0001,"lines":[
            {"lineId":"r2","name":"60","direction":1,"startSn":"乙","endSn":"甲","targetOrder":17,"targetStationId":"c"}]}
        ]}
        """
        let stationBoard = try decoder.decode(TransitAPI.StopDetail.self, from: Data(boardJSON.utf8))
        let rows = StationBoardEntry.entries(stationBoard, selectedID: "a")
        precondition(rows.count == 2)
        precondition(rows.contains { $0.name == "99" })
        precondition(!rows.contains { $0.lineID == "r2" })
        let oppositeRows = StationBoardEntry.entries(stationBoard, selectedID: "c")
        precondition(oppositeRows.count == 1 && oppositeRows.first?.target?.sId == "c")
        precondition(StationBoardEntry.entries(stationBoard, selectedID: "unknown").isEmpty)
        let grouped = Dictionary(grouping: rows) { StationBoardEntry.groupKey($0, directory: []) }
        precondition(grouped.count == 2)
        precondition(grouped.values.allSatisfy { $0.count == 1 })
        let anchor = TransitAPI.NearbyStop(sId: "a", sn: "同名站", distance: 8, isSubway: false,
            physicalStId: "p", namesakeStId: "n", lines: nil)
        let paired = try decoder.decode(TransitAPI.StopDetail.self, from: Data("""
        {"stations":[
          {"sId":"a","sn":"同名站","lat":30.0,"lng":120.0,"lines":[{"lineId":"r1","name":"60","startSn":"甲","endSn":"乙","targetOrder":3}]},
          {"sId":"c","sn":"同名站","lat":30.00015,"lng":120.0001,"lines":[{"lineId":"r2","name":"60","startSn":"乙","endSn":"甲","targetOrder":17}]}
        ]}
        """.utf8))
        let choices = StationBoardStore.expandedPlatforms(paired, anchor: anchor, location: point)
        precondition(choices.count == 2 && Set(choices.map { $0.sId }) == Set(["a","c"]))
        precondition(StationBoardStore.hasReverseEvidence(choices[0], choices[1]))
        precondition(!StationBoardStore.hasReverseEvidence(choices[0], choices[0]))
        let sharedID = try decoder.decode(TransitAPI.Detail.self, from: Data("""
        {"stations":[{"order":35,"sId":"a","sn":"同名站","physicalStId":"other","namesakeStId":"n","wgsLat":30.00015,"wgsLng":120.0001}]}
        """.utf8))
        precondition(StationBoardStore.oppositeStation(in: sharedID, anchor: anchor, location: point)?.physicalStId == "other")
        precondition(StationBoardStore.oppositeStation(in: sharedID, anchor: anchor, location: far) == nil)
        print("PASS: station board includes unfollowed lines and groups only returned directions")
        print("PASS: opposite directions with different stop names/IDs, far location rejection, inaccurate fix rejection, line and stop decoding, fare, bus order (synthetic fixtures)")
    }
}
