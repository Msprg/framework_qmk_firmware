#!/usr/bin/env python3
# Copyright 2026 Msprg
# SPDX-License-Identifier: GPL-2.0-or-later
"""macropad-sysmon: one command for everything the sysmon host can do.

Installed, this is macropad-sysmon.exe, on the system PATH: the service, the
self-test, the flasher, the limit report, and the pad's preview and testing
tools (bootanim_preview.py), as subcommands. From source:

    python host\\macropad_sysmon.py <command> ...

It is a front end. The work stays where it was -- fw16_sysmon.main() with the
engine's own flags (what fw16-sysmon.exe, the service, the Start-menu
shortcuts and Setup run, unchanged), service.py, limitreport.py and
bootanim_preview.py, whose functions get the arguments as typed -- so a new
option there needs nothing here.

The exe runs as the user who typed it. Commands that need administrator
rights (NEED_ADMIN below) ask for them with UAC and run elevated in the same
terminal (elevate.py); the rest just run.
"""

import os
import sys

if not getattr(sys, "frozen", False):
    # `python -I macropad_sysmon.py` (as the readme runs the preview tool)
    # leaves the script's own directory off sys.path; the modules beside it
    # are this program.
    _HERE = os.path.dirname(os.path.abspath(__file__))
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)

import argparse  # noqa: E402

import elevate  # noqa: E402
import paths  # noqa: E402

PROG = "macropad-sysmon"

# How a command stands with administrator rights.
NEED_ADMIN = "admin"    # can't work without them: elevate, or fail
PREFER_ADMIN = "prefer"  # works without, but the ring0 sensors read nothing:
                         # elevate unless --no-elevate

HELP = f"""\
usage: {PROG} <command> [options]       ({PROG} help <command> for more)

Status
  status                    the service, and what the pad is showing
  selftest [--json]       * probe every sensor and dependency
  report [--days N] [--since DATE] [--csv DIR] [--db PATH]
                            the limit log: what held the CPU and dGPU back
  log [-n N] [-f]           the service log (sysmon.log); -f follows it

Host and service
  run [--verbose] [...]   * run the host in this terminal (--verbose: the
                            live view); pauses the service meanwhile
  service [status]          installed? running? which binary?
  service install | uninstall | start | stop | restart
                          * register, remove or control it (restart applies
                            an edited sysmon.ini)

Settings
  config [path]             which sysmon.ini is read
  config edit               open it in Notepad (elevated if it has to be)
  config write-default    * write the commented default (never overwrites)

Firmware
  flash [UF2]             * flash the bundled image (or UF2); pauses the
                            service around it
  bootloader                restart the pad into its UF2 bootloader only

Pad preview and testing (raw HID; fine while the service runs)
  anim [N | N-M] [xR] [--speed X]
                            replay boot animations (none given: every one,
                            each named by dots); X = 0.1 .. 10 times as fast
  anim boot | stop | warn [N[-M]]
                            the next power-up pick, as a boot plays it; stop
                            a replay; preview the disconnect-warning styles
  reboot [N]                restart the pad (N times), name each pick
  text TEXT... [options]    show text; several play one after another
  msg TEXT... [options]     scroll a limit message over the live bars
  goodbye                   send the host's clean-stop notice
  trace [N [xR]] [--speed X] [--out DIR]
                            what the LEDs were sent: the last ~13 s, or
                            animation N -> CSV, summary and PNG
  trace saved [N | last]    the traces saved in the pad's flash (hold Esc
                            for a second); with N, write that one's files
  trace save                save one into the pad's flash from here
  trace --render CSV...     redraw a saved trace's PNG and summary

  version                   this program's version
  fetch-lhm [--force]       (source checkouts) download the LHM DLLs

* needs administrator rights. From a normal terminal it asks (UAC), then
  runs elevated right here. selftest and run take --no-elevate to run as
  you instead (the ring0 sensors -- ryzenadj, LibreHardwareMonitor -- then
  read nothing).
"""

# The engine's old flags, for someone who types them here out of habit.
LEGACY_FLAGS = {
    "--selftest": "selftest", "--verbose": "run --verbose",
    "--flash": "flash", "--bootloader": "bootloader",
    "--install-service": "service install",
    "--uninstall-service": "service uninstall",
    "--start-service": "service start", "--stop-service": "service stop",
    "--restart-service": "service restart", "--limit-report": "report",
    "--write-default-config": "config write-default",
    "--fetch-lhm": "fetch-lhm",
}

# BOOT REPLAY status echo (bootanim_preview.replay(dev, [0xFD])); the names
# are fw16_sysmon's CAPS_* and keymap.c's SYSMON_CAPS_*.
CAPS_OFFSET, LIGHTING_OFFSET = 23, 24
CAPS_VALID = 0x80
CAPS_NAMES = ((0x01, "ghost bars"), (0x02, "ghost flags"), (0x04, "messages"))


def _parser(cmd, description, **kw):
    return argparse.ArgumentParser(prog=f"{PROG} {cmd}",
                                   description=description, **kw)


def _wants_help(argv):
    return "-h" in argv or "--help" in argv


def _first(argv):
    """The first argument that isn't an option, or None."""
    return next((a for a in argv if not a.startswith("-")), None)


def _engine():
    import fw16_sysmon
    return fw16_sysmon


def _version():
    return _engine().__version__


def _legacy(argv):
    """Run the engine's own command line: fw16-sysmon.exe's flags, the same
    code path the Start-menu shortcuts and Setup take."""
    return _engine().main(argv) or 0


def _open_pad():
    import bootanim_preview
    return bootanim_preview.open_dev()  # exits "macropad not found"


# --- status and diagnosis ---------------------------------------------------

def cmd_status(argv):
    _parser("status", "The service's state and what the macropad is "
            "showing. Needs no administrator rights.").parse_args(argv)
    import service
    state = service.query_state()
    cfg = service.query_config() if state is not None else None
    if state is None:
        line = "not installed"
    elif state == "unknown":
        line = service.query_error()
    else:
        line = state + (f", starts {cfg['start']}" if cfg else "")
    print(f"service  {service.SERVICE_NAME}: {line}")
    if cfg:
        print(f"         {cfg['binary']}")
    reported = _service_state()
    if reported:
        print(f"         reports version {reported.get('version', '?')} "
              f"(as of {reported.get('written', '?')})")
    print(f"program  {PROG} {_version()} ({paths.app_dir()})")
    _pad_status()
    return 0


def _service_state():
    import json
    try:
        with open(paths.service_state_path(), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _pad_status():
    import bootanim_preview as bp
    import hid
    try:
        path = bp.raw_path()
    except Exception as err:
        print(f"pad      USB HID can't be enumerated ({err})")
        return
    if path is None:
        print("pad      not found (no Framework RGB macropad attached)")
        return
    dev = hid.device()
    try:
        dev.open_path(path)
    except OSError as err:
        print(f"pad      found, but its raw-HID interface didn't open ({err})")
        return
    try:
        rep = bp.replay(dev, [0xFD])  # a status query: changes nothing
    finally:
        dev.close()
    if rep is None:
        print("pad      found, but no answer on channel 0x42 (not running the "
              "sysmon firmware?)")
        return
    caps = rep[CAPS_OFFSET]
    if caps & CAPS_VALID:
        has = ", ".join(name for bit, name in CAPS_NAMES if caps & bit)
        print(f"pad      sysmon firmware ({has})")
        if not rep[LIGHTING_OFFSET]:
            print("         its RGB lighting is switched off: the bars don't "
                  "show (NumLock off, top-left key switches it back on)")
    else:
        print(f"pad      older sysmon firmware, from before this host: "
              f"`{PROG} flash` installs the bundled image")
    print(f"         {bp.describe(rep)}")


def cmd_selftest(argv):
    p = _parser("selftest", "Probe every sensor and dependency, and say how "
                "to fix whatever doesn't work. Runs elevated: the ring0 "
                "sensors need it, and so does what the service sees.")
    p.add_argument("--json", action="store_true",
                   help="machine-readable output (what Setup reads)")
    p.add_argument("--no-elevate", action="store_true",
                   help="run as you are, without asking for admin rights")
    a = p.parse_args(argv)
    return _legacy(["--selftest"] + (["--json"] if a.json else []))


def cmd_report(argv):
    p = _parser("report", "Tally the limit log: which limits held the CPU "
                "and dGPU back, how long, and under what conditions. The log "
                "is read without administrator rights, while the service "
                "keeps writing it.")
    p.add_argument("--days", type=float, default=None, metavar="N",
                   help="only the last N days")
    p.add_argument("--since", default=None, metavar="YYYY-MM-DD",
                   help="only from this local date on")
    p.add_argument("--csv", default=None, metavar="DIR",
                   help="also export every table as CSV into DIR")
    p.add_argument("--db", default=None, metavar="PATH",
                   help="read this copy of limitlog.sqlite instead")
    a = p.parse_args(argv)
    import time
    import limitreport
    since = None
    if a.since:
        try:
            since = time.mktime(time.strptime(a.since, "%Y-%m-%d"))
        except ValueError:
            p.error(f"--since: {a.since!r} is not a YYYY-MM-DD date")
    return limitreport.report(a.db, days=a.days, since=since, csv_dir=a.csv)


def cmd_log(argv):
    p = _parser("log", f"Show the end of the service log ({paths.log_path()}).")
    p.add_argument("-n", "--lines", type=int, default=40, metavar="N",
                   help="how many lines (default 40)")
    p.add_argument("-f", "--follow", action="store_true",
                   help="keep printing what is added, until Ctrl+C")
    a = p.parse_args(argv)
    path = paths.log_path()
    if not os.path.isfile(path):
        print(f"No log at {path} yet: the service writes it.", file=sys.stderr)
        if not a.follow:
            return 1
    pos = 0
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            fh.seek(max(0, size - (1 << 20)))
            lines = fh.read().decode("utf-8", "replace").splitlines()
            pos = size
        for line in lines[-a.lines:] if a.lines > 0 else []:
            print(line)
    except OSError:
        pass
    if not a.follow:
        return 0
    import time
    partial = ""
    try:
        while True:
            time.sleep(0.5)
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if size < pos:  # rotated: sysmon.log starts over
                pos, partial = 0, ""
            if size == pos:
                continue
            with open(path, "rb") as fh:
                fh.seek(pos)
                data = fh.read()
            pos += len(data)
            text = partial + data.decode("utf-8", "replace")
            *done, partial = text.split("\n")
            for line in done:
                print(line.rstrip("\r"), flush=True)
    except KeyboardInterrupt:
        return 0


# --- host and service --------------------------------------------------------

RUN_HELP = f"""\
{PROG} run: run the host in this terminal, as the service would (--verbose:
the live view, each tick printed). The service is paused meanwhile -- the pad
has one raw-HID endpoint, and two writers fight over it -- and started again
when this ends (Ctrl+C, or closing the window).

options of `{PROG} run` itself:
  --keep-service   leave the service running (to see what two writers do)
  --no-elevate     run as you are: no UAC prompt, but the ring0 sensors
                   (ryzenadj, LibreHardwareMonitor) read nothing, and the
                   service can't be paused

the host's options (any can also be set in sysmon.ini's [cli] section):
"""


def cmd_run(argv):
    keep = "--keep-service" in argv
    argv = [a for a in argv if a != "--keep-service"]
    eng = _engine()
    if _wants_help(argv):
        print(RUN_HELP)
        return eng.main(argv, prog=f"{PROG} run", engine_only=True) or 0

    import threading
    import service
    stop, done = threading.Event(), threading.Event()
    paused = False
    if not keep and elevate.is_admin():
        state = service.query_state()
        if state in ("running", "starting"):
            print(f"Pausing the {service.SERVICE_NAME} service while this runs "
                  f"(--keep-service leaves it running)")
            if service.stop(quiet=True) == 0:
                paused = True
            else:
                print("It could not be stopped: both will write to the pad.",
                      file=sys.stderr)
    handler = _on_console_close(stop, done) if paused else None
    try:
        return eng.main(argv, stop_event=stop, prog=f"{PROG} run",
                        engine_only=True) or 0
    finally:
        if paused:
            print(f"Starting the {service.SERVICE_NAME} service again")
            service.start()
        done.set()
        if handler is not None:
            _set_ctrl_handler(handler, False)


def _set_ctrl_handler(handler, add):
    import ctypes
    k32 = ctypes.windll.kernel32
    k32.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, ctypes.c_int]
    k32.SetConsoleCtrlHandler(ctypes.cast(handler, ctypes.c_void_p), add)


def _on_console_close(stop, done):
    """Closing the window (or logging off) ends the run like Ctrl+C does, so
    the service is started again: Windows waits ~5 s for this handler.
    Returns the callback, which must stay referenced while registered."""
    import ctypes
    from ctypes import wintypes
    events = (2, 5, 6)  # CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    def handler(event):
        if event not in events:
            return False  # Ctrl+C / Ctrl+Break: Python's own handler
        stop.set()
        done.wait(4.5)
        return True

    _set_ctrl_handler(handler, True)
    return handler


SERVICE_ACTIONS = ("status", "install", "uninstall", "start", "stop", "restart")


def cmd_service(argv):
    p = _parser("service", "The FW16Sysmon boot-start service (LocalSystem). "
                "status needs no administrator rights; the rest do. restart "
                "applies an edited sysmon.ini.")
    p.add_argument("action", nargs="?", default="status", choices=SERVICE_ACTIONS)
    a = p.parse_args(argv)
    import service
    if a.action == "status":
        state = service.query_state()
        if state is None:
            print(f"{service.SERVICE_NAME}: not installed")
            return 1
        if state == "unknown":
            print(service.query_error(), file=sys.stderr)
            return 1
        cfg = service.query_config() or {}
        print(f"{service.SERVICE_NAME} ({service.SERVICE_DISPLAY}): {state}")
        if cfg:
            print(f"  start  : {cfg['start']}")
            print(f"  binary : {cfg['binary']}")
            print(f"  account: {cfg['account']}")
        reported = _service_state()
        if reported:
            print(f"  reports: version {reported.get('version', '?')}, "
                  f"temperature from {reported.get('temp_src', '?')} "
                  f"(as of {reported.get('written', '?')})")
        return 0 if state == "running" else 3
    return {"install": service.install, "uninstall": service.uninstall,
            "start": service.start, "stop": service.stop,
            "restart": service.restart}[a.action]()


def _service_need(argv):
    return None if _first(argv) in (None, "status") else NEED_ADMIN


# --- settings ------------------------------------------------------------------

def cmd_config(argv):
    p = _parser("config", "The tunables INI (sysmon.ini). Edit it, then "
                f"apply it with `{PROG} service restart`.")
    p.add_argument("action", nargs="?", default="path",
                   choices=("path", "edit", "write-default"))
    p.add_argument("file", nargs="?", default=None, metavar="PATH",
                   help="write-default: where to (default: the config path)")
    a = p.parse_args(argv)
    path = paths.config_path()
    if a.action == "path":
        print(path + ("" if os.path.isfile(path) else "  (not created yet: "
                      f"`{PROG} config write-default`)"))
        return 0
    if a.action == "write-default":
        extra = ["--config", os.path.abspath(a.file)] if a.file else []
        return _legacy(["--write-default-config"] + extra)
    if not os.path.isfile(path):
        print(f"No {path} yet; create it with `{PROG} config write-default`.",
              file=sys.stderr)
        return 1
    try:
        with open(path, "r+b"):
            verb = "open"  # writable as we are
    except PermissionError:
        verb = "open" if elevate.is_admin() else "runas"
    notepad = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                           "notepad.exe")
    import subprocess
    try:
        handle = elevate.shell_execute(notepad, subprocess.list2cmdline([path]),
                                       verb=verb)
    except OSError as err:
        print(f"Could not start Notepad: {err}", file=sys.stderr)
        return 1
    if handle is None:
        print(f"Not opened: saving {path} needs administrator rights, and the "
              "UAC prompt was declined.", file=sys.stderr)
        return 1
    if handle:
        import ctypes
        ctypes.windll.kernel32.CloseHandle(handle)
    print(f"Opened {path} in Notepad. Apply your changes with "
          f"`{PROG} service restart`.")
    return 0


def _config_need(argv):
    return NEED_ADMIN if _first(argv) == "write-default" else None


# --- firmware ------------------------------------------------------------------

def cmd_flash(argv):
    p = _parser("flash", "Flash firmware onto the macropad: jump to its "
                "bootloader, wait for the RPI-RP2 drive, copy the image, wait "
                "for the pad to come back. The service is paused around it.")
    p.add_argument("uf2", nargs="?", default=None, metavar="UF2",
                   help="the image (default: the bundled one)")
    a = p.parse_args(argv)
    return _legacy(["--flash"] + ([os.path.abspath(a.uf2)] if a.uf2 else []))


def cmd_bootloader(argv):
    _parser("bootloader", "Restart the macropad into its UF2 bootloader (an "
            "RPI-RP2 drive appears) and exit; `flash` does all of it."
            ).parse_args(argv)
    return _legacy(["--bootloader"])


def cmd_fetch_lhm(argv):
    p = _parser("fetch-lhm", "Download LibreHardwareMonitorLib and its "
                "dependencies into lib/ (source checkouts; the installed "
                "program bundles them).")
    p.add_argument("--force", action="store_true",
                   help="download again even if they are there")
    a = p.parse_args(argv)
    if paths.is_frozen():
        print(f"Nothing to fetch: the installed program bundles them in "
              f"{paths.lhm_lib_dir()}.")
        return 0
    return _legacy(["--fetch-lhm"] + (["--force"] if a.force else []))


# --- pad preview and testing -------------------------------------------------

ANIM_HELP = f"""\
usage: {PROG} anim [N | N-M] [xR] [--speed X]
       {PROG} anim boot | stop | warn [N[-M]]

Replay the macropad's boot animations without power-cycling it.

  (nothing)      every animation, each named by dots first
  N [xR]         animation N (R times), without the naming dots
  N-M [xR]       animations N..M, each named by dots, R rounds
  --speed X      play them X times as fast: 0.25 = a quarter of the speed,
                 2 = twice as fast (0.1 to 10)
  boot           the next power-up pick, exactly as a boot plays it
  stop           stop a running replay
  warn [N[-M]]   preview the disconnect-warning styles (all, N, or N..M),
                 each named by amber dots; queues behind a replay

Safe while the service runs: the pad only draws the replay, then goes back
to the bars.
"""


def cmd_anim(argv):
    if _wants_help(argv):
        print(ANIM_HELP)
        return 0
    import bootanim_preview as bp
    argv, speed = bp.take_speed(argv)
    if speed is not None and argv and not argv[0][:1].isdigit():
        sys.exit(f"{PROG} anim: --speed works with replays of animations "
                 f"(N, N-M, or all)")
    try:
        cmd = bp.parse(argv)
    except (ValueError, IndexError):
        print(ANIM_HELP, file=sys.stderr)
        return 2
    if speed is not None:
        cmd += [speed & 0xFF, speed >> 8]
    dev = _open_pad()
    try:
        print(bp.describe(bp.replay(dev, cmd)))
        print(f"sent {cmd}")
    finally:
        dev.close()
    return 0


def cmd_reboot(argv):
    p = _parser("reboot", "Restart the macropad, like replugging it, and name "
                "the animation it picked; N times in a row, each after the "
                "previous animation has finished.")
    p.add_argument("times", nargs="?", type=int, default=1, metavar="N")
    a = p.parse_args(argv)
    import bootanim_preview as bp
    dev = _open_pad()
    try:
        dev = bp.reboot_main(dev, [str(a.times)])
    finally:
        dev.close()
    return 0


def cmd_text(argv):
    return _with_pad("text_main", argv)


def cmd_msg(argv):
    return _with_pad("msg_main", argv)


def _with_pad(fn, argv):
    """bootanim_preview's text_main / msg_main, which parse argv themselves
    (--help needs no pad)."""
    import bootanim_preview as bp
    prog = f"{PROG} {fn.split('_')[0]}"
    if _wants_help(argv):
        getattr(bp, fn)(None, argv, prog=prog)  # prints the help, exits
        return 0
    dev = _open_pad()
    try:
        getattr(bp, fn)(dev, argv, prog=prog)
    finally:
        dev.close()
    return 0


def cmd_goodbye(argv):
    _parser("goodbye", "Send the host's clean-stop notice (GOODBYE), as a "
            "stopping host does: for testing the disconnect warning, which "
            "a GOODBYE skips.").parse_args(argv)
    dev = _open_pad()
    try:
        dev.write(b"\x00" + bytes([0x07, 0x42, 0x04]) + bytes(29))
        print("sent goodbye")
    finally:
        dev.close()
    return 0


TRACE_HELP = f"""\
usage: {PROG} trace [N [xR]] [--speed X] [--out DIR]
       {PROG} trace saved [N | last] [--out DIR]
       {PROG} trace save
       {PROG} trace --render CSV [CSV ...]

Read out the macropad's LED flight recorder: what was sent to the LED chip,
frame by frame (~16 ms each), over the last ~13 s -- or, with N, animation N
from its start (R times; the recorder keeps the last ~13 s) and the fade into
the bars after it. Writes a CSV, a summary and a timeline PNG, and prints the
summary.

  --speed X      with N: play the animation X times as fast (0.1 to 10)
  --out DIR      where the files go (default: {paths.traces_dir()})
  saved          list the traces saved in the pad's flash: holding the
                 top-left key (Esc) for a second saves one, the last four
                 are kept; saved N (or saved last) writes that one's files
  save           save one into the pad's flash from here, as the key does
  --render CSV   redraw the PNG and summary of saved traces (no pad needed;
                 written beside each CSV)
"""


def cmd_trace(argv):
    if _wants_help(argv):
        print(TRACE_HELP)
        return 0
    import bootanim_preview as bp
    out, rest, it = None, [], iter(argv)
    for arg in it:
        if arg == "--out":
            out = next(it, None)
            if out is None:
                sys.exit(f"{PROG} trace: --out needs a directory")
        elif arg.startswith("--out="):
            out = arg.split("=", 1)[1]
        else:
            rest.append(arg)
    bp.TRACE_DIR = os.path.abspath(out) if out else paths.traces_dir()
    rest, speed = bp.take_speed(rest)
    if rest[:1] == ["--render"]:
        bp.trace_main(None, rest)
        return 0
    dev = _open_pad()
    try:
        bp.trace_main(dev, rest, speed)
    finally:
        dev.close()
    return 0


def cmd_version(argv):
    print(f"{PROG} {_version()}")
    return 0


# name -> (handler, what it needs: None, PREFER_ADMIN, NEED_ADMIN or a
# function of the command's arguments that returns one)
COMMANDS = {
    "status": (cmd_status, None),
    "selftest": (cmd_selftest, PREFER_ADMIN),
    "report": (cmd_report, None),
    "log": (cmd_log, None),
    "run": (cmd_run, PREFER_ADMIN),
    "service": (cmd_service, _service_need),
    "config": (cmd_config, _config_need),
    "flash": (cmd_flash, NEED_ADMIN),
    "bootloader": (cmd_bootloader, None),
    "fetch-lhm": (cmd_fetch_lhm, None),
    "anim": (cmd_anim, None),
    "reboot": (cmd_reboot, None),
    "text": (cmd_text, None),
    "msg": (cmd_msg, None),
    "goodbye": (cmd_goodbye, None),
    "trace": (cmd_trace, None),
    "version": (cmd_version, None),
}


def _unknown(name):
    print(f"{PROG}: unknown command {name!r}", file=sys.stderr)
    if name in LEGACY_FLAGS:
        print(f"  {PROG} uses commands: `{PROG} {LEGACY_FLAGS[name]}`. "
              f"(fw16-sysmon.exe still takes {name}.)", file=sys.stderr)
    else:
        import difflib
        near = difflib.get_close_matches(name, COMMANDS, n=2)
        if near:
            print(f"  did you mean: {' or '.join(near)}?", file=sys.stderr)
    print(f"  `{PROG} help` lists the commands.", file=sys.stderr)
    return 2


def _elevated_run(argv):
    """Hand the command to an elevated copy in this terminal (elevate.py)."""
    if sys.stderr.isatty():
        print(f"{PROG} {argv[0]}: asking for administrator rights...",
              file=sys.stderr)
    try:
        rc = elevate.relay(argv, __file__)
    except OSError as err:
        print(f"{PROG}: could not start an elevated copy: {err}",
              file=sys.stderr)
        return 1
    if rc is None:
        print(f"{PROG} {argv[0]} needs administrator rights, and the UAC "
              f"prompt was declined.", file=sys.stderr)
        return 1
    # an NTSTATUS-sized code (0xC000013A after Ctrl+Break, say) as the
    # signed int sys.exit() can pass on
    return rc - (1 << 32) if rc > 0x7FFFFFFF else rc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    adopted = argv[:1] == [elevate.FLAG]
    if adopted:
        argv = elevate.adopt(argv)
    try:
        rc = _dispatch(argv, adopted)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        rc = 130
    if adopted and elevate.own_window:
        import applog
        applog.pause_if_own_console()
    return rc


def _dispatch(argv, adopted):
    if not argv or argv[0] in ("-h", "--help"):
        print(HELP)
        if not argv:
            import applog
            applog.pause_if_own_console()  # double-clicked: let it be read
        return 0
    if argv[0] == "help":
        if len(argv) > 1 and argv[1] in COMMANDS:
            return _dispatch([argv[1], "--help"], adopted)
        print(HELP)
        return 0
    if argv[0] in ("--version", "-V"):
        return cmd_version([])
    name, rest = argv[0], argv[1:]
    if name not in COMMANDS:
        return _unknown(name)
    handler, need = COMMANDS[name]
    if callable(need):
        need = need(rest)
    if _wants_help(rest):
        need = None  # help needs no rights
    elif need == PREFER_ADMIN and "--no-elevate" in rest:
        need = None
        if name == "run":  # the engine's parser doesn't know it
            rest = [a for a in rest if a != "--no-elevate"]
    if need and not adopted and not elevate.is_admin():
        return _elevated_run(argv)
    return handler(rest)


if __name__ == "__main__":
    sys.exit(main())
