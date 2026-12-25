"""Shortcuts on the desktop, in the Start menu, and starting together with Windows."""
import os, sys
from core.config import ROOT

NAME = "Jarvis.lnk"


def _special(name):
    import win32com.client
    return win32com.client.Dispatch("WScript.Shell").SpecialFolders(name)


def place(where):
    """where: Desktop, Programs (Start menu) or Startup (starts with Windows)."""
    return os.path.join(_special(where), NAME)


def exists(where):
    return os.path.isfile(place(where))


def create(where, path=None):
    import win32com.client
    path = path or place(where)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s = win32com.client.Dispatch("WScript.Shell").CreateShortcut(path)
    windowless = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    s.TargetPath = windowless if os.path.isfile(windowless) else sys.executable
    s.Arguments = f'"{os.path.join(ROOT, "jarvis.py")}" --gui'
    s.WorkingDirectory = ROOT
    s.IconLocation = os.path.join(ROOT, "ui", "assets", "jarvis.ico")
    s.Description = "Jarvis, your assistant"
    s.Save()
    return path


def set_on(where, on):
    if on:
        create(where)
    elif exists(where):
        os.remove(place(where))
