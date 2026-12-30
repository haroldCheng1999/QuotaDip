#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
    echo 'Install Python 3.9 or newer. / 请先安装 Python 3.9 或更高版本。' >&2
    exit 1
fi
cat <<'MENU'
QuotaDip  ·  Press Enter to exit / 直接回车退出
1  Open the 7-day report / 查看最近 7 天用量（本地报告）
2  Enable Smart (2 hooks) / 开启 Smart（保存和恢复摘录，2 个事件）
3  Enable Pro (5 hooks) / 开启 Pro（增加工具采样、压缩前和子任务事件，共 5 个）
4  Turn off protection, keep Core / 关闭自动保护，保留基础功能和历史记录
5  Check installation / 检查当前状态
6  Uninstall, keep local data / 卸载，保留本地数据
7  Find recent pauses and codes / 找回最近的暂停记录和恢复口令
Smart and Pro may pause large requests after a break.
Excerpts are stored locally in plaintext. Recovery sends selected text to your model.
长间隔后恢复大对话时，Smart 和 Pro 会在发送前自动暂停。
自动保护会在本机保存明文摘录。恢复时会发送给当前模型。
MENU
printf 'Choice / 输入数字后回车 > '
read -r choice || exit 0
case "$choice" in
  1) python3 -I -B quotadip.py report
     open "${CODEX_HOME:-$HOME/.codex}/quotadip/report.html" ;;
  2) exec python3 -I -B quotadip.py protect ;;
  3) exec python3 -I -B quotadip.py pro ;;
  4) exec python3 -I -B quotadip.py off ;;
  5) exec python3 -I -B quotadip.py doctor ;;
  6) exec python3 -I -B quotadip.py remove ;;
  7) exec python3 -I -B quotadip.py pauses ;;
  '') exit 0 ;;
  *) echo 'Invalid choice. Enter 1–7 or press Enter to exit. / 无效选项，请输入 1–7 或直接回车退出。' >&2; exit 2 ;;
esac
