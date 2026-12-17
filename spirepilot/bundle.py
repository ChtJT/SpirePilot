"""Build an offline source + adapter archive from the owner's local installation."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .install import ASSEMBLIES, PORTABLE, PROJECT, discover, release, source_digest
from .runtime import framework


def compiler(install):
    env = install.environment()
    version = subprocess.check_output([install.dotnet, "--version"], env=env, cwd=PROJECT,
                                      encoding="utf8").strip()
    versions = subprocess.check_output([install.dotnet, "--list-sdks"], env=env, cwd=PROJECT,
                                       encoding="utf8")
    for item in versions.splitlines():
        if item.startswith(version + " ["):
            return Path(item[len(version)+2:-1]) / version / "Roslyn/bincore/csc.dll"
    raise RuntimeError("找不到 .NET SDK 编译器。")


def compile_adapter(install, temp):
    host = install.build()
    target = host.parent.name
    shapes = PROJECT / "ports/obj/Release" / target / "Shapes.g.cs"
    globals_file = temp / "GlobalUsings.cs"
    namespaces = ["System", "System.Linq", "System.IO", "System.Collections.Generic",
                  "System.Threading", "System.Threading.Tasks"]
    globals_file.write_text("".join(f"global using {ns};\n" for ns in namespaces), encoding="utf8")
    csc = compiler(install)
    refs = list(framework(install.data))

    def compile_one(folder, name, kind, files, references):
        # Reference the platform assemblies in place, never package them.
        lines = ["-nologo", "-langversion:12", "-optimize+", "-nullable:enable", "-nostdlib+",
                 "-deterministic+", "-platform:anycpu", f"-t:{kind}", f'-out:"{temp / name}"']
        lines += [f'-r:"{p}"' for p in (*refs, *references)]
        lines += [f'"{p}"' for p in (globals_file, *files, *sorted((PROJECT / folder).glob("*.cs")))]
        response = temp / "build.rsp"
        response.write_text("\n".join(lines), encoding="utf-8-sig")
        subprocess.run([install.dotnet, str(csc), "-noconfig", "@" + str(response)],
                       cwd=PROJECT, env=install.environment(), check=True, timeout=180)

    compile_one("ports", "GodotSharp.dll", "library", [shapes], [])
    compile_one("host", "SpirePilot.dll", "exe", [], [temp / "GodotSharp.dll", install.data / "sts2.dll"])
    compile_one("search", "SpireSearch.dll", "exe", [], [])
    manifest = {name: hashlib.sha256((temp / name).read_bytes()).hexdigest() for name in ASSEMBLIES}
    manifest.update(source=source_digest(), game=release(install.data))
    (temp / "build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    PORTABLE.mkdir(exist_ok=True)
    for name in (*ASSEMBLIES, "build.json"):
        os.replace(temp / name, PORTABLE / name)


def package_files():
    # An explicit allowlist keeps private logs, Steam data and repository history out.
    for name in (".gitignore", ".gitattributes", "README.md", "TRAINING.md", "Directory.Build.props",
                 ".python-version", "pyproject.toml", "uv.lock", "Start.cmd", "Start.command"):
        yield PROJECT / name
    for pattern in ("host/*.cs", "host/*.csproj", "ports/*.cs", "ports/*.csproj",
                    "metadata/*.cs", "metadata/*.csproj", "spirepilot/*.py",
                    "search/*.cs", "search/*.csproj", "spirepilot/ai/*.py", "spirepilot/ai/weights.json",
                    "spirepilot/ai/styles.json", "spirepilot/ai/report.html", "examples/regent-dual.json",
                    "spirepilot/web/*.css", "spirepilot/web/*.html", "spirepilot/web/*.js",
                    "tests/*.py", "tests/*.cjs"):
        yield from sorted(PROJECT.glob(pattern))
    for name in (*ASSEMBLIES, "build.json"):
        yield PORTABLE / name


def main():
    parser = argparse.ArgumentParser(description="从本机游戏构建 SpirePilot 便携包")
    parser.add_argument("--game")
    args = parser.parse_args()
    install = discover(args.game, mode="sdk")
    dist = PROJECT / "dist"
    dist.mkdir(exist_ok=True)
    dest = dist / "SpirePilot-AI.zip"
    with tempfile.TemporaryDirectory(dir=dist) as directory:
        temp = Path(directory)
        compile_adapter(install, temp)
        with zipfile.ZipFile(temp / dest.name, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in package_files():
                if path.is_symlink():
                    raise ValueError(f"Unexpected symlink: {path}")
                archive.write(path, (Path("SpirePilot") / path.relative_to(PROJECT)).as_posix())
        os.replace(temp / dest.name, dest)
    print(dest)


if __name__ == "__main__":
    main()
