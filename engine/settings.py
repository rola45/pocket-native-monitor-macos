"""Machine-local preferences and native directory selection."""

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

HOME = Path(os.environ.get("PN_MONITOR_HOME") or Path.home() / ".config/pocket-native-monitor")
FILE = HOME / "settings.json"


def load():
    try:
        settings = json.loads(FILE.read_text())
        return settings if isinstance(settings, dict) else {}
    except (OSError, ValueError):
        return {}


def save(settings):
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    pending = FILE.with_suffix(".part")
    pending.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
    pending.replace(FILE)


def choose_directory():
    if platform.system() == "Darwin" and shutil.which("osascript"):
        command = ["osascript", "-e", 'POSIX path of (choose folder with prompt "Select a folder for Pocket Native Monitor / Selecciona una carpeta")']
    elif platform.system() == "Windows" and shutil.which("powershell.exe"):
        command = ["powershell.exe", "-NoProfile", "-STA", "-Command",
                   "Add-Type -AssemblyName System.Windows.Forms; "
                   "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                   "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
                   "$d.Description = 'Select a folder for Pocket Native Monitor'; "
                   "if ($d.ShowDialog() -eq 'OK') { [Console]::WriteLine($d.SelectedPath) }"]
    elif shutil.which("zenity"):
        command = ["zenity", "--file-selection", "--directory", "--title=Pocket Native Monitor"]
    elif shutil.which("kdialog"):
        command = ["kdialog", "--getexistingdirectory", str(Path.home())]
    else:
        raise RuntimeError("The folder picker is unavailable. Enter the directory path instead.")
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=180)
    path = result.stdout.strip()
    return path if result.returncode == 0 and path else None
