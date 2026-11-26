#!/usr/bin/env python3
# Copyright 2026 Msprg
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run a command elevated, in the terminal it was typed in.

macropad-sysmon runs as the user who typed it (asInvoker), so most of its
commands -- everything that only talks raw HID to the pad, the limit report,
status -- just run, with no UAC prompt. A few need administrator rights: the
ring0 sensors (selftest, run), the Service Control Manager (service install,
start, stop, ...) and the flasher, which stops the service. Those relaunch
the program elevated.

An elevated process can't be started *into* an unelevated console: the
AppInfo service creates it, it gets a console of its own, and that window
closes with it -- which is why `fw16-sysmon.exe --selftest` typed in a
terminal opens a second window and its output never reaches the first.
Instead:

  1. relay() starts an elevated copy of this program (ShellExecuteEx "runas",
     window hidden), telling it this process's id, the working directory, and
     which of this process's standard handles are not the console;
  2. that copy, in adopt(), leaves its own hidden console, attaches to the
     caller's (AttachConsole), and duplicates the caller's redirected handles
     (a pipe, a file) into itself -- so output, prompts, Ctrl+C, `> file` and
     `| tool` all work where the command was typed;
  3. relay() waits for it and returns its exit code.

If the copy can't attach (another account's console: a standard user who
typed an administrator's password into UAC, say), it opens a window of its
own instead and waits for Enter at the end, as the Start-menu items do.

The trade-off, the same as Windows' own sudo in its "inline" mode: other
unelevated programs on that console could type into the elevated process
while it runs. Nothing relayed reads commands from the console; the flasher
asks one yes/no question, and a pause waits for Enter.
"""

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes

FLAG = "--elevated-from"  # argv[1] of the elevated copy; never typed by hand

ERROR_CANCELLED = 1223  # the UAC prompt was declined

_STD = (-10, -11, -12)  # STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
_INVALID = wintypes.HANDLE(-1).value
_SW_HIDE, _SW_SHOWNORMAL = 0, 1
_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SEE_MASK_NOASYNC = 0x00000100
_SEE_MASK_FLAG_NO_UI = 0x00000400
_PROCESS_DUP_HANDLE = 0x0040
_DUPLICATE_SAME_ACCESS = 0x0002
_GENERIC_READ, _GENERIC_WRITE = 0x80000000, 0x40000000
_FILE_SHARE_READ, _FILE_SHARE_WRITE = 0x1, 0x2
_OPEN_EXISTING = 3
_INFINITE = 0xFFFFFFFF

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)

_k32.GetStdHandle.argtypes = [wintypes.DWORD]
_k32.GetStdHandle.restype = wintypes.HANDLE
_k32.SetStdHandle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
_k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k32.GetConsoleProcessList.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
_k32.GetConsoleProcessList.restype = wintypes.DWORD
_k32.AttachConsole.argtypes = [wintypes.DWORD]
_k32.GetConsoleWindow.restype = wintypes.HWND
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.GetCurrentProcess.restype = wintypes.HANDLE
_k32.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE,
                                 ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
                                 wintypes.BOOL, wintypes.DWORD]
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                             ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                             wintypes.HANDLE]
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.WaitForSingleObject.restype = wintypes.DWORD
_k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, wintypes.BOOL]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


_shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]

own_window = False  # set by adopt() when the copy fell back to its own console


def is_admin():
    """Does this process hold administrator rights (an elevated token)?"""
    try:
        return bool(_shell32.IsUserAnAdmin())
    except Exception:
        return False


def shell_execute(file, params="", verb="open", directory=None, show=_SW_SHOWNORMAL,
                  wait=False):
    """ShellExecuteEx: start `file`; verb "runas" asks UAC for it. Returns the
    process handle when wait is False and one was made (the caller closes
    it), the exit code when wait is True, or None when UAC was declined.
    Raises OSError on any other failure."""
    sei = _SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = _SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_NOASYNC | _SEE_MASK_FLAG_NO_UI
    sei.lpVerb = verb
    sei.lpFile = file
    sei.lpParameters = params
    sei.lpDirectory = directory
    sei.nShow = show
    if not _shell32.ShellExecuteExW(ctypes.byref(sei)):
        err = ctypes.get_last_error()
        if err == ERROR_CANCELLED:
            return None
        raise ctypes.WinError(err)
    if not wait:
        return sei.hProcess or 0  # 0: started, but no process handle came back
    if not sei.hProcess:
        return 0
    try:
        _k32.WaitForSingleObject(sei.hProcess, _INFINITE)
        code = wintypes.DWORD()
        if not _k32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value
    finally:
        _k32.CloseHandle(sei.hProcess)


def _self_command(script):
    """The executable and leading arguments that start this program again:
    the frozen exe, or the interpreter and `script` (from source)."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [os.path.abspath(script)]


def _handle_spec(std):
    """How the copy should reach this process's standard handle `std`: "con"
    (the console: attach to it), "-" (none), or the handle's value in hex (a
    pipe or file: duplicate it)."""
    h = _k32.GetStdHandle(std)
    if not h or h == _INVALID:
        return "-"
    mode = wintypes.DWORD()
    if _k32.GetConsoleMode(h, ctypes.byref(mode)):
        return "con"
    return format(h, "x")


def relay(argv, script):
    """Run the command `argv` in an elevated copy of this program that shares
    this terminal; `script` is the program's entry script (used from source).
    Returns the copy's exit code, or None when UAC was declined; raises
    OSError when the copy can't be started at all."""
    import applog
    exe, lead = _self_command(script)
    params = lead + [FLAG, str(os.getpid()), os.getcwd()]
    params += [_handle_spec(std) for std in _STD]
    # Whether this terminal can be seen: the copy's own STARTUPINFO says
    # hidden (it is started so), and its questions and pauses go by that.
    params += ["hidden" if applog.launched_hidden() else "shown"] + list(argv)
    # The copy gets Ctrl+C from the console it attaches to and decides what
    # it means; this process just waits for it, so it must not die of it.
    _k32.SetConsoleCtrlHandler(None, True)
    try:
        # No lpDirectory: the copy changes to the working directory itself
        # (adopt), and says so when it can't -- a mapped drive the elevated
        # session doesn't have, given as lpDirectory, could fail the launch.
        return shell_execute(exe, subprocess.list2cmdline(params), verb="runas",
                             show=_SW_HIDE, wait=True)
    finally:
        _k32.SetConsoleCtrlHandler(None, False)


def _open_console(output):
    h = _k32.CreateFileW("CONOUT$" if output else "CONIN$",
                         _GENERIC_READ | _GENERIC_WRITE,
                         _FILE_SHARE_READ | _FILE_SHARE_WRITE, None,
                         _OPEN_EXISTING, 0, None)
    return None if not h or h == _INVALID else h


def _duplicate(process, value):
    h = wintypes.HANDLE()
    if not _k32.DuplicateHandle(process, value, _k32.GetCurrentProcess(),
                                ctypes.byref(h), 0, False, _DUPLICATE_SAME_ACCESS):
        return None
    return h.value


def _release_std_fds():
    """Close the C runtime's descriptors 0-2, before leaving their console.

    FreeConsole closes those console handles under the descriptors, and the
    handle values are then free for reuse -- the very next CreateFileW or
    DuplicateHandle can return one of them. A descriptor still holding that
    value would then be "closed" by dup2 onto it with CloseHandle on the new
    handle: the stream bound next is dead (seen: the handle is invalid, now
    and then, from the frozen exe). Closed first, the slots are free and
    nothing stale is left to close."""
    for fd in (0, 1, 2):
        try:
            os.close(fd)
        except OSError:
            pass


def _bind(fd, handle):
    """Make `handle` this process's standard stream `fd` (0, 1, 2): the OS
    standard handle, the C runtime's descriptor and Python's sys stream.
    `fd` is free (_release_std_fds), so placing it closes nothing."""
    import msvcrt
    tmp = msvcrt.open_osfhandle(handle, os.O_RDONLY if fd == 0 else os.O_WRONLY)
    if tmp != fd:
        os.dup2(tmp, fd)
        os.close(tmp)
    _k32.SetStdHandle(_STD[fd], msvcrt.get_osfhandle(fd))
    tty = os.isatty(fd)
    if fd == 0:
        stream = open(0, "r", closefd=False, errors="replace")
    else:
        stream = open(fd, "w", closefd=False, errors="replace",
                      buffering=1 if tty else -1)
    name = ("stdin", "stdout", "stderr")[fd]
    setattr(sys, name, stream)
    setattr(sys, f"__{name}__", stream)


_HANDLER_ROUTINE = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
_ctrl_handler = None  # referenced for as long as it is registered: always


def _forward_ctrl_c():
    """Give Ctrl+C back to Python after changing consoles.

    Measured (not documented): after FreeConsole + AttachConsole a process
    ignores Ctrl+C, and switching that back on alone gets it killed by the
    default handler -- the C runtime's handler, which is how Python turns
    Ctrl+C into KeyboardInterrupt, is gone from the list, and the runtime
    registers it only once. So this registers one of its own that raises
    SIGINT the way the runtime's would. Ctrl+Break, closing the window,
    logoff and shutdown go on down the list, as they do in any Python
    process (macropad-sysmon run registers its own for closing)."""
    global _ctrl_handler
    import signal

    @_HANDLER_ROUTINE
    def handler(event):
        if event == 0:  # CTRL_C_EVENT
            signal.raise_signal(signal.SIGINT)
            return True
        return False

    _ctrl_handler = handler
    _k32.SetConsoleCtrlHandler(None, False)
    _k32.SetConsoleCtrlHandler(ctypes.cast(handler, ctypes.c_void_p), True)


def adopt(argv):
    """In the elevated copy: take over the caller's terminal, then return the
    command's own arguments. argv is everything after the program name,
    starting with FLAG (see relay)."""
    global own_window
    if len(argv) < 7:
        sys.exit(f"{FLAG}: incomplete")
    pid, cwd, specs, shown, rest = (int(argv[1]), argv[2], argv[3:6],
                                    argv[6] == "shown", argv[7:])
    _release_std_fds()
    _k32.FreeConsole()
    attached = bool(_k32.AttachConsole(pid))
    if not attached:
        _k32.AllocConsole()
        _user32.ShowWindow(_k32.GetConsoleWindow(), _SW_SHOWNORMAL)
        own_window = True
    # Until the standard streams are rebound, an error would go to the
    # console this process just left, and the command would end with no word
    # of why: write it to the one it has now instead.
    try:
        _take_handles(pid, specs)
        _forward_ctrl_c()
    except Exception:
        import traceback
        _console_write(f"{FLAG}: could not take over the terminal:\n"
                       f"{traceback.format_exc()}")
        sys.exit(1)
    import applog
    if own_window or shown:
        # This process was started hidden, but the console it now uses can be
        # seen: the caller's terminal, or a window of its own. (A caller that
        # was itself started hidden gets no questions asked, as before.)
        applog.console_shown()
    if own_window:
        print("(This window is the elevated part of the command: it could not "
              "share the terminal it was typed in.)\n")
    try:
        os.chdir(cwd)
    except OSError as err:
        # e.g. a mapped network drive: those are per logon session, and an
        # elevated process doesn't see the unelevated session's mappings
        print(f"(The elevated command can't change to {cwd} -- {err.strerror}; "
              f"it runs in {os.getcwd()}, and relative paths won't resolve.)",
              file=sys.stderr)
    if not is_admin():
        # Never relay again from here: that would loop.
        sys.exit(f"{FLAG}: this copy is not elevated")
    return rest


def _take_handles(pid, specs):
    """Rebind stdin, stdout, stderr: duplicates of the caller's redirected
    handles, the console (now the caller's, or this process's own) for the
    rest."""
    parent = _k32.OpenProcess(_PROCESS_DUP_HANDLE, False, pid)
    try:
        for fd, spec in enumerate(specs):
            h = None
            if spec not in ("con", "-") and parent and not own_window:
                h = _duplicate(parent, int(spec, 16))
            if h is None:
                h = _open_console(output=fd != 0)
            if h is not None:
                _bind(fd, h)
    finally:
        if parent:
            _k32.CloseHandle(parent)


def _console_write(text):
    """Best effort: text straight onto this process's console."""
    h = _open_console(output=True)
    if h is None:
        return
    try:
        _k32.WriteConsoleW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        _k32.WriteConsoleW(h, text, len(text), ctypes.byref(wintypes.DWORD()), None)
    finally:
        _k32.CloseHandle(h)
