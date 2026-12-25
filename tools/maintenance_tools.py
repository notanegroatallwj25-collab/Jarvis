"""Backups and the self-test: back up now, list backups, restore one (asks first), run the health check."""
from core import backup, health
from core.permissions import DANGEROUS
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
B = lambda d: {"type": "boolean", "description": d}


def _size(n):
    return f"{n / 2 ** 20:.1f} MB" if n > 2 ** 20 else f"{n / 1024:.0f} KB"


@tool("backup_now", "Back up his Jarvis data and settings now (memory, calendar, my life, settings, encrypted keys).", {})
def backup_now():
    r = backup.make("manual")
    skipped = f" Skipped: {', '.join(r['skipped'])}." if r["skipped"] else ""
    return f"Backed up {r['files']} files ({_size(r['bytes'])}), checked.{skipped}"


@tool("list_backups", "List the backups Jarvis has made (newest first).", {})
def list_backups():
    bs = backup.backups()
    if not bs:
        return "No backups yet."
    return "\n".join(f"{i}. {b['made']:%a %d %b %H:%M} ({b['kind']}, {_size(b['bytes'])})" for i, b in enumerate(bs[:15], 1))


@tool("restore_backup", "Put back his data from an earlier backup (replaces what is there now; a backup of the "
      "current state is made first, so it can be undone). Ask him which backup and what to restore.",
      {"backup": S("'latest', 'yesterday', or the number from list_backups"),
       "only": S("only these, comma separated: memory, secretary (calendar/tasks/notes), life, config, watches, "
                 "vault (keys), organizer... empty = everything")},
      risk=DANGEROUS, required=["backup"],
      describe=lambda a: f"restore Jarvis data from backup '{a.get('backup')}'" + (f" (only {a['only']})" if a.get("only")
                                                                                   else " (everything)"))
def restore_backup(backup="latest", only=""):
    import core.backup as B_
    b = B_.find(backup)
    if not b:
        raise ToolError(f"There is no backup '{backup}'. " + list_backups())
    words = [w.strip() for w in str(only or "").split(",") if w.strip()]
    try:
        r = B_.restore(b["path"], words or None)
    except ValueError as e:
        raise ToolError(str(e))
    return (f"Restored {len(r['restored'])} file(s) from {b['made']:%a %d %b %H:%M}: " + ", ".join(r["restored"][:8]) +
            (" ..." if len(r["restored"]) > 8 else "") + ". What was there before is saved as a 'before-restore' backup."
            " Settings apply at once; restart Jarvis if a restored database seems old.")


@tool("health_check", "Run Jarvis's self-test now (settings, databases, keys, disk, internet, microphone, speech model, "
      "backups, monitor; with full=true also a brain).", {"full": B("also ask one AI brain (uses a little quota)")})
def health_check(full=False):
    res = health.run(full=bool(full))
    return health.summary(res) + "\n" + "\n".join(f"{'OK  ' if s == 'ok' else s.upper():5} {n}: {d}" for n, s, d in res)
