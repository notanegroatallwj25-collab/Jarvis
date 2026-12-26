"""Automation: reminders, saved workflows, schedules and background jobs."""
import datetime, json, re
import yaml
from core import jobs
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}


def _quick_reminder(r, lang):
    m = re.match(r"Reminder saved for (\w+) (\d\d:\d\d)", r)
    if not m:
        return None
    return f"تم ضبط التذكير على الساعة {m.group(2)}." if lang == "ar" else f"Reminder set for {m.group(2)}, sir."


@tool("set_reminder", "Remind the user out loud later. Give minutes from now OR a clock time today/tomorrow (HH:MM). "
      "Reminders survive a restart.",
      {"text": S("what to remind him about"), "minutes": {"type": "number", "description": "minutes from now"},
       "at_time": S("clock time HH:MM, 24-hour")}, required=["text"],
      quick=lambda a, r, lang: _quick_reminder(r, lang))
def set_reminder(text, minutes=None, at_time=None):
    now = datetime.datetime.now()
    if at_time:
        try:
            h, m = map(int, str(at_time).strip().split(":")[:2])
        except ValueError:
            raise ToolError("at_time must look like 18:30")
        when = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if when <= now:
            when += datetime.timedelta(days=1)
    elif minutes is not None:
        when = now + datetime.timedelta(minutes=float(minutes))
    else:
        raise ToolError("give minutes or at_time")
    jobs.add_reminder(when, text)
    return f"Reminder saved for {when:%A %H:%M}: {text}"


@tool("list_reminders", "List the reminders that are waiting.")
def list_reminders():
    items = jobs.list_reminders()
    return "; ".join(f"{r['at'][:16]}: {r['text']}" for r in items) if items else "No reminders waiting."


@tool("list_workflows", "List saved workflows (automations), their schedules and steps.")
def list_workflows():
    wfs = jobs.load_workflows()
    if not wfs:
        return "No workflows saved yet."
    return " | ".join(f"{w['name']}: {w.get('description', '')} (schedule: {w.get('schedule') or 'none'}, "
                      f"{'enabled' if w.get('enabled', True) else 'disabled'}, {len(w.get('steps') or [])} steps)"
                      for w in wfs.values())


@tool("run_workflow", "Run a saved workflow now, in the background. Every step still asks permission when needed.",
      {"name": S("workflow name")})
def run_workflow(name):
    try:
        job = jobs.run_workflow(name)
    except KeyError as e:
        raise ToolError(str(e))
    return f"Started background job number {job.id}: {job.name}. I will tell you when it finishes."


def _wf_from_args(name, description, steps, schedule):
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except ValueError:
            steps = yaml.safe_load(steps)
    wf = {"name": name, "description": description or "", "enabled": True, "steps": steps}
    if schedule:
        wf["schedule"] = schedule
    return wf


@tool("save_workflow", "Save a reusable workflow (automation), optionally on a schedule. Steps are a list; each step "
      "is ONE of: {\"say\": text}, {\"tool\": tool_name, \"args\": {...}, \"save_as\": var}, "
      "{\"ask\": a request for the brain, may use {var}}, {\"wait\": seconds}. "
      "Schedules: 'daily 09:00', 'weekdays 08:30', 'weekends 10:00', 'mon,wed 18:00', 'every 30 minutes', "
      "'hourly', 'once 2026-12-24 18:00'.",
      {"name": S("short name, e.g. morning"), "description": S("what it does"),
       "steps": {"type": "array", "items": {"type": "object"}, "description": "the steps"},
       "schedule": S("optional schedule")}, risk=CONFIRM, required=["name", "steps"],
      describe=lambda a: f"save the workflow '{a.get('name')}'" + (f" to run {a.get('schedule')}" if a.get("schedule") else ""),
      details=lambda a: yaml.safe_dump(_wf_from_args(a.get("name"), a.get("description"), a.get("steps"),
                                                     a.get("schedule")), sort_keys=False, allow_unicode=True))
def save_workflow(name, steps, description="", schedule=None):
    wf = _wf_from_args(name, description, steps, schedule)
    try:
        path = jobs.save_workflow(wf)
    except ValueError as e:
        raise ToolError(f"the workflow was not saved: {e}")
    return f"Saved workflow {name} to {path}" + (f", scheduled {schedule}." if schedule else ".")


@tool("delete_workflow", "Delete a saved workflow.", {"name": S("workflow name")}, risk=CONFIRM,
      describe=lambda a: f"delete the workflow '{a.get('name')}'")
def delete_workflow(name):
    import os
    from send2trash import send2trash
    wfs = jobs.load_workflows()
    key = jobs._safe_name(name)
    if key not in wfs:
        raise ToolError(f"no workflow called {name}")
    send2trash(os.path.join(jobs.WORKFLOWS, wfs[key]["_file"]))
    return f"Workflow {name} sent to the Recycle Bin."


@tool("start_background_task", "Do a request in the background while the user does other things (research, "
      "downloads, long checks). He can ask 'status' any time.", {"request": S("the full request")})
def start_background_task(request):
    job = jobs.run_request_in_background(request)
    return f"Started background job number {job.id}. I will tell you when it is done."


@tool("job_status", "Show background jobs: running, finished and failed, with their last progress line.")
def job_status():
    items = jobs.list_jobs()
    if not items:
        return "No background jobs."
    return " | ".join(f"#{j['id']} {j['name']}: {j['status']} ({j['seconds']}s) {j['result'][:120] or j['last'][:120]}"
                      for j in items)


@tool("cancel_job", "Stop a background job by its number.", {"job_id": {"type": "number"}})
def cancel_job(job_id):
    how = jobs.cancel_job(job_id)
    if how == "ended":
        return f"Job {int(job_id)} was already over, so there was nothing to stop. job_status says how it ended."
    return f"I asked job {int(job_id)} to stop; it stops at its next step." if how else f"There is no job number {job_id}."


# ---------------------------------------------------------------- one switch for all background activity
@tool("pause_background", "Pause ALL scheduled background activity: scheduled workflows, the morning briefing, "
      "reminders (they wait and come after resume), PC health alerts and file indexing.", required=[])
def pause_background():
    from core import background
    background.set_paused(True, "voice")
    return "Paused all background activity. Reminders will wait until you resume it."


@tool("resume_background", "Turn scheduled background activity back on after a pause.", required=[])
def resume_background():
    from core import background
    background.set_paused(False, "voice")
    return "Background activity is running again. Any reminders that waited come now."


@tool("background_status", "Is background activity paused or running, and when is the next morning briefing?", required=[])
def background_status():
    from core import background, briefing, config
    on = config.get("briefing.enabled", True)
    return (background.status_text() + (f" Morning briefing: {config.get('briefing.time', '08:00')} "
            f"({config.get('briefing.days', 'every day')}), last given {briefing.last_given() or 'never'}."
            if on else " The morning briefing is off."))


# ---------------------------------------------------------------- morning briefing
@tool("morning_briefing", "Give the spoken morning briefing now: weather, calendar, free time, upcoming events, "
      "overdue and due tasks, reminders and important notices. Read it out as it is.", required=[])
def morning_briefing():
    from core import briefing
    return briefing.compose()


@tool("set_morning_briefing", "Change the automatic morning briefing: its time, which days, or turn it on/off.",
      {"time": S("HH:MM, 24-hour"), "days": S("'every day', 'weekdays', 'weekends' or day names like 'monday, friday'"),
       "enabled": {"type": "boolean"}}, required=[])
def set_morning_briefing(time=None, days=None, enabled=None):
    from core import config
    values = {}
    if time:
        m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", str(time).strip())
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            raise ToolError("time must look like 07:30")
        values["briefing.time"] = f"{int(m.group(1)):02d}:{m.group(2)}"
    if days:
        d = str(days).lower().strip()
        names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        if d not in ("every day", "daily", "weekdays", "weekends") and not all(x.strip() in names for x in d.split(",")):
            raise ToolError("days must be 'every day', 'weekdays', 'weekends' or day names")
        values["briefing.days"] = d
    if enabled is not None:
        values["briefing.enabled"] = bool(enabled)
    if not values:
        raise ToolError("Nothing to change: give a time, days or enabled.")
    config.save_values(values)
    return (f"Morning briefing {'on' if config.get('briefing.enabled', True) else 'off'}: "
            f"{config.get('briefing.time')} ({config.get('briefing.days')}).")
