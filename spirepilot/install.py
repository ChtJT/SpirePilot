"""Find a Steam install without copying libraries or changing game files."""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .runtime import library

PROJECT = Path(__file__).resolve().parents[1]
TITLE = "Slay the Spire 2"
PORTABLE = PROJECT / "prebuilt-ai"
ASSEMBLIES = ("SpirePilot.dll", "GodotSharp.dll", "SpireSearch.dll")


def source_digest():
    digest = hashlib.sha256()
    for folder in ("host", "ports", "metadata", "search"):
        for file in sorted((PROJECT / folder).glob("*.cs")):
            digest.update(file.name.encode())
            digest.update(file.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def release(data):
    for folder in (data.parent, data):
        try:
            return json.loads((folder / "release_info.json").read_text(encoding="utf8"))["version"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return "unknown"


def steam_build(data):
    """Read only branch and build. Never expose accounts or library paths."""
    root = next((p for p in data.parents if p.name.lower() == "steamapps"), None)
    if root is None:
        return {}
    try:
        text = (root / "appmanifest_2868840.acf").read_text(encoding="utf8")
    except (OSError, UnicodeError):
        return {}
    def field(key):
        match = re.search(r'"' + key + r'"\s+"([\w.-]+)"', text, re.I)
        return match[1] if match else ""
    if field("appid") != "2868840" or not field("buildid").isdecimal():
        return {}
    return {"branch": field("BetaKey") or "public", "build": field("buildid")}


def portable_available(data):
    if not library(data).is_file():
        return False
    try:
        info = json.loads((PORTABLE / "build.json").read_text(encoding="utf8"))
        return info["source"] == source_digest() and all(
            hashlib.sha256((PORTABLE / name).read_bytes()).hexdigest() == info[name]
            for name in ASSEMBLIES)
    except (OSError, ValueError, KeyError, TypeError):
        return False


@dataclass(frozen=True)
class Install:
    data: Path
    pack: Path
    dotnet: Optional[str]

    def command(self, host):
        if self.dotnet:
            return [self.dotnet, str(host)]
        return [sys.executable, "-I", str(PROJECT / "spirepilot/runtime.py"), str(host)]

    def environment(self):
        return dict(os.environ, STS2_DIR=str(self.data), DOTNET_NOLOGO="1",
                    DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_CLI_UI_LANGUAGE="en-US")

    def build(self, *, search=False):
        assembly = "SpireSearch.dll" if search else "SpirePilot.dll"
        project = "search/Search.csproj" if search else "host/Host.csproj"
        if not self.dotnet:
            return PORTABLE / assembly
        cmd = [self.dotnet, "build", project, "-c", "Release", "-v:q",
               "-t:Build", "-getProperty:TargetPath", "-p:UseSharedCompilation=false", "-m:1"]
        result = subprocess.run(cmd, cwd=PROJECT, env=self.environment(), capture_output=True,
                                text=True, encoding="utf8", errors="replace", timeout=180)
        if result.returncode:
            raise RuntimeError((result.stdout + result.stderr)[-3000:].strip())
        for line in reversed(result.stdout.splitlines()):
            if line.endswith(assembly) and Path(line).is_file():
                return Path(line)
        raise RuntimeError(f"编译未生成 {assembly}。请检查 .NET SDK 版本。")


def steam_roots():
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                yield Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            pass
        for key in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.getenv(key):
                yield Path(os.environ[key]) / "Steam"
    elif sys.platform == "darwin":
        yield Path.home() / "Library/Application Support/Steam"
        for disk in Path("/Volumes").glob("*"):
            yield disk / "SteamLibrary"
    else:
        yield Path.home() / ".local/share/Steam"
        yield Path.home() / ".steam/steam"


def libraries(steam):
    yield steam
    try:
        text = (steam / "steamapps/libraryfolders.vdf").read_text(encoding="utf8")
    except OSError:
        return
    for path in re.findall(r'"path"\s+"([^"]+)"', text, flags=re.I):
        yield Path(path.replace("\\\\", "\\"))


def data_folders(folder, machine=None):
    arch = (machine or platform.machine()).lower()
    suffix = "arm64" if arch in ("arm64", "aarch64") else "x86_64"
    yield folder
    for base in (folder, folder / "Contents/Resources",
                 folder / "SlayTheSpire2.app/Contents/Resources"):
        yield base / ("data_sts2_macos_" + suffix)
        yield base / ("data_sts2_windows_" + suffix)
        yield from sorted(base.glob("data_sts2_*"))


def locate(explicit=None):
    explicit = explicit or os.getenv("STS2_DIR")
    folders = [Path(explicit).expanduser()] if explicit else (
        library / "steamapps/common" / TITLE for root in steam_roots() for library in libraries(root)
    )
    for folder in folders:
        for data in data_folders(folder):
            if not all((data / name).is_file() for name in ("sts2.dll", "GodotSharp.dll")):
                continue
            for parent in (data, data.parent):
                for name in (TITLE + ".pck", "SlayTheSpire2.pck", "sts2.pck"):
                    if (parent / name).is_file():
                        return data.resolve(), (parent / name).resolve()
    raise FileNotFoundError("找不到 sts2.dll、GodotSharp.dll 和游戏资源包。请用 --game 指定游戏安装目录。")


def discover(explicit=None, mode=None):
    data, pack = locate(explicit)
    mode = mode or os.getenv("SPIREPILOT_RUNTIME", "auto")
    if mode not in ("game", "sdk", "auto"):
        raise ValueError("SPIREPILOT_RUNTIME must be auto, game, or sdk")
    if mode != "sdk" and portable_available(data):
        if sys.platform == "darwin" and (sys.executable.startswith("/Library/Developer/")
                                         or sys.executable.startswith("/Applications/Xcode")
                                         or sys.executable == "/usr/bin/python3"):
            raise RuntimeError("请用 uv run -m spirepilot doctor 或独立 Python，苹果开发工具自带的 Python 无法加载本机游戏运行时。")
        return Install(data, pack, None)
    if mode == "game":
        raise FileNotFoundError("找不到匹配的便携适配器或游戏运行时，请重新解压便携包。")
    dotnet = shutil.which(os.getenv("DOTNET", "dotnet"))
    if not dotnet:
        raise FileNotFoundError("源码构建需要 .NET SDK 10 或 11。也可使用带 prebuilt 的完整便携包。")
    return Install(data, pack, dotnet)
