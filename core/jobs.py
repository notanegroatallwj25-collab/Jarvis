"""Background jobs, saved workflows and the scheduler.

Workflow = a YAML file in workflows\\. Example (workflows\\morning.yaml):

    name: morning
    description: Morning briefing
    schedule: daily 09:00          # optional. Also: weekdays 08:30, weekends 10:00, mon,wed 18:00,
                                   #   every 30 minutes, every 2 hours, hourly, once 2026-12-24 18:00
    enabled: true
    steps:
      - say: Good morning sir, here is your briefing.
      - tool: system_status            # run one tool (it still goes through the permission gate)
        save_as: status
      - ask: Tell me the weather in Amman today in one sentence.   # a request for the brain
      - ask: "Mention this PC status only if something looks wrong: {status}"

Every step goes through the normal permission gate. A background job that needs approval asks you out loud
(or with the GUI buttons), the same way as a normal task."""
import datetime, json, os, re, threading, time, traceback
import yaml
from core import config, events, voice
from core import tool_registry as registry
from core.config import ROOT
from core.logger import log_action

WORKFLOWS = os.path.join(ROOT, "workflows")
STATE = os.path.join(ROOT, "data", "schedule_state.json")
REMINDERS = os.path.join(ROOT, "data", "reminders.json")
_jobs, _next_id, _lock = {}, 1, threading.Lock()
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class Job:
    def __init__(self, name, kind):
        global _next_id
        with _lock:
            self.id, _next_id = _next_id, _next_id + 1
        self.name, self.kind = name, kind
        self.status, self.result, self.log = "running", "", []
        self.started, self.ended = time.time(), None
        self.cancel = threading.Event()

    def note(self, text):
        line = f"{datetime.datetime.now():%H:%M:%S} {text}"
        self.log.append(line)
        del self.log[:-200]
        events.emit("job", id=self.id, name=self.name, status=self.status, line=line)

    def as_dict(self):
        return {"id": self.id, "name": self.name, "kind": self.kind, "status": self.status,
                "result": self.result[:300], "started": time.strftime("%H:%M", time.localtime(self.started)),
                "seconds": round((self.ended or time.time()) - self.started), "last": self.log[-1] if self.log else ""}


def start_job(name, func, kind="task", announce=True):
    """Run func(job) in the background. func returns the result text."""
    job = Job(name, kind)
    _jobs[job.id] = job

    def run():
        try:
            job.note("started")
            job.result = str(func(job) or "finished")
            # what it says itself counts: stopped too late means it was finished, and a job that gave up is not done
            ended_early = job.cancel.is_set() and re.match(r"(?i)(?:cancelled|stopped)\b", job.result)
            job.status = "cancelled" if ended_early else "failed" if getattr(job, "failed", False) else "done"
        except Exception as e:
            job.status, job.result = "cancelled" if job.cancel.is_set() else "failed", f"{type(e).__name__}: {e}"
            log_action("JOB_ERROR", f"#{job.id} {name}: {traceback.format_exc()[-400:]}")
        job.ended = time.time()
        job.note(f"{job.status}: {job.result[:200]}")
        log_action("JOB", f"#{job.id} {name} {job.status}: {job.result[:200]}")
        if announce and job.status != "cancelled" and not getattr(job, "quiet", False):
            word = "finished" if job.status == "done" else "failed"
            events.notify("jobs", f"Background job {name} {word}. {job.result[:300]}", "Background job")
    threading.Thread(target=run, daemon=True, name=f"job-{job.id}").start()
    return job


def list_jobs():
    return [j.as_dict() for j in sorted(_jobs.values(), key=lambda j: j.id)][-20:]


def cancel_job(job_id):
    j = _jobs.get(int(job_id))
    if not j:
        return False
    if j.status != "running":
        return "ended"
    j.cancel.set()
    return True


def spoken_summary():
    jobs = list_jobs()
    if not jobs:
        return "There are no background jobs, sir."
    running = [j for j in jobs if j["status"] == "running"]
    recent = [j for j in jobs if j["status"] != "running"][-3:]
    parts = []
    if running:
        parts.append("Running: " + "; ".join(f"number {j['id']}, {j['name']}, for {j['seconds']} seconds" for j in running) + ".")
    else:
        parts.append("Nothing is running right now.")
    for j in recent:
        parts.append(f"Job {j['id']}, {j['name']}, {j['status']}: {j['result'][:120]}.")
    return " ".join(parts)


# ---------------------------------------------------------------- workflows
def _safe_name(name):
    return re.sub(r"[^a-z0-9_-]+", "_", str(name).lower()).strip("_")[:50] or "workflow"


def load_workflows():
    out = {}
    os.makedirs(WORKFLOWS, exist_ok=True)
    for fn in sorted(os.listdir(WORKFLOWS)):
        if fn.endswith((".yaml", ".yml")):
            try:
                with open(os.path.join(WORKFLOWS, fn), encoding="utf-8") as f:
                    wf = yaml.safe_load(f) or {}
                wf.setdefault("name", fn.rsplit(".", 1)[0])
                wf["_file"] = fn
                out[_safe_name(wf["name"])] = wf
            except Exception as e:
                print(f"   [workflow {fn} has an error: {e}]")
    return out


def validate(wf):
    """Return a list of problems with a workflow (empty = fine)."""
    problems = []
    if not isinstance(wf.get("steps"), list) or not wf["steps"]:
        problems.append("it has no steps")
    for i, st in enumerate(wf.get("steps") or [], 1):
        if not isinstance(st, dict) or not ({"tool", "ask", "say", "wait"} & set(st)):
            problems.append(f"step {i} needs one of: tool, ask, say, wait")
        elif "tool" in st and st["tool"] not in registry.TOOLS:
            problems.append(f"step {i}: there is no tool called {st['tool']}")
    if wf.get("schedule") and parse_schedule(wf["schedule"]) is None:
        problems.append(f"I don't understand the schedule '{wf['schedule']}'")
    return problems


def save_workflow(wf):
    problems = validate(wf)
    if problems:
        raise ValueError("; ".join(problems))
    os.makedirs(WORKFLOWS, exist_ok=True)
    path = os.path.join(WORKFLOWS, _safe_name(wf["name"]) + ".yaml")
    clean = {k: v for k, v in wf.items() if not k.startswith("_")}
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(clean, f, sort_keys=False, allow_unicode=True)
    return path


def _fill(value, saved):
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: str(saved.get(m.group(1), m.group(0)))[:3000], value)
    if isinstance(value, dict):
        return {k: _fill(v, saved) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, saved) for v in value]
    return value


def run_workflow_steps(wf, job):
    from core import brain
    saved, outputs = {}, []
    max_fail = int(config.get("agent.max_failures", 3))
    fails = 0
    for i, st in enumerate(wf.get("steps") or [], 1):
        if job.cancel.is_set():
            return "cancelled"
        if "say" in st:
            voice.say(_fill(st["say"], saved), wait=False)
            job.note(f"step {i}: said it")
            continue
        if "wait" in st:
            end = time.time() + min(float(st["wait"]), 3600)
            while time.time() < end and not job.cancel.is_set():
                time.sleep(0.5)
            continue
        if "tool" in st:
            result, ok = registry.execute_ex(st["tool"], _fill(st.get("args") or {}, saved), background=True,
                                             cancel=job.cancel)
        else:
            request = _fill(st["ask"], saved)
            msgs = [{"role": "system", "content": brain.system_prompt(request, "fast") +
                     "\nYou are running a step of a saved workflow in the background. Answer in 1-3 sentences."},
                    {"role": "user", "content": request}]
            used = []
            tier = brain.route(request)
            try:
                result = brain.run_agent(request, msgs, tier, used, job.cancel, speak=False, checkpoint=False,
                                         background=True)
                ok = bool(result)
            except Exception as e:
                result, ok = f"Error: {e}", False
            if st.get("speak", True) and result:
                voice.say(result, wait=False)
        job.note(f"step {i} ({st.get('tool') or 'ask'}): {'ok' if ok else 'FAILED'} - {str(result)[:150]}")
        if st.get("save_as"):
            saved[st["save_as"]] = result
        outputs.append(str(result))
        if not ok:
            fails += 1
            if st.get("stop_on_error", True) or fails >= max_fail:
                job.failed = True
                return f"it could not go on after step {i}: {str(result)[:200]}"
    return outputs[-1][:300] if outputs else "all steps done"


def run_workflow(name, announce=True):
    wfs = load_workflows()
    key = _safe_name(name)
    if key not in wfs:
        import difflib
        close = difflib.get_close_matches(key, list(wfs), n=1, cutoff=0.5)
        if not close:
            raise KeyError(f"no workflow called {name}. Saved workflows: {', '.join(wfs) or 'none'}")
        key = close[0]
    wf = wfs[key]
    return start_job(f"workflow {wf['name']}", lambda job: run_workflow_steps(wf, job), "workflow", announce)


def run_request_in_background(request):
    """Any natural-language request, done quietly in the background."""
    from core import brain

    def go(job):
        msgs = [{"role": "system", "content": brain.system_prompt(request, "smart") +
                 "\nYou are working in the background; he is doing something else. Finish the task, then give a "
                 "short summary of the result."},
                {"role": "user", "content": request}]
        steps = []
        said = brain.run_agent(request, msgs, brain.route(request), [], job.cancel, speak=False, checkpoint=False, background=True, steps=steps)
        # it only started another job (a game...): that one tells him when it is really finished, "finished" now would be false
        did = [s for s in steps if s[0] != "update_plan"]
        job.quiet = bool(did) and all(s[0] in ("make_project", "change_project") and s[2] for s in did)
        return said
    return start_job(request[:60], go, "task")


# ---------------------------------------------------------------- schedules
def parse_schedule(text):
    """Turn 'daily 09:00' etc. into a dict, or None if not understood."""
    s = str(text or "").strip().lower()
    s = s.replace("every day at", "daily").replace("every morning at", "daily").replace("each day at", "daily")
    m = re.fullmatch(r"every (\d+) ?(minutes?|mins?|hours?|h)", s)
    if m:
        n = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
        return {"every_min": max(1, n)}
    if s == "hourly":
        return {"every_min": 60}
    m = re.fullmatch(r"once (\d{4}-\d\d-\d\d)[ t](\d{1,2}):(\d\d)", s)
    if m:
        return {"once": f"{m.group(1)} {int(m.group(2)):02d}:{m.group(3)}"}
    m = re.fullmatch(r"(daily|weekdays|weekends|[a-z]{3}(?:,[a-z]{3})*) (?:at )?(\d{1,2}):(\d\d)( ?[ap]m)?", s)
    if m:
        h, mi = int(m.group(2)), int(m.group(3))
        if m.group(4):
            h = h % 12 + (12 if "p" in m.group(4) else 0)
        when = m.group(1)
        days = (list(range(7)) if when == "daily" else [0, 1, 2, 3, 4] if when == "weekdays"
                else [5, 6] if when == "weekends" else [DAYS.index(d) for d in when.split(",") if d in DAYS])
        if not days or h > 23 or mi > 59:
            return None
        return {"days": days, "time": f"{h:02d}:{mi:02d}"}
    return None


def is_due(sched, last_run, now):
    if "every_min" in sched:
        return last_run is None or (now - last_run).total_seconds() >= sched["every_min"] * 60 - 5
    if "once" in sched:
        at = datetime.datetime.strptime(sched["once"], "%Y-%m-%d %H:%M")
        return last_run is None and now >= at and (now - at).total_seconds() < 3600
    if now.weekday() not in sched["days"] or now.strftime("%H:%M") < sched["time"]:
        return False
    today_at = now.replace(hour=int(sched["time"][:2]), minute=int(sched["time"][3:]), second=0, microsecond=0)
    if (now - today_at).total_seconds() > 3600:          # missed by more than an hour (PC was off): skip today
        return False
    return last_run is None or last_run < today_at


_files = threading.RLock()       # reading, changing and saving one of these files is one step


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError:                           # damaged: kept under another name, never written over as if it were empty
        aside = f"{path}.damaged-{datetime.datetime.now():%Y%m%d-%H%M%S}"
        try:
            os.replace(path, aside)
            log_action("DAMAGED_FILE", f"{os.path.basename(path)} could not be read; kept as {os.path.basename(aside)}")
            events.notify("system", f"Sir, my file {os.path.basename(path)} was damaged. I kept it and started a new one; the last backup has the older version.")
        except OSError as e:
            raise RuntimeError(f"{os.path.basename(path)} cannot be read and not be moved: nothing was changed") from e
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    __import__('core.tasks', fromlist=['x']).replace_retry(tmp, path)


# ---------------------------------------------------------------- reminders (survive a restart)
def add_reminder(when, text, tag=None):
    with _files:
        items = _read_json(REMINDERS, [])
        items.append({"at": when.strftime("%Y-%m-%d %H:%M:%S"), "text": text, **({"tag": tag} if tag else {})})
        _write_json(REMINDERS, items)


def remove_reminders(tag):
    """Remove waiting reminders that carry this tag (e.g. 'event:3'). Returns how many."""
    with _files:
        items = _read_json(REMINDERS, [])
        keep = [r for r in items if r.get("tag") != tag]
        if len(keep) != len(items):
            _write_json(REMINDERS, keep)
    return len(items) - len(keep)


def list_reminders():
    return _read_json(REMINDERS, [])


def _check_reminders(now):
    from core import background
    if background.is_paused():
        return                                   # they wait; said after resume ("a little late")
    def is_now(r):
        try:
            return datetime.datetime.strptime(r["at"], "%Y-%m-%d %H:%M:%S") <= now
        except (KeyError, TypeError, ValueError):            # one broken entry must not stop all the others
            return False
    with _files:
        items = _read_json(REMINDERS, [])
        due = [r for r in items if is_now(r)]
        if due:
            _write_json(REMINDERS, [r for r in items if r not in due])
    if due:
        for r in due:
            late = (now - datetime.datetime.strptime(r["at"], "%Y-%m-%d %H:%M:%S")).total_seconds() > 300
            off = _started_at and r["at"] < _started_at      # it was due before this start: he was not running then
            why = "" if not late else f" (a little late, it was for {r['at'][11:16]}: " + ("I was off then)" if off else "background was paused)")
            events.notify("reminders", f"Reminder, sir{why}: {r['text']}",
                          "Reminder")
            log_action("REMINDER", r["text"])


def _scheduler_loop():
    while True:
        try:
            now = datetime.datetime.now()
            _check_reminders(now)
            from core import background, briefing
            briefing.check(now)
            paused = background.is_paused()
            state = _read_json(STATE, {})
            for key, wf in load_workflows().items():
                if not wf.get("schedule") or wf.get("enabled", True) is False:
                    continue
                sched = parse_schedule(wf["schedule"])
                if not sched:
                    continue
                last = state.get(key)
                try:
                    last_dt = datetime.datetime.fromisoformat(last) if last else None
                except (TypeError, ValueError):
                    last_dt = None
                if "every_min" in sched and last_dt is None:      # first time seen: start counting from now
                    state[key] = now.isoformat(timespec="seconds"); _write_json(STATE, state)
                    continue
                if is_due(sched, last_dt, now):
                    state[key] = now.isoformat(timespec="seconds")
                    _write_json(STATE, state)                 # before it runs: after a crash it must not run (and send) a second time
                    if paused:
                        log_action("SCHEDULE", f"skipped workflow {wf['name']}: background is paused")
                        continue
                    log_action("SCHEDULE", f"running workflow {wf['name']} ({wf['schedule']})")
                    try:
                        run_workflow(key)
                    except Exception as e:                    # the others still get their turn
                        log_action("SCHEDULER_ERROR", f"{key}: {e}")
        except Exception as e:
            log_action("SCHEDULER_ERROR", e)
        time.sleep(20)


_started = False
_started_at = ""


def start_scheduler():
    global _started, _started_at
    if _started:
        return
    _started, _started_at = True, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    threading.Thread(target=_scheduler_loop, daemon=True, name="scheduler").start()
    n = sum(1 for w in load_workflows().values() if w.get("schedule") and w.get("enabled", True))
    print(f"Scheduler running ({n} scheduled workflow{'s' if n != 1 else ''}).")
