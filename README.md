# TuxSpice

TuxSpice is a native Linux schematic capture and waveform viewer that works with LTspice files.
It opens and saves LTspice `.asc` schematics and `.asy` symbols, uses the symbol and model libraries
from your own LTspice installer, and runs simulations with [ngspice](https://ngspice.sourceforge.io/).
It does not need Wine.

It is written in Python with PySide6 (Qt), pyqtgraph and numpy.

![TuxSpice simulating the OP113 example: transient waveforms of V(IN) and V(OUT) above the schematic](example.png)

> The Python package and command are still called `pyltspice`, so the commands below use that name.

## Features

- **Schematics**: renders LTspice schematics with symbols, rotated and mirrored text, junction dots,
  net labels, ground and I/O ports. All 4,365 bundled example schematics round-trip byte for byte,
  so files saved here still open in LTspice.
- **Looks and feels like LTspice 26** (checked side by side against LTspice running under Wine):
  its default colors and fonts, toolbar order and redrawn icons, window tabs, mode cursors,
  status-bar hints and dialog layouts. The menu bar swaps between LTspice's three layouts (no
  window, schematic, waveform), item for item with LTspice's icons and keys, and the right-click
  menus of schematics and plots match too. Keys mean what they mean in LTspice for the active
  window (C places a capacitor on a schematic, a cursor on a plot).
- **Light and dark desktops**: the window follows the desktop's palette, GTK themes included
  (e.g. Adwaita-dark, Mint-L-Dark), and switches to dark itself when the desktop prefers dark
  but Qt didn't apply it. On a dark toolbar the icons are restyled the way dark icon themes
  do: white strokes, dark fills, and vivid colours with an azure blue. Settings > Operation > Application theme forces System, Light or Dark (a TuxSpice
  extra). Schematic and plot colours stay LTspice's, set in Tools > Color Preferences.
- **Settings** (Tools > Settings): LTspice's ten tabs (plus a TuxSpice tab for the extras below). Drafting options (including pin shorts,
  ortho stretch and cutting angled wires), schematic font and pen thickness, waveform font and
  trace width, toolbar icon size, background image, save-on-run, expanded listing, Rser warnings,
  .raw/.log directory, automatic .raw deletion, SPICE tolerances, integration method, solver and
  threads (passed to ngspice), what gets saved (device and subcircuit currents and voltages),
  default devices and libraries (with your own user.dio/.bjt/.mos/.jft), ASCII .raw files,
  repeatable or clock-seeded random numbers, netlist µ→u and order, and symbol/library search
  paths (including schematic subfolders) all work. As in LTspice, only settings marked [*] are
  remembered. The few options with no ngspice equivalent (matrix compiler, thread priority,
  .raw compression, most hacks, the Internet tab) stay greyed out with a tooltip.
- **Editing & Symbol Editor**: LTspice-style editing modes (place, wire, label, move, stretch, duplicate, rotate,
  mirror, delete, zoom area, search), undo/redo, LTspice's own placement and wiring behavior
  (parts carried by their middle, labels kept upright on rotation, click an open pin to start a
  wire), copy and paste between schematics, the component browser, R/C/L editors with "Select
  Resistor/Capacitor/Inductor" from LTspice's part databases, "Pick New Transistor/Diode/MOSFET/
  JFET" for semiconductors (including your own `user.dio`/`.bjt`/`.mos`/`.jft` models labeled
  `User`), source, net-label, text and analysis dialogs, the attribute editor, a built-in `.asy`
  **symbol editor** (File > New Symbol, File > Open `*.asy`, Hierarchy > Create a New Blank Symbol
  with lines, rectangles, circles, arcs, text, pins, attribute windows, undo/redo, and automatic
  block symbol generation from schematic I/O ports), and LTspice 26's default shortcuts
  (W/G/V/R/C/L/D/P/N/T, `.` directive, S stretch, Z zoom area, Alt+R run; XVII's F2–F9 still work).
- **Common parts LTspice doesn't ship**: LTspice's own libraries cover ~2,500 transistors, diodes
  and FETs but only Analog Devices ICs. TuxSpice ships **197 custom symbols across 17 categories**
  and **19 model libraries** (all written from datasheet typicals, tested in ngspice, and verified
  to run cleanly in real LTspice 26.1 with zero errors or warnings):
  - **Op-amps & Comparators**: 741, LM358, LM324, LM224, LM258, LM348, LM2902, LM4558, LMV358,
    TL071/072/074, TL081/082, NE5532, LM833, MCP6002, CA3130/3140/3240, AD620/623; comparators
    LM311, LM393, LM293, LM2903, LM339, LM239.
  - **Regulators, Switchers, PWM & Timers**: 78xx/79xx/78Lxx/79Lxx/78M05, LM317, AMS1117, LF33,
    LM723, TL431, MT3608 boost, LM2575/LM2576 (5.0 V & ADJ), UC2842, UC3842–3845, TL3845, TL494,
    SG3525; NE555, LM555, TLC555.
  - **Logic (74xx & CD4000)**: 27 `74HC`/`74LS` parts (gates, buffers, 3-state, muxes, adders,
    JK/D flip-flops, counters, 7-seg decoders, shift registers incl. `74HC595` & `NPIC6C595`) and
    19 `CD4000` CMOS parts (`CD4001B`–`CD4511B`).
  - **Drivers, Optocouplers, Interface, Audio, Sensors, RTC & Memory**: ULN2003/2803, TD62783,
    L293D/L293B, L298N, L9110S, A3955, IR2104/2110, TC4420/TC4427/TC427; 4N25–29, 6N136/137,
    PC814/817, EL817, H11L1, MOC3020–3022, TLP250/251; MAX485/487/1483/1487, SN75176, MAX232/3232,
    DS14C88/89, AM26C32; LM386, TDA2030, MSGEQ7; DAC0808, MCP3008, CM8870, MAX7219/XD7219,
    MAX705/706/813, LM3914, LM35, A3144, DS18B20, DS1302/1307, AT24C01–128, 93C46, 27C/28C/28F
    parallel memory bus models.
  - **Connectors & Footswitches (guitar-pedal / audio ready)**: KiCad-style 9V DC barrel jacks
    (`Barrel_Jack`, `Barrel_Jack_Switch`, `DC_Jack_9V_CenterNeg`, `DC_Jack_9V_CenterPos`) and
    6.3 mm (1/4") TS/TRS audio jacks (`AudioJack2_6.3mm`, `AudioJack3_6.3mm`, switched &
    unswitched) that output user-defined voltage and current across `.op`/`.dc`/`.ac`/`.tran`
    (with smooth `IMAX` current limiting, `PLUGGED=0/1` battery-shunt failover, and passive Hi-Z
    mode when unplugged or zeroed); plus `3PDT_Footswitch`, `3PDT_Footswitch_3x3` (stompbox 3×3
    lug grid), `3PDT_Footswitch_Ctrl` (voltage-controlled mid-transient toggle), `DPDT_Switch`,
    and `SPDT_Switch`.
  - **Discrete semiconductors**: BJTs (`BC107–109`, `BC177–179`, `BC237–239`, `BC307–309`,
    `BC546–560` with A/B/C groups, `BC337/327`, `S8050/8550`, `PN2222A`, `2N5551`, `MPSA42/92`,
    `BD139/140`, `TIP31C/32C/41C/42C`, `MJE3055/2955`), germanium transistors (`AC125–128`,
    `AC187/188`, `OC44/45/71/72`, `2N404`, `2N1305/1308`, `AF117/139` with temperature-dependent
    `Icbo`/`Iceo` leakage), diodes (`1N4001–4004`, `1N5408`, `FR107`, `UF4007`, `MUR160`, `1N5822`,
    `BAT85`, `1N47xxA`/`BZX84` zeners, LEDs, germanium `1N34A`/`1N60`/`1N270`/`OA90–95`/`AA119`),
    MOSFETs (`2N7000`, `BS250`, `AO3400`, `IRF520–3205`, `IRLZ44N`, `IRF9540`, `IRF9Z34N`), and
    JFETs (`2N5457/5458/5460`, `BF245A`, `MPF102`). Schematics using these parts run in real
    LTspice too as long as TuxSpice's `.lib`/`.asy` files are alongside them.
- **Simulation**: netlists the schematic and translates the LTspice dialect for ngspice:
  - parasitics (`Rser`, `Cpar`, ...), one-argument `.tran`, `.lib`, default models, `table()`,
    LTspice functions (`u()`, `uramp()`, `rand()`, `random()`, `white()`, `mc()`, ...),
    frequency lists in `.ac`/`.noise`, hierarchical sheets
  - Laplace sources: rational functions, delays `exp(-sT)` and `sqrt()` terms (approximated to ~0.1 dB)
  - `wavefile=` sources, hysteretic-core (`Hc`/`Bs`/`Br`) and `Flux=` inductors
  - every LTspice `A` device: OTA, logic gates, flip-flops, Schmitt triggers (incl. differential),
    sample-and-hold, modulator/VCO, varistor, phase detector and counter
  - model-library quirks: per-subcircuit model scoping, LTspice ideal diodes and switch
    extensions, VDMOS defaults, unbalanced `.model` parentheses, perfect (k = 1) coupling,
    threshold `G` clamps (`vto=`/`dir=`), `G`/`E` `table(...)`/`table=(...)`, `load` current
    sources, relative PWL `+dt` timestamps, behavioral `R=`/`Q=` elements, device currents such as
    `Id(M3)` in expressions, `temp` and `smallsig()` in expressions, nested `{}` braces, symbols
    that skip pin numbers
  - ngspice-only analyses LTspice lacks: `.pz` (pole-zero table) and `.disto` (2nd/3rd harmonic
    distortion plots)
  - IGBTs are approximated by a MOSFET-plus-transistor equivalent circuit (with a warning).

  `.step` (linear, octave, decade, list) and `.meas` are handled by TuxSpice itself. Measurements
  can use earlier results, and are reported per step in the SPICE Error Log (Ctrl+L).
- **Waveforms**: stacked plot panes (add above/below, move, delete), colored trace labels, dB and
  phase for AC, a second axis for currents, trace arithmetic with `plot.defs` user functions,
  average/RMS, cursors, FFT, step selection, manual limits, data-point marks, undo/redo of trace
  changes, notes and annotations (text, arrows, lines, boxes, ellipses, cursor position, phase
  and gain margin, step labels; move, stretch, duplicate and delete them),
  Execute .MEAS Script, and `.plt` plot settings (save, open, reload).
- **AI assistants (MCP)**: like LTspice 26.1, TuxSpice has a local MCP server, so assistants such as
  Claude Code, Claude Desktop, Cursor or GitHub Copilot can read, edit and simulate your designs and
  read the results. It offers the same tools as LTspice's server. See [AI assistants](#ai-assistants-mcp).
- **Output**: print, print preview and setup (optionally monochrome), SVG/PNG images, subcircuit
  netlists of a sheet, and PCB netlists (Tango, PADS, Allegro/Telesis, wire list).
- **Probing & Hierarchy**: click a wire to plot its voltage, a part to plot its current, Alt-click
  a part to plot its power — including inside descended hierarchical sheets (nested instance paths
  map directly onto the parent's waveform window, and hierarchical-sheet vectors are always
  preserved regardless of Save Defaults). `$G_` global nets join across the hierarchy.

### What TuxSpice adds on top of LTspice

These are extras: files stay plain LTspice files, LTspice's menus keep their items and order
with a few entries added, and the options are on an eleventh Settings tab, TuxSpice.

- **Circuit check before each run** (Simulate > Check Circuit, and automatically on Run): no
  ground, parts never given a value (a resistor left at `R`, which ngspice quietly makes 1 mΩ),
  the classic suffix traps (`1M` on a resistor is one milliohm, `10F` on a capacitor ten
  femtofarads), loops of ideal voltage sources, duplicate names, open or shorted two-terminal
  parts, and nets with no DC path to ground. Problems that would spoil the run ask before
  simulating; the rest are listed. Checked against all 4,365 example schematics: none is
  blocked.
- **Readable simulator errors**: ngspice's "singular matrix: check node n003", "timestep too
  small ... trouble with node", "unknown subckt", "can't find model" become plain explanations
  with what to do. Errors and check results share a Problems panel; clicking one highlights the
  part or net on the schematic.
- **Automatic waveform measurements** (Plot Settings > Measurements Panel): for the chosen trace
  and step, over the range on screen: min/max/peak-to-peak, average, RMS, frequency, period, duty
  cycle, 10-90 % rise and fall time, overshoot and undershoot; for AC plots peak gain, -3 dB band
  edges, unity-gain frequency, phase and gain margin. LTspice only measures what a `.meas` asks.
- **`.step` legend and histograms**: a Steps panel lists every run by its parameter values
  (`R=4.7K`) with check boxes, optionally one colour per run, and a histogram with mean, standard
  deviation and worst runs of any `.meas` result over the runs (Monte Carlo, worst case).
- **Plot export** (File > Export Plot): PNG at up to 4x resolution, SVG, or CSV of every trace and
  every `.step` run, in screen colours or a report style (white background, colours darkened to
  print well).
- **Vendor models in one step**: drop a `.lib`/`.sub`/`.mod` file on a schematic (or Edit > Place
  SPICE Model from File) and place any `.subckt` or `.model` in it. TuxSpice draws a symbol with
  the pin names (read from the `.subckt` line or the vendor's pin-ladder comment), uses
  LTspice's op-amp symbol for 5-pin op-amps, and includes the file in the netlist. In LTspice
  this is "open the library, Create Symbol, edit the attributes" for each part.
- **Autosave and crash recovery**: unsaved schematics are copied every 2 minutes (adjustable) and
  offered back at the next start if TuxSpice crashed or was killed. Undo on a recovered schematic
  shows the version on disk.
- **Desktop notification** when a simulation that took a while finishes in the background.

### How many LTspice examples run

| Example set | Result |
|---|---|
| Educational (82) | **79 (96%)** simulate (1 encrypted, 1 slow ~5 min, 1 PLL2 stall) |
| Applications (4,277) | 3,322 use encrypted ADI models (behavioural clones in progress via `clonegen`: buck/µModule, boost, LDO, op-amp, analog switch/mux). Of the other 1,043, **962+ (~92%)** simulate |

[`pyltspice/docs/PLAN.md`](pyltspice/docs/PLAN.md) lists what still fails and why.

## How TuxSpice compares

| | TuxSpice | LTspice | ngspice | KiCad |
|---|---|---|---|---|
| Runs natively on Linux | yes | no (Windows/macOS; Wine on Linux) | yes | yes |
| Schematic editor | yes, LTspice-style | yes | no (text netlists only) | yes, KiCad-style |
| Opens/saves LTspice `.asc`/`.asy` unchanged | yes, byte for byte | yes | no | imports `.asc` into its own format (KiCad 8+), doesn't save `.asc` |
| Uses LTspice's symbol/model libraries | yes (from your installer) | yes | by hand, many models need edits | by hand |
| LTspice dialect (A-devices, Rser/Cpar, `table()`, Laplace, `.step`, `.meas`...) | translated for ngspice | native | partly (`ngbehavior=lt`) | via ngspice, partly |
| Simulation engine | ngspice | LTspice's own | itself | ngspice |
| Waveform viewer | LTspice-style, `.raw` files | yes | basic plots | yes |
| PCB layout | no | no | no | yes |
| Circuit check before simulating, explained simulator errors | yes | no | no | ERC (connectivity, not SPICE values) |
| Automatic waveform measurements (rise time, overshoot, -3 dB, margins...) | yes | only via `.meas` | no | no |
| Place a vendor `.lib` part without making a symbol by hand | yes (drop the file) | no (Create Symbol per part) | n/a | no (assign a model to a symbol) |

- **Compared with ngspice**: ngspice is only the simulator (a command-line program that reads
  netlists), and TuxSpice uses it underneath. On top of it, TuxSpice provides the schematic
  editor and waveform viewer, and a translation layer that makes LTspice schematics and vendor
  model libraries run unmodified. That layer handles LTspice-only devices and syntax, ADI
  macro-model quirks, `.step`/`.meas` (done by TuxSpice), and smoothing and retries where
  ngspice converges differently. You also get ngspice's own extras, such as `.pz` and `.disto`.
- **Compared with KiCad**: KiCad is a full schematic-to-PCB suite whose simulator also uses
  ngspice. It has its own schematic format, symbol libraries and SPICE model assignment, and it
  can import LTspice schematics, but it doesn't edit them as LTspice files and doesn't use
  LTspice's libraries and dialect directly. TuxSpice does one thing: it is a drop-in LTspice
  work-alike for Linux. Your `.asc` files stay LTspice files, and the libraries, shortcuts and
  workflow are LTspice's. It has no PCB layout.


## Requirements

- Linux, Python 3.10 or newer
- ngspice (`sudo apt install ngspice`)
- 7z, to extract the libraries (`sudo apt install p7zip-full`)
- Your own copy of the LTspice installer, `LTspice64.msi`, which you can download from Analog Devices

## Installation

```sh
python3 -m venv .venv
.venv/bin/pip install -e pyltspice

# Optional: TuxSpice offers this itself on first start (it looks for LTspice64.msi in
# Downloads, Desktop and your home folder). From the command line:
.venv/bin/python pyltspice/scripts/extract_msi.py LTspice64.msi
```

The libraries are extracted to `~/.local/share/pyltspice/ltspice_lib`. They stay on your machine;
TuxSpice does not include or redistribute any LTspice files.

To add a desktop launcher, an icon, and `.asc`/`.raw` file associations (writes only under
`~/.local/share`):

```sh
.venv/bin/python pyltspice/scripts/install_desktop.py           # install
.venv/bin/python pyltspice/scripts/install_desktop.py --remove  # uninstall
```

## Usage

```sh
pyltspice                     # new schematic
pyltspice circuit.asc         # open a schematic
pyltspice results.raw         # open a waveform file
python -m pyltspice ...       # same as above
```

### AI assistants (MCP)

TuxSpice includes a local [MCP](https://modelcontextprotocol.io) server, `pyltspice-mcp`, that AI
assistants launch over stdio. It is compatible with LTspice 26.1's `ltspice-mcp-bridge`: same tools,
arguments, annotations, reply format, error messages and SQLite export schema, checked call by call
against the real bridge (`scripts/mcp_diff.py`). Prompts and scripts written for LTspice work here:

- open designs, read and replace their text, generate the netlist
- run simulations, poll them and read the SPICE log (including `.meas` results)
- list signals in the results, read waveform data (windowed, per `.step`, dB/phase for AC), or
  export it to SQLite
- read reference documentation: LTspice's AI reference from your installer (extracted by
  `scripts/extract_msi.py`) plus notes on how TuxSpice differs

If TuxSpice is running, the assistant shares that window: it sees your open documents, its edits
appear live and each one is a normal undo step (Ctrl+Z), and nothing is saved until you save.
Otherwise the server works headless on files (edits are written to disk). Running windows listen
on 127.0.0.1 only, with a per-session token in a file only you can read.

To set it up, use **Tools > Configure Third-Party AI Assistants...**. It detects and configures
Claude Code, Claude Desktop, Cursor and VS Code (GitHub Copilot), for your user or for one project
folder. TuxSpice also offers this once at startup. Or register it by hand as a stdio server named
`tuxspice`, for example:

```sh
claude mcp add --scope user tuxspice -- /path/to/.venv/bin/python -m pyltspice.mcp
```

Assistants send what they read to their provider's servers, so don't connect one to designs you
can't share with that provider, and check what it changes. Set `PYLTSPICE_NO_MCP=1` to keep a
TuxSpice window from accepting assistants.

### Configuration

| Variable | Purpose |
|---|---|
| `PYLTSPICE_DATA` | Data directory (default `~/.local/share/pyltspice`) |
| `PYLTSPICE_LIB` | Extracted library directory (default `<data>/ltspice_lib`) |
| `PYLTSPICE_NGSPICE` | Path to the ngspice binary (default: a copy in the data directory, then `/usr/bin/ngspice`) |
| `PYLTSPICE_NO_MCP` | Don't let AI assistants attach to this window (no MCP host, no startup offer) |
| `PYLTSPICE_NGSPICE_MEM` | Memory cap per simulation in GB (default: 60 % of the RAM free when it starts) |

Colors and other preferences are stored in `~/.config/pyltspice`, autosaved copies of unsaved
schematics in `~/.local/state/pyltspice/autosave`, and symbols generated for vendor model files
in `<data>/sym/AutoGenerated` (or next to the schematic when the model file is there too).

Each simulation is limited to 60 % of the free memory, so a circuit that makes ngspice grow
without bound fails with "ngspice ran out of memory" instead of freezing the desktop.

## Limitations


- `COUNTER` is undocumented in LTspice and no example uses it; TuxSpice models it as a clock
  divider (`cycles=` sets the ratio). The phase detector works on its own, but ngspice can stall
  inside some PLL loops (the PLL2 example).
- Some LTspice-only commands are not available: `.machine` state machines, `.timedomain`, the
  Transient Frequency Response analysis, efficiency reports, `.wave` export.
- Some LTspice menu commands are present but greyed out because they're not implemented yet:
  buses (BUS tap), marching waveforms, eye diagrams, the Nyquist unit circle and Fast Access files.
  Images are written as SVG or PNG instead of EMF.
- ngspice converges differently from LTspice, so a few circuits fail or need relaxed options.
  TuxSpice retries non-converging runs automatically, for at most 30 seconds per retry.
- Some circuits are slow in ngspice: the Electrometer example takes about 5 minutes. Use Halt
  to stop a run.

## Development

Run these from the `pyltspice/` directory:

```sh
../.venv/bin/pip install -e '.[test]'
../.venv/bin/python -m pytest -q                                # full test suite (582 tests, ~35 s)
../.venv/bin/python scripts/sim_example.py ../work <asc...>      # headless netlist + sim, OK/FAIL per file
../.venv/bin/python scripts/sweep_examples.py ../work/out.tsv <dir|asc...>  # parallel compatibility sweep
../.venv/bin/python scripts/clone_models.py --family <buck|boost|ldo|opamp|switch> --out ../work/clones.tsv
../.venv/bin/python scripts/render_png.py <asc> <png>            # render a schematic to PNG
QT_QPA_PLATFORM=offscreen ../.venv/bin/python scripts/gui_smoke.py ...  # drive the GUI headlessly
```

Layout (inside `pyltspice/`):

| Path | Contents |
|---|---|
| `pyltspice/model/` | `.asc`/`.asy` formats, symbol library, netlister, edit operations |
| `pyltspice/sim/` | LTspice → ngspice translation, runner, `.raw` reader, `.meas`, FFT, A-device, Laplace, magnetics and `.wav` emulation |
| `pyltspice/ui/` | Qt main window, schematic editor, `.asy` symbol editor, dialogs, waveform viewer |
| `pyltspice/clonegen/` | Black-box behavioural clone generators & fitters for encrypted ADI models (buck, boost, LDO, op-amp, switch/mux) |
| `pyltspice/data/` | 197 custom `.asy` symbols (17 categories) & 19 LTspice/ngspice-compatible model libraries |
| `scripts/` | Library extraction, desktop install, headless sim, clone batch runner and rendering tools |
| `docs/PLAN.md` | Roadmap and status |
| `docs/ui_spec.md` | Every LTspice menu, shortcut and behavior with its implementation status |

### Clean-room policy

UI parity with LTspice comes only from LTspice's documented behavior (its help pages) and from
watching it run. Contributions must not decompile or disassemble `LTspice.exe` or copy its bitmaps.
Toolbar icons are drawn in code.

## Disclaimer

TuxSpice is an independent project. It is not affiliated with, endorsed by, or supported by
Analog Devices. LTspice is a trademark of Analog Devices, Inc.
