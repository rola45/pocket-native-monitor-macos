import json
import os
import re
import secrets
import queue
import shutil
import time
import subprocess
import threading
from datetime import datetime
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from tempfile import TemporaryDirectory

import build_native
import handheld
import settings as local_settings

HERE = Path(__file__).resolve().parent
EMBEDDED_KIT = HERE / "embedded-kit" / "pocket-native-0.6.5"
SETTINGS = local_settings.load()
DEFAULT_OUTPUT = Path.home() / "Pocket Native Builds"


def ensure_output(path):
    parts = path.parts
    if len(parts) >= 3 and parts[1] == "Volumes" and not Path(*parts[:3]).is_mount():
        raise OSError(f"The output volume is not mounted: {Path(*parts[:3])}")
    path.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pn-write-check-", dir=path):
        pass


def select_output():
    override = os.environ.get("PN_MONITOR_OUTPUT")
    preferred = Path(override or SETTINGS.get("output") or DEFAULT_OUTPUT).expanduser()
    try:
        ensure_output(preferred)
        return preferred, ""
    except OSError as error:
        if override or preferred == DEFAULT_OUTPUT:
            return preferred, str(error)
        return DEFAULT_OUTPUT, f"The saved build folder is unavailable. Using {DEFAULT_OUTPUT}."


OUTPUT, OUTPUT_NOTICE = select_output()
PORT = int(os.environ.get("PN_MONITOR_PORT", "18766"))
HOST = f"127.0.0.1:{PORT}"
TOKEN = secrets.token_urlsafe(32)
SETTINGS_LOCK = threading.Lock()
DEPLOY_LOCK = threading.Lock()
JOB_LOCK = threading.Lock()
BUILD_CANCEL = threading.Event()
DEPLOY_CANCEL = threading.Event()
BATCHES = queue.Queue()
ACTIVE_DEPLOY = None
ACTIVE_BUILD = None
DEVICE = None
DEVICE_NAME = None
DEFAULT_DEVICE = {"host": "muos.local", "port": 2022, "username": "muos", "fingerprint": "", "platform": "muos", "destination": ""}
EXTENSIONS = {".3ds", ".cci", ".cia", ".zcci", ".zcia"}


def choices():
    folder = Path(SETTINGS["roms"]) if SETTINGS.get("roms") else None
    if folder is None or not folder.is_dir():
        return []
    return sorted(path for path in folder.rglob("*")
                  if path.suffix.lower() in EXTENSIONS and not path.name.startswith("._") and path.is_file())


def configured_kit():
    if SETTINGS.get("kit"):
        kit = Path(SETTINGS["kit"])
        if build_native.is_kit(kit) or not build_native.is_kit(EMBEDDED_KIT):
            return kit
    return EMBEDDED_KIT if build_native.is_kit(EMBEDDED_KIT) else None


def update_settings(**values):
    with SETTINGS_LOCK:
        updated = {**SETTINGS, **values}
        local_settings.save(updated)
        SETTINGS.update(values)


def build_batch(kit, jobs):
    global ACTIVE_BUILD
    with TemporaryDirectory(prefix="pn-monitor-kit-") as scratch:
        root = Path(scratch)
        clean = root / "kit"
        compiler = None
        setup_failed = None
        for rom, job in jobs:
            with JOB_LOCK:
                if "BUILD_CANCELLED" in read_tail(job / "build.log"):
                    continue
                ACTIVE_BUILD = job
                BUILD_CANCEL.clear()
            context = build_native.CANCEL_BUILD.set(BUILD_CANCEL)
            with (job / "build.log").open("a", buffering=1) as log:
                print("== Native compilation", file=log)
                try:
                    if setup_failed:
                        raise RuntimeError(setup_failed)
                    if compiler is None:
                        try:
                            compiler = build_native.prepare(kit, clean, local_settings.HOME / "toolchain", log)
                        except build_native.BuildCancelled:
                            shutil.rmtree(clean, ignore_errors=True)
                            raise
                        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                            setup_failed = str(error)
                            raise
                    work = root / "work"
                    build_native.compile_rom(kit, clean, rom, job, work, compiler, log)
                    with JOB_LOCK:
                        print("BUILD_CANCELLED" if BUILD_CANCEL.is_set() else "BUILD_SUCCESS", file=log)
                        ACTIVE_BUILD = None
                except build_native.BuildCancelled:
                    print("BUILD_CANCELLED", file=log)
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    print(f"BUILD_FAILED {error}", file=log)
            with JOB_LOCK:
                ACTIVE_BUILD = None
            build_native.CANCEL_BUILD.reset(context)


def work_queue():
    while True:
        kit, jobs = BATCHES.get()
        try:
            build_batch(kit, jobs)
        finally:
            BATCHES.task_done()


def restore_queue():
    batches = {}
    for path in OUTPUT.glob("*/job.json"):
        try:
            metadata = json.loads(path.read_text())
            kit = EMBEDDED_KIT if metadata.get("kit_bundled") else Path(metadata["kit_path"])
            rom = Path(metadata["rom_path"])
            order = metadata["queue_position"]
            log = path.with_name("build.log")
            raw = read_tail(log)
            if any(marker in raw for marker in ("BUILD_SUCCESS", "BUILD_FAILED", "BUILD_CANCELLED")):
                continue
            if "== Native compilation" in raw:
                with log.open("a") as stream:
                    print("BUILD_FAILED Monitor restarted during compilation. Add this ROM again to retry.", file=stream)
            else:
                batch = metadata.get("batch_id", str(path.parent))
                batches.setdefault((kit, batch), []).append((order, rom, path.parent))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    remaining = sorted(batches.items(), key=lambda item: min(row[0] for row in item[1]))
    for (kit, _), jobs in remaining:
        BATCHES.put((kit, [(rom, folder) for _, rom, folder in sorted(jobs)]))


def remembered_device():
    return {**DEFAULT_DEVICE, **SETTINGS.get("device", {})}


def device_public():
    return {key: value for key, value in remembered_device().items() if key in DEFAULT_DEVICE}


def external_transfer():
    return any(external_deploy_running(log.parent) for log in OUTPUT.glob("*/.deploying"))


def read_tail(path):
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 192_000))
            return stream.read().decode(errors="replace")
    except OSError:
        return ""


def external_deploy_running(job):
    try:
        pid = int((job / ".deploying").read_text())
        if pid > 0:
            os.kill(pid, 0)
            return True
    except (OSError, ValueError):
        pass
    return False


def report(log):
    parent = log.parent
    raw = read_tail(log)
    deploy = read_tail(parent / "deploy.log")
    try:
        metadata = json.loads((parent / "job.json").read_text())
    except (OSError, ValueError):
        metadata = {"name": parent.name}
    if parent.name == "pocket-native-0.6.1-smd":
        metadata = {"name": "Pokémon Super Mystery Dungeon (USA)", "kit": "Pocket Native 0.6.1"}

    total = re.findall(r"compiling (\d+) files,", raw)
    completed = re.findall(r"compiled (\d+) of (\d+)", raw)
    count, maximum = map(int, completed[-1]) if completed else (0, int(total[-1]) if total else 0)
    if "built /work/recomp/" in raw and maximum:
        count = maximum

    phases = re.findall(r"(?m)^DEPLOY_PHASE ([^\r\n]+)", deploy)
    transfer_status = None
    if "DEPLOY_CANCELLED" in deploy:
        status = "Transferencia cancelada"
    elif "BUILD_CANCELLED" in raw:
        status = "Compilación cancelada"
    elif "DEPLOY_SUCCESS" in deploy:
        transfer_status = {"phase": "Copia verificada", "active": False}
        status = "Instalado en la handheld"
    elif "DEPLOY_FAILED" in deploy:
        status = "Revisar la transferencia"
        failure = deploy.rsplit("DEPLOY_FAILED ", 1)[-1].splitlines()[0]
        transfer_status = {"phase": failure, "active": False}
    elif deploy:
        active = ACTIVE_DEPLOY == parent or external_deploy_running(parent)
        status = "Copiando a la handheld" if active else "Transferencia interrumpida"
        transfer_status = {"phase": phases[-1] if phases else "Enviando archivos", "active": active}
    elif "BUILD_SUCCESS" in raw:
        status = "Paquete listo"
    elif "BUILD_FAILED" in raw or re.search(r"(?mi)^(?:error:|docker: Error response|failed to solve)", raw):
        status = "Revisar el registro"
    elif "== exporting package" in raw or "== done: copy" in raw:
        status = "Exportando paquete"
    elif "== putting Pocket Native together" in raw or "== repackaging compiled game" in raw:
        status = "Preparando paquete"
    elif maximum:
        status = "Recompilación del juego"
    elif "== Building the native recompiler" in raw or "== building the recompiler" in raw:
        status = "Compilación del runtime"
    elif "== Native compilation" in raw or "== compilación nativa en macOS" in raw:
        status = "Preparando compilación nativa"
    elif raw.startswith(("QUEUED", "En cola para recompilar")):
        status = "En cola"
    else:
        status = "Preparación del contenedor"

    updated = max(log.stat().st_mtime, (parent / "deploy.log").stat().st_mtime if (parent / "deploy.log").exists() else 0)
    return {
        **metadata, "status": status, "count": count, "total": maximum,
        "updated": datetime.fromtimestamp(updated).strftime("%d/%m %H:%M:%S"),
        "location": str(parent), "tail": "\n".join((deploy or raw).splitlines()[-14:]),
        "transfer": transfer_status,
        "key": str(parent),
        "can_cancel": ACTIVE_BUILD == parent or ACTIVE_DEPLOY == parent or status == "En cola",
        "can_retry": bool(metadata.get("rom_path") and status in ("Compilación cancelada", "Revisar el registro")),
        "ready": "BUILD_SUCCESS" in raw and "DEPLOY_SUCCESS" not in deploy
        and not metadata.get("managed") and not (transfer_status and transfer_status["active"]),
    }


def reports():
    logs = set(OUTPUT.glob("*/build.log"))
    logs.update(OUTPUT.parent.glob("pocket-native-*/build.log"))
    return [report(path) for path in sorted(logs, key=lambda path: path.stat().st_mtime, reverse=True)]


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json; charset=utf-8", status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def data(self, value, status=200):
        self.reply(json.dumps(value, ensure_ascii=False).encode(), status=status)

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            self.send_error(403)
            return
        path = urlsplit(self.path).path
        if path == "/":
            self.reply((HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/assets/atkinson-hyperlegible-next.woff2":
            self.reply((HERE / "assets" / "atkinson-hyperlegible-next.woff2").read_bytes(), "font/woff2")
        elif path == "/assets/monitor.js":
            self.reply((HERE / "assets" / "monitor.js").read_bytes(), "text/javascript; charset=utf-8")
        elif path == "/api/options":
            kit = configured_kit()
            self.data({
                "output_notice": OUTPUT_NOTICE, "token": TOKEN, "kit": str(kit) if kit else "", "rom_folder": SETTINGS.get("roms", ""),
                "bundled_kit": str(EMBEDDED_KIT) if build_native.is_kit(EMBEDDED_KIT) else "",
                "roms": [{"path": str(path), "name": path.name} for path in choices()],
                "device": device_public(),
                "profiles": list(SETTINGS.get("profiles", {}).values()),
            })
        elif path == "/api/progress":
            device = DEVICE
            self.data({
                "app": "pocket-native-monitor", "jobs": reports(), "busy": ACTIVE_BUILD is not None or not BATCHES.empty(),
                "connected": handheld.connection(device), "device_enabled": device is not None,
                "device_name": DEVICE_NAME if device else None,
                "deploying": ACTIVE_DEPLOY is not None or external_transfer(),
            })
        else:
            self.send_error(404)

    def do_POST(self):
        actions = {
            "/api/folders": self.set_folders, "/api/pick": self.pick_folder, "/api/build": self.enqueue,
            "/api/cancel": self.cancel_job, "/api/retry": self.retry_job,
            "/api/probe-device": self.probe_device,
            "/api/connect": self.connect_device, "/api/disconnect": self.disconnect_device,
            "/api/deploy": lambda body: self.deploy_job(body.get("job")),
        }
        if (self.path not in actions or self.headers.get("Host") != HOST
                or self.headers.get("Origin") != f"http://{HOST}"):
            self.send_error(403)
            return
        try:
            size = int(self.headers["Content-Length"])
            if self.headers.get_content_type() != "application/json" or not 0 < size <= 1_048_576:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict) or not secrets.compare_digest(str(data.get("token", "")), TOKEN):
                raise ValueError
        except (TypeError, ValueError, KeyError):
            self.data({"error": "Invalid request. Reload the page."}, 400)
            return
        try:
            actions[self.path](data)
        except (TypeError, ValueError, KeyError) as error:
            self.data({"error": str(error) or "Invalid request."}, 400)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            self.data({"error": str(error)}, 503)

    def pick_folder(self, _):
        self.data({"path": local_settings.choose_directory()})

    def set_folders(self, data):
        kit_value, rom_value = data["kit"], data["rom_folder"]
        if not isinstance(kit_value, str) or not isinstance(rom_value, str) or not kit_value.strip() or not rom_value.strip():
            raise ValueError("Select a Pocket Native kit folder and a ROM folder.")
        kit = Path(kit_value).expanduser().resolve(strict=True)
        rom_folder = Path(rom_value).expanduser().resolve(strict=True)
        if not build_native.is_kit(kit):
            raise ValueError("Select an unpacked Pocket Native kit with a bundled ARM64 runtime.")
        if not rom_folder.is_dir():
            raise ValueError("Select a ROM directory.")
        update_settings(kit="" if kit == EMBEDDED_KIT.resolve() else str(kit), roms=str(rom_folder))
        self.data({"saved": True})

    def enqueue(self, data):
        kit = configured_kit()
        if kit is None:
            raise ValueError("Save your kit and ROM folders before building.")
        if not build_native.is_kit(kit):
            raise ValueError("The configured kit is unavailable.")
        values = data.get("roms")
        if not isinstance(values, list) or not values or not all(isinstance(value, str) for value in values):
            raise ValueError("Select at least one ROM.")
        available = set(choices())
        roms = [Path(value) for value in dict.fromkeys(values)]
        if not all(rom in available for rom in roms):
            raise ValueError("A selected ROM is no longer in the configured folder.")
        self.queue_roms(kit, roms)

    def queue_roms(self, kit, roms, retry_of=None):
        try:
            ensure_output(OUTPUT)
        except OSError as error:
            raise RuntimeError(f"Cannot write to the build folder {OUTPUT}: {error}") from error
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        batch_id = secrets.token_hex(8)
        order = time.time_ns()
        jobs = []
        bundled = kit.resolve() == EMBEDDED_KIT.resolve()
        for index, rom in enumerate(roms):
            job = OUTPUT / f"{stamp}-{secrets.token_hex(4)}"
            job.mkdir(parents=True)
            metadata = {"name": rom.stem, "kit": kit.name, "kit_path": "" if bundled else str(kit),
                        "kit_bundled": bundled, "batch_id": batch_id,
                        "rom_path": str(rom), "queue_position": order + index}
            if retry_of:
                metadata["retry_of"] = retry_of
            (job / "job.json").write_text(json.dumps(metadata, ensure_ascii=False))
            (job / "build.log").write_text("QUEUED\n")
            jobs.append((rom, job))
        BATCHES.put((kit, jobs))
        self.data({"queued": len(jobs)}, 202)

    def cancel_job(self, data):
        with JOB_LOCK:
            job = next((item for item in reports() if item["key"] == data["job"] and item["can_cancel"]), None)
            if job is None:
                raise ValueError("This job can no longer be cancelled.")
            path = Path(job["key"])
            if ACTIVE_DEPLOY == path:
                DEPLOY_CANCEL.set()
            elif ACTIVE_BUILD == path:
                BUILD_CANCEL.set()
            else:
                with (path / "build.log").open("a") as log:
                    print("BUILD_CANCELLED", file=log)
        self.data({"accepted": True}, 202)

    def retry_job(self, data):
        job = next((item for item in reports() if item["key"] == data["job"] and item["can_retry"]), None)
        if job is None:
            raise ValueError("This job cannot be retried.")
        kit = EMBEDDED_KIT if job.get("kit_bundled") else Path(job.get("kit_path", ""))
        rom = Path(job["rom_path"])
        if not rom.is_file() or not build_native.is_kit(kit):
            raise ValueError("The original ROM or Pocket Native kit is unavailable.")
        self.queue_roms(kit, [rom], retry_of=job["key"])

    def probe_device(self, data):
        self.data({"ports": handheld.probe_ports(data["host"].strip())})

    def connect_device(self, data):
        global DEVICE, DEVICE_NAME
        if external_transfer() or not DEPLOY_LOCK.acquire(blocking=False):
            self.data({"error": "Wait for the active transfer to finish."}, 409)
            return
        try:
            username = str(data["username"]).strip()
            password = data.get("password") or (os.environ.get("MUOS_SFTP_PASSWORD", "muos") if username == "muos" else "")
            detect = data.get("detect") is True
            device = handheld.Device(str(data["host"]).strip(), int(data["port"]), username,
                                     str(data.get("fingerprint", "")).strip(), str(password),
                                     "muos" if detect else data.get("platform", "muos"),
                                     "" if detect else data.get("destination", "").strip())
            try:
                if detect:
                    name, platform, destination = handheld.detect_system(device)
                    if not platform or (platform != "muos" and not destination):
                        self.data({"setup_required": True, "device_name": name, "platform": platform})
                        return
                    device = replace(device, platform=platform, destination=destination)
                else:
                    name = handheld.identify(device)
            except handheld.UntrustedHost as prompt:
                self.data({"fingerprint": prompt.fingerprint, "confirmation": True}, 409)
                return
            profile = {"host": device.host, "port": device.port, "username": device.username,
                       "fingerprint": device.fingerprint, "platform": device.platform, "destination": device.destination,
                       "autoconnect": username == "muos" and not data.get("password")}
            key = f"{device.host.lower()}:{device.port}/{device.username}"
            profiles = {**SETTINGS.get("profiles", {}), key: {**profile, "id": key, "name": name}}
            update_settings(device=profile, profiles=profiles)
            DEVICE, DEVICE_NAME = device, name
            self.data({"connected": True, "device_name": name, "platform": device.platform,
                       "destination": device.destination})
        finally:
            DEPLOY_LOCK.release()

    def disconnect_device(self, _):
        global DEVICE, DEVICE_NAME
        if external_transfer() or not DEPLOY_LOCK.acquire(blocking=False):
            self.data({"error": "Wait for the active transfer to finish."}, 409)
            return
        try:
            update_settings(device={**remembered_device(), "autoconnect": False})
            DEVICE, DEVICE_NAME = None, None
            self.data({"connected": False})
        finally:
            DEPLOY_LOCK.release()

    def deploy_job(self, key):
        global ACTIVE_DEPLOY
        job = next((job for job in reports() if job["key"] == key and job["ready"]), None)
        if job is None or not job.get("kit"):
            self.data({"error": "No hay un paquete completo para copiar."}, 400)
            return
        if external_transfer() or not DEPLOY_LOCK.acquire(blocking=False):
            self.data({"error": "Ya hay una transferencia en curso."}, 409)
            return
        device = DEVICE
        if not handheld.connection(device):
            DEPLOY_LOCK.release()
            self.data({"error": "Connect your handheld via SFTP first."}, 503)
            return

        DEPLOY_CANCEL.clear()
        ACTIVE_DEPLOY = Path(key)

        def send():
            global ACTIVE_DEPLOY
            try:
                handheld.deploy(Path(key), job, device, DEPLOY_CANCEL)
            finally:
                ACTIVE_DEPLOY = None
                DEPLOY_LOCK.release()

        threading.Thread(target=send, daemon=True).start()
        self.data({"started": True}, 202)


def try_autoconnect():
    global DEVICE, DEVICE_NAME
    profile = remembered_device()
    if not profile.get("autoconnect") or not profile.get("fingerprint"):
        return
    try:
        device = handheld.Device(profile["host"], int(profile["port"]), profile["username"],
                                 profile["fingerprint"], os.environ.get("MUOS_SFTP_PASSWORD", "muos"),
                                 profile["platform"], profile["destination"])
        name = handheld.identify(device)
        with DEPLOY_LOCK:
            if DEVICE is None and remembered_device() == profile:
                DEVICE, DEVICE_NAME = device, name
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        pass


def watch_autoconnect():
    while True:
        if DEVICE is None:
            try_autoconnect()
        time.sleep(5)


def serve(on_ready=None):
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    restore_queue()
    threading.Thread(target=work_queue, daemon=True).start()
    threading.Thread(target=watch_autoconnect, daemon=True).start()
    if on_ready:
        on_ready()
    with server:
        server.serve_forever()


if __name__ == "__main__":
    serve()
