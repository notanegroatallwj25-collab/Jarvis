"""The buttons, boxes and menus of the window in front as a numbered list, straight from Windows (what screen readers
use). No screenshot, no guessing where something is, and after every action the control itself is read again.
The idea comes from Skydive-style assistants; this is Jarvis's own code. Games and apps that draw everything themselves
give no list: then click_text / click are used as before."""
import os, re, time
import win32gui
from core.tool_registry import tool, ToolError
from tools import screen as scr

S = scr.S
KINDS = {"ButtonControl": "button", "HyperlinkControl": "link", "EditControl": "text box", "CheckBoxControl": "checkbox",
         "RadioButtonControl": "option", "ComboBoxControl": "dropdown", "ListItemControl": "item", "TabItemControl": "tab",
         "MenuItemControl": "menu item", "TreeItemControl": "item", "SplitButtonControl": "button", "SliderControl": "slider",
         "DocumentControl": "page or document"}
MOST, SECONDS = 120, 4
_last = {"hwnd": 0, "title": "", "at": 0.0, "items": []}      # items: (kind, name, rect, runtime id)


def _short(s, n=60):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def is_password(c):
    """Also True when Windows does not say: then the box is treated as secret."""
    try:
        return bool(c.IsPassword)
    except Exception:
        return True


def value(c):
    """The text inside a box, or None when it cannot be read (never of a password box)."""
    if is_password(c):
        return None
    import uiautomation as auto
    try:
        if c.GetPattern(auto.PatternId.ValuePattern):
            return c.GetValuePattern().Value or ""
        if c.GetPattern(auto.PatternId.TextPattern):
            return c.GetTextPattern().DocumentRange.GetText(20000) or ""
    except Exception:
        pass
    return None


def _state(c, kind):
    import uiautomation as auto
    try:
        if kind == "checkbox":
            return " [on]" if c.GetTogglePattern().ToggleState == 1 else " [off]"
        if kind in ("option", "tab", "item") and c.GetPattern(auto.PatternId.SelectionItemPattern):
            return " [selected]" if c.GetSelectionItemPattern().IsSelected else ""
        if kind == "text box":
            if is_password(c):
                return " [password: his to fill in]"
            v = value(c)
            return f" = '{_short(v, 50)}'" if v else " [empty]"
    except Exception:
        pass
    return ""


def _collect(root):
    """[(control, kind, name, rect)] of what can be used and is in view, from top to bottom."""
    out, stack, end = [], [(root, 0)], time.time() + SECONDS
    while stack and len(out) < MOST and time.time() < end:
        c, depth = stack.pop()
        try:
            kind, name, r = KINDS.get(c.ControlTypeName), _short(c.Name), c.BoundingRectangle
            seen = r.width() > 2 and r.height() > 2 and not c.IsOffscreen
            if kind and seen and c.IsEnabled and (name or kind == "text box") and (kind != "page or document" or c.IsKeyboardFocusable):
                out.append((c, kind, name, (r.left, r.top, r.right, r.bottom)))
            if depth < 40:
                stack += [(k, depth + 1) for k in reversed(c.GetChildren())]
        except Exception:
            continue                                   # it disappeared while we were looking
    return out


@tool("list_controls", "List the buttons, links, text boxes, checkboxes, tabs and menu items of the window in front, each with a "
      "number, its state and what a box contains. Faster and more exact than a screenshot for normal Windows apps and "
      "browsers (not games). Then act with use_control.",
      {"search": S("optional: only controls whose name contains this")}, required=[], screen=True, untrusted=True)
def list_controls(search=""):
    import uiautomation as auto
    scr._step_aside()
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or win32gui.GetClassName(hwnd) in ("Shell_TrayWnd", "Progman", "WorkerW"):
        from core import desktop                       # the taskbar or the desktop: he means the app window on top
        top = next((w for w in desktop.windows() if w.pid != os.getpid() and not win32gui.IsIconic(w.hwnd)), None)
        if top and desktop.focus(top.hwnd):
            hwnd = top.hwnd
    title = win32gui.GetWindowText(hwnd)
    with auto.UIAutomationInitializerInThread():
        found = _collect(auto.ControlFromHandle(hwnd))
        _last.update(hwnd=hwnd, title=title, at=time.time(),
                     items=[(kind, name, rect, tuple(c.GetRuntimeId())) for c, kind, name, rect in found])
        lines = [f"{n}. {kind} '{name}'{_state(c, kind)}" for n, (c, kind, name, _) in enumerate(found, 1)
                 if not search or search.lower() in name.lower()]
    if not found:
        return f"'{title}' shows no list of its controls (a game, or an app that draws itself). Use read_screen_text and click_text."
    if not lines:
        return f"No control named like '{search}' in '{title}' ({len(found)} others)."
    return f"Window '{title}': " + "; ".join(lines) + ("; ... (more: use search)" if len(found) >= MOST else "")


def _again(number):
    """The same control, found again now. An old number must never press something else."""
    import uiautomation as auto
    items = _last["items"]
    if not 1 <= number <= len(items):
        raise ToolError(f"There is no number {number}. Call list_controls first.")
    if win32gui.GetForegroundWindow() != _last["hwnd"] or time.time() - _last["at"] > 120:
        raise ToolError("Another window is in front now, or the list is old. Call list_controls again.")
    kind, name, rect, rid = items[number - 1]
    found = _collect(auto.ControlFromHandle(_last["hwnd"]))
    for c, k, n, r in found:
        if tuple(c.GetRuntimeId()) == rid and k == kind and n == name:
            return c, kind, name, r
    same = [x for x in found if x[1] == kind and x[2] == name]
    if name and len(same) == 1:                        # the app rebuilt its list: it is still the only one of that name
        return same[0]
    raise ToolError(f"{kind} '{name}' is not there any more. Call list_controls again.")


def plain(s):
    return re.sub(r"\s+", " ", (s or "").replace("\u200b", "").replace("\ufffc", "")).strip()


def judge(before, after, text):
    """What typing really did: 'yes', 'no' (certainly not there) or '?' (this box cannot be read)."""
    if after is None:
        return "?"
    if plain(text) in plain(after) and (after != before or before is None or plain(before) == plain(text)):
        return "yes"
    return "no" if before is not None and after == before and len(after) < 20000 else "?"


def read_until(c, before, text, seconds=1.2):
    end = time.time() + seconds
    while True:
        after = value(c)
        got = judge(before, after, text)
        if got == "yes" or time.time() > end:
            return got, after
        time.sleep(0.15)


def _look():
    """(window, title, its controls with their states): compared before and after, so a video playing elsewhere never
    counts as 'it worked'."""
    import uiautomation as auto
    h = win32gui.GetForegroundWindow()
    return h, win32gui.GetWindowText(h), [f"{k} '{n}'{_state(c, k)}" for c, k, n, _ in _collect(auto.ControlFromHandle(h))] if h else []


def _press(c, kind):
    """Press it through Windows itself, without the mouse. False when this control has no such way."""
    import uiautomation as auto
    try:
        if kind in ("text box", "page or document"):
            c.SetFocus(); return True
        if c.GetPattern(auto.PatternId.InvokePattern):
            c.GetInvokePattern().Invoke(); return True
        if c.GetPattern(auto.PatternId.SelectionItemPattern):
            c.GetSelectionItemPattern().Select(); return True
        if c.GetPattern(auto.PatternId.TogglePattern):
            c.GetTogglePattern().Toggle(); return True
        if c.GetPattern(auto.PatternId.ExpandCollapsePattern):
            p = c.GetExpandCollapsePattern()
            (p.Collapse() if p.ExpandCollapseState == 1 else p.Expand()); return True
    except Exception as e:
        print("   [pressing directly did not work, using the mouse]", str(e)[:80])
    return False


@tool("use_control", "Use a control from list_controls by its number: press (buttons, links, tabs, menus, options), type (replaces what is in a "
      "text box), on / off (checkbox). The control is read again afterwards, so the result says what really happened.",
      {"number": {"type": "integer"}, "action": {"type": "string", "enum": ["press", "type", "on", "off"]},
       "text": S("for type: the text")}, required=["number", "action"], **scr.CONTROL)
def use_control(number, action, text=""):
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        c, kind, name, r = _again(int(number))
        label = f"{kind} '{name}'"
        if kind == "text box" and is_password(c) and action != "press":
            raise ToolError("That is a password box: he fills it in himself.")
        if action in ("on", "off"):
            if not c.GetPattern(auto.PatternId.TogglePattern):
                raise ToolError(f"{label} cannot be switched on or off.")
            p, want = c.GetTogglePattern(), int(action == "on")
            if p.ToggleState == want:
                return f"{label} was already {action}."
            p.Toggle(); time.sleep(0.3)
            if c.GetTogglePattern().ToggleState != want:
                raise ToolError(f"{label} did not change.")
            return f"{label} is {action} now."
        if action == "type":
            if kind not in ("text box", "dropdown", "page or document"):
                raise ToolError(f"{label} is not a text box.")
            if kind == "page or document":
                raise ToolError("That is a whole document: typing would replace all of it. Press it, then use type_text.")
            before = value(c)
            c.SetFocus(); time.sleep(0.15)
            if win32gui.GetForegroundWindow() != _last["hwnd"]:
                raise ToolError("Another window came to the front, so I typed nothing.")
            try:
                c.GetValuePattern().SetValue(text)     # directly into the box: no keys, no clipboard
            except Exception:
                scr.pyautogui.hotkey("ctrl", "a"); scr.paste(text)
            got, after = read_until(c, before, text)
            if got == "no":
                raise ToolError(f"The text did not arrive in {label}; it still contains '{_short(after)}'.")
            return f"Typed into {label}" + (", checked: it is there." if got == "yes" else ". This box cannot be read back, so check the screen.")
        before = _look()
        how = _press(c, kind)
        if not how:                                    # no direct way: the mouse, exactly in its middle
            x, y = scr._to1000((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
            return scr._checked_click(x, y, label=label)
        for _ in range(8):
            time.sleep(0.2)
            after = _look()
            if after != before:
                break
    if after[0] != before[0]:
        return f"Pressed {label}. Another window is in front now: '{after[1]}'."
    new, gone = [x for x in after[2] if x not in before[2]], [x for x in before[2] if x not in after[2]]
    if new or gone or after[1] != before[1]:
        return f"Pressed {label}." + (" New: " + "; ".join(new[:15]) + "." if new else "") + \
            (" Gone: " + "; ".join(gone[:8]) + "." if gone else "") + (f" The title is now '{after[1]}'." if after[1] != before[1] else "")
    if kind in ("text box", "page or document"):
        return f"The cursor is in {label} now."
    return f"Pressed {label}, but no control in that window changed. Check the screen before you say it worked."
