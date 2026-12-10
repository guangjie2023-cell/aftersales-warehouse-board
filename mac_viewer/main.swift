// 售后仓库管理看板：Mac 专用看板窗口
// 用系统自带的网页引擎（WKWebView）全屏显示本机平台 http://127.0.0.1:8765 ，没有浏览器的地址栏和标签栏。
//
// 重新编译（需要 Xcode 命令行工具），在本文件夹里运行：
//   swiftc -O -target x86_64-apple-macos10.15 main.swift -o board_x86
//   swiftc -O -target arm64-apple-macos10.15  main.swift -o board_arm
//   lipo -create board_x86 board_arm -output ../售后仓库管理看板.app/Contents/MacOS/board
//   codesign --force --deep -s - ../售后仓库管理看板.app
import Cocoa
import WebKit

let PORT = 8765
let BASE_URL = URL(string: "http://127.0.0.1:\(PORT)/")!
let TITLE = "售后仓库管理看板"

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let env = ProcessInfo.processInfo.environment
    var snapshotMode: Bool { env["BOARD_SNAPSHOT"] != nil }   // 测试用：按指定尺寸截图后退出

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        var frame = screen
        if snapshotMode, let s = env["BOARD_SIZE"]?.split(separator: "x"), s.count == 2,
           let w = Double(s[0]), let h = Double(s[1]) {
            frame = NSRect(x: 0, y: 0, width: w, height: h)
        }
        window = NSWindow(contentRect: frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = TITLE
        window.collectionBehavior = [.fullScreenPrimary]
        window.minSize = NSSize(width: 800, height: 560)
        if !snapshotMode { window.setFrame(screen, display: true) }

        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .default()           // 保留"操作人"等页面记忆
        web = WKWebView(frame: window.contentView!.bounds, configuration: cfg)
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        web.uiDelegate = self
        window.contentView = web
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        if snapshotMode {
            if let z = Double(env["BOARD_ZOOM"] ?? "") { setZoom(CGFloat(z)) }
            web.load(URLRequest(url: URL(string: env["BOARD_URL"] ?? BASE_URL.absoluteString)!))
            return
        }
        web.loadHTMLString("""
            <html><body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
            font-family:'PingFang SC',sans-serif;background:#F6F7F9;color:#595959;font-size:18px">正在启动看板……</body></html>
            """, baseURL: nil)
        window.toggleFullScreen(nil)                 // 打开即全屏；⌃⌘F 可退出
        startServer()
    }

    /// 运行 Resources/run：平台没在运行就在后台启动它，等它就绪后返回 0；失败时脚本自己弹提示。
    func startServer() {
        guard let script = Bundle.main.path(forResource: "run", ofType: nil) else {
            fail("程序包不完整：缺少 Contents/Resources/run"); return
        }
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = [script]
            do { try p.run() } catch { DispatchQueue.main.async { self.fail("无法运行启动脚本：\(error)") }; return }
            p.waitUntilExit()
            DispatchQueue.main.async {
                if p.terminationStatus == 0 { self.web.load(URLRequest(url: BASE_URL)) } else { NSApp.terminate(nil) }
            }
        }
    }

    func fail(_ msg: String) {
        let a = NSAlert(); a.messageText = TITLE; a.informativeText = msg; a.runModal()
        NSApp.terminate(nil)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    // MARK: 菜单（同时提供复制粘贴、刷新、缩放、全屏等快捷键）
    func buildMenu() {
        let main = NSMenu()
        func add(_ title: String, _ items: [NSMenuItem]) {
            let top = NSMenuItem(); let m = NSMenu(title: title)
            items.forEach { m.addItem($0) }
            top.submenu = m; main.addItem(top)
        }
        func item(_ t: String, _ sel: Selector?, _ key: String, _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = NSMenuItem(title: t, action: sel, keyEquivalent: key); i.keyEquivalentModifierMask = mods; return i
        }
        add(TITLE, [item("隐藏", #selector(NSApplication.hide(_:)), "h"),
                    .separator(),
                    item("关闭看板窗口（平台仍在后台运行）", #selector(NSApplication.terminate(_:)), "q")])
        add("编辑", [item("撤销", Selector(("undo:")), "z"),
                    item("重做", Selector(("redo:")), "z", [.command, .shift]),
                    .separator(),
                    item("剪切", #selector(NSText.cut(_:)), "x"),
                    item("复制", #selector(NSText.copy(_:)), "c"),
                    item("粘贴", #selector(NSText.paste(_:)), "v"),
                    item("全选", #selector(NSText.selectAll(_:)), "a")])
        add("显示", [item("刷新", #selector(reload), "r"),
                    .separator(),
                    item("实际大小（100%）", #selector(zoomReset), "0"),
                    item("放大", #selector(zoomIn), "="),
                    item("放大", #selector(zoomIn), "+"),
                    item("缩小", #selector(zoomOut), "-"),
                    .separator(),
                    item("进入 / 退出全屏", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])])
        add("窗口", [item("最小化", #selector(NSWindow.miniaturize(_:)), "m")])
        NSApp.mainMenu = main
    }

    @objc func reload() { if web.url?.scheme == "http" { web.reload() } else { web.load(URLRequest(url: BASE_URL)) } }
    func setZoom(_ z: CGFloat) {
        let v = max(0.5, min(2.0, z))
        if #available(macOS 11.0, *) { web.pageZoom = v } else { web.magnification = v }
    }
    var zoom: CGFloat { if #available(macOS 11.0, *) { return web.pageZoom } else { return web.magnification } }
    @objc func zoomIn() { setZoom(zoom + 0.1) }
    @objc func zoomOut() { setZoom(zoom - 0.1) }
    @objc func zoomReset() { setZoom(1.0) }

    // MARK: 页面加载
    func webView(_ w: WKWebView, didFinish nav: WKNavigation!) {
        guard snapshotMode, w.url?.scheme == "http" else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + (Double(env["BOARD_DELAY"] ?? "3") ?? 3)) {
            w.takeSnapshot(with: nil) { img, _ in
                if let img = img, let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
                   let png = rep.representation(using: .png, properties: [:]) {
                    try? png.write(to: URL(fileURLWithPath: self.env["BOARD_SNAPSHOT"]!))
                }
                NSApp.terminate(nil)
            }
        }
    }

    // 外部链接交给默认浏览器；本机平台的页面留在窗口里
    func webView(_ w: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = action.request.url, let host = u.host, host != "127.0.0.1", host != "localhost",
           u.scheme == "http" || u.scheme == "https" {
            NSWorkspace.shared.open(u); decisionHandler(.cancel); return
        }
        decisionHandler(.allow)
    }

    // 导出 Excel 等下载：弹出保存对话框
    func webView(_ w: WKWebView, decidePolicyFor resp: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let h = resp.response as? HTTPURLResponse
        let disp = (h?.allHeaderFields["Content-Disposition"] as? String) ?? ""
        if disp.lowercased().contains("attachment") || !resp.canShowMIMEType, let url = resp.response.url {
            decisionHandler(.cancel)
            download(url, suggested: filename(from: disp) ?? resp.response.suggestedFilename ?? "导出.xlsx")
            return
        }
        decisionHandler(.allow)
    }

    func filename(from disp: String) -> String? {
        for part in disp.components(separatedBy: ";") {
            let p = part.trimmingCharacters(in: .whitespaces)
            if p.lowercased().hasPrefix("filename*="), let r = p.range(of: "''") {
                return String(p[r.upperBound...]).removingPercentEncoding
            }
        }
        for part in disp.components(separatedBy: ";") {
            let p = part.trimmingCharacters(in: .whitespaces)
            if p.lowercased().hasPrefix("filename=") {
                return String(p.dropFirst(9)).trimmingCharacters(in: CharacterSet(charactersIn: "\""))
            }
        }
        return nil
    }

    func download(_ url: URL, suggested: String) {
        URLSession.shared.downloadTask(with: url) { tmp, _, err in
            DispatchQueue.main.async {
                guard let tmp = tmp, err == nil else {
                    let a = NSAlert(); a.messageText = "导出失败"; a.informativeText = err?.localizedDescription ?? ""; a.runModal(); return
                }
                let panel = NSSavePanel()
                panel.nameFieldStringValue = suggested
                panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
                panel.beginSheetModal(for: self.window) { r in
                    guard r == .OK, let dest = panel.url else { return }
                    try? FileManager.default.removeItem(at: dest)
                    do { try FileManager.default.moveItem(at: tmp, to: dest)
                         NSWorkspace.shared.activateFileViewerSelecting([dest])
                    } catch { let a = NSAlert(); a.messageText = "保存失败"; a.informativeText = "\(error)"; a.runModal() }
                }
            }
        }.resume()
    }

    // 页面里的 alert / confirm，以及要求开新窗口的链接（在本窗口打开）
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage msg: String,
                 initiatedByFrame f: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = msg; a.runModal(); completionHandler()
    }
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage msg: String,
                 initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = msg; a.addButton(withTitle: "确定"); a.addButton(withTitle: "取消")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }
    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let u = action.request.url { w.load(URLRequest(url: u)) }
        return nil
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
