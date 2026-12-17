"""Start the adapter inside the installed game's CoreCLR in an isolated child.

Only the .NET platform libraries and the local no-display port are on the
trusted platform list. The adapter resolves game dependencies on demand.
"""

import ctypes as c
import os
import sys
from pathlib import Path


def library(data, platform=None):
    name = {"win32": "coreclr.dll", "darwin": "libcoreclr.dylib"}.get(platform or sys.platform,
                                                                       "libcoreclr.so")
    return data / name


def framework(data):
    for path in sorted(data.glob("*.dll")):
        if (path.name.startswith(("System.", "Microsoft.Win32.", "Microsoft.VisualBasic."))
                or path.stem in ("System", "netstandard", "mscorlib", "Microsoft.CSharp")):
            yield path


def strings(values):
    return (c.c_char_p * len(values))(*(item.encode("utf8") for item in values))


def check(code, operation):
    if code < 0:
        raise RuntimeError(f"Game runtime {operation} failed (0x{code & 0xffffffff:08X})")


def launch(data, host, args):
    base = host.parent
    native = library(data)
    try:
        clr = c.CDLL(str(native))
    except OSError as exc:
        raise RuntimeError(f"无法载入 {native.name}，请检查 Python 和游戏的 CPU 架构是否相同。{exc}") from exc
    trusted = list(framework(data))
    if host.name == "SpirePilot.dll":
        trusted.insert(0, base / "GodotSharp.dll")
    properties = {
        "TRUSTED_PLATFORM_ASSEMBLIES": os.pathsep.join(map(str, trusted)),
        "APP_PATHS": str(base),
        "NATIVE_DLL_SEARCH_DIRECTORIES": str(data),
        "APP_CONTEXT_BASE_DIRECTORY": str(base) + os.sep,
    }
    handle, domain = c.c_void_p(), c.c_uint()
    text, array = c.c_char_p, c.POINTER(c.c_char_p)
    clr.coreclr_initialize.argtypes = [text, text, c.c_int, array, array,
                                       c.POINTER(c.c_void_p), c.POINTER(c.c_uint)]
    clr.coreclr_execute_assembly.argtypes = [c.c_void_p, c.c_uint, c.c_int, array, text, c.POINTER(c.c_uint)]
    clr.coreclr_shutdown_2.argtypes = [c.c_void_p, c.c_uint, c.POINTER(c.c_int)]
    check(clr.coreclr_initialize(sys.executable.encode("utf8"), b"SpirePilot", len(properties),
                                 strings(properties), strings(properties.values()), c.byref(handle),
                                 c.byref(domain)), "initialize")
    result = c.c_uint()
    try:
        check(clr.coreclr_execute_assembly(handle, domain, len(args), strings(args),
                                           str(host).encode("utf8"), c.byref(result)), "execute")
    finally:
        clr.coreclr_shutdown_2(handle, domain, c.byref(c.c_int()))
    return result.value


if __name__ == "__main__":
    try:
        sys.exit(launch(Path(os.environ["STS2_DIR"]), Path(sys.argv[1]), sys.argv[2:]))
    except (AttributeError, OSError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
