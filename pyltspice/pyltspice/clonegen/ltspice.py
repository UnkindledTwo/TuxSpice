"""Run netlists in the user's LTspice (Windows build) under Wine, headless.

LTspice runs in a private copy of the user's Wine prefix (`PREFIX`), so batch runs never touch
their own settings. The copy keeps LTspice.ini (without it LTspice opens a modal "share usage
data" prompt and batch mode hangs) and uses Wine's null graphics driver, so no X server is
needed. Several runs may share the prefix at once.
"""
import os
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .. import config
from ..sim.rawfile import read_raw

PREFIX = Path(os.environ.get("PYLTSPICE_CLONE_WINE", config.DATA_DIR / "clonegen" / "wine"))
EXE = "C:/Program Files/ADI/LTspice/LTspice.exe"
RUN_DIR = config.DATA_DIR / "clonegen" / "runs"


def ensure_prefix(source: Path = Path.home() / ".wine") -> Path:
    """Create the private prefix from the user's Wine prefix on first use."""
    if (PREFIX / "drive_c").exists():
        return PREFIX
    if not (source / "drive_c" / EXE[3:]).exists():
        raise RuntimeError(f"LTspice is not installed in the Wine prefix {source}")
    PREFIX.parent.mkdir(parents=True, exist_ok=True)
    tmp = PREFIX.with_name(PREFIX.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    subprocess.run(["cp", "-a", str(source), str(tmp)], check=True)
    env = dict(os.environ, WINEPREFIX=str(tmp), WINEDEBUG="-all")
    env.pop("DISPLAY", None)
    subprocess.run(["wine", "reg", "add", r"HKCU\Software\Wine\Drivers", "/v", "Graphics",
                    "/d", "null", "/f"], env=env, check=True, capture_output=True)
    subprocess.run(["wineserver", "-w"], env=env)
    tmp.rename(PREFIX)
    return PREFIX


def lib_dir() -> Path:
    """LTspice's own lib folder inside the private prefix (its .lib search path)."""
    users = PREFIX / "drive_c" / "users"
    for u in sorted(users.iterdir()) if users.exists() else []:
        d = u / "AppData" / "Local" / "LTspice" / "lib"
        if d.exists():
            return d
    return config.LIB_ROOT / "lib"


@dataclass
class Result:
    ok: bool
    log: str = ""
    plots: list = field(default_factory=list)
    seconds: float = 0.0

    def plot(self, analysis="tran"):
        return next((p for p in self.plots if p.analysis == analysis), None)


def run(netlist: str, name: str = "bench", timeout: float = 120, workdir: Path | None = None,
        files: dict | None = None) -> Result:
    """Simulate `netlist` (LTspice dialect) and return its log and plots.

    `files` maps extra file names to contents written next to the netlist (e.g. a PWL file).
    The run directory is deleted afterwards unless `workdir` is given."""
    import time
    ensure_prefix()
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    d = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="lt-", dir=RUN_DIR))
    d.mkdir(parents=True, exist_ok=True)
    try:
        (d / f"{name}.net").write_text(netlist, encoding="latin-1", errors="replace")
        for fname, text in (files or {}).items():
            (d / fname).write_text(text)
        env = dict(os.environ, WINEPREFIX=str(PREFIX), WINEDEBUG="-all")
        env.pop("DISPLAY", None)
        t0 = time.monotonic()
        proc = subprocess.Popen(["wine", EXE, "-b", f"{name}.net"], cwd=d, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            return Result(False, f"timeout after {timeout} s", seconds=timeout)
        secs = time.monotonic() - t0
        logp = d / f"{name}.log"
        log = logp.read_bytes().decode("utf-16-le" if logp.exists() and
                                       logp.read_bytes()[1:2] == b"\0" else "latin-1",
                                       errors="replace") if logp.exists() else ""
        plots = []
        for raw in (d / f"{name}.raw", d / f"{name}.op.raw"):
            if raw.exists():
                try:
                    plots += read_raw(raw)
                except Exception as e:          # noqa: BLE001 - report, don't crash a sweep
                    log += f"\nraw read error: {e}"
        ok = bool(plots) and "fatal" not in log.lower()
        return Result(ok, log, plots, secs)
    finally:
        if workdir is None:
            shutil.rmtree(d, ignore_errors=True)
