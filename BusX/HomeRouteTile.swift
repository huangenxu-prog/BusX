import SwiftUI
import UIKit
import NaturalLanguage

// Homepage only. The existing detail-page RouteTile is deliberately unchanged.
struct HomeRouteTile: View {
    let routeID: String
    let name: String
    let width: CGFloat
    let height: CGFloat

    private var label: String {
        name.allSatisfy(\.isNumber) && !name.isEmpty ? name + "路" : name
    }

    private var illustration: Int {
        var hash: UInt64 = 14695981039346656037
        for byte in routeID.utf8 { hash = (hash ^ UInt64(byte)) &* 1099511628211 }
        return Int(hash % 24)
    }

    var body: some View {
        let pad: CGFloat = 5
        let innerWidth = max(1, width - 2 * pad)
        let layout = RouteNameLayout.make(label, width: innerWidth, height: height)
        VStack(spacing: 0) {
            Group {
                if label.hasSuffix("路"), !label.dropLast().isEmpty,
                   label.dropLast().allSatisfy(\.isNumber) {
                    HStack(alignment: .firstTextBaseline, spacing: 1) {
                        Text(String(label.dropLast()))
                            .font(.system(size: min(39, innerWidth * 0.43), weight: .bold))
                            .foregroundStyle(Self.routeOrange)
                        Text("路")
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(Color(white: 0.18))
                    }
                    .lineLimit(1).minimumScaleFactor(0.5)
                } else {
                    Text(verbatim: layout.lines.joined(separator: "\n"))
                        .font(.system(size: layout.font, weight: .bold))
                        .foregroundStyle(Self.routeOrange)
                        .multilineTextAlignment(.center)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(width: innerWidth, height: layout.zone, alignment: .center)
            RouteLineArt(index: illustration)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, pad)
        .padding(.top, 3)
        .frame(width: width, height: height)
        .background(Color.white)
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .overlay {
            RoundedRectangle(cornerRadius: 10)
                .strokeBorder(Color(red: 0.80, green: 0.81, blue: 0.82), lineWidth: 0.8)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label)
    }

    private static let routeOrange = Color(red: 0.90, green: 0.30, blue: 0.02)
}

private struct RouteNameLayout {
    let lines: [String]
    let font: CGFloat
    let zone: CGFloat

    static func make(_ label: String, width: CGFloat, height: CGFloat) -> Self {
        let textZone = max(16, (height - 3) * 0.49)
        let expandedZone = max(textZone, height - 14)
        let initial = min(32, width * 0.38)
        let tokenizer = NLTokenizer(unit: .word)
        tokenizer.string = label
        var boundaries = Set<Int>()
        tokenizer.enumerateTokens(in: label.startIndex..<label.endIndex) { range, _ in
            boundaries.insert(label.distance(from: label.startIndex, to: range.upperBound))
            return true
        }
        let chars = Array(label)
        // Prefer semantic breaks; every original character is preserved.
        for word in ["区间", "地铁专线", "旅游专线", "微循环公交", "东环", "西环", "附属医院", "就医", "免费接送专线", "公交专线"] {
            var searchStart = label.startIndex
            while searchStart < label.endIndex,
                  let r = label.range(of: word, range: searchStart..<label.endIndex) {
                boundaries.insert(label.distance(from: label.startIndex, to: r.lowerBound))
                boundaries.insert(label.distance(from: label.startIndex, to: r.upperBound))
                searchStart = r.upperBound
            }
        }
        func wrap(_ size: CGFloat) -> [String] {
            let font = UIFont.boldSystemFont(ofSize: size)
            var result: [String] = []
            var start = 0
            while start < chars.count {
                var end = start
                while end < chars.count {
                    let candidate = String(chars[start...end])
                    if (candidate as NSString).size(withAttributes: [.font: font]).width > width - 1 { break }
                    end += 1
                }
                end = max(start + 1, end)
                if end < chars.count {
                    let earliest = start + max(1, (end - start) * 2 / 3)
                    if earliest <= end,
                       let natural = (earliest...end).reversed().first(where: { boundaries.contains($0) }) {
                        end = natural
                    }
                }
                result.append(String(chars[start..<end]))
                start = end
            }
            return result.isEmpty ? [""] : result
        }
        func needed(_ lines: [String], _ size: CGFloat) -> CGFloat {
            CGFloat(lines.count) * (UIFont.boldSystemFont(ofSize: size).lineHeight + 1) + 2
        }
        // Preserve the normal illustration zone and favor larger, legible type.
        for size in stride(from: initial, through: 11, by: -0.5) {
            let lines = wrap(size)
            if lines.count <= 4, needed(lines, size) <= textZone {
                return Self(lines: lines, font: size, zone: textZone)
            }
        }
        // Extreme names can borrow illustration space rather than lose characters.
        for size in stride(from: CGFloat(11), through: 6, by: -0.5) {
            let lines = wrap(size)
            let required = needed(lines, size)
            if required <= expandedZone {
                return Self(lines: lines, font: size, zone: max(textZone, required))
            }
        }
        let lines = wrap(6)
        return Self(lines: lines, font: 6, zone: max(textZone, needed(lines, 6)))
    }
}

// Resolution-independent, original line drawings, not crops of mockup images.
// Six scene families with four distinct compositions per family.
private struct RouteLineArt: View {
    let index: Int
    var body: some View {
        Canvas { context, size in
            guard size.width > 0, size.height > 0 else { return }
            let scale = min(size.width / 120, size.height / 120)
            let ox = (size.width - 120 * scale) / 2
            let oy = size.height - 120 * scale
            let family = index / 4
            let variant = index % 4
            let dark = Color(red: 0.29, green: 0.28, blue: 0.26)
            let light = Color(red: 0.64, green: 0.63, blue: 0.61)
            func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
                CGPoint(x: ox + x * scale, y: oy + y * scale)
            }
            func draw(_ points: [(CGFloat, CGFloat)], color: Color = dark, weight: CGFloat = 0.75, close: Bool = false, white: Bool = false) {
                guard let first = points.first else { return }
                var path = Path()
                path.move(to: p(first.0, first.1))
                for a in points.dropFirst() { path.addLine(to: p(a.0, a.1)) }
                if close { path.closeSubpath() }
                if white { context.fill(path, with: .color(.white)) }
                context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: max(0.4, weight * scale), lineCap: .round, lineJoin: .round))
            }
            func curve(_ a: (CGFloat, CGFloat), _ b: (CGFloat, CGFloat), _ c: (CGFloat, CGFloat), color: Color = dark, weight: CGFloat = 0.75) {
                var path = Path()
                path.move(to: p(a.0, a.1))
                path.addQuadCurve(to: p(c.0, c.1), control: p(b.0, b.1))
                context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: max(0.4, weight * scale), lineCap: .round))
            }
            func box(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, white: Bool = false, color: Color = dark) {
                draw([(x,y),(x+w,y),(x+w,y+h),(x,y+h)], color: color, close: true, white: white)
            }
            func circle(_ x: CGFloat, _ y: CGFloat, _ r: CGFloat, white: Bool = false) {
                let a = p(x-r,y-r)
                let path = Path(ellipseIn: CGRect(x:a.x,y:a.y,width:2*r*scale,height:2*r*scale))
                if white { context.fill(path, with:.color(.white)) }
                context.stroke(path, with:.color(dark), lineWidth:max(0.45,0.8*scale))
            }
            func house(_ x: CGFloat,_ y: CGFloat,_ w: CGFloat,_ h: CGFloat, gable: Bool) {
                box(x,y,w,h,white:true)
                if gable {
                    draw([(x-3,y),(x+w*0.45,y-12),(x+w+3,y),(x+w,y+2),(x,y+2)],close:true,white:true)
                    draw([(x-1,y-2),(x+w*0.45,y-10),(x+w+1,y-2)],color:light)
                } else {
                    draw([(x-4,y-2),(x+2,y-8),(x+w-2,y-8),(x+w+4,y-2),(x+w,y+1),(x,y+1)],close:true,white:true)
                    draw([(x-2,y-4),(x+w+2,y-4)],color:light)
                }
                let windows = max(1,Int(w/10))
                for j in 0..<windows {
                    let xx = x+3+CGFloat(j)*((w-4)/CGFloat(windows))
                    box(xx,y+5,4,7)
                    draw([(xx+2,y+5),(xx+2,y+12)],color:light)
                }
                box(x+w*0.42,y+h-10,6,10)
                draw([(x,y+h-2),(x+w,y+h-2)],color:light)
            }
            func willow(_ x: CGFloat,_ y: CGFloat, flip: Bool) {
                let d: CGFloat = flip ? -1 : 1
                curve((x,y+44),(x+4*d,y+13),(x+15*d,y),weight:1.4)
                for j in 0..<5 {
                    let k = CGFloat(j)
                    let xx = x+5*d+k*5*d
                    curve((x+8*d,y+4),(xx+8*d,y+7),(xx+3*d,y+32+k*1.5),color:dark)
                    for a in 0..<4 {
                        let yy = y+10+CGFloat(a)*6
                        curve((xx+5*d,yy),(xx+9*d,yy+2),(xx+10*d,yy+6),color:light)
                    }
                }
            }
            func mountain(_ x: CGFloat,_ y: CGFloat,_ w: CGFloat,_ h: CGFloat) {
                curve((x,y),(x+w*0.30,y-h*1.6),(x+w*0.58,y-h*0.28),color:light)
                curve((x+w*0.58,y-h*0.28),(x+w*0.82,y-h*0.9),(x+w,y),color:light)
            }
            func bridge(_ x: CGFloat,_ y: CGFloat,_ w: CGFloat,_ h: CGFloat) {
                curve((x,y),(x+w/2,y-h*2),(x+w,y),weight:1)
                curve((x,y+4),(x+w/2,y-h*2+4),(x+w,y+4))
                curve((x+w*0.23,y+5),(x+w/2,y-h*1.45),(x+w*0.77,y+5),weight:1.1)
                for i in 1..<12 {
                    let t = CGFloat(i)/12
                    let xx = x+w*t
                    let yy = y-4*h*t*(1-t)
                    draw([(xx,yy),(xx,yy+4)],color:light)
                }
                draw([(x,y+6),(x+w*0.23,y+6)],color:light)
                draw([(x+w*0.77,y+6),(x+w,y+6)],color:light)
            }
            func pagoda(_ x: CGFloat,_ y: CGFloat,_ tiers: Int) {
                for t in 0..<tiers {
                    let n = CGFloat(t)
                    let w = 12+n*4
                    let yy = y+n*10
                    box(x-w*0.36,yy+2,w*0.72,9,white:true)
                    draw([(x-w*0.6,yy+3),(x-w*0.37,yy),(x,yy-5),(x+w*0.37,yy),(x+w*0.6,yy+3)],close:true,white:true)
                    draw([(x-w*0.42,yy+5),(x+w*0.42,yy+5)],color:light)
                    box(x-2,yy+6,4,4)
                }
                draw([(x,y-5),(x,y-11)],weight:1)
            }
            func reeds(_ x: CGFloat,_ y: CGFloat) {
                for j in 0..<5 {
                    let k=CGFloat(j)
                    curve((x+k*2,y),(x-3+k*4,y-7-k),(x-4+k*4,y-12-k),color:light)
                }
            }
            func water(_ y: CGFloat) {
                for j in 0..<7 {
                    let yy = y+CGFloat(j)*2.3
                    let xx = CGFloat((j*17+variant*13)%41)
                    draw([(xx,yy),(xx+21+CGFloat(j%3)*7,yy)],color:light,weight:0.45)
                    draw([(xx+51,yy+1),(min(119,xx+80),yy+1)],color:light,weight:0.45)
                }
            }
            func bus(_ x: CGFloat,_ y: CGFloat,_ w: CGFloat,_ h: CGFloat, facingRight: Bool) {
                let d: CGFloat = facingRight ? 1 : -1
                func point(_ a: CGFloat,_ b: CGFloat) -> (CGFloat,CGFloat) { (x+d*a,y+b) }
                let body = [point(0,4),point(4,1),point(w-7,0),point(w,5),point(w,h-4),point(w-3,h),point(2,h),point(0,h-4)]
                draw(body,weight:1.15,close:true,white:true)
                let front = [point(w-10,4),point(w-3,5),point(w-2,h*0.48),point(w-10,h*0.48)]
                draw(front,close:true)
                for j in 0..<4 {
                    let a=CGFloat(j)*(w-14)/4+2
                    draw([point(a,4),point(a+(w-14)/4-1,4),point(a+(w-14)/4-1,h*0.48),point(a,h*0.48)],close:true)
                }
                draw([point(1,h*0.60),point(w-1,h*0.60)],color:light)
                draw([point(w-11,h*0.49),point(w-11,h-2)],color:light)
                draw([point(w-7,h*0.72),point(w-2,h*0.72)])
                draw([point(3,h*0.78),point(6,h*0.78)])
                for a in [w*0.20,w*0.76] {
                    circle(x+d*a,y+h,3.3,white:true)
                    circle(x+d*a,y+h,1.25)
                }
            }

            switch family {
            case 0: // Historic bridges and canals
                let h = CGFloat(12+variant*4)
                house(2,41,20,22,gable:variant%2==0)
                house(95,35,24,28,gable:variant%2 != 0)
                bridge(12,70,96,h)
                if variant == 1 { bridge(2,49,43,10) }
                if variant == 3 { willow(6,7,flip:false) }
                water(76)
            case 1: // Waterfront residences, lanes and stone embankments
                for j in 0..<4 {
                    let x=CGFloat(j)*29
                    let y=CGFloat(33+(j+variant)%3*8)
                    house(x,y,25,65-y,gable:(j+variant)%2==0)
                }
                draw([(0,66),(120,66)],weight:1)
                water(70)
                if variant%2==0 { willow(105,7,flip:true) }
                else { bridge(27,82,62,10) }
            case 2: // Cultural landmarks, pavilion, tower, courtyard
                mountain(0,62,73,16)
                mountain(46,65,73,23)
                if variant == 0 || variant == 2 {
                    pagoda(70,12,variant==0 ? 5 : 4)
                    house(7,59,26,17,gable:true)
                } else {
                    house(32,45,56,30,gable:variant==1)
                    draw([(26,43),(60,23),(94,43),(90,45),(30,45)],close:true,white:true)
                    for j in 0..<5 {
                        let x=CGFloat(j)*11+38
                        draw([(x,48),(x,72)],weight:1)
                    }
                }
                reeds(13,81)
                reeds(104,80)
            case 3: // Lake, hills and waterside pavilion
                mountain(0,56,75,CGFloat(17+variant*6))
                mountain(40,60,80,CGFloat(12+variant*4))
                if variant == 0 || variant == 3 { bridge(18,77,82,13) }
                else { house(variant==1 ? 9 : 79,50,29,21,gable:true) }
                water(79)
                willow(variant%2==0 ? 4 : 116,12,flip:variant%2 != 0)
            case 4: // Modern station architecture
                let top = CGFloat(19+variant*5)
                let base: CGFloat = 77
                curve((5,48),(60,top),(115,48),weight:1.1)
                curve((5,52),(60,top+5),(115,52),weight:1.1)
                box(12,52,96,base-52,white:true)
                for j in 0..<9 {
                    let x = CGFloat(j)*10+15
                    draw([(x,52),(x,base)],color:light)
                    if variant%2==1 { draw([(x,52),(min(108,x+9),base)],color:light) }
                }
                box(46,60,29,17,white:true)
                draw([(60,60),(60,77)])
                box(3,55,8,12,white:true)
                draw([(7,67),(7,83)])
                circle(7,59,2.3)
                if variant==2 { draw([(7,37),(36,16),(91,16),(115,37)],weight:0.9) }
            default: // Rural roads, fields and village roofs
                mountain(0,52,65,18)
                mountain(47,56,73,CGFloat(10+variant*6))
                house(CGFloat(8+variant*8),40,25,25,gable:true)
                house(CGFloat(72-variant*6),46,29,22,gable:variant%2==0)
                for j in 0..<5 {
                    let y=CGFloat(70+j*3)
                    curve((0,y),(45,y-5),(120,y+1),color:light)
                }
                reeds(9,92)
                reeds(105,91)
            }
            // Vehicles deliberately vary position, direction and silhouette.
            let bw = CGFloat(43+variant*4)
            let right = (index % 2 == 0)
            let startX: CGFloat = right ? CGFloat(18+variant*5) : CGFloat(102-variant*4)
            curve((0,111),(59,91),(120,106),color:light,weight:0.6)
            bus(startX,CGFloat(86-variant%2*3),bw,CGFloat(17+variant%3*2),facingRight:right)
            curve((0,119),(57,96),(120,116),color:Color(red:0.87,green:0.48,blue:0.27),weight:0.65)
        }
    }
}
