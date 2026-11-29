"""Prepare a local Pocket Native compiler and build one ROM into a package."""

import hashlib
import os
import platform
import shutil
import subprocess
import signal
from contextvars import ContextVar
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from zipfile import ZipFile

ZIG = {
    ("Darwin", "arm64"): (
        "zig-macos-aarch64-0.13.0",
        "46fae219656545dfaf4dce12fb4e8685cec5b51d721beee9389ab4194d43394c",
    ),
    ("Linux", "x86_64"): (
        "zig-linux-x86_64-0.13.0",
        "d45312e61ebcc48032b77bc4cf7fd6915c11fa16e4aad116b66c9468211230ea",
    ),
    ("Linux", "aarch64"): (
        "zig-linux-aarch64-0.13.0",
        "041ac42323837eb5624068acd8b00cd5777dac4cf91179e8dad7a7e90dd0c556",
    ),
    ("Windows", "x86_64"): (
        "zig-windows-x86_64-0.13.0",
        "d859994725ef9402381e557c60bb57497215682e355204d754ee3df75ee3c158",
    ),
}


def is_kit(folder):
    runtime = all((folder / path).is_file() for path in ("scripts/device/run.sh", "bin/aarch64/pocket-native"))
    embedded = any((folder / "bin" / name).is_file() for name in ("3dsrecomp", "3dsrecomp.exe", "3dsrecomp-macos-arm64"))
    source = all((folder / path).is_file() for path in ("Cargo.toml", "Cargo.lock", "recompiler/Cargo.toml"))
    return runtime and (embedded or source)


CANCEL_BUILD = ContextVar("cancel_build", default=None)


class BuildCancelled(RuntimeError):
    pass


def run(command, log, **kwargs):
    cancel = CANCEL_BUILD.get()
    if cancel is None:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, **kwargs)
        return
    if cancel.is_set():
        raise BuildCancelled()
    with subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, **kwargs) as process:
        while process.poll() is None:
            if cancel.wait(0.2):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                raise BuildCancelled()
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)


def toolchain(cache, system, machine, log):
    entry = ZIG.get((system, machine))
    if entry is None:
        raise RuntimeError(f"Native compilation is unavailable for {system} {machine}.")
    name, expected = entry
    windows = system == "Windows"
    executable = "zig.exe" if windows else "zig"
    extension = "zip" if windows else "tar.xz"
    zig = cache / name / executable
    if zig.is_file():
        return zig
    cache.mkdir(parents=True, exist_ok=True)
    print("== Downloading Zig 0.13.0", file=log, flush=True)
    with tempfile.TemporaryDirectory(dir=cache) as scratch:
        root = Path(scratch)
        archive = root / f"zig.{extension}"
        url = f"https://ziglang.org/download/0.13.0/{name}.{extension}"
        if system == "Darwin":
            try:
                run([
                    "/usr/bin/curl", "--disable", "--fail", "--silent", "--show-error",
                    "--location", "--proto", "=https", "--proto-redir", "=https",
                    "--connect-timeout", "30", "--max-time", "600", "--output", str(archive), url,
                ], log)
            except subprocess.CalledProcessError as error:
                raise RuntimeError("Could not download Zig over HTTPS. See the curl error in the build log.") from error
        else:
            with urllib.request.urlopen(url, timeout=60) as incoming:
                with archive.open("wb") as out:
                    shutil.copyfileobj(incoming, out)
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise RuntimeError("Zig archive failed SHA-256 verification.")
        if windows:
            with ZipFile(archive) as source:
                source.extractall(root)
        else:
            with tarfile.open(archive, "r:xz") as source:
                source.extractall(root, filter="data")
        if not (root / name / executable).is_file():
            raise RuntimeError("Zig executable is missing from the archive.")
        (root / name).rename(zig.parent)
    return zig


def prepare(source, clean, cache, log):
    system, machine = platform.system(), platform.machine()
    if machine.lower() == "amd64":
        machine = "x86_64"
    print("== Preparing a clean copy of the kit", file=log, flush=True)
    shutil.copytree(source, clean, ignore=shutil.ignore_patterns(
        "._*", ".DS_Store", ".git", "build", "target", "toolchain", "zig-cache", ".zig-cache",
    ))
    zig = toolchain(cache, system, machine, log)
    recompiler = clean / "bin/3dsrecomp"
    if system == "Windows":
        recompiler = clean / "bin/3dsrecomp.exe"
        if not recompiler.is_file():
            raise RuntimeError("Select a kit with the bundled Windows recompiler in bin/3dsrecomp.exe.")
        with recompiler.open("rb") as binary:
            if binary.read(2) != b"MZ":
                raise RuntimeError("The kit's 3dsrecomp.exe is not a Windows executable.")
            binary.seek(0x3C)
            binary.seek(int.from_bytes(binary.read(4), "little"))
            if binary.read(6) != b"PE\x00\x00\x64\x86":
                raise RuntimeError("The kit's Windows recompiler is not x64.")
    elif system == "Linux" and recompiler.is_file():
        with recompiler.open("rb") as binary:
            header = binary.read(20)
        expected = {"x86_64": b"\x3e\x00", "aarch64": b"\xb7\x00"}.get(machine)
        if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != expected:
            recompiler = None
        else:
            recompiler.chmod(0o755)
    elif system == "Darwin" and machine == "arm64" and (clean / "bin/3dsrecomp-macos-arm64").is_file():
        recompiler = clean / "bin/3dsrecomp-macos-arm64"
        recompiler.chmod(0o755)
    else:
        recompiler = None
    if recompiler is None:
        cargo = shutil.which("cargo")
        if not cargo:
            path = Path.home() / ".cargo/bin/cargo"
            cargo = str(path) if path.is_file() else None
        if not cargo:
            raise RuntimeError("Install Rust and Cargo to build the native recompiler on this computer.")
        target = cache / "cargo-target"
        print("== Building the native recompiler", file=log, flush=True)
        run([cargo, "build", "--release", "--locked", "-p", "recomp3ds", "--bin", "3dsrecomp"],
            log, cwd=clean, env={**os.environ, "CARGO_TARGET_DIR": str(target)})
        recompiler = target / "release/3dsrecomp"

    if system == "Darwin":
        wrapper = clean.parent / "zig"
        objcopy = shutil.which("llvm-objcopy")
        if not objcopy:
            candidate = Path("/opt/homebrew/opt/llvm/bin/llvm-objcopy")
            objcopy = str(candidate) if candidate.is_file() else ""
        wrapper.write_text(
            '#!/bin/bash\n'
            'if [ "$1" = objcopy ]; then\n'
            '    [ -n "$PN_MONITOR_OBJCOPY" ] || exit 1\n'
            '    shift\n'
            '    exec "$PN_MONITOR_OBJCOPY" "$@"\n'
            'fi\n'
            'exec "$PN_MONITOR_ZIG" "$@"\n'
        )
        wrapper.chmod(0o755)
    else:
        wrapper, objcopy = zig, ""
    env = {**os.environ, "RECOMP_TARGET": "aarch64-linux-gnu", "CC": str(wrapper),
           "RECOMP_A64": "1", "RECOMP_CFLAGS": "-DRECOMP_FASTMEM",
           "PN_MONITOR_ZIG": str(zig), "PN_MONITOR_OBJCOPY": objcopy,
           "ZIG_GLOBAL_CACHE_DIR": str(cache / "zig-cache")}
    env.setdefault("RECOMP_JOBS", str(min(5, max(1, (os.cpu_count() or 2) - 1))))
    return recompiler, env


def compile_rom(source, clean, rom, job, work, compiler, log):
    recompiler, env = compiler
    command = [str(recompiler), "kit", str(rom), str(job), "--kit", str(clean), "--work", str(work)]
    for path in (rom.parent / "aes_keys.txt", source / "aes_keys.txt"):
        if path.is_file():
            command.extend(["--keys", str(path)])
            break
    run(command, log, env=env, cwd=work.parent)
    runtime = job / "Pocket Native/pocket-native"
    titles = list((runtime / "games").glob("*/title.so"))
    if not (runtime / "pocket-native").is_file() or len(titles) != 1:
        raise RuntimeError("The compiler did not produce a complete handheld package.")
    if not titles[0].stat().st_size or not titles[0].with_name("game.3ds").is_file():
        raise RuntimeError("The handheld package is missing the compiled game or ROM.")
