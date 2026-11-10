# macOS 26 kernel leak (data.kalloc.1024) warning. macOS only.
# Run it as `/bin/zsh <this file>` (for example from a launchd job); executing it through a #! line adds to the leak.
LOG=$HOME/Library/Logs/kalloc-watch.log
# Warn at KALLOC_WARN elements; KALLOC_LIMIT is the count to reboot before. Defaults are the values measured on one machine.
KALLOC_WARN=${KALLOC_WARN:-12000000}
KALLOC_LIMIT=${KALLOC_LIMIT:-19800000}
k=$(/usr/bin/zprint 2>/dev/null | /usr/bin/awk '/^data\.kalloc\.1024 /{print $(NF-2)}')
# My processes whose executable (first txt entry) is gone from disk = still running after an update deleted the executable
orph=$(/usr/sbin/lsof -nP -u "$(/usr/bin/id -u)" -a -d txt -Fpn 2>/dev/null | /usr/bin/awk '
  /^p/ {pid=substr($0,2); seen=0; next}
  /^n/ && !seen {seen=1; f=substr($0,2); if (system("[ -e \"" f "\" ]")) {n=split(f,a,"/"); c[a[n]]++; t++}}
  END {s=""; for (x in c) s=s " " x "×" c[x]; printf "%d%s", t, s}')
cnt=${orph%% *}
echo "$(/bin/date '+%F %T') kalloc=${k:-?} orphan=${orph}" >> "$LOG"
msg=""
[ "${k:-0}" -ge "$KALLOC_WARN" ] && msg="Kernel leak zone at ${k} elements (about $((k/1048576)) GB). Save your work and reboot before ${KALLOC_LIMIT}"
[ "${cnt:-0}" -gt 0 ] && msg="${msg:+$msg / }${cnt} processes running with a deleted executable: restart them"
[ -n "$msg" ] && /usr/bin/osascript -e "display notification \"$msg\" with title \"Memory leak warning\"" >/dev/null 2>&1
exit 0
