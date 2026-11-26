// Generates the PDF fixtures used by tests/test_knowledge.py (macOS CoreText; no extra libraries).
//   swiftc -O make_pdf.swift -o /tmp/make_pdf
//   /tmp/make_pdf plan-ko.pdf $'체크메이트 재검증 계획\n\n…' $'반올림 규칙\n\n…'      (FONT=AppleGothic, default)
//   /tmp/make_pdf scanned.pdf "" ""                                                   (image-only pages: no text)
//   FONT=AppleSDGothicNeo-Regular /tmp/make_pdf no-unicode-map.pdf $'…'              (CFF font without a Unicode map)
// One argument per page.
import CoreGraphics
import CoreText
import Foundation

let args = CommandLine.arguments
let url = URL(fileURLWithPath: args[1]) as CFURL
let fontName = ProcessInfo.processInfo.environment["FONT"] ?? "AppleGothic"
var box = CGRect(x: 0, y: 0, width: 595, height: 842)
let ctx = CGContext(url, mediaBox: &box, nil)!
let font = CTFontCreateWithName(fontName as CFString, 14, nil)
for t in args.dropFirst(2) {
    ctx.beginPDFPage(nil)
    if t.isEmpty {
        ctx.setFillColor(CGColor(gray: 0.5, alpha: 1))
        ctx.fill(CGRect(x: 100, y: 100, width: 300, height: 400))
    } else {
        let attr = NSAttributedString(string: t, attributes: [kCTFontAttributeName as NSAttributedString.Key: font])
        let fs = CTFramesetterCreateWithAttributedString(attr)
        let path = CGPath(rect: CGRect(x: 50, y: 50, width: 495, height: 742), transform: nil)
        CTFrameDraw(CTFramesetterCreateFrame(fs, CFRange(location: 0, length: 0), path, nil), ctx)
    }
    ctx.endPDFPage()
}
ctx.closePDF()
