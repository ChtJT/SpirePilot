"""Interactive launcher for double-clicking Start.command or Start.cmd."""

import subprocess
import sys


def launch():
    if sys.version_info < (3, 10):
        print("请用 uv run -m spirepilot.launch 或 Python 3.10 及以上版本。")
        return 1
    print("SpirePilot · AI 实验版\n单人可观察 AI 或自己操作。多人空位由本地 AI 补齐，开局后仍能接手。")
    while True:
        size = input("1 单人　2 / 3 / 4 局域网队伍总人数（含 AI），回车选单人 › ").strip() or "1"
        if size in ("1", "2", "3", "4"):
            break
        print("请输入 1、2、3 或 4。")
    print("正在创建房间，请保留此窗口…", flush=True)
    return subprocess.call([sys.executable, "-m", "spirepilot", "room",
                            "--seats", size, "--open", *sys.argv[1:]])


if __name__ == "__main__":
    try:
        sys.exit(launch())
    except (EOFError, KeyboardInterrupt):
        print("房间已关闭。")
