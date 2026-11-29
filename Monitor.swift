import SwiftUI
import AppKit

@main struct NativeMonitor: App {
    var body: some Scene {
        Window("Pocket Native Monitor", id: "monitor") {
            MonitorView().preferredColorScheme(.dark).frame(minWidth: 760, minHeight: 550)
        }.defaultSize(width: 970, height: 670)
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

    @State private var connectionOpen = false
    @State private var online = false
    @State private var profiles: [[String: Any]] = []

    private func tr(_ text: String) -> String {
        if text.hasPrefix("Copiando ROM · ") {
            return text.replacingOccurrences(of: "Copiando ROM", with: "Copying ROM").replacingOccurrences(of: " de ", with: " of ")
        }
        return Self.translations[text] ?? text
    }
    @AppStorage("pendingROMPaths") private var pendingROMPaths = "[]"

    private var queuedROMs: [String] {
        (try? JSONDecoder().decode([String].self, from: Data(pendingROMPaths.utf8))) ?? []
    }

    private func saveQueue(_ paths: [String]) {
        if let data = try? JSONEncoder().encode(paths) {
            pendingROMPaths = String(decoding: data, as: UTF8.self)
        }
    }

    private var selectedROMs: [String] {
        roms.compactMap { $0["path"] }.filter { checked.contains($0) }
    }

    private var buildBatch: [String] {
        queuedROMs.isEmpty ? selectedROMs : queuedROMs
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                Image(systemName: "gamecontroller.fill").font(.title2)
                    .frame(width: 44, height: 44)
                    .foregroundStyle(Color.accentColor)
                    .background(Color.accentColor.opacity(0.12), in: RoundedRectangle(cornerRadius: 13))
                Text("Pocket Native Monitor").font(.title2.bold())
                Spacer()
                Button {
                    connectionOpen = true
                } label: {
                    Label(device.isEmpty ? "Connect handheld" : device, systemImage: online ? "checkmark.circle.fill" : "externaldrive.connected.to.line.below")
                        .padding(.horizontal, 4)
                }.buttonStyle(.glass)
                .accessibilityHint("Opens SFTP connection settings")
            }.padding(22)
            Divider()
            if !message.isEmpty {
                HStack(alignment: .firstTextBaseline) {
                    Image(systemName: "info.circle")
                    Text(message).textSelection(.enabled)
                    Spacer()
                    Button("Dismiss", systemImage: "xmark") { message = "" }.labelStyle(.iconOnly).buttonStyle(.borderless)
                }.foregroundStyle(.secondary).padding(.horizontal, 22).padding(.vertical, 10)
                Divider()
            }
            HStack(spacing: 0) {
                library.frame(minWidth: 340, idealWidth: 440, maxWidth: .infinity)
                Divider()
                queue.frame(minWidth: 340, maxWidth: .infinity)
            }
            Divider()
            HStack {
                Link("Pocket Native by whovian64", destination: URL(string: "https://github.com/whovian64/pocket-native")!)
                Spacer()
                if busy { ProgressView().controlSize(.small).accessibilityLabel("Working") }
                Text(kit == embedded && !kit.isEmpty ? "Kit 0.6.5 included" : URL(filePath: kit).lastPathComponent)
                    .foregroundStyle(.secondary)
            }.font(.footnote).padding(.horizontal, 22).padding(.vertical, 10)
        }
        .tint(Color(red: 0.40, green: 0.74, blue: 0.99))
        .sheet(isPresented: $connectionOpen) {
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Text("Handheld connection").font(.title2.bold())
                    Spacer()
                    Button("Done") { connectionOpen = false }.keyboardShortcut(.cancelAction)
                }
                if !profiles.isEmpty {
                    Menu("Saved handhelds") {
                        ForEach(profiles.compactMap { $0["id"] as? String }, id: \.self) { id in
                            if let profile = profiles.first(where: { $0["id"] as? String == id }) {
                                Button("\(profile["name"] as? String ?? id) · \(profile["host"] as? String ?? "")") {
                                    useProfile(profile)
                                }
                            }
                        }
                    }.disabled(busy)
                }
                Text("Use the IP address or network name shown on your handheld.").foregroundStyle(.secondary)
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
                            message = ports.isEmpty ? "No SSH service on ports 22 or 2022." : "SSH ports found: " + ports.map(String.init).joined(separator: ", ")
                        }}
                        if enabled {
                            Button("Disconnect") { run { _ = try await request("/api/disconnect", [:]) } }
                        }
                        Button("Connect") { run {
                            guard let number = Int(port) else { message = "Enter a valid port."; return }
                            let trusted = ([settings] + profiles).first {
                                ($0["host"] as? String)?.lowercased() == host.trimmingCharacters(in: .whitespaces).lowercased() && $0["port"] as? Int == number
                            }
                            try await connect(["host": host, "port": number, "username": user, "password": password,
                                "platform": platform, "destination": destination, "detect": auto,
                                "fingerprint": trusted?["fingerprint"] as? String ?? ""])
                        }}
                    }
                if !message.isEmpty { Text(message).foregroundStyle(.secondary).textSelection(.enabled) }
            }.padding(24).frame(width: 560)
            .alert("Trust this handheld?", isPresented: $trust) {
                Button("Cancel", role: .cancel) { pending = [:] }
                Button("Trust and connect") { run { let payload = pending; pending = [:]; try await connect(payload) } }
            } message: {
                Text("Verify this key against your handheld before trusting it." + "\n" + (pending["fingerprint"] as? String ?? ""))
            }
        }
        .task { await start() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in worker?.terminate() }
    }

    private var visibleROMs: [[String: String]] {
        roms.filter { search.isEmpty || ($0["name"] ?? "").localizedCaseInsensitiveContains(search) }
    }

    private var library: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("ROM library").font(.title3.bold())
                Spacer()
                Menu("Kit") {
                    Button("Change kit version…") { pick(kitFolder: true) }
                    if kit != embedded { Button("Use included kit") { kit = embedded; save() } }
                }.menuStyle(.borderlessButton).fixedSize()
            }
            if folder.isEmpty {
                ContentUnavailableView {
                    Label("Choose a ROM folder", systemImage: "folder")
                } description: {
                    Text("Select the folder with your Nintendo 3DS ROMs to start a build.")
                } actions: {
                    Button("Choose ROM folder…") { pick(kitFolder: false) }.buttonStyle(.glassProminent)
                }
            } else {
                HStack {
                    Label(URL(filePath: folder).lastPathComponent, systemImage: "folder")
                        .lineLimit(1).help(folder)
                    Spacer()
                    Button("Change folder…") { pick(kitFolder: false) }
                }
                TextField("Filter ROMs", text: $search).textFieldStyle(.roundedBorder)
                if visibleROMs.isEmpty {
                    ContentUnavailableView(roms.isEmpty ? "No supported ROMs" : "No matching ROMs", systemImage: "magnifyingglass")
                } else {
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 4) {
                            ForEach(visibleROMs, id: \.self) { rom in
                                if let path = rom["path"] {
                                    Toggle(rom["name"] ?? path, isOn: Binding(get: { checked.contains(path) }, set: {
                                        if $0 { checked.insert(path) } else { checked.remove(path) }
                                    })).padding(8).frame(maxWidth: .infinity, alignment: .leading)
                                }
                            }
                        }
                    }
                }
                HStack {
                    Button("Select visible") { checked.formUnion(visibleROMs.compactMap { $0["path"] }) }
                        .disabled(visibleROMs.isEmpty)
                    Button("Clear") { checked.removeAll() }.disabled(checked.isEmpty)
                    Spacer()
                    Button("Add to queue") {
                        saveQueue(queuedROMs + selectedROMs.filter { !queuedROMs.contains($0) })
                        checked.removeAll()
                    }.buttonStyle(.glass).disabled(checked.isEmpty || busy)
                }
            }
        }.padding(22).frame(maxHeight: .infinity, alignment: .topLeading)
    }

    private var queue: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("Queue & history").font(.title3.bold())
                Spacer()
                Text((jobs.count + queuedROMs.count).formatted()).foregroundStyle(.secondary).monospacedDigit()
            }
            Button("Start compilation", systemImage: "play.fill") {
                    let batch = buildBatch
                    run {
                        let result = try await request("/api/build", ["roms": batch])
                        saveQueue(queuedROMs.filter { !batch.contains($0) })
                        checked.subtract(batch)
                        let count = result["queued"] as? Int ?? batch.count
                        message = "\(count) sent to the compiler."
                    }
            }.buttonStyle(.glassProminent).disabled(buildBatch.isEmpty || busy)
            if jobs.isEmpty && queuedROMs.isEmpty {
                ContentUnavailableView("No builds yet", systemImage: "tray", description: Text("Queued builds and transfers will appear here."))
            } else {
                ScrollView {
                    LazyVStack(spacing: 10) {
                        ForEach(queuedROMs, id: \.self) { path in
                            HStack {
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(URL(filePath: path).deletingPathExtension().lastPathComponent).font(.headline)
                                    Text("Waiting to start").font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button("Remove from queue", systemImage: "xmark") {
                                    saveQueue(queuedROMs.filter { $0 != path })
                                }.labelStyle(.iconOnly).buttonStyle(.borderless).disabled(busy)
                            }.padding(12).background(.quaternary.opacity(0.55), in: RoundedRectangle(cornerRadius: 12))
                        }
                        ForEach(jobs.compactMap { $0["key"] as? String }, id: \.self) { key in
                            if let job = jobs.first(where: { $0["key"] as? String == key }) {
                                DisclosureGroup {
                                    Text(job["tail"] as? String ?? "").font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                                        .frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 7)
                                    Button("Show in Finder", systemImage: "folder") {
                                        NSWorkspace.shared.activateFileViewerSelecting([URL(filePath: key)])
                                    }.buttonStyle(.borderless)
                                } label: {
                                    VStack(alignment: .leading, spacing: 5) {
                                        Text(job["name"] as? String ?? key).font(.headline)
                                        Text(tr((job["transfer"] as? [String: Any])?["phase"] as? String ?? job["status"] as? String ?? "")).font(.caption).foregroundStyle(.secondary)
                                        if let total = job["total"] as? Int, total > 0 {
                                            ProgressView(value: Double(job["count"] as? Int ?? 0), total: Double(total))
                                        }
                                        if job["can_cancel"] as? Bool == true {
                                            Button("Cancel job") { run { _ = try await request("/api/cancel", ["job": key]) } }
                                                .buttonStyle(.borderless).disabled(busy)
                                        }
                                        if job["can_retry"] as? Bool == true {
                                            Button("Retry build") { run { _ = try await request("/api/retry", ["job": key]) } }
                                                .buttonStyle(.borderless).disabled(busy)
                                        }
                                        if job["ready"] as? Bool == true {
                                            Button("Copy to handheld", systemImage: "arrow.up.right") {
                                                run { _ = try await request("/api/deploy", ["job": key]) }
                                            }.buttonStyle(.borderless).disabled(!online || busy)
                                        }
                                    }
                                }.padding(12).background(.quaternary.opacity(0.55), in: RoundedRectangle(cornerRadius: 12))
                            }
                        }
                    }
                }
            }
        }.padding(22).frame(maxHeight: .infinity, alignment: .topLeading)
    }

    func run(_ action: @escaping () async throws -> Void) {
        guard !busy else { return }
        busy = true
        message = ""
        Task { defer { busy = false }; do { try await action() } catch { message = tr(error.localizedDescription) } }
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
            let options = try await request("/api/options")
            profiles = options["profiles"] as? [[String: Any]] ?? []
            useProfile(options["device"] as? [String: Any] ?? [:])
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
        let available = Set(roms.compactMap { $0["path"] })
        checked.formIntersection(available)
        saveQueue(queuedROMs.filter { available.contains($0) })
        profiles = result["profiles"] as? [[String: Any]] ?? []
        if initial {
            useProfile(result["device"] as? [String: Any] ?? [:])
            if let notice = result["output_notice"] as? String, !notice.isEmpty { message = notice }
        }
    }

    private func useProfile(_ profile: [String: Any]) {
        settings = profile
        host = profile["host"] as? String ?? ""
        port = String(profile["port"] as? Int ?? 2022)
        user = profile["username"] as? String ?? ""
        platform = profile["platform"] as? String ?? "muos"
        destination = profile["destination"] as? String ?? ""
        password = ""
        auto = false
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
                    online = result["connected"] as? Bool == true
                    device = online ? "\(result["device_name"] ?? "Handheld") via SFTP" : ""
                }
                try await Task.sleep(for: .seconds(2))
            }
        } catch is CancellationError {} catch { message = tr(error.localizedDescription) }
    }

    private static let translations: [String: String] = [
        "En cola": "Queued",
        "Paquete listo": "Ready to copy",
        "Instalado en la handheld": "Installed on handheld",
        "Copiando a la handheld": "Copying to handheld",
        "Transferencia interrumpida": "Transfer interrupted",
        "Transferencia cancelada": "Transfer cancelled",
        "Compilación cancelada": "Build cancelled",
        "Revisar la transferencia": "Transfer failed",
        "Revisar el registro": "Build failed",
        "Recompilación del juego": "Compiling game",
        "Compilación del runtime": "Building runtime",
        "Preparando compilación nativa": "Preparing build",
        "Preparación del contenedor": "Preparing build",
        "Preparando paquete": "Preparing package",
        "Exportando paquete": "Exporting package",
        "Copia verificada": "Transfer verified",
        "Conectando por SFTP": "Connecting over SFTP",
        "Copiando paquete para importar en Android": "Copying Android import package",
        "Instalando el runtime": "Installing runtime",
        "Copiando el binario y los recursos": "Copying game files",
        "Activando y verificando la instalación": "Verifying installation",
        "Enviando archivos": "Sending files",
        "Ya hay una transferencia en curso.": "A transfer is already in progress.",
        "No hay un paquete completo para copiar.": "No complete package to transfer.",
    ]
}
