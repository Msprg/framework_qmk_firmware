# 5. The host program

[Manual](README.md) › The host program

**FW16 Macropad Sysmon** is the program on the laptop that feeds the pad. It
runs as a Windows **service** named `FW16Sysmon`:

- It **starts at boot**, before anyone signs in, so the bars are live at the
  sign-in screen. Nothing needs to stay open on the desktop.
- It runs as **LocalSystem**. Some sensors (the processor's power table, the
  embedded controller) need administrator rights, and a service has them
  without asking.
- It reads the sensors and sends the pad an update **every 0.4 seconds**
  (`interval` in the settings). Most readings are cached for a second or two,
  so the CPU cost stays small.
- It copes with the pad coming and going. Unplug the module and the service
  waits, and picks it up again within about 5 seconds of reinsertion. It also
  copes with sleep: after a wake, it rebuilds its connections.
- It keeps recording the [limit log](07-limit-log.md) even while the pad is
  unplugged.

**Only one program may drive the pad at a time.** The macropad has a single
data connection, and two programs writing to it make the display jump between
their states. The service is that one program. Before running a second copy,
such as the [live view](#live-view), stop the service first.

## Start menu

The installer adds a **FW16 Macropad Sysmon** folder to the Start menu. Each
item that runs the program asks for administrator rights (a UAC prompt),
since the program needs them.

| Item | What it does |
|------|--------------|
| **Self-test (what works on this machine)** | Checks every sensor and dependency, says what works, and tells you how to fix what doesn't. See [Self-test](#self-test). |
| **Live view (console)** | Runs the program in a console window and prints every update. Stop the service first (see [Live view](#live-view)). |
| **Edit settings (sysmon.ini)** | Opens the settings file in Notepad. See [Settings](06-settings.md). |
| **View log** | Opens the service log in Notepad. See [The log](#the-log). |
| **Limit report** | Prints the report of which limits held the CPU and dGPU back, for how long, and under what conditions. See [The limit log](07-limit-log.md). |
| **Flash firmware onto the macropad** | Puts the firmware that came with this version onto the pad. See [Flashing](09-install-update-remove.md#flashing-the-firmware). |
| **Restart the service** | Stops and starts the service, which applies changes to `sysmon.ini`. |
| **Third-party notices** | Licences of the bundled components |
| **Uninstall FW16 Macropad Sysmon** | Removes the program. See [Uninstalling](09-install-update-remove.md#uninstalling). |

The self-test, limit report, flash and restart windows wait for **Enter** at
the end, so you can read the result. Everything here can also be typed in a
terminal, with the [`macropad-sysmon` command](#command-line).

## Files

| Where | What |
|-------|------|
| `C:\Program Files\FW16 Macropad Sysmon\` | The program: `fw16-sysmon.exe` (the service and the Start-menu items run it) and `macropad-sysmon.exe` (the [command](#command-line); this folder is on the system PATH). Also its bundled libraries, the firmware image `framework_macropad_sysmon.uf2`, and the technical `readme.md`. |
| `C:\ProgramData\FW16Sysmon\sysmon.ini` | [Settings](06-settings.md). Only administrators can change it. |
| `C:\ProgramData\FW16Sysmon\sysmon.log` | The service log, rotated at 1 MB, keeping `sysmon.log.1` to `.3` |
| `C:\ProgramData\FW16Sysmon\limitlog.sqlite` | The [limit log](07-limit-log.md). Anyone can read it, only the service writes it. |
| `C:\ProgramData\FW16Sysmon\service-state.json` | What the service itself could see at its last start, used by the self-test |
| `%LOCALAPPDATA%\FW16Sysmon\traces\` | LED traces written by `macropad-sysmon trace`, such as the [saves of the top-left key](04-keys-and-lighting.md#the-top-left-key-tap-or-hold-to-save-a-trace). One folder per Windows user. |

`C:\ProgramData` is hidden by default. Type the path into Explorer's address
bar.

## Controlling the service

From the Start menu: **Restart the service**. From a terminal:

```powershell
macropad-sysmon service            # installed? running?
macropad-sysmon service stop       # stop: the pad switches to its regular effect
macropad-sysmon service start      # start: the bars come back
macropad-sysmon service restart    # stop and start, which applies an edited sysmon.ini
```

`stop`, `start` and `restart` need administrator rights: in a normal terminal
the command asks (UAC), then carries on in that same terminal.

Windows' own `sc.exe` works too, from an elevated terminal
(`sc.exe stop FW16Sysmon`). Type `sc.exe`, not just `sc`. In Windows
PowerShell, `sc` is short for `Set-Content`, so `sc stop FW16Sysmon` writes a
file named `stop` instead of stopping the service. (In Command Prompt, plain
`sc` works.)

The Windows **Services** console (`services.msc`) lists it as `FW16Sysmon`,
set to start automatically. To stop the pad being a monitor for a while
without uninstalling, stop the service. To keep it off across restarts, set
its startup type to *Manual* in the Services console.

## Self-test

**Start menu → Self-test**, or `macropad-sysmon selftest` in a terminal (it
asks for administrator rights). It probes everything the program uses and
prints one line per item:

```text
[ ok ]  works
[ -- ]  not applicable on this machine (for example no NVIDIA card): nothing to fix
[warn]  works, but not as well as it could, or needs a look
[FAIL]  should work here and doesn't; a remedy is printed below it
```

What it checks, in order:

| Line | What it checks |
|------|----------------|
| Elevated | Whether the test runs with administrator rights. The service always has them. |
| Macropad attached | Whether the RGB Macropad is present and offers its data connection. It also catches the numpad module fitted instead. |
| sysmon firmware | Whether the pad runs the sysmon firmware, whether that firmware is as new as the host, and whether its lights are switched on |
| AMD APU power limits | Whether ryzenadj can read the processor's power table. Lists the limits with their current values. |
| Ring0 driver | Whether Windows allows the sensor driver to load, or Memory Integrity blocks it |
| dGPU power state | Whether the dGPU is on, in light sleep, or powered off |
| NVIDIA dGPU | Whether the NVIDIA driver answers |
| LibreHardwareMonitor lib | The secondary processor sensor source |
| framework_tool (EC) | Whether `framework_tool` is installed and can reach the embedded controller (charge limit, temperature) |
| Temperature source | What **every** temperature source reads, and which one wins |
| Screen brightness | Whether the screen brightness can be read |
| Battery state | Whether charge and discharge rates can be read |
| GPU counters (PDH) | Windows' GPU usage counters, the GPUs found, and the NPU |
| Settings file | Whether `sysmon.ini` parses, and how many of its settings were applied or ignored |
| Service's own view | What the **service** found at its last start. It can differ from what you see, because the service runs as a different user. |
| Limit log | Whether the service is writing the limit log, and how much it holds |
| Service | Whether the service is installed and running |

It ends with a summary of anything you need to act on. Note that the
self-test reports what the machine *can* do. It ignores switches in
`sysmon.ini` that turn a source off. Line-by-line help is in
[Troubleshooting](08-troubleshooting.md#the-self-test-line-by-line).

## Live view

The live view runs the program in a console and prints every update, which
is the quickest way to see what the host sees. Only one program may drive the
pad, so the service has to pause meanwhile.

- **From a terminal:** `macropad-sysmon run --verbose` (it asks for
  administrator rights). It pauses the service while it runs, and starts it
  again when you press **Ctrl+C** or close the window.
- **From the Start menu:** stop the service first
  (`macropad-sysmon service stop`), then start **Live view (console)**. When
  done, press **Ctrl+C**, and the pad switches to its regular effect. Start
  the service again with **Restart the service**.

If the service still runs, both write to the pad, the display jumps, and the
console warns you:

```text
WARNING: the FW16Sysmon service is also running and writing to the macropad.
```

At the start it lists the graphics adapters it found and how it classified
them:

```text
adapter luid 0x2A4C1: AMD Radeon(TM) 890M Graphics [iGPU]
adapter luid 0x2A7F3: NVIDIA GeForce RTX 5070 Laptop GPU [dGPU]
adapter luid 0x2A5D0: compute-only [NPU -> iGPU row ghost]
Limit log: C:\ProgramData\FW16Sysmon\limitlog.sqlite
Connected to macropad
```

Then, every update, a block like this (an invented example):

```text
bright=96
  batt  lvl=255 val=80 hue=85
  cpu   lvl=97 val=255 hue=0 env=breathe@48 floor=110
  mem   lvl=140 val=255 hue=36
  igpu  lvl=12 val=255 hue=0 ghost=40@hue128/val96
  dgpu  lvl=0 val=255 hue=85 ghost=63@hue140/val80 right
  temp  lvl=115 val=255 hue=85 grad->0
  limits ac=True weak=False cpu ryzenadj[stapm=34.9/35.0W* slow=29.1/42.0W fast=36.0/63.0W ...] clock[3.41GHz busy=92%] -> stapm(1.00 35.0W) dgpu[nvml] - -> None power=D3cold for 412s
```

| Part | Meaning |
|------|---------|
| `bright=` | The pad brightness sent (0-255), from the screen brightness |
| `lvl=` | The bar's length, 0 (empty) to 255 (full) |
| `val=` | The row's base brightness (80 = the dim idle battery or sleep marker) |
| `hue=` | Its colour, a QMK hue (0 red, 16 orange, 36 gold, 85 green, 128 cyan, 140 teal) |
| `env=breathe@48` / `env=blink@32` | The row breathes or blinks, with its period in 32 ms units (48 = about 1.5 s) |
| `ovl=risex2up` / `ovl=fallx1down` | Battery pulse: charging (`rise`) or draining (`fall`), how many keys animate, and in which direction |
| `ghost=` | The second bar behind the main one: the NPU on the iGPU row, the sleep marker (`right`) on the dGPU row |
| `limits ac= weak=` | On AC? Is the charger too weak (battery helping)? |
| `cpu ryzenadj[...]` | Every processor limit as *value/limit*. A `*` marks one binding right now. `heuristic(...)` appears instead when ryzenadj isn't available. |
| `clock[...]` | The busy cores' fastest clock, and the busiest core's load. `HELD` means held at base clock. |
| `-> stapm(1.00 35.0W)` | The limit the row breathes for: its name, how close it is (1.00 = at the limit), and its value. `None` means no limit. |
| `dgpu[nvml]` | Where the dGPU readings come from (`nvml` = the NVIDIA driver, `pdh` = Windows counters) |
| `power=D3cold for 412s` | The dGPU's power state (`D0` on, `D3hot` light sleep, `D3cold` off), and how long it has been in that sleep state without a break |

A line `Message to the pad: CPU STAPM 35W` appears when a limit is named.

## The log

The service writes `C:\ProgramData\FW16Sysmon\sysmon.log` (**View log** in
the Start menu). In a terminal, `macropad-sysmon log` prints its last 40
lines (`-n 200` for more), and `macropad-sysmon log -f` keeps printing what
is added until Ctrl+C. Each line starts with a date and time. It's quiet in normal
operation. It records starts and stops, what the host found, and anything
that went wrong:

| Line | Meaning |
|------|---------|
| `Loaded config from C:\ProgramData\FW16Sysmon\sysmon.ini` | The settings were read |
| `Config ... [section] NAME: ...; keeping default ...` | A setting had a bad value and was ignored |
| `Config ...: unknown setting 'NAME' ignored` | A misspelt or outdated setting name |
| `framework_tool: C:\...\framework_tool.exe` | `framework_tool` was found |
| `framework_tool not found (EC temperature and battery charge cap ...` | It wasn't, so the battery bar is scaled to 100 % and one temperature source is missing |
| `Limit log: C:\ProgramData\FW16Sysmon\limitlog.sqlite` | The limit log is being written |
| `Connected to macropad` | The pad was found, at start, after reinsertion, or after a wake |
| `Device error (...); reconnecting...` | The pad went away (unplugged, sleep, a flash). The service looks for it again. |
| `Message to the pad: CPU STAPM 28W` | A limit was named on the pad |
| `The macropad's RGB lighting is switched off ...` / `... is back on` | Someone switched the pad's lights off or on |
| `NPU found: ...` | The NPU was found and feeds the ghost bar on the iGPU row |
| `dGPU power state from PnP: ...` | The dGPU whose power state drives the sleep marker |
| `ryzenadj Tctl is stuck at ... C ...` | The processor's temperature reading stopped moving, so the host stopped trusting it |
| `CPU clock counters unavailable (will retry): ...` | Windows' clock counters weren't ready yet, which is common right after boot |
| `Limit log disabled: ...` | The limit log couldn't be opened. The pad works regardless. |

A Python traceback in the log means the program hit an unexpected error.
Restart the service. If the error repeats, the traceback is what to report.

## Command line

Setup puts the **`macropad-sysmon`** command on the system PATH, so a
terminal opened after installing can run it from anywhere.
`macropad-sysmon help` lists the commands, and `macropad-sysmon help report`
(or any other command) explains one. The command comes with version 1.1.0 of
the host program; with an older one, use the Start menu, or `fw16-sysmon.exe`
as at the end of this section.

| Command | Does |
|---------|------|
| `macropad-sysmon status` | The service's state, the host's version, and what the pad shows: its firmware, what it's displaying, and its boot animation |
| `macropad-sysmon selftest` ¹ | The [self-test](#self-test). Add `--json` for machine-readable output. |
| `macropad-sysmon run --verbose` ¹ | The [live view](#live-view), pausing the service meanwhile |
| `macropad-sysmon log` | The end of [the log](#the-log). `-n N` for more lines, `-f` to follow it. |
| `macropad-sysmon report` | The [limit report](07-limit-log.md#the-report). Options: `--days N` (only the last N days), `--since YYYY-MM-DD` (only from that date on), `--csv DIR` (also write every table as CSV), `--db PATH` (read a copy of the log). |
| `macropad-sysmon service` | Whether the service is installed and running. `service stop`, `start` and `restart` ¹ [control it](#controlling-the-service); `service install` and `uninstall` ¹ register or remove it (Setup does this). |
| `macropad-sysmon config` | Which `sysmon.ini` is read. `config edit` opens it in Notepad, with the rights to save it. `config write-default` ¹ writes a fresh, fully commented one, if none exists. |
| `macropad-sysmon flash` ¹ | [Flash](09-install-update-remove.md#flashing-the-firmware) the bundled firmware onto the pad, pausing the service around it. `flash path\to\file.uf2` flashes a different image. |
| `macropad-sysmon bootloader` | Only restart the pad into its bootloader (an `RPI-RP2` drive appears) |
| `macropad-sysmon trace saved` | The [traces the top-left key saved](04-keys-and-lighting.md#the-top-left-key-tap-or-hold-to-save-a-trace). `trace saved last` writes the newest one out. |
| `macropad-sysmon anim`, `text`, `msg`, `reboot` | The pad's preview tools: replay the boot animations, show text or a limit message, restart the pad. `macropad-sysmon help anim` and so on explain them. |
| `macropad-sysmon version` | Print the version |

¹ Needs administrator rights. In a normal terminal the command asks for them
(UAC), then runs in that same terminal: its output, Ctrl+C and redirection
(`macropad-sysmon selftest --json > selftest.json`) work as usual.
`selftest` and `run` take `--no-elevate` to run without them, but then the
processor's power table and the secondary sensors read nothing. Everything
else needs no rights at all, and the pad's tools work while the service runs.

`fw16-sysmon.exe` is still the service's program, and the Start-menu items
run it. Its old options still work from an elevated terminal: `--selftest`,
`--verbose`, `--limit-report`, `--flash`, `--bootloader`,
`--restart-service` and so on. Typed in a normal terminal it opens a window
of its own, so `macropad-sysmon` is the one to type. Typed to
`macropad-sysmon`, an old option is pointed to its command.

The tuning options (`--max-led`, `--interval` and so on) also exist:
`macropad-sysmon run --help` lists them. For the service, set them in the
[`[cli]` section of `sysmon.ini`](06-settings.md#command-line-defaults-cli)
instead.

---

Previous: [4. Keys and lighting controls](04-keys-and-lighting.md) · Next: [6. Settings](06-settings.md)
