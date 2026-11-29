"""Authenticated SFTP access to Pocket Native handhelds."""

import base64
import hashlib
import ipaddress
import re
import secrets
import socket
import time
import stat
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

CARD = PurePosixPath("/Secondary Storage")
PORTS_FOLDERS = {
    "arkos": ("ArkOS", ("/roms/ports", "/roms2/ports")),
    "darkos": ("dArkOS", ("/roms/ports", "/roms2/ports")),
    "darkosre": ("dArkOSRE", ("/roms/ports", "/roms2/ports")),
    "knulli": ("Knulli", ("/userdata/roms/ports",)),
    "rocknix": ("ROCKNIX", ("/storage/roms/ports",)),
    "bananaos": ("BananaOS", ()),
    "spruceos": ("spruceOS", ()),
}


@dataclass(frozen=True)
class Device:
    host: str
    port: int
    username: str
    fingerprint: str
    password: str = field(repr=False)

    platform: str = "muos"
    destination: str = ""

    def __post_init__(self):
        if self.platform not in ("muos", "linux", "android"):
            raise ValueError("Select a supported handheld platform.")
        if self.platform != "muos":
            path = PurePosixPath(self.destination)
            if path.anchor != "/" or path == PurePosixPath("/") or ".." in path.parts or any(ord(c) < 32 for c in self.destination):
                raise ValueError("Enter an absolute SFTP destination folder.")

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", self.host):
            try:
                ipaddress.IPv6Address(self.host)
            except ValueError:
                raise ValueError("Enter an IP address or a valid hostname.") from None
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", self.username):
            raise ValueError("Enter a valid SFTP username.")
        if not 1 <= self.port <= 65535:
            raise ValueError("The SFTP port must be between 1 and 65535.")
        if "\r" in self.password or "\n" in self.password:
            raise ValueError("The SFTP password must be a single line.")


class UntrustedHost(RuntimeError):
    def __init__(self, fingerprint):
        self.fingerprint = fingerprint


def connection(device):
    if device is None:
        return False
    try:
        with socket.create_connection((device.host, device.port), timeout=1):
            return True
    except OSError:
        return False


@contextmanager
def open_sftp(device, timeout=8):
    try:
        import paramiko
    except ImportError as error:
        raise RuntimeError("Install the monitor's dependencies with the included launcher.") from error
    with socket.create_connection((device.host, device.port), timeout=timeout) as sock:
        with paramiko.Transport(sock) as transport:
            transport.banner_timeout = timeout
            transport.auth_timeout = 12
            transport.channel_timeout = 12
            try:
                transport.start_client(timeout=timeout + 2)
                key = transport.get_remote_server_key()
                digest = hashlib.sha256(key.asbytes()).digest()
                fingerprint = "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")
                if not device.fingerprint:
                    raise UntrustedHost(fingerprint)
                if not secrets.compare_digest(device.fingerprint, fingerprint):
                    raise RuntimeError("The handheld's SFTP fingerprint changed.")
                transport.auth_password(device.username, device.password)
                with paramiko.SFTPClient.from_transport(transport) as sftp:
                    sftp.get_channel().settimeout(45)
                    yield sftp
            except paramiko.AuthenticationException as error:
                raise RuntimeError("SFTP authentication failed. Check the username and password.") from error
            except paramiko.SSHException as error:
                raise RuntimeError("The SFTP connection failed: " + str(error)) from error


def probe_ports(host):
    ports = []
    for port in (22, 2022):
        device = Device(host, port, "probe", "", "")
        try:
            with open_sftp(device, timeout=2):
                pass
        except UntrustedHost:
            ports.append(port)
        except (OSError, RuntimeError):
            continue
    return ports


def read_identity(sftp, path):
    try:
        with sftp.open(path, "rb") as stream:
            return stream.read(4096).decode(errors="replace").strip()
    except (FileNotFoundError, PermissionError):
        return ""


def board_name(sftp):
    name = read_identity(sftp, "/Internal/device/config/board/name")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,62}", name):
        return ""
    if re.fullmatch(r"rg[0-9a-z-]+", name, re.I):
        return name.replace("-", "").upper()
    return name.replace("-", " ").replace("_", " ").title()


def detect_system(device):
    with open_sftp(device) as sftp:
        board = board_name(sftp)
        if board and is_directory(sftp, CARD):
            return board, "muos", ""
        release = read_identity(sftp, "/etc/os-release")
        identifier = re.search(r"^ID=[\"']?([a-z0-9_-]+)", release, re.I | re.M)
        firmware = PORTS_FOLDERS.get(identifier[1].lower()) if identifier else None
        if firmware:
            label, folders = firmware
            available = [path for path in folders if is_directory(sftp, path)]
            return label, "linux", available[0] if len(available) == 1 else ""
        return board or device.host, "", ""


def identify(device):
    with open_sftp(device) as sftp:
        sftp.stat(device.destination if device.platform != "muos" else "/")
        return board_name(sftp) or device.host


def info(sftp, path):
    try:
        return sftp.stat(str(path))
    except FileNotFoundError:
        return None


def is_directory(sftp, path):
    try:
        attributes = info(sftp, path)
    except PermissionError:
        return False
    return bool(attributes and stat.S_ISDIR(attributes.st_mode))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def verify(sftp, local, remote):
    size = local.stat().st_size
    with sftp.open(str(remote), "rb") as stream:
        stream.prefetch(size, 16)
        if hashlib.file_digest(stream, "sha256").digest() != digest(local):
            raise RuntimeError(f"Copied {remote.name} does not match the local file.")


def remove_stage(sftp, path):
    with suppress(OSError):
        if stat.S_ISDIR(sftp.lstat(str(path)).st_mode):
            for item in sftp.listdir_attr(str(path)):
                remove_stage(sftp, path / item.filename)
            sftp.rmdir(str(path))
        else:
            sftp.remove(str(path))


class TransferCancelled(RuntimeError):
    pass


def upload_tree(sftp, local, remote, omit=(), executable=True, callback=None):
    sftp.mkdir(str(remote))
    for item in sorted(local.iterdir()):
        if item.name.startswith(".") or item.name in omit:
            continue
        if item.is_dir():
            upload_tree(sftp, item, remote / item.name, executable=executable, callback=callback)
        elif item.is_file():
            target = remote / item.name
            sftp.put(str(item), str(target), callback=callback)
            if executable and (item.suffix == ".sh" or item.name == "pocket-native"):
                sftp.chmod(str(target), 0o755)


def deploy_phase(log, phase):
    print(f"DEPLOY_PHASE {phase}", file=log, flush=True)


def deploy(job, metadata, device, cancel=None):
    def check_cancel(*_):
        if cancel is not None and cancel.is_set():
            raise TransferCancelled()

    with (job / "deploy.log").open("w", buffering=1) as log:
        try:
            runtime = job / "Pocket Native/pocket-native"
            games = sorted((runtime / "games").glob("00040000*"))
            if len(games) != 1 or not re.fullmatch(r"00040000[0-9A-Fa-f]{8}", games[0].name):
                raise RuntimeError("Select a package containing one compiled Nintendo 3DS game.")
            game = games[0]
            title = game.name
            library, rom = game / "title.so", game / "game.3ds"
            binary = runtime / "pocket-native"
            for path in (binary, library, rom):
                if not path.is_file() or not path.stat().st_size:
                    raise RuntimeError(f"The package is missing {path.name}.")
            version = Path(metadata["kit"]).name
            safe_version = re.sub(r"[^A-Za-z0-9._-]", "-", version)
            binary_hash = digest(binary).hex()
            muos = device.platform == "muos"
            destination = CARD if muos else PurePosixPath(device.destination)
            ports = CARD / "ROMS/PORTS" if muos else destination
            runtime_parent = CARD / "ports" if muos else ports
            root = runtime_parent / f"{safe_version}-{binary_hash[:10]}"
            version_number = re.search(r"(\d+\.\d+\.\d+)$", version)
            label = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", metadata["name"]).strip() or title
            label = re.sub(r"\s*\([^)]*\).*$", "", label).strip() or title
            nonce = secrets.token_hex(4)
            deploy_phase(log, "Conectando por SFTP")
            with open_sftp(device) as sftp, ExitStack() as cleanup:
                check_cancel()
                target = info(sftp, destination)
                if not target or not stat.S_ISDIR(target.st_mode):
                    raise RuntimeError("The SFTP destination folder does not exist.")
                if device.platform == "android":
                    final = destination / f"Pocket Native [{title}]"
                    if info(sftp, final):
                        raise RuntimeError("This title is already staged for Android import.")
                    incoming = destination / f".pocket-native-{nonce}"
                    deploy_phase(log, "Copiando paquete para importar en Android")
                    cleanup.callback(remove_stage, sftp, incoming)
                    upload_tree(sftp, job / "Pocket Native", incoming, executable=False, callback=check_cancel)
                    imported = incoming / "pocket-native/games" / title
                    verify(sftp, library, imported / "title.so")
                    if sftp.stat(str(imported / "game.3ds")).st_size != rom.stat().st_size:
                        raise RuntimeError("The copied ROM is incomplete.")
                    check_cancel()
                    sftp.rename(str(incoming), str(final))
                    print("DEPLOY_SUCCESS", file=log)
                    return
                for directory in ((runtime_parent, CARD / "ROMS", ports) if muos else ()):
                    if not info(sftp, directory):
                        sftp.mkdir(str(directory))
                if muos and version_number:
                    canonical = CARD / "ports" / f"pocket-native-{version_number.group(1)}"
                    stamp = canonical / "runtime.sha256"
                    if info(sftp, stamp):
                        with sftp.open(str(stamp), "rb") as stream:
                            if stream.read(128).decode("ascii").strip() == binary_hash:
                                root = canonical
                if not info(sftp, root / "run.sh"):
                    deploy_phase(log, "Instalando el runtime")
                    incoming = root.with_name(f".{root.name}-{nonce}")
                    cleanup.callback(remove_stage, sftp, incoming)
                    upload_tree(sftp, runtime, incoming, omit=("games", "config"), callback=check_cancel)
                    sftp.mkdir(str(incoming / "games"))
                    verify(sftp, binary, incoming / "pocket-native")
                    check_cancel()
                    sftp.rename(str(incoming), str(root))
                final_game = root / "games" / title
                if info(sftp, final_game):
                    raise RuntimeError("This title is already installed in the selected runtime.")
                final_launcher = ports / f"{label}.sh"
                if info(sftp, final_launcher):
                    final_launcher = ports / f"{label} [{title}].sh"
                if info(sftp, final_launcher):
                    raise RuntimeError("A launcher already exists for this title.")
                stage = root / "games" / f".{title}-{nonce}"
                deploy_phase(log, "Copiando el binario y los recursos")
                cleanup.callback(remove_stage, sftp, stage)
                upload_tree(sftp, game, stage, omit=("game.3ds", "data"), callback=check_cancel)
                verify(sftp, library, stage / "title.so")
                last = 0

                def progress(sent, total):
                    nonlocal last
                    check_cancel()
                    now = time.monotonic()
                    if now-last >= 5 or sent == total:
                        deploy_phase(log, f"Copiando ROM · {sent/1024**2:.1f} de {total/1024**2:.1f} MiB")
                        last = now

                sftp.put(str(rom), str(stage / "game.3ds"), callback=progress, confirm=True)
                relative_runtime = f"../../ports/{root.name}" if muos else root.name
                script = f'#!/bin/bash\nexec "$(dirname "$0")/{relative_runtime}/run.sh" {title}\n'.encode()
                stage_launcher = ports / f".{title}-{nonce}.sh"
                cleanup.callback(remove_stage, sftp, stage_launcher)
                with sftp.open(str(stage_launcher), "wb") as stream:
                    stream.write(script)
                sftp.chmod(str(stage_launcher), 0o755)
                deploy_phase(log, "Activando y verificando la instalación")
                check_cancel()
                sftp.rename(str(stage), str(final_game))
                try:
                    sftp.rename(str(stage_launcher), str(final_launcher))
                except OSError:
                    remove_stage(sftp, final_game)
                    raise
                with sftp.open(str(final_launcher), "rb") as stream:
                    if stream.read() != script:
                        raise RuntimeError("The installed launcher did not match the staged launcher.")
                if sftp.stat(str(final_game / "game.3ds")).st_size != rom.stat().st_size:
                    raise RuntimeError("The installed ROM is incomplete.")
            print("DEPLOY_SUCCESS", file=log)
        except TransferCancelled:
            print("DEPLOY_CANCELLED", file=log)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"DEPLOY_FAILED {error}", file=log)
