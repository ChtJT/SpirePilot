#!/bin/sh
cd "$(dirname "$0")" || exit 1

# Finder may start Terminal without the paths configured in the interactive shell.
run_room() {
    for tool in "$(command -v uv)" "$HOME/.local/bin/uv" /opt/homebrew/bin/uv /usr/local/bin/uv; do
        if [ -x "$tool" ]; then
            "$tool" run --locked -m spirepilot.launch "$@"
            return $?
        fi
    done
    for tool in .venv/bin/python3 "$(command -v python3)" /opt/homebrew/bin/python3 /usr/local/bin/python3; do
        if [ -x "$tool" ] && [ "$tool" != /usr/bin/python3 ]; then
            "$tool" -m spirepilot.launch "$@"
            return $?
        fi
    done
    echo '请先安装 uv 或独立的 Python 3.10+，再运行启动器。'
    return 1
}

run_room "$@" && exit 0
printf '按回车关闭窗口…'
read -r answer
exit 1
