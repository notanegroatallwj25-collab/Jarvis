"""The buttons, boxes and menus of the window in front as a numbered list, straight from Windows (what screen readers
use). No screenshot, no guessing where something is, and after every action the control itself is read again.
The idea comes from Skydive-style assistants; this is Jarvis's own code. Games and apps that draw everything themselves
give no list: then click_text / click are used as before."""
import os, re, time, unicodedata
import win32gui
from core.tool_registry import tool, ToolError
from tools import screen as scr

S = scr.S
KINDS = {"ButtonControl": "button", "HyperlinkControl": "link", "EditControl": "text box", "CheckBoxControl": "checkbox",
         "RadioButtonControl": "option", "ComboBoxControl": "dropdown", "ListItemControl": "item", "TabItemControl": "tab",
         "MenuItemControl": "menu item", "TreeItemControl": "item", "SplitButtonControl": "button", "SliderControl": "slider",
         "DocumentControl": "page or document"}
MOST, SECONDS = 120, 4
SHOWN = 70                                                   # more than this many: the brain gets the first ones and is told to search
_last = {"hwnd": 0, "title": "", "at": 0.0, "items": []}      # items: (kind, name, rect, runtime id)


def _short(s, n=60):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def is_password(c, unsure=True):
    """Also True when Windows does not say: then the box is treated as secret (unsure=False: only when it surely is one)."""
    try:
        return bool(c.IsPassword)
    except Exception:
        return unsure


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
            return {0: " [off]", 1: " [on]"}.get(c.GetTogglePattern().ToggleState, " [partly on]")
        if kind in ("option", "tab", "item") and c.GetPattern(auto.PatternId.SelectionItemPattern):
            return " [selected]" if c.GetSelectionItemPattern().IsSelected else ""
        if kind == "slider":
            p = c.GetRangeValuePattern()
            return f" = {p.Value:g} (from {p.Minimum:g} to {p.Maximum:g})"
        if kind in ("dropdown", "item", "menu item") and c.GetPattern(auto.PatternId.ExpandCollapsePattern):
            v = value(c) if kind == "dropdown" else ""
            return (f" = '{_short(v, 50)}'" if v else "") + {0: " [closed]", 1: " [open]"}.get(c.GetExpandCollapsePattern().ExpandCollapseState, "")
        if kind == "text box":
            if is_password(c):
                return " [password: his to fill in]"
            v = value(c)
            locked = " [read only]" if c.GetPattern(auto.PatternId.ValuePattern) and c.GetValuePattern().IsReadOnly else ""
            return (f" = '{_short(v, 50)}'" if v else " [empty]") + locked
    except Exception:
        pass
    return ""


def _plain(s):
    return re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", s or "").casefold()).strip()


def rank(names, search):
    """The positions of the names that fit the search, best first: the same, begins with it, contains it, has all its words in any order.
    (Ranking after NVIDIA NOCA's core/semantic.py; our own code.)"""
    want = _plain(search)
    if not want:
        return list(range(len(names)))
    out = []
    for i, n in enumerate(names):
        p = _plain(n)
        score = 4 if p == want else 3 if p.startswith(want) else 2 if want in p else 1 if want and set(want.split()) <= set(p.split()) else 0
        if score:
            out.append((-score, len(p), i))
    return [i for *_, i in sorted(out)]


def _collect(root):
    """[(control, kind, name, rect)] of what can be used and is in view, from top to bottom."""
    out, stack, end, missed = [], [(root, 0)], time.time() + SECONDS, False
    while stack and len(out) < MOST and time.time() < end:
        c, depth = stack.pop()
        try:
            kind, name, r = KINDS.get(c.ControlTypeName), _short(c.Name), c.BoundingRectangle
            seen = r.width() > 2 and r.height() > 2 and not c.IsOffscreen
            if kind and seen and (name or kind == "text box") and (kind != "page or document" or c.IsKeyboardFocusable):
                out.append((c, kind, name, (r.left, r.top, r.right, r.bottom)))
            if depth < 40:
                stack += [(k, depth + 1) for k in reversed(c.GetChildren())]
            else:
                missed = True
        except Exception:
            missed = missed or depth < 3               # a big part of the window did not answer
            continue                                   # it disappeared while we were looking
    _last["cut"] = bool(stack) or missed                         # there is more than was read
    return out


def _usable(c):
    try:
        return bool(c.IsEnabled)
    except Exception:
        return False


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
        fit = rank([name for _, _, name, _ in found], search)
        cut = _last.get("cut")
        lines = [f"{i + 1}. {found[i][1]} '{found[i][2]}'{_state(found[i][0], found[i][1])}{'' if _usable(found[i][0]) else ' [greyed out]'}" for i in fit[:SHOWN]]
    if not found:
        return f"'{title}' shows no list of its controls (a game, or an app that draws itself). Use read_screen_text and click_text."
    if not lines:
        return f"No control named like '{search}' in '{title}' ({len(found)} others)." + (" But the window is so big or slow that I could not read all of it: it may be there. Use click_text or look at the screen." if cut else "")
    more = len(fit) - len(lines)
    return f"Window '{title}': " + "; ".join(lines) + (f"; ... and {more} more: use search" if more > 0 else "") + \
        ("; (the window has even more controls than I could read)" if cut else "")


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
    if name and len(same) == 1 and not _last.get("cut"):                        # the app rebuilt its list: it is still the only one of that name
        return same[0]
    raise ToolError(f"{kind} '{name}' is not there any more. Call list_controls again.")


def plain(s):
    return re.sub(r"\s+", " ", (s or "").replace("\u200b", "").replace("\ufffc", "")).strip()


def judge(before, after, text):
    """What typing really did: 'yes', 'no' (certainly not there), 'different' (it changed, but these words are not in it) or '?' (this box cannot be read)."""
    if after is None:
        return "?"
    if plain(text) in plain(after) and (after != before or before is None or plain(before) == plain(text)):
        return "yes"
    if before is None or len(after) >= 20000:
        return "?"
    return "no" if after == before else "different" if plain(after) else "?"


def differs(after):
    """For the brain: the program changed what was typed (autocorrect, a number format, a length limit)."""
    return f"Typed, but the box now contains '{_short(after)}', not exactly that text. If only the format differs it is fine; otherwise correct just the wrong part and check again."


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
        if not scr.refused(e):
            return "unsure"                            # it may have been pressed: not a second time with the mouse
        print("   [pressing directly did not work, using the mouse]", str(e)[:80])
    return False


def _more_actions(auto, c, label, action, text):
    """Dropdowns, sliders and scrolling through Windows itself; each one is read again afterwards.
    (The set of actions follows NVIDIA NOCA's platforms/windows/semantic.py; our own code.)"""
    P = auto.PatternId
    if action in ("open", "close"):
        if not c.GetPattern(P.ExpandCollapsePattern):
            raise ToolError(f"{label} cannot be opened or closed. Try press.")
        want, p = int(action == "open"), c.GetExpandCollapsePattern()
        if p.ExpandCollapseState == want:
            return f"{label} was already {'open' if want else 'closed'}."
        p.Expand() if want else p.Collapse()
        time.sleep(0.4)
        if c.GetExpandCollapsePattern().ExpandCollapseState != want:
            raise ToolError(f"{label} did not {action}.")
        return f"{label} is {'open' if want else 'closed'} now." + (" Call list_controls to see what is in it." if want else "")
    if action == "set":
        if not c.GetPattern(P.RangeValuePattern):
            raise ToolError(f"{label} is not a slider.")
        p = c.GetRangeValuePattern()
        try:
            want = float(re.search(r"-?\d+(?:[.,]\d+)?", str(text)).group(0).replace(",", "."))
        except AttributeError:
            raise ToolError("Give the number for the slider in text.")
        if p.IsReadOnly:
            raise ToolError(f"{label} cannot be changed.")
        if not p.Minimum <= want <= p.Maximum:
            raise ToolError(f"{label} goes from {p.Minimum:g} to {p.Maximum:g}.")
        p.SetValue(want)
        time.sleep(0.3)
        got = c.GetRangeValuePattern().Value
        if abs(got - want) > max(abs(p.SmallChange or 0), (p.Maximum - p.Minimum) / 100, 0.01):
            raise ToolError(f"{label} is at {got:g}, not {want:g}.")
        return f"{label} is at {got:g} now."
    if action == "show":
        if not c.GetPattern(P.ScrollItemPattern):
            raise ToolError(f"{label} cannot be scrolled into view by itself. Use scroll.")
        c.GetScrollItemPattern().ScrollIntoView()
        return f"{label} is in view now."
    box = c
    for _ in range(12):
        if box is None:
            break
        if box.GetPattern(P.ScrollPattern) and box.GetScrollPattern().VerticallyScrollable:
            p = box.GetScrollPattern()
            at = p.VerticalScrollPercent
            p.Scroll(auto.ScrollAmount.NoAmount, auto.ScrollAmount.LargeIncrement if action == "scroll_down" else auto.ScrollAmount.LargeDecrement)
            time.sleep(0.3)
            now = box.GetScrollPattern().VerticalScrollPercent
            if abs(now - at) < 0.01:
                return f"It is already at the {'end' if action == 'scroll_down' else 'top'}."
            return f"Scrolled: {now:.0f}% of the way down now. Call list_controls to see what is there."
        box = box.GetParentControl()
    raise ToolError(f"Nothing around {label} can be scrolled this way. Use scroll.")


@tool("use_control", "Use a control from list_controls by its number: press (buttons, links, tabs, menus, options), type (replaces what is in a "
      "text box), on / off (checkbox), open / close (dropdown, tree, menu), set (slider: text = the number), scroll_down / scroll_up (the list or page the control is in), show "
      "(bring it into view). The control is read again afterwards, so the result says what really happened.",
      {"number": {"type": "integer"}, "action": {"type": "string", "enum": ["press", "type", "on", "off", "open", "close", "set", "scroll_down", "scroll_up", "show"]},
       "text": S("for type: the text; for set: the number")}, required=["number", "action"], **scr.CONTROL)
def use_control(number, action, text=""):
    try:
        return _use(number, action, text)
    except (ToolError, scr.pyautogui.FailSafeException):
        raise
    except Exception as e:                             # after the action the program did not answer: not "it failed, do it again"
        if scr.refused(e) and not getattr(e, "hresult", None):
            raise
        raise ToolError(f"Windows gave no answer in the middle of this ({type(e).__name__}). It may have worked: look before you do it again.", uncertain=True)


def _use(number, action, text):
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        c, kind, name, r = _again(int(number))
        label = f"{kind} '{name}'"
        if kind == "text box" and is_password(c) and action != "press":
            raise ToolError("That is a password box: he fills it in himself.")
        if not _usable(c) and action not in ("show", "scroll_down", "scroll_up"):
            raise ToolError(f"{label} is greyed out: it cannot be used yet. Something else is missing first (a field, a choice, a page that is still loading).")
        if action in ("on", "off"):
            if not c.GetPattern(auto.PatternId.TogglePattern):
                raise ToolError(f"{label} cannot be switched on or off.")
            p, want = c.GetTogglePattern(), int(action == "on")
            if p.ToggleState == want:
                return f"{label} was already {action}."
            for _ in range(2):                         # (partly on -> off -> on)
                was = c.GetTogglePattern().ToggleState
                p.Toggle()
                end = time.time() + 1.2                # a slow one is waited for: switched twice it would be back where it was
                while time.time() < end and c.GetTogglePattern().ToggleState == was:
                    time.sleep(0.05)
                if c.GetTogglePattern().ToggleState in (want, was):
                    break
            if c.GetTogglePattern().ToggleState != want:
                raise ToolError(f"{label} did not change.")
            return f"{label} is {action} now."
        if action in ("open", "close", "set", "scroll_down", "scroll_up", "show"):
            return _more_actions(auto, c, label, action, text)
        if action == "type" and c.GetPattern(auto.PatternId.ValuePattern) and c.GetValuePattern().IsReadOnly and kind == "text box":
            raise ToolError(f"{label} is read only: nothing can be typed there.")
        if action == "type":
            if kind not in ("text box", "dropdown", "page or document"):
                raise ToolError(f"{label} is not a text box.")
            if kind == "page or document":
                raise ToolError("That is a whole document: typing would replace all of it. Press it, then use type_text.")
            before = value(c)
            scr._go()
            c.SetFocus(); time.sleep(0.15)
            if win32gui.GetForegroundWindow() != _last["hwnd"]:
                raise ToolError("Another window came to the front, so I typed nothing.")
            try:
                c.GetValuePattern().SetValue(text)     # directly into the box: no keys, no clipboard
            except Exception:
                scr.hotkey(["ctrl", "a"]); scr.paste(text)
            got, after = read_until(c, before, text)
            if got == "different":
                return differs(after)
            if got == "no":
                raise ToolError(f"The text did not arrive in {label}; it still contains '{_short(after)}'.")
            return f"Typed into {label}" + (", checked: it is there." if got == "yes" else ". This box cannot be read back, so check the screen.")
        before = _look()
        scr._go()
        how = _press(c, kind)
        if not how:                                    # no direct way: the mouse, exactly in its middle
            mx, my = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            scr.displays.use(scr.displays.at(mx, my) or scr.displays.choose())
            x, y = scr._to1000(mx, my)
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
        with auto.UIAutomationInitializerInThread():
            for _ in range(5):
                try:
                    if c.HasKeyboardFocus:
                        return f"The cursor is in {label} now."
                except Exception:
                    break
                time.sleep(0.1)
        return f"Pressed {label}, but Windows does not say that the cursor is in it: check before you type."
    if how == "unsure":
        raise ToolError(f"Windows gave no clear answer after pressing {label}, and nothing changed yet. It may have been pressed: look at the screen, do not press it again blindly.")
    return f"Pressed {label}, but no control in that window changed. Check the screen before you say it worked."
