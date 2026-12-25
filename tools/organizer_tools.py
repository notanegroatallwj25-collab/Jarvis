"""Organize whole folders (preview -> one approval -> undo), find duplicates, and find files by description.
The logic lives in core\\organizer.py; the Files page in the window uses the same code."""
import os
from send2trash import send2trash
from core import organizer
from core.permissions import CONFIRM, DANGEROUS
from core.tool_registry import tool, ToolError
from tools.files import resolve

S = lambda d: {"type": "string", "description": d}


@tool("scan_folder",
      "Look at a folder and make an organizing PLAN with a preview (nothing changes): files sorted into Documents, "
      "Images, Videos, Music, Archives, Installers, Code... folders, duplicates found, messy names tidied, old files "
      "and stale installers listed. Read the preview to him, then ask before organize_folder.",
      {"folder": S("downloads, desktop, documents, pictures, videos, or a full path"),
       "rename": {"type": "boolean", "description": "tidy messy names like 'IMG_20250101_101010' or 'file (1)'; default true"}},
      required=["folder"], untrusted=True)
def scan_folder(folder, rename=True):
    try:
        p = organizer.plan(resolve(folder), rename=rename)
    except (PermissionError, FileNotFoundError) as e:
        raise ToolError(str(e))
    return organizer.preview(p) + f"\n(To carry it out: organize_folder with plan_id {p['id']}.)"


def _describe(a):
    try:
        p = organizer.load_plan(a.get("plan_id"))
        return (f"organize {p['folder']}: move {len(p['actions'])} files into folders"
                + (f", {p['duplicates']} duplicates into 'Duplicates'" if p["duplicates"] else "")
                + ". Nothing is deleted and it can be undone")
    except Exception:
        return "organize a folder (plan " + str(a.get("plan_id")) + ")"


@tool("organize_folder", "Carry out an organizing plan made by scan_folder (after he has seen the preview). "
      "Files are only moved and renamed, never deleted; undo_organize puts everything back.",
      {"plan_id": S("the plan number from scan_folder; 'last' for the newest")}, risk=CONFIRM, describe=_describe,
      details=lambda a: organizer.preview(organizer.load_plan(a.get("plan_id")), 60))
def organize_folder(plan_id="last"):
    try:
        return organizer.apply(plan_id)
    except (FileNotFoundError, RuntimeError, PermissionError) as e:
        raise ToolError(str(e))


@tool("undo_organize", "Undo an organizing run: put every moved file back where it was.",
      {"run_id": S("run number; 'last' for the newest")}, required=[], risk=CONFIRM,
      describe=lambda a: "undo the last folder organizing and put the files back")
def undo_organize(run_id="last"):
    try:
        return organizer.undo(run_id)
    except (FileNotFoundError, RuntimeError) as e:
        raise ToolError(str(e))


@tool("organize_history", "List earlier folder organizing runs (what was moved, undone or skipped).", required=[])
def organize_history():
    h = organizer.history()
    if not h:
        return "No folder has been organized yet."
    return "\n".join(f"#{r['id']} {r['started'][:16]} {r['folder']}: {r['status']}, moved {r['moved']}, "
                     f"skipped {r['skipped']}" for r in h)


def _dup_details(a):
    files = organizer.duplicates_of_run(a.get("run_id"))
    return "These copies go to the Recycle Bin (the originals stay):\n" + "\n".join(files[:60]) + (
        f"\n... and {len(files) - 60} more" if len(files) > 60 else "")


@tool("delete_duplicates", "Send the duplicate copies that organizing put in the 'Duplicates' folder to the Recycle "
      "Bin (the original of each stays). Only when he asks for it.",
      {"run_id": S("run number; 'last' for the newest")}, required=[], risk=DANGEROUS,
      describe=lambda a: "send the duplicate copies to the Recycle Bin", details=_dup_details)
def delete_duplicates(run_id=None):
    try:
        files = organizer.duplicates_of_run(run_id)
    except FileNotFoundError as e:
        raise ToolError(str(e))
    if not files:
        return "There are no duplicate copies left to remove."
    gone = 0
    for f in files:
        try:
            send2trash(f); gone += 1
        except OSError:
            pass
    from core.logger import log_action
    log_action("DUPLICATES_TO_RECYCLE_BIN", f"{gone} files")
    return f"Sent {gone} duplicate copies to the Recycle Bin (restore them from there if needed)."


@tool("find_files", "Find files from a plain description, e.g. 'the pdf about my history homework from last week', "
      "'photos from yesterday', 'my budget spreadsheet'. Understands kinds (pdf, photo, video...), times (today, last "
      "week...) and the meaning of names. Returns full paths.",
      {"description": S("what he is looking for, in his words")}, untrusted=True)
def find_files(description):
    found = organizer.search(description)
    if not found:
        return "I found no file that matches that."
    return "\n".join(f"{f['path']}  (changed {f['modified']}, {f['size']})" for f in found)
