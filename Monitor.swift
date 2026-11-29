import SwiftUI
import AppKit

@main struct NativeMonitor: App {
    var body: some Scene {
        Window("Pocket Native Monitor", id: "monitor") {
            MonitorView().preferredColorScheme(.dark).frame(minWidth: 660, minHeight: 560)
        }.defaultSize(width: 900, height: 740)
    }
}

struct MonitorView: View {
    @State private var worker: Process?
    @State private var url = ""
    @State private var token = ""
    @State private var jobs: [[String: Any]] = []
    @State private var roms: [[String: String]] = []
    @State private var checked = Set<String>()
    @State private var settings: [String: Any] = [:]
    @State private var kit = ""
    @State private var embedded = ""
    @State private var folder = ""
    @State private var host = ""
    @State private var port = "2022"
    @State private var user = ""
    @State private var password = ""
    @State private var platform = "muos"
    @State private var destination = ""
    @State private var device = ""
    @State private var enabled = false
    @State private var auto = false
    @State private var busy = false
    @State private var message = ""
    @State private var trust = false
    @State private var pending: [String: Any] = [:]
    @State private var search = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                HStack {
                    Text("Pocket Native Monitor").font(.largeTitle.bold())
                    Spacer()
                    Label(device, systemImage: "externaldrive.connected.to.line.below")
                        .padding(10).glassEffect()
                }
                DisclosureGroup("Handheld connection") {
                    Grid(alignment: .leading) {
                        GridRow { Text("Host"); TextField("IP or hostname", text: $host); Text("Port"); TextField("Port", text: $port).frame(width: 70) }
                        GridRow { Text("User"); TextField("Username", text: $user); Text("Password"); SecureField("Password", text: $password) }
                    }
                    Picker("System", selection: $platform) {
                        Text("muOS").tag("muos"); Text("Other Linux").tag("linux"); Text("Android").tag("android")
                    }.onChange(of: platform) { _, _ in auto = false }
                    if platform != "muos" { TextField("Absolute SFTP destination", text: $destination) }
                    HStack {
                        Button("Detect by IP") { run {
                            let result = try await request("/api/probe-device", ["host": host])
                            let ports = result["ports"] as? [Int] ?? []
                            auto = !ports.isEmpty
                            if ports.count == 1 { port = String(ports[0]) }
                            message = ports.isEmpty ? "No SSH service on ports 22 or 2022." : "SSH ports found: \(ports.map(String.init).joined(separator: ", "))."
                        }}
                        Button(enabled ? "Disconnect" : "Connect") { run {
                            if enabled { _ = try await request("/api/disconnect", [:]); return }
                            guard let number = Int(port) else { message = "Enter a valid port."; return }
                            let same = settings["host"] as? String == host && settings["port"] as? Int == number
                            try await connect(["host": host, "port": number, "username": user, "password": password,
                                "platform": platform, "destination": destination, "detect": auto,
                                "fingerprint": same ? settings["fingerprint"] as? String ?? "" : ""])
                        }}
                    }
                }
                if !message.isEmpty { Text(message).foregroundStyle(.secondary).textSelection(.enabled) }
                GroupBox("Build games") {
                    VStack(alignment: .leading, spacing: 10) {
                        HStack {
                            Text(kit == embedded ? "Pocket Native 0.6.5 included" : URL(filePath: kit).lastPathComponent)
                            Button("Change version") { pick(kitFolder: true) }
                            if kit != embedded { Button("Use included kit") { kit = embedded; save() } }
                        }
                        HStack {
                            Text(folder.isEmpty ? "Choose your ROM folder" : folder).lineLimit(1)
                            Button("Choose ROM folder") { pick(kitFolder: false) }
                        }
                        TextField("Filter ROMs", text: $search)
                        let visible = roms.filter { search.isEmpty || ($0["name"] ?? "").localizedCaseInsensitiveContains(search) }
                        LazyVStack(alignment: .leading) {
                            ForEach(visible, id: \.self) { rom in
                                if let path = rom["path"] {
                                    Toggle(rom["name"] ?? path, isOn: Binding(get: { checked.contains(path) }, set: { if $0 { checked.insert(path) } else { checked.remove(path) } }))
                                }
                            }
                        }
                        HStack {
                            Button("Select visible") { checked.formUnion(visible.compactMap { $0["path"] }) }
                            Button("Clear") { checked.removeAll() }
                            Spacer()
                            Button("Add \(checked.count) to queue") { run {
                                _ = try await request("/api/build", ["roms": roms.compactMap { $0["path"] }.filter { checked.contains($0) }])
                                checked.removeAll()
                            }}.buttonStyle(.glassProminent).disabled(checked.isEmpty)
                        }
                    }.padding(8)
                }
                Text("Queue & history").font(.title2.bold())
                ForEach(jobs.compactMap { $0["key"] as? String }, id: \.self) { key in
                    if let job = jobs.first(where: { $0["key"] as? String == key }) {
                        DisclosureGroup {
                            Text(job["tail"] as? String ?? "").font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                            Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([URL(filePath: key)]) }
                        } label: {
                            HStack {
                                VStack(alignment: .leading) {
                                    Text(job["name"] as? String ?? key).font(.headline)
                                    Text((job["transfer"] as? [String: Any])?["phase"] as? String ?? job["status"] as? String ?? "").foregroundStyle(.secondary)
                                    if let total = job["total"] as? Int, total > 0 { ProgressView(value: Double(job["count"] as? Int ?? 0), total: Double(total)) }
                                }
                                Spacer()
                                if job["ready"] as? Bool == true {
                                    Button("Copy to handheld") { run { _ = try await request("/api/deploy", ["job": key]) } }.disabled(!enabled)
                                }
                            }
                        }
                    }
                }
                Link("Pocket Native by whovian64", destination: URL(string: "https://github.com/whovian64/pocket-native")!).font(.footnote)
            }.padding(26)
        }
        .task { await start() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in worker?.terminate() }
        .alert("Trust this handheld?", isPresented: $trust) {
            Button("Cancel", role: .cancel) { pending = [:] }
            Button("Trust and connect") { run { let payload = pending; pending = [:]; try await connect(payload) } }
        } message: { Text("First connection to \(host):\(port). Verify this key against your handheld before trusting it.\n\(pending["fingerprint"] as? String ?? "")") }
    }

    func run(_ action: @escaping () async throws -> Void) {
        guard !busy else { return }
        busy = true
        message = ""
        Task { defer { busy = false }; do { try await action() } catch { message = error.localizedDescription } }
    }

    func request(_ path: String, _ payload: [String: Any]? = nil) async throws -> [String: Any] {
        guard let endpoint = URL(string: url + path), !url.isEmpty else { throw CocoaError(.fileNoSuchFile) }
        var req = URLRequest(url: endpoint, timeoutInterval: 55)
        if var payload {
            payload["token"] = token
            req.httpMethod = "POST"
            req.setValue(url, forHTTPHeaderField: "Origin")
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: payload)
        }
        let (data, response) = try await URLSession.shared.data(for: req)
        let result = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
        if (response as? HTTPURLResponse)?.statusCode ?? 500 >= 400, result["confirmation"] as? Bool != true {
            throw NSError(domain: "PocketNative", code: 1, userInfo: [NSLocalizedDescriptionKey: result["error"] as? String ?? "Request failed"])
        }
        return result
    }

    func connect(_ payload: [String: Any]) async throws {
        let result = try await request("/api/connect", payload)
        if result["confirmation"] as? Bool == true {
            pending = payload; pending["fingerprint"] = result["fingerprint"]; trust = true
        } else if result["setup_required"] as? Bool == true {
            auto = false; message = "Select the handheld system and destination, then connect again."
        } else {
            auto = false; password = ""
            settings = try await request("/api/options")["device"] as? [String: Any] ?? [:]
        }
    }

    func pick(kitFolder: Bool) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        if panel.runModal() == .OK, let path = panel.url?.path { if kitFolder { kit = path } else { folder = path }; save() }
    }

    func save() {
        guard !kit.isEmpty, !folder.isEmpty else { return }
        run { _ = try await request("/api/folders", ["kit": kit, "rom_folder": folder]); try await loadOptions() }
    }

    func loadOptions(initial: Bool = false) async throws {
        let result = try await request("/api/options")
        token = result["token"] as? String ?? ""
        folder = result["rom_folder"] as? String ?? ""
        kit = result["kit"] as? String ?? ""
        embedded = result["bundled_kit"] as? String ?? ""
        roms = result["roms"] as? [[String: String]] ?? []
        checked.formIntersection(roms.compactMap { $0["path"] })
        if initial {
            settings = result["device"] as? [String: Any] ?? [:]
            host = settings["host"] as? String ?? ""
            port = String(settings["port"] as? Int ?? 2022)
            user = settings["username"] as? String ?? ""
            platform = settings["platform"] as? String ?? "muos"
            destination = settings["destination"] as? String ?? ""
        }
    }

    func start() async {
        do {
            if worker == nil {
                let number = Int.random(in: 49152...65535)
                url = "http://127.0.0.1:\(number)"
                let process = Process()
                process.executableURL = Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/worker/worker")
                process.environment = ProcessInfo.processInfo.environment.merging(["PN_MONITOR_PORT": String(number)]) { _, new in new }
                process.standardOutput = FileHandle.nullDevice
                process.standardError = FileHandle.nullDevice
                try process.run()
                worker = process
                for _ in 0..<50 {
                    if (try? await request("/api/options")) != nil { break }
                    try await Task.sleep(for: .milliseconds(200))
                }
            }
            try await loadOptions(initial: true)
            while !Task.isCancelled {
                if let result = try? await request("/api/progress") {
                    jobs = result["jobs"] as? [[String: Any]] ?? []
                    enabled = result["device_enabled"] as? Bool ?? false
                    device = result["connected"] as? Bool == true ? "\(result["device_name"] ?? "Handheld") via SFTP" : "Disconnected"
                }
                try await Task.sleep(for: .seconds(2))
            }
        } catch is CancellationError {} catch { message = error.localizedDescription }
    }
}
