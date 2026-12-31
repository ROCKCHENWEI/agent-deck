import Cocoa
import WebKit

final class Controller: NSObject, NSApplicationDelegate, WKScriptMessageHandlerWithReply, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let dir = Bundle.main.resourceURL!
    let queue = DispatchQueue(label:"local.agentdeck.backend")
    let preview = CommandLine.arguments.contains("--check-ui")

    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSMenu()
        let menu = NSMenu()
        menu.addItem(withTitle:"退出 Agent Deck",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        let entry = NSMenuItem()
        entry.submenu = menu
        bar.addItem(entry)
        let edit = NSMenu(title:"编辑")
        for (name, cmd, key) in [("撤销","undo:","z"),("剪切","cut:","x"),("复制","copy:","c"),
                                 ("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle:name,action:Selector(cmd),keyEquivalent:key)
        }
        let editEntry = NSMenuItem()
        editEntry.submenu = edit
        bar.addItem(editEntry)
        NSApp.mainMenu = bar
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()
        cfg.userContentController.addScriptMessageHandler(self,contentWorld:.page,name:"deck")
        window = NSWindow(contentRect:NSRect(x:0,y:0,width:1230,height:800),
                          styleMask:[.titled,.closable,.resizable,.miniaturizable],backing:.buffered,defer:false)
        window.title = "Agent Deck"
        window.minSize = NSSize(width:940,height:640)
        window.isReleasedWhenClosed = false
        web = WKWebView(frame:window.contentView!.bounds,configuration:cfg)
        web.navigationDelegate = self
        window.contentView = web
        window.center()
        if !preview {
            window.setFrameAutosaveName("AgentDeckV1")
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps:true)
        }
        let ui = dir.appendingPathComponent("ui")
        web.loadFileURL(ui.appendingPathComponent("index.html"),allowingReadAccessTo:ui)
        if preview {
            DispatchQueue.main.asyncAfter(deadline:.now()+15) { exit(2) }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication) -> Bool { true }
    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,
                 decisionHandler:@escaping(WKNavigationActionPolicy)->Void) {
        let local = action.request.url?.standardizedFileURL == dir.appendingPathComponent("ui/index.html").standardizedFileURL
        decisionHandler(local ? .allow : .cancel)
    }

    func userContentController(_ userContentController:WKUserContentController,didReceive message:WKScriptMessage,
                               replyHandler:@escaping(Any?,String?)->Void) {
        guard message.frameInfo.isMainFrame, let req = message.body as? [String:Any],
              let action = req["action"] as? String else { replyHandler(nil,"请求无效");return }
        if preview && !["catalog","status","check","preview","mode"].contains(action) {
            replyHandler(nil,"只读预览");return
        }
        if preview && action=="preview" {
            print(req["result"] ?? "no result")
            replyHandler(true,nil)
            web.takeSnapshot(with:nil) { img,_ in
                if let image=img, let data=image.tiffRepresentation,
                   let png=NSBitmapImageRep(data:data)?.representation(using:.png,properties:[:]) {
                    try? png.write(to:self.dir.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("preview.png"))
                }
                exit(0)
            }
            return
        }
        if action=="mode" { replyHandler(preview,nil);return }
        if action=="folder" {
            let p = NSOpenPanel()
            p.canChooseFiles=false
            p.canChooseDirectories=true
            p.allowsMultipleSelection=false
            p.prompt="选取目录"
            p.beginSheetModal(for:window) { r in replyHandler(r == .OK ? p.url?.path ?? "" : "",nil) }
            return
        }
        if action=="copy" {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(req["text"] as? String ?? "",forType:.string)
            replyHandler(true,nil);return
        }
        if action=="cc" || action=="cmux" {
            let path = action=="cc" ? "/Applications/CC Switch.app" : "/Applications/cmux.app"
            replyHandler(NSWorkspace.shared.open(URL(fileURLWithPath:path)),nil);return
        }
        guard ["catalog","status","check","save","delete","load","launch","focus","stop"].contains(action),
              let data=try? JSONSerialization.data(withJSONObject:req) else {replyHandler(nil,"未知操作");return}
        queue.async {
            let p=Process(), input=Pipe(), output=Pipe()
            p.executableURL=URL(fileURLWithPath:"/usr/bin/python3")
            p.arguments=["-I",self.dir.appendingPathComponent("acc").path,"rpc"]
            p.standardInput=input
            p.standardOutput=output
            p.standardError=FileHandle.nullDevice
            do {
                try p.run()
                try input.fileHandleForWriting.write(contentsOf:data)
                try input.fileHandleForWriting.close()
                let out=output.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                let obj=try JSONSerialization.jsonObject(with:out)
                DispatchQueue.main.async {replyHandler(obj,nil)}
            } catch {
                DispatchQueue.main.async {replyHandler(nil,"无法启动本地管理程序，请检查系统 Python 3。")}
            }
        }
    }
}
let app = NSApplication.shared
let controller = Controller()
app.setActivationPolicy(controller.preview ? .accessory : .regular)
app.delegate = controller
app.run()
