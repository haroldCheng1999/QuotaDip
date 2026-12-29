#!/bin/sh
set -eu
cd "$(dirname "$0")"
echo 'QuotaDip  ·  请选择操作，直接回车退出'
echo '1  查看最近 7 天用量（本地报告）'
echo '2  开启 Smart（保存和恢复任务摘录，2 个事件）'
echo '3  开启 Pro（增加工具采样、压缩前和子任务事件，共 5 个）'
echo '4  关闭自动保护，保留基础功能和历史记录'
echo '5  检查当前状态'
echo '6  卸载，保留本地数据'
echo '7  找回最近的暂停记录和恢复口令'
echo '长间隔后恢复大对话时，Smart 和 Pro 会在发送前自动暂停。'
echo '自动保护会在本机保存明文摘录。恢复时会发送给当前模型。'
printf '输入数字后回车 > '
read -r choice
case "$choice" in
  1) python3 -I -B quotadip.py report
     open "${CODEX_HOME:-$HOME/.codex}/quotadip/report.html" ;;
  2) exec python3 -I -B quotadip.py protect ;;
  3) exec python3 -I -B quotadip.py pro ;;
  4) exec python3 -I -B quotadip.py off ;;
  5) exec python3 -I -B quotadip.py doctor ;;
  6) exec python3 -I -B quotadip.py remove ;;
  7) exec python3 -I -B quotadip.py pauses ;;
  *) exit 0 ;;
esac
