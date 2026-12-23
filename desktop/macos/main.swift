// Lapwing menu bar app.
//
// Runs the Python agent (`lapwing run`) as a child process. Because this signed .app is the
// "responsible process", macOS permission prompts (Screen Recording, Automation, files) name
// Lapwing, and grants belong to Lapwing rather than to Terminal or whichever app launched it.
import AppKit
import CoreImage
import IOKit.ps
import IOKit.pwr_mgt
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
    // invites (deskpilot_agent/guests.py): who is watching now; a bar shows it with Stop
    private var guests: [String] = [] { didSet { refresh(); guestBar.show(guests) } }
    private let guestBar = GuestBar()
    // privacy curtain (deskpilot_agent/curtain.py): black screen here, the phone sees the real one
    private let curtain = PrivacyCurtain()
    private let guestItem = NSMenuItem(title: "", action: #selector(stopGuests), keyEquivalent: "")
    private var shownPairingOnce = false
    private var shownModelsOnce = false  // a new Mac with no AI key: open the panel's models page once per launch
    private var pairing: PairWindow?

    private let stateItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let streamItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let phoneItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    // "Pair a phone…" when none is paired, "Disconnect <phone>…" when one is (one phone per Mac)
    private let pairItem = NSMenuItem(title: "Pair a phone…", action: #selector(pairOrDisconnect), keyEquivalent: "")
    private var pairedPhone: String? { didSet { refresh() } }  // the phone paired with this Mac
    private var phoneOpen = false { didSet { refresh() } }  // its Lapwing app is open right now
    private let pauseItem = NSMenuItem(title: "Pause agent", action: #selector(togglePause), keyEquivalent: "")
    private let loginItem = NSMenuItem(title: "Start at login", action: #selector(toggleLogin), keyEquivalent: "")
    private let awakeItem = NSMenuItem(title: "Keep Mac awake", action: #selector(toggleAwake), keyEquivalent: "")
    private var caffeinate: Process?
    private let chargingItem = NSMenuItem(title: "Stay reachable while charging", action: #selector(toggleCharging),
                                          keyEquivalent: "")
    private let charging = ChargingAwake()
    private var agentHandlesSleep = false  // the agent said "sleep signals ready"
    private var rootPort: io_connect_t = 0
    private var powerPort: IONotificationPortRef?
    private var powerNotifier: io_object_t = 0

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
        guestItem.target = self
        guestItem.isHidden = true
        menu.addItem(guestItem)
        menu.addItem(.separator())
        pairItem.target = self
        menu.addItem(pairItem)
        menu.addItem(.separator())
        for item in [item("Permissions…", #selector(openPermissions)), item("Open Lapwing panel…", #selector(openPanel))] {
            item.target = self
            menu.addItem(item)
        }
        menu.addItem(.separator())
        for item in [pauseItem, item("Open log", #selector(openLog)), item("Open settings folder", #selector(openFolder))] {
            item.target = self
            menu.addItem(item)
        }
        menu.addItem(.separator())
        loginItem.target = self
        menu.addItem(loginItem)
        awakeItem.target = self
        awakeItem.toolTip = "Stops the Mac sleeping while Lapwing runs, so your phone can always reach it. "
            + "The display can still turn off. Closing the lid on battery still sleeps."
        menu.addItem(awakeItem)
        chargingItem.target = self
        chargingItem.toolTip = "On the charger, the Mac stays awake even with the lid closed, so your phone can "
            + "always reach it. On battery it sleeps as usual. Asks for your admin password to turn on or off."
        menu.addItem(chargingItem)
        menu.addItem(.separator())
        let quit = item("Quit Lapwing", #selector(quitApp))
        quit.keyEquivalent = "q"
        menu.addItem(quit)
        statusItem.menu = menu
        UserDefaults.standard.register(defaults: ["keepAwake": true])
        setKeepAwake(UserDefaults.standard.bool(forKey: "keepAwake"))
        charging.onChange = { [weak self] in self?.refresh() }
        charging.start()
        watchSleep()
        refresh()
        // SIGTERM (pkill, logout, rebuild) → shut the agent down too instead of orphaning it
        signal(SIGTERM, SIG_IGN)
        termSource.setEventHandler { [weak self] in self?.quitApp() }
        termSource.resume()
        startAgent()
    }

    private let termSource = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)

    func applicationWillTerminate(_ notification: Notification) {
        if curtain.isOn { _ = curtain.lockAndLift() }
        if let p = process, p.isRunning { kill(p.processIdentifier, SIGKILL) }
        caffeinate?.terminate()
        charging.stop()  // never leave sleep disabled behind us
    }

    // MARK: sleep and wake

    /// Tells the agent when the Mac is about to sleep (SIGUSR1) and when it is fully awake again (SIGUSR2), so
    /// phones show "Asleep" with a Wake button instead of "Offline" (see deskpilot_agent/sleepwatch.py). Dark
    /// wakes, when the Mac briefly checks in with the screen off, deliberately send nothing.
    private func watchSleep() {
        NSWorkspace.shared.notificationCenter.addObserver(
            self, selector: #selector(didWake), name: NSWorkspace.didWakeNotification, object: nil)
        // IOKit rather than NSWorkspace for "will sleep": it lets us hold the sleep for a moment, so the agent's
        // "asleep" reaches the server before the network goes down
        let ctx = Unmanaged.passUnretained(self).toOpaque()
        rootPort = IORegisterForSystemPower(ctx, &powerPort, { ctx, _, type, arg in
            guard let ctx else { return }
            Unmanaged<AppDelegate>.fromOpaque(ctx).takeUnretainedValue().power(type, arg)
        }, &powerNotifier)
        if rootPort != 0, let port = powerPort {
            CFRunLoopAddSource(CFRunLoopGetMain(), IONotificationPortGetRunLoopSource(port).takeUnretainedValue(),
                               .commonModes)
        }
    }

    private static let canSystemSleep: UInt32 = 0xe000_0270  // kIOMessageCanSystemSleep
    private static let systemWillSleep: UInt32 = 0xe000_0280  // kIOMessageSystemWillSleep

    private func power(_ type: UInt32, _ arg: UnsafeMutableRawPointer?) {
        let id = Int(bitPattern: arg)
        switch type {
        case Self.canSystemSleep:
            IOAllowPowerChange(rootPort, id)
        case Self.systemWillSleep:
            signalAgent(SIGUSR1)
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [self] in IOAllowPowerChange(rootPort, id) }
        default:
            break
        }
    }

    @objc private func didWake(_ n: Notification) { signalAgent(SIGUSR2) }

    /// Only once the agent said it handles these: unhandled, SIGUSR1/2 would end its process.
    private func signalAgent(_ sig: Int32) {
        if agentHandlesSleep, let p = process, p.isRunning { kill(p.processIdentifier, sig) }
    }

    @objc private func toggleCharging() {
        charging.setEnabled(!charging.enabled)
        refresh()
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

    /// A developer build names the checkout's agent (DPAgentPath, see build.sh); the downloadable app
    /// carries its own in Contents/Resources/agent (see packaging/macos/build.sh).
    private func agentPath() -> String? {
        if let dev = Bundle.main.object(forInfoDictionaryKey: "DPAgentPath") as? String { return dev }
        let bundled = Bundle.main.resourceURL?.appendingPathComponent("agent/lapwing").path
        return bundled.flatMap { FileManager.default.isExecutableFile(atPath: $0) ? $0 : nil }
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
        env["LAPWING_CURTAIN"] = "1"  // this app draws the privacy curtain for the agent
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

    /// A line of the app's own in the agent's log.
    private func note(_ text: String) {
        guard !text.isEmpty else { return }
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd HH:mm:ss,SSS"
        logHandle?.write(Data("\(f.string(from: Date())) INFO menubar: \(text)\n".utf8))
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
        if line.hasSuffix("privacy curtain: on") {
            curtain.show()
            note(curtain.blocking ? "privacy curtain shown"
                 : "privacy curtain shown, but the keyboard and mouse here are NOT blocked (no Accessibility permission)")
        } else if line.hasSuffix("privacy curtain: off") {
            note(curtain.hide())
        } else if line.contains("no AI model is set up") {
            if !shownModelsOnce {
                shownModelsOnce = true
                launchPanel(page: "models")
            }
        } else if line.contains("sleep signals ready") {
            agentHandlesSleep = true
        } else if let r = line.range(of: "paired phones: ") {
            let name = String(line[r.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
            pairedPhone = name == "none yet" ? nil : name
        } else if line.contains("phone connected: ") {
            phoneOpen = true  // only logged for the paired phone (see runtime.py _presence)
        } else if line.contains("phone disconnected: ") {
            phoneOpen = false
        } else if let r = line.range(of: "guest watching: ") {
            let name = String(line[r.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
            if !guests.contains(name) { guests.append(name) }
        } else if let r = line.range(of: "guest left: ") {
            let rest = String(line[r.upperBound...])
            let name = (rest.range(of: " (").map { String(rest[..<$0.lowerBound]) } ?? rest)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guests.removeAll { $0 == name }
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
        if curtain.isOn {  // never leave a curtained Mac unlocked: lock, then lift
            note("privacy curtain: the agent stopped; locking the Mac")
            note(curtain.lockAndLift())
        }
        process = nil
        agentHandlesSleep = false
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
        // idle: Lapwing's own outline mark; while someone watches or controls the Mac, a status sign
        if !guests.isEmpty {
            // a guest is watching: a red mark nobody can miss
            let red = NSImage.SymbolConfiguration(paletteColors: [.systemRed])
            button.image = NSImage(systemSymbolName: "eye.circle.fill", accessibilityDescription: "Lapwing: a guest is watching")?
                .withSymbolConfiguration(red)
        } else {
            let image = controlled ? NSImage(systemSymbolName: "hand.tap.fill", accessibilityDescription: "Lapwing")
                : streaming ? NSImage(systemSymbolName: "eye.circle.fill", accessibilityDescription: "Lapwing")
                : Self.menuBarMark
            image?.isTemplate = true
            button.image = image
        }
        guestItem.isHidden = guests.isEmpty
        guestItem.title = "Stop \(guests.joined(separator: ", ")) watching"

        button.appearsDisabled = !connected
        button.toolTip = "Lapwing: \(state)"
        stateItem.title = "Lapwing: \(state)"
        streamItem.title = controlled ? "● Your Mac is being controlled from your phone" : "● Your screen is being viewed"
        streamItem.isHidden = !streaming
        if let name = pairedPhone {
            phoneItem.title = phoneOpen && connected ? "📱 \(name) · connected now" : "📱 \(name) · paired (app not open)"
        }
        phoneItem.isHidden = pairedPhone == nil
        pairItem.title = pairedPhone.map { "Disconnect \($0)…" } ?? "Pair a phone…"
        pauseItem.title = paused ? "Resume agent" : "Pause agent"
        chargingItem.state = charging.enabled ? .on : .off
        chargingItem.title = charging.holding ? "Stay reachable while charging (awake now)"
            : "Stay reachable while charging"
    }

    /// The Lapwing mark as a menu bar template image: a paper plane taking off from a laptop, in
    /// outline (design/icon/lapwing-menubar.svg). Drawn as vectors so it's sharp on every display.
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
        img.accessibilityDescription = "Lapwing"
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

    /// The Stop in the menu or on the bar: the agent ends every invite's session (it checks this file).
    @objc func stopGuests() {
        FileManager.default.createFile(atPath: deskpilotDir.appendingPathComponent("guests.stop").path, contents: Data())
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

    @objc private func openPermissions() { launchPanel(page: "permissions") }

    @objc private func openPanel() { launchPanel(page: nil) }

    /// The control panel (desktop/panel, Electron) from the same checkout as the agent:
    /// <desktop>/.venv/bin/lapwing → <desktop>/panel. A panel already open just shows the page.
    /// The downloadable app carries the panel as Contents/Resources/Lapwing Panel.app.
    private func launchPanel(page: String?) {
        if let bundled = Bundle.main.resourceURL?.appendingPathComponent("Lapwing Panel.app"),
           FileManager.default.fileExists(atPath: bundled.path) {
            let p = Process()
            p.executableURL = bundled.appendingPathComponent("Contents/MacOS/Electron")
            p.arguments = page.map { ["--page=\($0)"] } ?? []
            p.standardOutput = FileHandle.nullDevice
            p.standardError = FileHandle.nullDevice
            try? p.run()
            return
        }
        guard let agent = agentPath() else { return }
        let desktop = URL(fileURLWithPath: agent).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent()
        let panel = desktop.appendingPathComponent("panel")
        let electron = panel.appendingPathComponent("node_modules/electron/dist/Electron.app/Contents/MacOS/Electron")
        guard FileManager.default.isExecutableFile(atPath: electron.path) else {
            let alert = NSAlert()
            alert.messageText = "The Lapwing panel isn't installed"
            alert.informativeText = "Run `npm install` in \(panel.path), then try again."
            alert.runModal()
            return
        }
        let p = Process()
        p.executableURL = electron
        p.arguments = [panel.path] + (page.map { ["--page=\($0)"] } ?? [])
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try? p.run()
    }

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


/// "Pair a phone" window: runs `lapwing pair --json`, draws the QR code it returns, and reports success.
/// The QR carries a one-time secret and this Mac's public key, so the phone that scans it is end-to-end
/// encrypted with this Mac from its first message.
/// "<name> is watching your screen · Stop": always on top, on every Space, top centre of the main display, while a
/// guest (an invite) is in. Stop writes ~/.deskpilot/guests.stop, which the agent acts on within 2 seconds.
final class GuestBar: NSObject {
    private var panel: NSPanel?
    private let label = NSTextField(labelWithString: "")

    func show(_ names: [String]) {
        if names.isEmpty {
            panel?.orderOut(nil)
            return
        }
        let p = panel ?? make()
        label.stringValue = "\(names.joined(separator: ", ")) \(names.count == 1 ? "is" : "are") watching your screen"
        p.contentView?.layoutSubtreeIfNeeded()
        let size = p.contentView?.fittingSize ?? NSSize(width: 360, height: 40)
        if let screen = NSScreen.main {
            let f = screen.visibleFrame
            p.setFrame(NSRect(x: f.midX - size.width / 2, y: f.maxY - size.height - 8, width: size.width,
                              height: size.height), display: true)
        }
        p.orderFrontRegardless()
    }

    private func make() -> NSPanel {
        let p = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 360, height: 40),
                        styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
        p.level = .statusBar
        p.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary]
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = true
        let box = NSVisualEffectView()
        box.material = .hudWindow
        box.state = .active
        box.wantsLayer = true
        box.layer?.cornerRadius = 12
        let dot = NSTextField(labelWithString: "●")
        dot.textColor = .systemRed
        label.font = .systemFont(ofSize: 13, weight: .semibold)
        let stop = NSButton(title: "Stop", target: NSApp.delegate, action: #selector(AppDelegate.stopGuests))
        stop.bezelStyle = .rounded
        let row = NSStackView(views: [dot, label, stop])
        row.spacing = 10
        row.edgeInsets = NSEdgeInsets(top: 6, left: 14, bottom: 6, right: 8)
        row.translatesAutoresizingMaskIntoConstraints = false
        box.addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: box.leadingAnchor), row.trailingAnchor.constraint(equalTo: box.trailingAnchor),
            row.topAnchor.constraint(equalTo: box.topAnchor), row.bottomAnchor.constraint(equalTo: box.bottomAnchor),
        ])
        p.contentView = box
        panel = p
        return p
    }
}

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
        window.title = "Lapwing"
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
                status.stringValue = "In the Lapwing app on your phone, tap Pair laptop and scan this code.\n" +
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

/// "Stay reachable while charging": on the charger the Mac never sleeps, not even with the lid closed, so the
/// phone can always reach it; on battery it sleeps as usual, because a closed Mac in a bag must not stay awake.
/// `pmset -a disablesleep` needs root, so turning the option on installs a sudoers rule (admin password once)
/// allowing exactly `pmset -a disablesleep 0` and `pmset -a disablesleep 1`; turning it off removes the rule.
final class ChargingAwake {
    static let rule = "/etc/sudoers.d/lapwing-pmset"
    private static let key = "stayReachableCharging"
    private var source: CFRunLoopSource?
    private(set) var holding = false  // sleep is disabled right now
    var onChange: (() -> Void)?

    var installed: Bool { FileManager.default.fileExists(atPath: Self.rule) }
    var enabled: Bool { UserDefaults.standard.bool(forKey: Self.key) && installed }

    func start() {
        // a crash or SIGKILL can leave sleep disabled: always start from "sleep allowed", then decide
        if installed { setDisableSleep(false) }
        let ctx = Unmanaged.passUnretained(self).toOpaque()
        if let src = IOPSNotificationCreateRunLoopSource({ ctx in
            guard let ctx else { return }
            Unmanaged<ChargingAwake>.fromOpaque(ctx).takeUnretainedValue().apply()
        }, ctx)?.takeRetainedValue() {
            CFRunLoopAddSource(CFRunLoopGetMain(), src, .defaultMode)
            source = src
        }
        apply()
    }

    func stop() {
        if installed { setDisableSleep(false) }
        holding = false
    }

    /// Turn the option on or off; adding or removing the sudoers rule asks for the admin password.
    func setEnabled(_ on: Bool) {
        if on, !installed {
            guard let script = installScript(), runAsAdmin(script) else { return }
        }
        if !on {
            stop()
            if installed { _ = runAsAdmin("/bin/rm -f \(Self.rule)") }
        }
        UserDefaults.standard.set(on, forKey: Self.key)
        apply()
    }

    static func onCharger() -> Bool {
        guard let info = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let type = IOPSGetProvidingPowerSourceType(info)?.takeUnretainedValue() else { return false }
        return (type as String) == kIOPMACPowerKey
    }

    /// Called on every power source change (plugged in, unplugged).
    func apply() {
        let want = enabled && Self.onCharger()
        if want != holding {
            setDisableSleep(want)
            holding = want
            NSLog("Lapwing: sleep %@ (%@)", want ? "disabled" : "allowed", want ? "on charger" : "on battery or off")
        }
        onChange?()
    }

    private func setDisableSleep(_ on: Bool) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/sudo")
        p.arguments = ["-n", "/usr/bin/pmset", "-a", "disablesleep", on ? "1" : "0"]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try? p.run()
        p.waitUntilExit()
    }

    private func installScript() -> String? {
        let user = NSUserName()
        guard !user.isEmpty, user.allSatisfy({ $0.isLetter || $0.isNumber || "._-".contains($0) }) else { return nil }
        let line = "\(user) ALL=(root) NOPASSWD: /usr/bin/pmset -a disablesleep 0, /usr/bin/pmset -a disablesleep 1"
        return "t=$(/usr/bin/mktemp) && /bin/echo '\(line)' > \"$t\" && /usr/sbin/visudo -cf \"$t\" "
            + "&& /usr/bin/install -m 0440 -o root -g wheel \"$t\" \(Self.rule); r=$?; /bin/rm -f \"$t\"; exit $r"
    }

    private func runAsAdmin(_ shell: String) -> Bool {
        let quoted = shell.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
        let src = "do shell script \"\(quoted)\" with administrator privileges "
            + "with prompt \"Lapwing needs your password to keep this Mac awake while it is charging.\""
        var error: NSDictionary?
        NSAppleScript(source: src)?.executeAndReturnError(&error)
        if let error { NSLog("Lapwing: admin step failed: %@", error) }
        return error == nil
    }
}

/// The privacy curtain: a black panel over every screen that screen capture leaves out (`sharingType = .none`, so
/// the phone still sees the real screen), and an event tap that drops the Mac's own keyboard and mouse while letting
/// software input (Lapwing's take-over and the agent) through. Esc held 3 s at the Mac locks it and lifts the
/// curtain, so nobody is ever stuck in front of a black screen. If this app hangs, macOS switches the tap off by
/// itself and the keyboard comes back.
final class PrivacyCurtain: NSObject {
    static let holdSeconds: TimeInterval = 3
    static let text = "This computer is being used remotely with Lapwing."

    private(set) var isOn = false
    private(set) var blocking = false
    private var panels: [NSPanel] = []
    private var tap: CFMachPort?
    private var tapSource: CFRunLoopSource?
    private var timer: Timer?
    private var escDownAt: Date?
    private var blocked = 0, passed = 0

    func show() {
        guard !isOn else { return }
        isOn = true
        blocked = 0
        passed = 0
        cover()
        NotificationCenter.default.addObserver(self, selector: #selector(screensChanged),
                                               name: NSApplication.didChangeScreenParametersNotification, object: nil)
        startTap()
        timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in self?.tick() }
    }

    /// Takes it down; returns a line for the log.
    @discardableResult
    func hide() -> String {
        guard isOn else { return "" }
        isOn = false
        timer?.invalidate()
        timer = nil
        stopTap()
        NotificationCenter.default.removeObserver(self, name: NSApplication.didChangeScreenParametersNotification,
                                                  object: nil)
        panels.forEach { $0.orderOut(nil) }
        panels = []
        escDownAt = nil
        return "privacy curtain lifted (blocked \(blocked) keyboard/mouse events at the Mac, let \(passed) from Lapwing through)"
    }

    /// Lock the Mac, then lift the curtain.
    func lockAndLift() -> String {
        let locked = Self.lockMac()
        return hide() + (locked ? "; the Mac is locked" : "; the Mac did not confirm the lock")
    }

    // MARK: panels

    @objc private func screensChanged() {
        guard isOn else { return }
        panels.forEach { $0.orderOut(nil) }
        panels = []
        cover()
    }

    private func cover() {
        for screen in NSScreen.screens {
            let p = NSPanel(contentRect: screen.frame, styleMask: [.borderless, .nonactivatingPanel],
                            backing: .buffered, defer: false)
            p.sharingType = .none  // left out of screen capture: the phone sees what is underneath
            p.level = NSWindow.Level(rawValue: Int(CGShieldingWindowLevel()))
            p.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
            p.ignoresMouseEvents = true  // Lapwing's clicks reach the apps underneath
            p.hidesOnDeactivate = false
            p.isOpaque = true
            p.backgroundColor = .black
            p.hasShadow = false
            p.setFrame(screen.frame, display: false)
            let label = NSTextField(labelWithString: Self.text)
            label.textColor = NSColor(white: 0.55, alpha: 1)
            label.font = .systemFont(ofSize: 15, weight: .medium)
            label.translatesAutoresizingMaskIntoConstraints = false
            let view = NSView()
            view.addSubview(label)
            NSLayoutConstraint.activate([label.centerXAnchor.constraint(equalTo: view.centerXAnchor),
                                         label.centerYAnchor.constraint(equalTo: view.centerYAnchor)])
            p.contentView = view
            p.orderFrontRegardless()
            panels.append(p)
        }
    }

    private func tick() {
        panels.forEach { $0.orderFrontRegardless() }  // stay above anything that tries to come forward
        if let t = tap, !CGEvent.tapIsEnabled(tap: t) { CGEvent.tapEnable(tap: t, enable: true) }
        if let down = escDownAt, Date().timeIntervalSince(down) >= Self.holdSeconds { escape() }
    }

    private func escape() {
        escDownAt = nil
        _ = Self.lockMac()
        hide()
        // the agent tells the phone (curtain.py checks this file every second)
        FileManager.default.createFile(atPath: deskpilotDir.appendingPathComponent("curtain.escape").path,
                                       contents: Data())
    }

    // MARK: input

    private func startTap() {
        let types: [CGEventType] = [.keyDown, .keyUp, .flagsChanged, .leftMouseDown, .leftMouseUp, .rightMouseDown,
                                    .rightMouseUp, .otherMouseDown, .otherMouseUp, .mouseMoved, .leftMouseDragged,
                                    .rightMouseDragged, .otherMouseDragged, .scrollWheel]
        var mask = types.reduce(CGEventMask(0)) { $0 | (CGEventMask(1) << $1.rawValue) }
        mask |= CGEventMask(1) << 14  // NX_SYSDEFINED: media and brightness keys
        let me = Unmanaged.passUnretained(self).toOpaque()
        guard let t = CGEvent.tapCreate(tap: .cghidEventTap, place: .headInsertEventTap, options: .defaultTap,
                                        eventsOfInterest: mask, callback: { _, type, event, ctx in
            guard let ctx else { return Unmanaged.passUnretained(event) }
            return Unmanaged<PrivacyCurtain>.fromOpaque(ctx).takeUnretainedValue().filter(type, event)
        }, userInfo: me) else {
            blocking = false
            return
        }
        tap = t
        tapSource = CFMachPortCreateRunLoopSource(nil, t, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), tapSource, .commonModes)
        CGEvent.tapEnable(tap: t, enable: true)
        blocking = true
    }

    private func stopTap() {
        if let t = tap { CGEvent.tapEnable(tap: t, enable: false) }
        if let s = tapSource { CFRunLoopRemoveSource(CFRunLoopGetMain(), s, .commonModes) }
        tap = nil
        tapSource = nil
        blocking = false
    }

    fileprivate func filter(_ type: CGEventType, _ event: CGEvent) -> Unmanaged<CGEvent>? {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            if isOn, let t = tap { CGEvent.tapEnable(tap: t, enable: true) }
            return Unmanaged.passUnretained(event)
        }
        guard isOn else { return Unmanaged.passUnretained(event) }
        // Events posted by software carry the poster's process id; the Mac's own keyboard and mouse carry 0.
        if event.getIntegerValueField(.eventSourceUnixProcessID) != 0 {
            passed += 1
            return Unmanaged.passUnretained(event)
        }
        if (type == .keyDown || type == .keyUp) && event.getIntegerValueField(.keyboardEventKeycode) == 53 {  // Esc
            if type == .keyUp {
                escDownAt = nil
            } else if escDownAt == nil {
                escDownAt = Date()
            }
        }
        blocked += 1
        return nil
    }

    // MARK: locking

    /// ⌃⌘Q (posted by this app, so the tap lets it through), then display sleep as a fallback.
    static func lockMac() -> Bool {
        let src = CGEventSource(stateID: .hidSystemState)
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: src, virtualKey: 12, keyDown: down)  // Q
            e?.flags = [.maskControl, .maskCommand]
            e?.post(tap: .cghidEventTap)
        }
        if waitLocked(2) { return true }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/pmset")
        p.arguments = ["displaysleepnow"]
        try? p.run()
        p.waitUntilExit()
        return waitLocked(2)
    }

    private static func waitLocked(_ seconds: Double) -> Bool {
        let end = Date().addingTimeInterval(seconds)
        repeat {
            if let d = CGSessionCopyCurrentDictionary() as? [String: Any], d["CGSSessionScreenIsLocked"] as? Bool == true {
                return true
            }
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        } while Date() < end
        return false
    }
}
