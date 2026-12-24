# -*- coding: utf-8 -*-
"""دستور /mem (فقط ادمین اصلی): مصرف RAM ربات مادر و هر ربات فرزند. چیزی را تغییر نمی‌دهد."""
import os


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def rss_mb(pid):
    for line in _read(f"/proc/{pid}/status").splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return None


def container_mb():
    """(مصرف، سقف) کل سرویس از cgroup؛ اگر در دسترس نباشد None."""
    for used, limit in (("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.max"),
                        ("/sys/fs/cgroup/memory/memory.usage_in_bytes", "/sys/fs/cgroup/memory/memory.limit_in_bytes")):
        u, m = _read(used).strip(), _read(limit).strip()
        if u.isdigit():
            big = not m.isdigit() or int(m) > 1 << 50
            return int(u) / 1048576, None if big else int(m) / 1048576
    return None


def report(children: dict) -> str:
    """children: {شماره‌ی ربات: pid}"""
    mother = rss_mb(os.getpid()) or 0
    sizes = sorted(((rss_mb(pid), cid) for cid, pid in children.items() if rss_mb(pid)), reverse=True)
    lines = ["🧠 مصرف RAM (مگابایت)", f"ربات مادر: {mother:.0f}"]
    lines += [f"ربات #{cid}: {mb:.0f}" for mb, cid in sizes[:40]]
    total = sum(mb for mb, _ in sizes)
    lines.append(f"\nفرزندهای روشن: {len(sizes)} — جمع: {total:.0f}")
    if sizes:
        lines.append(f"میانگین هر فرزند: {total / len(sizes):.0f}")
    lines.append(f"جمع مادر و فرزندها: {mother + total:.0f}")
    box = container_mb()
    if box:
        lines.append(f"کل سرویس: {box[0]:.0f}" + (f" از {box[1]:.0f}" if box[1] else ""))
    lines.append("(جمع پردازه‌ها حافظه‌ی مشترک را چند بار می‌شمارد؛ «کل سرویس» شامل کش فایل هم هست.)")
    return "\n".join(lines)


def register(bot) -> None:
    import bot_core
    import bot_factory

    @bot.message_handler(commands=["mem"], chat_types=["private"],
                         func=lambda m: m.from_user.id in bot_core.ADMIN_IDS)
    def cmd_mem(m):
        with bot_factory._procs_lock:
            running = {cid: p.pid for cid, p in bot_factory._procs.items() if p.poll() is None}
        bot.send_message(m.chat.id, report(running), parse_mode="")
