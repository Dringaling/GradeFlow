"""Shared wrapper for bundled fzf and gum binaries styled with the SLS08 palette."""

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import threading

from gradeflow.errors import CliDependencyError, UserCancelledError
from gradeflow.messages import cli as cli_messages

# SLS08 palette mirrored from scratch/gumtheme.sh for visual consistency.
SLS08_0 = "#0d2b45"
SLS08_1 = "#203c56"
SLS08_2 = "#544e68"
SLS08_3 = "#8d697a"
SLS08_4 = "#d08159"
SLS08_5 = "#ffaa5e"
SLS08_6 = "#ffd4a3"
SLS08_7 = "#ffecd6"

FZF_COLOR_SCHEME = (
    f"fg:{SLS08_7},bg:{SLS08_0},hl:{SLS08_5},fg+:{SLS08_0},bg+:{SLS08_6},hl+:{SLS08_4},"
    f"info:{SLS08_6},prompt:{SLS08_5},pointer:{SLS08_6},marker:{SLS08_5},"
    f"spinner:{SLS08_5},header:{SLS08_4},border:{SLS08_2}"
)


def _vendor_os_dir() -> str:
    """Normalize platform.system() to 'linux' or 'windows'."""
    return "windows" if platform.system().lower().startswith("win") else "linux"


def _vendor_arch_dir() -> str:
    """Normalize platform.machine() to the vendor directory name."""
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "x86_64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    return machine


def resolve_binary_path(binary_name: str, *, root_dir: Path | None = None) -> Path:
    """Locate a bundled vendor binary first, falling back to PATH.

    Checks vendor/{os}/{name}/{arch}/{name}[.exe] first, then legacy vendor/{name}/{arch}/{name}.

    Input:
        binary_name: Either 'fzf' or 'gum'.
        root_dir: GradeFlow project root (defaults to cwd).
    Output:
        Path to executable binary. Raises CliDependencyError in Vietnamese if missing.
    """
    base_dir = root_dir if root_dir is not None else Path.cwd()
    os_dir = _vendor_os_dir()
    arch_dir = _vendor_arch_dir()
    exe_name = f"{binary_name}.exe" if os_dir == "windows" else binary_name

    candidates = (
        base_dir / "vendor" / os_dir / binary_name / arch_dir / exe_name,
        base_dir / "vendor" / binary_name / arch_dir / exe_name,
    )
    for candidate in candidates:
        if candidate.is_file() and (os_dir == "windows" or os.access(candidate, os.X_OK)):
            return candidate

    found = shutil.which(binary_name)
    if found:
        return Path(found)

    raise CliDependencyError(cli_messages.MISSING_BINARY.format(name=binary_name))


def build_themed_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a copy of the environment enriched with SLS08 gum/fzf color variables.

    Input:
        base_env: Optional base environment mapping (defaults to os.environ).
    Output:
        New environment dict ready for subprocess.run.
    """
    env = dict(os.environ if base_env is None else base_env)
    env.setdefault("GUM_INPUT_CURSOR_FOREGROUND", SLS08_6)
    env.setdefault("GUM_INPUT_PROMPT_FOREGROUND", SLS08_5)
    env.setdefault("GUM_CHOOSE_CURSOR_FOREGROUND", SLS08_6)
    env.setdefault("GUM_CHOOSE_SELECTED_FOREGROUND", SLS08_6)
    env.setdefault("GUM_CHOOSE_HEADER_FOREGROUND", SLS08_4)
    env.setdefault("GUM_CONFIRM_PROMPT_FOREGROUND", SLS08_5)
    env.setdefault("GUM_CONFIRM_SELECTED_BACKGROUND", SLS08_4)
    env.setdefault("GUM_CONFIRM_SELECTED_FOREGROUND", SLS08_0)
    env.setdefault("GUM_SPIN_SPINNER_FOREGROUND", SLS08_5)
    env.setdefault("GUM_SPIN_TITLE_FOREGROUND", SLS08_5)
    existing_opts = env.get("FZF_DEFAULT_OPTS", "").strip()
    color_flag = f"--color={FZF_COLOR_SCHEME}"
    env["FZF_DEFAULT_OPTS"] = f"{existing_opts} {color_flag}".strip()
    return env


def _build_fzf_select_one_cmd(
    fzf_bin: Path,
    items: list[str],
    *,
    prompt: str,
    header: str | None,
    preview_cmd: str | None,
) -> list[str]:
    """Construct the fzf CLI argument list for single-select pickers."""
    cmd = [
        str(fzf_bin),
        "--prompt",
        prompt,
        "--layout=reverse",
        "--border=rounded",
    ]
    if preview_cmd:
        cmd.extend(
            [
                "--height=85%",
                "--min-height=22",
                "--bind=alt-up:preview-up,alt-down:preview-down",
            ]
        )
    else:
        cmd.append("--height=~14")
    if items and all("\t" in item for item in items):
        cmd.extend(["--delimiter", "\t", "--with-nth", "2.."])
    hint = cli_messages.FZF_HINT_WITH_PREVIEW if preview_cmd else cli_messages.FZF_HINT_BASIC
    full_header = f"{header}\n{hint}" if header else hint
    cmd.extend(["--header", full_header])
    if preview_cmd:
        cmd.extend(["--preview", preview_cmd, "--preview-window=right:52%:wrap"])
    return cmd


def fzf_select_one(
    items: list[str],
    *,
    prompt: str = "> ",
    header: str | None = None,
    preview_cmd: str | None = None,
    root_dir: Path | None = None,
) -> str:
    """Display a single-select fzf picker styled with SLS08 colors.

    Input:
        items: Choice lines displayed to the user.
        prompt: Input prompt string.
        header: Optional header line.
        preview_cmd: Optional shell preview expression.
        root_dir: Optional GradeFlow root for vendor binary lookup.
    Output:
        Selected line string. Raises UserCancelledError on Esc/Ctrl-C.
    """
    fzf_bin = resolve_binary_path("fzf", root_dir=root_dir)
    cmd = _build_fzf_select_one_cmd(
        fzf_bin,
        items,
        prompt=prompt,
        header=header,
        preview_cmd=preview_cmd,
    )

    result = subprocess.run(
        cmd,
        input="\n".join(items),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        env=build_themed_env(),
        check=False,
    )
    if result.returncode != 0:
        raise UserCancelledError()
    return result.stdout.strip()


def fzf_select_one_live(
    initial_items: list[str],
    poll_items: Callable[[], list[str]],
    *,
    poll_interval: float = 3.0,
    prompt: str = "> ",
    header: str | None = None,
    preview_cmd: str | None = None,
    root_dir: Path | None = None,
) -> str:
    """Display a single-select fzf picker that streams newly appearing items every poll_interval seconds."""
    fzf_bin = resolve_binary_path("fzf", root_dir=root_dir)
    cmd = _build_fzf_select_one_cmd(
        fzf_bin,
        initial_items,
        prompt=prompt,
        header=header,
        preview_cmd=preview_cmd,
    )
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=build_themed_env(),
    )
    sent_items: set[str] = set()
    stop_event = threading.Event()
    write_lock = threading.Lock()

    def _write_lines(lines: list[str]) -> bool:
        if proc.stdin is None:
            return False
        with write_lock:
            for line in lines:
                if line in sent_items:
                    continue
                try:
                    proc.stdin.write(f"{line}\n")
                    sent_items.add(line)
                except (BrokenPipeError, OSError, ValueError):
                    return False
            try:
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                return False
        return True

    _write_lines(initial_items)

    def _poller() -> None:
        while not stop_event.wait(poll_interval):
            if proc.poll() is not None:
                return
            try:
                latest = poll_items()
            except Exception:
                continue
            new_lines = [item for item in latest if item not in sent_items]
            if new_lines and not _write_lines(new_lines):
                return

    thread = threading.Thread(target=_poller, daemon=True)
    thread.start()
    try:
        returncode = proc.wait()
    finally:
        stop_event.set()
        thread.join(timeout=1.0)
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass

    selected = proc.stdout.read().strip() if proc.stdout is not None else ""
    if proc.stdout is not None:
        try:
            proc.stdout.close()
        except OSError:
            pass
    if returncode != 0:
        raise UserCancelledError()
    return selected


def fzf_select_multi(
    items: list[str],
    *,
    prompt: str = "> ",
    header: str | None = None,
    preselected_indices: list[int] | None = None,
    tall: bool = False,
    root_dir: Path | None = None,
) -> list[str]:
    """Display a multi-select fzf picker styled with SLS08 colors.

    Input:
        items: Choice lines displayed to the user.
        prompt: Input prompt string.
        header: Optional header line.
        preselected_indices: Optional 1-indexed positions to pre-select on load in exact order.
        tall: Use tall 85% height when True (default False keeps compact ~14 height).
        root_dir: Optional GradeFlow root for vendor binary lookup.
    Output:
        List of selected lines in exact Tab selection order. Raises UserCancelledError on Esc/Ctrl-C.
    """
    fzf_bin = resolve_binary_path("fzf", root_dir=root_dir)
    cmd = [
        str(fzf_bin),
        "--multi",
        "--prompt",
        prompt,
        "--layout=reverse",
        "--border=rounded",
    ]
    if tall:
        cmd.extend(["--height=85%", "--min-height=22"])
    else:
        cmd.append("--height=~14")
    if items and all("\t" in item for item in items):
        cmd.extend(["--delimiter", "\t", "--with-nth", "2.."])
    if preselected_indices:
        actions = "+".join(f"pos({idx})+select" for idx in preselected_indices)
        cmd.extend(["--bind", f"load:{actions}+pos(1)"])
    if header or tall:
        hint = cli_messages.FZF_HINT_MULTI
        full_header = f"{header}\n{hint}" if header else hint
        cmd.extend(["--header", full_header])

    result = subprocess.run(
        cmd,
        input="\n".join(items),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        env=build_themed_env(),
        check=False,
    )
    if result.returncode != 0:
        raise UserCancelledError()
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def gum_confirm(
    prompt: str,
    *,
    default: bool = True,
    root_dir: Path | None = None,
) -> bool:
    """Ask a YES/NO confirmation prompt via gum confirm.

    Input:
        prompt: Vietnamese question text.
        default: Default selection (True = Có, False = Không).
        root_dir: Optional GradeFlow root for vendor binary lookup.
    Output:
        True for Yes, False for No. Raises UserCancelledError on Ctrl-C (130).
    """
    gum_bin = resolve_binary_path("gum", root_dir=root_dir)
    default_flag = "--default=true" if default else "--default=false"
    result = subprocess.run(
        [str(gum_bin), "confirm", default_flag, "--affirmative", "Có", "--negative", "Không", prompt],
        env=build_themed_env(),
        check=False,
    )
    if result.returncode == 130:
        raise UserCancelledError()
    return result.returncode == 0


def open_directory_in_file_manager(path: Path) -> bool:
    """Open a local directory in the OS file manager (Windows Explorer / macOS Finder / Linux xdg-open).

    Returns True when the launch command was dispatched successfully, False if unavailable or failed.
    """
    target = str(path.resolve())
    try:
        if sys.platform == "win32":
            startfile = getattr(os, "startfile", None)
            if callable(startfile):
                startfile(target)
                return True
            subprocess.Popen(["explorer", target])
            return True
        if sys.platform == "darwin":
            subprocess.Popen(
                ["open", target],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        opener = shutil.which("xdg-open")
        if not opener:
            return False
        subprocess.Popen(
            [opener, target],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError:
        return False


def gum_choose(
    options: list[str],
    *,
    header: str | None = None,
    root_dir: Path | None = None,
) -> str:
    """Show a short action menu using gum choose.

    Input:
        options: List of short Vietnamese choice strings.
        header: Optional header prompt.
        root_dir: Optional GradeFlow root for vendor binary lookup.
    Output:
        Chosen option string. Raises UserCancelledError on cancel.
    """
    gum_bin = resolve_binary_path("gum", root_dir=root_dir)
    cmd = [str(gum_bin), "choose"]
    if header:
        cmd.extend(["--header", header])
    cmd.extend(options)

    result = subprocess.run(
        cmd,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        env=build_themed_env(),
        check=False,
    )
    if result.returncode != 0:
        raise UserCancelledError()
    return result.stdout.strip()


def gum_input(prompt: str, *, placeholder: str = "", root_dir: Path | None = None) -> str:
    """Read a short single-line text input using gum input.

    Input:
        prompt: Vietnamese prompt prefix.
        placeholder: Optional placeholder hint.
        root_dir: Optional GradeFlow root for vendor binary lookup.
    Output:
        Trimmed user input string. Raises UserCancelledError on cancel.
    """
    gum_bin = resolve_binary_path("gum", root_dir=root_dir)
    cmd = [str(gum_bin), "input", "--prompt", prompt]
    if placeholder:
        cmd.extend(["--placeholder", placeholder])

    result = subprocess.run(
        cmd,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        env=build_themed_env(),
        check=False,
    )
    if result.returncode != 0:
        raise UserCancelledError()
    return result.stdout.strip()
