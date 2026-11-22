// DeskPilot menu bar app.
//
// Runs the Python agent (`deskpilot run`) as a child process. Because this signed .app is the
// "responsible process", macOS permission prompts (Screen Recording, Automation, files) name
// DeskPilot, and grants belong to DeskPilot rather than to Terminal or whichever app launched it.
import AppKit
import CoreImage
import ServiceManagement

let deskpilotDir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".deskpilot")
let logURL = deskpilotDir.appendingPathComponent("agent.log")
let maxLogBytes = 5 * 1024 * 1024

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var statusItem: NSStatusItem!
    private var process: Process?
    private var logHandle: FileHandle?
    private var buffer = ""
    private var paused = false
    private var quitting = false
    private var restartDelay: TimeInterval = 2
    private var connected = false
    private var state = "Starting…" { didSet { refresh() } }
    private var streaming = false { didSet { refresh() } }
    private var controlled = false { didSet { refresh() } }
    private var shownPairingOnce = false
    private var pairing: PairWindow?

    private let stateItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let streamItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let phoneItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    // "Pair a phone…" when none is paired, "Disconnect <phone>…" when one is (one phone per Mac)
    private let pairItem = NSMenuItem(title: "Pair a phone…", action: #selector(pairOrDisconnect), keyEquivalent: "")
    private var pairedPhone: String? { didSet { refresh() } }  // the phone paired with this Mac
    private var phoneOpen = false { didSet { refresh() } }  // its DeskPilot app is open right now
    private let pauseItem = NSMenuItem(title: "Pause agent", action: #selector(togglePause), keyEquivalent: "")
    private let loginItem = NSMenuItem(title: "Start at login", action: #selector(toggleLogin), keyEquivalent: "")
    private let awakeItem = NSMenuItem(title: "Keep Mac awake", action: #selector(toggleAwake), keyEquivalent: "")
    private var caffeinate: Process?

    // MARK: lifecycle

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        let menu = NSMenu()
        menu.delegate = self
        stateItem.isEnabled = false
        streamItem.isEnabled = false
        phoneItem.isEnabled = false
        menu.addItem(stateItem)
        menu.addItem(phoneItem)
        menu.addItem(streamItem)
        menu.addItem(.separator())
        pairItem.target = self
        menu.addItem(pairItem)
        menu.addItem(.separator())
        for item in [pauseItem, item("Open log", #selector(openLog)), item("Open settings folder", #selector(openFolder))] {
            item.target = self
            menu.addItem(item)
        }
        menu.addItem(.separator())
        loginItem.target = self
        menu.addItem(loginItem)
        awakeItem.target = self
        awakeItem.toolTip = "Stops the Mac sleeping while DeskPilot runs, so your phone can always reach it. "
            + "The display can still turn off. Closing the lid on battery still sleeps."
        menu.addItem(awakeItem)
        menu.addItem(.separator())
        let quit = item("Quit DeskPilot", #selector(quitApp))
        quit.keyEquivalent = "q"
        menu.addItem(quit)
        statusItem.menu = menu
        UserDefaults.standard.register(defaults: ["keepAwake": true])
        setKeepAwake(UserDefaults.standard.bool(forKey: "keepAwake"))
        refresh()
        // SIGTERM (pkill, logout, rebuild) → shut the agent down too instead of orphaning it
        signal(SIGTERM, SIG_IGN)
        termSource.setEventHandler { [weak self] in self?.quitApp() }
        termSource.resume()
        startAgent()
    }

    private let termSource = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)

    func applicationWillTerminate(_ notification: Notification) {
        if let p = process, p.isRunning { kill(p.processIdentifier, SIGKILL) }
        caffeinate?.terminate()
    }

    // MARK: keep awake

    /// `caffeinate -i` blocks idle system sleep (the display may still sleep); `-w` ends it with this app.
    private func setKeepAwake(_ on: Bool) {
        caffeinate?.terminate()
        caffeinate = nil
        if on {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/caffeinate")
            p.arguments = ["-i", "-w", String(ProcessInfo.processInfo.processIdentifier)]
            try? p.run()
            caffeinate = p
        }
        UserDefaults.standard.set(on, forKey: "keepAwake")
        awakeItem.state = on ? .on : .off
    }

    @objc private func toggleAwake() { setKeepAwake(caffeinate == nil) }

    func menuNeedsUpdate(_ menu: NSMenu) {
        loginItem.state = SMAppService.mainApp.status == .enabled ? .on : .off
    }

    private func item(_ title: String, _ action: Selector) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: "")
        i.target = self
        return i
    }

    // MARK: agent process

    private func agentPath() -> String? {
        Bundle.main.object(forInfoDictionaryKey: "DPAgentPath") as? String
    }

    private func openLogFile() {
        try? FileManager.default.createDirectory(at: deskpilotDir, withIntermediateDirectories: true,
                                                 attributes: [.posixPermissions: 0o700])
        if let size = (try? FileManager.default.attributesOfItem(atPath: logURL.path))?[.size] as? Int,
           size > maxLogBytes {
            let old = logURL.appendingPathExtension("1")
            try? FileManager.default.removeItem(at: old)
            try? FileManager.default.moveItem(at: logURL, to: old)
        }
        if !FileManager.default.fileExists(atPath: logURL.path) {
            FileManager.default.createFile(atPath: logURL.path, contents: nil, attributes: [.posixPermissions: 0o600])
        }
        logHandle = try? FileHandle(forWritingTo: logURL)
        logHandle?.seekToEndOfFile()
    }

    private func startAgent() {
        guard process == nil else { return }
        guard let path = agentPath(), FileManager.default.isExecutableFile(atPath: path) else {
            state = "Agent not found — rebuild the app"
            return
        }
        if logHandle == nil { openLogFile() }

        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = ["run"]
        p.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        var env = ProcessInfo.processInfo.environment
        // Apps launched from Finder/login get a minimal PATH; give the agent's shell tool the usual one.
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PYTHONUNBUFFERED"] = "1"
        p.environment = env

        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            guard !data.isEmpty else { return }
            DispatchQueue.main.async { self?.consume(data) }
        }
        p.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async { self?.agentExited(proc.terminationStatus) }
        }
        do {
            try p.run()
            process = p
            connected = false
            state = "Connecting…"
        } catch {
            state = "Failed to start: \(error.localizedDescription)"
        }
    }

    private func consume(_ data: Data) {
        logHandle?.write(data)
        buffer += String(decoding: data, as: UTF8.self)
        while let nl = buffer.firstIndex(of: "\n") {
            let line = String(buffer[..<nl])
            buffer.removeSubrange(...nl)
            parse(line)
        }
    }

    // Status comes from the agent's own log lines (see ws_client.py and stream/screen.py).
    private func parse(_ line: String) {
        if let r = line.range(of: "paired phones: ") {
            let name = String(line[r.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
            pairedPhone = name == "none yet" ? nil : name
        } else if line.contains("phone connected: ") {
            phoneOpen = true  // only logged for the paired phone (see runtime.py _presence)
        } else if line.contains("phone disconnected: ") {
            phoneOpen = false
        } else if line.contains("remote control: on") {
            controlled = true
        } else if line.contains("remote control: off") {
            controlled = false
        } else if line.contains("screen stream: connected") {
            streaming = true
        } else if line.contains("screen stream: stopped") {
            streaming = false
            controlled = false
        } else if line.contains("ws_client: connected to") {
            connected = true
            restartDelay = 2
            state = "Connected"
        } else if line.contains("connection lost") || line.contains("reconnecting in") {
            connected = false
            streaming = false
            phoneOpen = false
            state = "Reconnecting…"
        } else if line.contains("Not paired") {
            state = "Not paired — choose Pair a phone"
            pairedPhone = nil
            phoneOpen = false
            if line.contains("removed from your account") {
                state = "Removed on your phone — choose Pair a phone"
                shownPairingOnce = true  // the user removed it on purpose: don't pop the pairing window
            }
            if !shownPairingOnce {  // first run: walk the user straight into pairing
                shownPairingOnce = true
                showPairing()
            }
        }
    }

    private func agentExited(_ code: Int32) {
        process = nil
        connected = false
        phoneOpen = false
        streaming = false
        controlled = false
        if quitting {
            NSApp.terminate(nil)
            return
        }
        if paused {
            state = "Paused"
            return
        }
        state = "Stopped (exit \(code)) — restarting…"
        let delay = restartDelay
        restartDelay = min(restartDelay * 2, 60)
        DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
            guard let self, !self.paused, !self.quitting else { return }
            self.startAgent()
        }
    }

    // MARK: UI

    private func refresh() {
        guard let button = statusItem?.button else { return }
        // idle: DeskPilot's own outline mark; while someone watches or controls the Mac, a status sign
        let image = controlled ? NSImage(systemSymbolName: "hand.tap.fill", accessibilityDescription: "DeskPilot")
            : streaming ? NSImage(systemSymbolName: "eye.circle.fill", accessibilityDescription: "DeskPilot")
            : Self.menuBarMark
        image?.isTemplate = true
        button.image = image
        button.appearsDisabled = !connected
        button.toolTip = "DeskPilot: \(state)"
        stateItem.title = "DeskPilot: \(state)"
        streamItem.title = controlled ? "● Your Mac is being controlled from your phone" : "● Your screen is being viewed"
        streamItem.isHidden = !streaming
        if let name = pairedPhone {
            phoneItem.title = phoneOpen && connected ? "📱 \(name) · connected now" : "📱 \(name) · paired (app not open)"
        }
        phoneItem.isHidden = pairedPhone == nil
        pairItem.title = pairedPhone.map { "Disconnect \($0)…" } ?? "Pair a phone…"
        pauseItem.title = paused ? "Resume agent" : "Pause agent"
    }

    /// The DeskPilot mark as a menu bar template image: a paper plane taking off from a laptop, in
    /// outline (design/icon/deskpilot-menubar.svg). Drawn as vectors so it's sharp on every display.
    static let menuBarMark: NSImage = {
        let img = NSImage(size: NSSize(width: 22, height: 16), flipped: true) { _ in
            NSColor.black.setStroke()
            func stroke(_ p: NSBezierPath) {
                p.lineWidth = 1.4
                p.lineCapStyle = .round
                p.lineJoinStyle = .round
                p.stroke()
            }
            stroke(NSBezierPath(roundedRect: NSRect(x: 1.2, y: 3.2, width: 14, height: 9.6), xRadius: 1.6, yRadius: 1.6))
            let base = NSBezierPath()
            base.move(to: NSPoint(x: 0.7, y: 14.8))
            base.line(to: NSPoint(x: 15.7, y: 14.8))
            stroke(base)
            let plane = NSBezierPath()
            plane.move(to: NSPoint(x: 8.4, y: 9.6))
            plane.line(to: NSPoint(x: 20.8, y: 1.2))
            plane.line(to: NSPoint(x: 17.6, y: 11.2))
            plane.line(to: NSPoint(x: 14.6, y: 8.6))
            plane.close()
            // the plane sits in front of the screen: clear the screen's outline under it first
            NSGraphicsContext.current?.compositingOperation = .clear
            plane.fill()
            NSGraphicsContext.current?.compositingOperation = .sourceOver
            stroke(plane)
            let fold = NSBezierPath()
            fold.move(to: NSPoint(x: 14.6, y: 8.6))
            fold.line(to: NSPoint(x: 20.8, y: 1.2))
            stroke(fold)
            return true
        }
        img.isTemplate = true
        img.accessibilityDescription = "DeskPilot"
        return img
    }()

    @objc private func togglePause() {
        if paused {
            paused = false
            restartDelay = 2
            startAgent()
        } else {
            paused = true
            if let p = process, p.isRunning { p.terminate() } else { state = "Paused" }
        }
        refresh()
    }

    @objc private func pairOrDisconnect() {
        if let name = pairedPhone { disconnectPhone(name) } else { showPairing() }
    }

    /// Forgets the phone's key on this Mac: it can't reach the Mac any more until it's paired again.
    private func disconnectPhone(_ name: String) {
        guard let path = agentPath() else { return }
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "Disconnect \(name)?"
        alert.informativeText = "\(name) will no longer be able to chat with or see this Mac. "
            + "To use it again, choose Pair a phone and scan the new code."
        alert.addButton(withTitle: "Disconnect")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = ["phones", "--remove", name]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run(); p.waitUntilExit() } catch { return }
        guard p.terminationStatus == 0 else {
            let err = NSAlert()
            err.messageText = "Couldn't disconnect \(name)"
            err.informativeText = "Open the log for details."
            err.runModal()
            return
        }
        pairedPhone = nil
        phoneOpen = false
        // restart so the running agent drops the phone's key right away
        restartDelay = 2
        if let p = process, p.isRunning { p.terminate() } else if !paused { startAgent() }
    }

    @objc private func showPairing() {
        guard let path = agentPath() else { return }
        if pairing == nil {
            pairing = PairWindow(agentPath: path) { [weak self] in
                // a newly paired laptop: (re)start the agent so it connects with the new device token
                guard let self else { return }
                self.restartDelay = 2
                if let p = self.process, p.isRunning { p.terminate() } else { self.startAgent() }
            }
        }
        pairing?.show()
    }

    @objc private func openLog() { NSWorkspace.shared.open(logURL) }

    @objc private func openFolder() { NSWorkspace.shared.open(deskpilotDir) }

    @objc private func toggleLogin() {
        let service = SMAppService.mainApp
        do {
            if service.status == .enabled {
                try service.unregister()
            } else {
                try service.register()
                if service.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems() }
            }
        } catch {
            let alert = NSAlert()
            alert.messageText = "Couldn't change Start at login"
            alert.informativeText = error.localizedDescription
            alert.runModal()
        }
    }

    @objc private func quitApp() {
        quitting = true
        guard let p = process, p.isRunning else {
            NSApp.terminate(nil)
            return
        }
        p.terminate()
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
            NSApp.terminate(nil)
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)  // menu bar only, no Dock icon
app.run()


/// "Pair a phone" window: runs `deskpilot pair --json`, draws the QR code it returns, and reports success.
/// The QR carries a one-time secret and this Mac's public key, so the phone that scans it is end-to-end
/// encrypted with this Mac from its first message.
final class PairWindow: NSObject, NSWindowDelegate {
    private let agentPath: String
    private let onPaired: () -> Void
    private var window: NSWindow!
    private let image = NSImageView()
    private let title = NSTextField(labelWithString: "Pair a phone")
    private let status = NSTextField(wrappingLabelWithString: "")
    private let copyButton = NSButton(title: "Copy link", target: nil, action: nil)
    private var process: Process?
    private var link = ""
    private var buffer = ""

    init(agentPath: String, onPaired: @escaping () -> Void) {
        self.agentPath = agentPath
        self.onPaired = onPaired
        super.init()
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 380, height: 520),
                          styleMask: [.titled, .closable], backing: .buffered, defer: false)
        window.title = "DeskPilot"
        window.isReleasedWhenClosed = false
        window.delegate = self
        title.font = .boldSystemFont(ofSize: 18)
        status.alignment = .center
        status.preferredMaxLayoutWidth = 320
        image.imageScaling = .scaleProportionallyUpOrDown
        copyButton.target = self
        copyButton.action = #selector(copyLink)
        copyButton.isHidden = true
        let stack = NSStackView(views: [title, image, status, copyButton])
        stack.orientation = .vertical
        stack.spacing = 14
        stack.edgeInsets = NSEdgeInsets(top: 24, left: 24, bottom: 24, right: 24)
        image.widthAnchor.constraint(equalToConstant: 280).isActive = true
        image.heightAnchor.constraint(equalToConstant: 280).isActive = true
        window.contentView = stack
    }

    func show() {
        NSApp.activate(ignoringOtherApps: true)
        window.center()
        window.makeKeyAndOrderFront(nil)
        if process == nil { start() }
    }

    private func start() {
        image.image = nil
        copyButton.isHidden = true
        status.stringValue = "Preparing a secure pairing code…"
        let p = Process()
        p.executableURL = URL(fileURLWithPath: agentPath)
        p.arguments = ["pair", "--json"]
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        pipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            guard !data.isEmpty else { return }
            DispatchQueue.main.async { self?.consume(data) }
        }
        p.terminationHandler = { [weak self] _ in DispatchQueue.main.async { self?.process = nil } }
        do {
            try p.run()
            process = p
        } catch {
            status.stringValue = "Couldn't start pairing: \(error.localizedDescription)"
        }
    }

    private func consume(_ data: Data) {
        buffer += String(decoding: data, as: UTF8.self)
        while let nl = buffer.firstIndex(of: "\n") {
            let line = String(buffer[..<nl])
            buffer.removeSubrange(...nl)
            guard let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any],
                  let event = obj["event"] as? String else { continue }
            switch event {
            case "qr":
                link = obj["url"] as? String ?? ""
                image.image = qrImage(link)
                copyButton.isHidden = false
                status.stringValue = "In the DeskPilot app on your phone, tap Pair laptop and scan this code.\n" +
                    "It works once and expires in 10 minutes.\n" +
                    "This Mac works with one phone: a new phone replaces the one paired now."
            case "paired":
                image.image = NSImage(systemSymbolName: "checkmark.seal.fill", accessibilityDescription: "Paired")
                copyButton.isHidden = true
                status.stringValue = "Paired with \(obj["phone"] as? String ?? "your phone") 🔒\nEnd-to-end encrypted."
                onPaired()
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in self?.window.close() }
            case "error":
                image.image = nil
                copyButton.isHidden = true
                status.stringValue = "\(obj["message"] as? String ?? "Pairing failed.")\nClose and choose Pair a phone again."
            default:
                break
            }
        }
    }

    private func qrImage(_ text: String) -> NSImage? {
        guard let f = CIFilter(name: "CIQRCodeGenerator") else { return nil }
        f.setValue(Data(text.utf8), forKey: "inputMessage")
        f.setValue("M", forKey: "inputCorrectionLevel")
        guard let out = f.outputImage?.transformed(by: CGAffineTransform(scaleX: 10, y: 10)) else { return nil }
        let rep = NSCIImageRep(ciImage: out)
        let img = NSImage(size: rep.size)
        img.addRepresentation(rep)
        return img
    }

    @objc private func copyLink() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(link, forType: .string)
        status.stringValue = "Link copied. Paste it in the app (Pair laptop → No camera? Paste the link)."
    }

    func windowWillClose(_ notification: Notification) {
        if let p = process, p.isRunning { p.terminate() }  // the offer simply expires unused
        process = nil
    }
}
