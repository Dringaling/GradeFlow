"""Shared wrapper for bundled fzf and gum binaries styled with the SLS08 palette."""

from __future__ import annotations

import base64
from collections.abc import Callable, Sequence
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import threading
import unicodedata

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
    f"spinner:{SLS08_5},header:{SLS08_6},border:{SLS08_2}"
)

_HINT_KEY_RE = re.compile(r"(Alt\+↑/↓|↑/↓|Enter|Tab|Esc)")


def _hex_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _ansi_fg(hex_color: str, *, bold: bool = False) -> str:
    r, g, b = _hex_rgb(hex_color)
    prefix = "1;" if bold else ""
    return f"\033[{prefix}38;2;{r};{g};{b}m"


def _ansi_badge(fg_hex: str, bg_hex: str, *, bold: bool = True) -> str:
    fr, fg, fb = _hex_rgb(fg_hex)
    br, bg, bb = _hex_rgb(bg_hex)
    prefix = "1;" if bold else ""
    return f"\033[{prefix}38;2;{fr};{fg};{fb};48;2;{br};{bg};{bb}m"


def style_fzf_header_title(header: str) -> str:
    """Style main menu header lines in bold vibrant SLS08_5 (#ffaa5e)."""
    title_start = _ansi_fg(SLS08_5, bold=True)
    return "\n".join(f"{title_start}{line}\033[0m" for line in header.splitlines())


def style_fzf_hint(hint: str) -> str:
    """Highlight shortcut command keys (Tab, ↑/↓, Alt+↑/↓, Enter, Esc) as SLS08 keycap badges."""
    text_fg = _ansi_fg(SLS08_7)
    sep_fg = _ansi_fg(SLS08_4)
    key_badge = _ansi_badge(SLS08_0, SLS08_6, bold=True)

    def _replace_key(match: re.Match[str]) -> str:
        return f"{key_badge} {match.group(1)} \033[0m{text_fg}"

    highlighted = _HINT_KEY_RE.sub(_replace_key, hint)
    highlighted = highlighted.replace("•", f"{sep_fg}•{text_fg}")
    return f"{text_fg}{highlighted}\033[0m"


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
    env.setdefault("GUM_CHOOSE_HEADER_FOREGROUND", SLS08_6)
    env.setdefault("GUM_CONFIRM_PROMPT_FOREGROUND", SLS08_5)
    env.setdefault("GUM_CONFIRM_SELECTED_BACKGROUND", SLS08_4)
    env.setdefault("GUM_CONFIRM_SELECTED_FOREGROUND", SLS08_0)
    env.setdefault("GUM_SPIN_SPINNER_FOREGROUND", SLS08_5)
    env.setdefault("GUM_SPIN_TITLE_FOREGROUND", SLS08_5)
    existing_opts = env.get("FZF_DEFAULT_OPTS", "").strip()
    color_flag = f"--color={FZF_COLOR_SCHEME}"
    env["FZF_DEFAULT_OPTS"] = f"{existing_opts} {color_flag}".strip()
    return env


def _display_width(text: str) -> int:
    """Compute monospace terminal display width after NFC normalization."""
    normalized = unicodedata.normalize("NFC", text)
    width = 0
    for ch in normalized:
        if unicodedata.combining(ch):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def _fit_cell(text: str, width: int, *, ellipsis: str = "…", pad: bool = True) -> str:
    """Normalize, truncate with ellipsis when exceeding width, and right-pad to exact display width."""
    cleaned = unicodedata.normalize("NFC", " ".join(str(text).split()))
    if width <= 0:
        return ""
    if _display_width(cleaned) > width:
        ell = unicodedata.normalize("NFC", ellipsis)
        ell_w = _display_width(ell)
        if ell_w >= width:
            fitted = ell[:width]
        else:
            budget = width - ell_w
            chars: list[str] = []
            used = 0
            for ch in cleaned:
                ch_w = (
                    0
                    if unicodedata.combining(ch)
                    else (2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1)
                )
                if used + ch_w > budget:
                    break
                chars.append(ch)
                used += ch_w
            fitted = "".join(chars).rstrip() + ell
    else:
        fitted = cleaned
    if not pad:
        return fitted
    return fitted + (" " * max(0, width - _display_width(fitted)))


def format_aligned_row(
    cells: Sequence[str],
    widths: Sequence[int],
    *,
    sep: str = " │ ",
    ellipsis: str = "…",
    pad_last: bool = False,
) -> str:
    """Format a single table row into fixed-width padded/truncated aligned columns."""
    if len(cells) != len(widths):
        raise ValueError(f"Column count mismatch: got {len(cells)} cells for {len(widths)} widths.")
    if not cells:
        return ""
    last_idx = len(cells) - 1
    fitted = [
        _fit_cell(cell, width, ellipsis=ellipsis, pad=(pad_last or idx < last_idx))
        for idx, (cell, width) in enumerate(zip(cells, widths))
    ]
    return sep.join(fitted)


def format_aligned_columns(
    rows: Sequence[Sequence[str]],
    widths: Sequence[int],
    *,
    sep: str = " │ ",
    ellipsis: str = "…",
    pad_last: bool = False,
) -> list[str]:
    """Format multiple rows into fixed-width padded/truncated aligned columns."""
    return [
        format_aligned_row(row, widths, sep=sep, ellipsis=ellipsis, pad_last=pad_last)
        for row in rows
    ]


def format_notice_box(
    lines: Sequence[str],
    *,
    title: str | None = None,
    ansi_style: str = "1;33",
    use_color: bool | None = None,
) -> str:
    """Render a prominent Unicode double-bordered warning/notice box with aligned edges.

    Reusable across modules for high-visibility notices (e.g. global config warnings).
    Automatically strips ANSI escape codes when not writing to a TTY unless use_color is set.
    """
    cleaned_body = [unicodedata.normalize("NFC", " ".join(str(line).split())) for line in lines]
    cleaned_title = (
        unicodedata.normalize("NFC", " ".join(str(title).split()))
        if title is not None and str(title).strip()
        else None
    )
    all_lines = ([cleaned_title] if cleaned_title else []) + cleaned_body
    inner_width = max((_display_width(ln) for ln in all_lines), default=0)
    border = "═" * (inner_width + 4)

    boxed = [f"╔{border}╗"]
    if cleaned_title is not None:
        padded_title = format_aligned_row([cleaned_title], [inner_width], pad_last=True)
        boxed.append(f"║  {padded_title}  ║")
        if cleaned_body:
            boxed.append(f"╠{border}╣")
    for line in cleaned_body:
        padded = format_aligned_row([line], [inner_width], pad_last=True)
        boxed.append(f"║  {padded}  ║")
    boxed.append(f"╚{border}╝")

    text = "\n".join(boxed)
    should_color = sys.stdout.isatty() if use_color is None else use_color
    if should_color and ansi_style:
        return f"\033[{ansi_style}m{text}\033[0m"
    return text


def print_notice_box(
    lines: Sequence[str],
    *,
    title: str | None = None,
    ansi_style: str = "1;33",
    file=None,
) -> None:
    """Print a prominent Unicode bordered notice box surrounded by blank lines."""
    stream = sys.stdout if file is None else file
    is_tty = bool(getattr(stream, "isatty", lambda: False)())
    box_text = format_notice_box(lines, title=title, ansi_style=ansi_style, use_color=is_tty)
    print(f"\n{box_text}\n", file=stream)


def encode_fzf_preview(text: str) -> str:
    """Encode arbitrary UTF-8 preview text into shell-safe ASCII base64 for fzf field 3."""
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def build_inline_preview_cmd() -> str:
    """Build a cross-platform fzf --preview command decoding UTF-8 text from tab field 3."""
    py = sys.executable.replace("\\", "/")
    return (
        f'"{py}" -c "import base64, sys; '
        f"p=sys.argv[1].split(chr(9)); "
        f"print(base64.urlsafe_b64decode(p[2]).decode(chr(117)+chr(116)+chr(102)+chr(45)+chr(56)) "
        f'if len(p)>=3 and p[2] else (p[1] if len(p)>=2 else p[0]))" {{}}'
    )


def _append_tab_delimiter_flags(cmd: list[str], items: list[str]) -> None:
    """Configure fzf delimiter/display fields for 2-field (key\\tlabel) or 3-field (key\\tlabel\\tpreview) rows."""
    if not items or not all("\t" in item for item in items):
        return
    if all(item.count("\t") >= 2 for item in items):
        cmd.extend(["--delimiter", "\t", "--with-nth", "2", "--nth", "1,2"])
    else:
        cmd.extend(["--delimiter", "\t", "--with-nth", "2.."])


def _build_fzf_select_one_cmd(
    fzf_bin: Path,
    items: list[str],
    *,
    prompt: str,
    header: str | None,
    column_header: str | None = None,
    preview_cmd: str | None,
    preview_window: str = "right:52%:wrap",
    tall: bool = False,
) -> list[str]:
    """Construct the fzf CLI argument list for single-select pickers."""
    cmd = [
        str(fzf_bin),
        "--ansi",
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
    elif tall:
        cmd.extend(["--height=85%", "--min-height=22"])
    else:
        cmd.append("--height=~14")
    _append_tab_delimiter_flags(cmd, items)
    hint = cli_messages.FZF_HINT_WITH_PREVIEW if preview_cmd else cli_messages.FZF_HINT_BASIC
    styled_header = style_fzf_header_title(header) if header else None
    styled_hint = style_fzf_hint(hint)
    header_parts = [part for part in (styled_header, styled_hint, column_header) if part]
    cmd.extend(["--header", "\n".join(header_parts)])
    if preview_cmd:
        cmd.extend(["--preview", preview_cmd, f"--preview-window={preview_window}"])
    return cmd


def fzf_select_one(
    items: list[str],
    *,
    prompt: str = "> ",
    header: str | None = None,
    column_header: str | None = None,
    preview_cmd: str | None = None,
    preview_window: str = "right:52%:wrap",
    tall: bool = False,
    root_dir: Path | None = None,
) -> str:
    """Display a single-select fzf picker styled with SLS08 colors.

    Input:
        items: Choice lines displayed to the user.
        prompt: Input prompt string.
        header: Optional header line.
        column_header: Optional aligned column header line displayed right above items.
        preview_cmd: Optional shell preview expression.
        preview_window: fzf --preview-window layout (default 'right:52%:wrap').
        tall: Use tall 85% height even without preview when True.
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
        column_header=column_header,
        preview_cmd=preview_cmd,
        preview_window=preview_window,
        tall=tall,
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
    column_header: str | None = None,
    preselected_indices: list[int] | None = None,
    tall: bool = False,
    preview_cmd: str | None = None,
    preview_window: str = "right:52%:wrap",
    root_dir: Path | None = None,
) -> list[str]:
    """Display a multi-select fzf picker styled with SLS08 colors.

    Input:
        items: Choice lines displayed to the user.
        prompt: Input prompt string.
        header: Optional header line.
        column_header: Optional aligned column header line displayed right above items.
        preselected_indices: Optional 1-indexed positions to pre-select on load in exact order.
        tall: Use tall 85% height when True (default False keeps compact ~14 height).
        preview_cmd: Optional shell preview expression.
        preview_window: fzf --preview-window layout (default 'right:52%:wrap').
        root_dir: Optional GradeFlow root for vendor binary lookup.
    Output:
        List of selected lines in exact Tab selection order. Raises UserCancelledError on Esc/Ctrl-C.
    """
    fzf_bin = resolve_binary_path("fzf", root_dir=root_dir)
    cmd = [
        str(fzf_bin),
        "--ansi",
        "--multi",
        "--prompt",
        prompt,
        "--layout=reverse",
        "--border=rounded",
    ]
    if tall or preview_cmd:
        cmd.extend(["--height=85%", "--min-height=22"])
    else:
        cmd.append("--height=~14")
    _append_tab_delimiter_flags(cmd, items)
    if preselected_indices:
        actions = "+".join(f"pos({idx})+select" for idx in preselected_indices)
        cmd.extend(["--bind", f"load:{actions}+pos(1)"])
    if preview_cmd:
        cmd.extend(["--bind", "alt-up:preview-up,alt-down:preview-down"])
    if header or tall or preview_cmd or column_header:
        hint = cli_messages.FZF_HINT_MULTI_WITH_PREVIEW if preview_cmd else cli_messages.FZF_HINT_MULTI
        styled_header = style_fzf_header_title(header) if header else None
        styled_hint = style_fzf_hint(hint)
        header_parts = [part for part in (styled_header, styled_hint, column_header) if part]
        cmd.extend(["--header", "\n".join(header_parts)])
    if preview_cmd:
        cmd.extend(["--preview", preview_cmd, f"--preview-window={preview_window}"])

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
