// DeskPilot menu bar app.
//
// Runs the Python agent (`deskpilot run`) as a child process. Because this signed .app is the
// "responsible process", macOS permission prompts (Screen Recording, Automation, files) name
// DeskPilot, and grants belong to DeskPilot rather than to Terminal or whichever app launched it.
import AppKit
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

    private let stateItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let streamItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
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
        menu.addItem(stateItem)
        menu.addItem(streamItem)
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
        if line.contains("remote control: on") {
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
            state = "Reconnecting…"
        } else if line.contains("Not paired") {
            state = "Not paired — run `deskpilot pair`"
        }
    }

    private func agentExited(_ code: Int32) {
        process = nil
        connected = false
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
        let symbol = controlled ? "hand.tap.fill" : streaming ? "eye.circle.fill" : "macbook.and.iphone"
        let image = NSImage(systemSymbolName: symbol, accessibilityDescription: "DeskPilot")
        image?.isTemplate = true
        button.image = image
        button.appearsDisabled = !connected
        button.toolTip = "DeskPilot: \(state)"
        stateItem.title = "DeskPilot: \(state)"
        streamItem.title = controlled ? "● Your Mac is being controlled from your phone" : "● Your screen is being viewed"
        streamItem.isHidden = !streaming
        pauseItem.title = paused ? "Resume agent" : "Pause agent"
    }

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
