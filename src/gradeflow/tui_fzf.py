"""Shared wrapper for bundled fzf and gum binaries styled with the MIA16 palette."""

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
import tomllib
import unicodedata

from gradeflow.errors import CliDependencyError, UserCancelledError
from gradeflow.messages import cli as cli_messages

# MIA16 semantic palette mirrored from assets/palette.txt and scratch/gumtheme.sh.
MIA16_BG_BASE = "#1b1f27"
MIA16_BG_SURFACE = "#232934"
MIA16_HINT_BG = "#2f3848"
MIA16_BORDER_MUTED = "#4f4e4d"
MIA16_TEXT_MUTED = "#9b9a98"
MIA16_TEXT_PRIMARY = "#efeeec"
MIA16_HEADER_MAIN = "#66a5d2"
MIA16_BORDER_ACTIVE = "#56729d"
MIA16_HEADER_SUB = "#b2ccd6"
MIA16_ACCENT_BG = "#42378a"
MIA16_BRAND_GOLD = "#e5b869"
MIA16_KEY_WARN = "#e9c786"
MIA16_ACTION_ACTIVE = "#cb66b8"
MIA16_SUCCESS_TEXT = "#7fba5c"
MIA16_SUCCESS_BG = "#00835e"
MIA16_ERROR_TEXT = "#db7d59"
MIA16_ERROR_BORDER = "#9e514d"
MIA16_ERROR_BG = "#5d2b26"

FZF_COLOR_SCHEME = (
    f"fg:{MIA16_TEXT_PRIMARY},bg:{MIA16_BG_BASE},hl:{MIA16_KEY_WARN},"
    f"fg+:{MIA16_TEXT_PRIMARY},bg+:{MIA16_BG_SURFACE},hl+:{MIA16_KEY_WARN},"
    f"info:{MIA16_TEXT_MUTED},prompt:{MIA16_HEADER_MAIN},"
    f"pointer:{MIA16_ACTION_ACTIVE},marker:{MIA16_ACTION_ACTIVE},spinner:{MIA16_ACTION_ACTIVE},"
    f"header:{MIA16_HEADER_SUB},header-bg:{MIA16_BG_SURFACE},"
    f"border:{MIA16_BORDER_ACTIVE},separator:{MIA16_BORDER_MUTED},"
    f"label:{MIA16_HEADER_SUB},query:{MIA16_TEXT_PRIMARY},gutter:{MIA16_BG_BASE}"
)

_HINT_KEY_RE = re.compile(r"(Alt\+↑/↓|↑/↓|Enter|Tab|Esc)")
_NOTICE_TONE_COLORS = {
    "warn": MIA16_KEY_WARN,
    "error": MIA16_ERROR_TEXT,
    "success": MIA16_SUCCESS_TEXT,
    "info": MIA16_HEADER_MAIN,
}


def _hex_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _ansi_fg(hex_color: str, *, bold: bool = False) -> str:
    r, g, b = _hex_rgb(hex_color)
    prefix = "1;" if bold else ""
    return f"\033[{prefix}38;2;{r};{g};{b}m"


def _ansi_bg(hex_color: str) -> str:
    r, g, b = _hex_rgb(hex_color)
    return f"\033[48;2;{r};{g};{b}m"


def _ansi_badge(fg_hex: str, bg_hex: str, *, bold: bool = True) -> str:
    fr, fg, fb = _hex_rgb(fg_hex)
    br, bg, bb = _hex_rgb(bg_hex)
    prefix = "1;" if bold else ""
    return f"\033[{prefix}38;2;{fr};{fg};{fb};48;2;{br};{bg};{bb}m"


def style_fzf_header_main(header: str) -> str:
    """Style primary menu header as a prominent ACCENT_BG banner with bold TEXT_PRIMARY."""
    banner = _ansi_badge(MIA16_TEXT_PRIMARY, MIA16_ACCENT_BG, bold=True)
    return "\n".join(f"{banner}  {line}  \033[0m" for line in header.splitlines())


def style_fzf_header_sub(header: str) -> str:
    """Style sub-header lines on a BG_SURFACE bar with HEADER_SUB text."""
    bar = _ansi_badge(MIA16_HEADER_SUB, MIA16_BG_SURFACE, bold=False)
    return "\n".join(f"{bar} {line} \033[0m" for line in header.splitlines())


def style_fzf_header_title(header: str) -> str:
    """Alias for style_fzf_header_main kept for callers referencing the previous helper name."""
    return style_fzf_header_main(header)


def style_fzf_hint(hint: str, *, mode: str = "auto") -> str:
    """Render a prominent 3-layer MIA16 keycap guidance bar.

    - Layer 1: lifted HINT_BG (#2f3848) bar distinct from BG_BASE (#1b1f27) and BG_SURFACE (#232934)
    - Layer 2: strong keycap (1-3 keys: KEY_WARN bg + bold BG_BASE fg) or
      subtle keycap (4+ keys: ACCENT_BG bg + bold KEY_WARN fg)
    - Layer 3: bold TEXT_PRIMARY (#efeeec) label, HEADER_SUB colon, TEXT_MUTED dot separators
    """
    parts = [segment.strip() for segment in hint.replace("·", "•").split("•") if segment.strip()]
    if not parts:
        return hint

    resolved_mode = mode
    if resolved_mode == "auto":
        resolved_mode = "strong" if len(parts) <= 3 else "subtle"

    bg_hint = _ansi_bg(MIA16_HINT_BG)
    fg_label = _ansi_fg(MIA16_TEXT_PRIMARY, bold=True)
    fg_colon = _ansi_fg(MIA16_HEADER_SUB)
    fg_dot = _ansi_fg(MIA16_TEXT_MUTED)
    if resolved_mode == "subtle":
        key_style = _ansi_badge(MIA16_KEY_WARN, MIA16_ACCENT_BG, bold=True)
    else:
        key_style = _ansi_badge(MIA16_BG_BASE, MIA16_KEY_WARN, bold=True)

    rendered_segments: list[str] = []
    for part in parts:
        if ":" in part:
            key, label = part.split(":", 1)
            key = key.strip()
            label = label.strip()
            rendered_segments.append(
                f"{key_style} {key} \033[22m{bg_hint}{fg_colon}: {fg_label}{label}\033[22m"
            )
        else:
            rendered_segments.append(f"{key_style} {part} \033[22m{bg_hint}")

    separator = f"{bg_hint}{fg_dot} • "
    return f"{bg_hint} {separator.join(rendered_segments)}{bg_hint} \033[0m"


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
    """Return a copy of the environment enriched with MIA16 gum/fzf color variables.

    Input:
        base_env: Optional base environment mapping (defaults to os.environ).
    Output:
        New environment dict ready for subprocess.run.
    """
    env = dict(os.environ if base_env is None else base_env)
    env.setdefault("GUM_INPUT_CURSOR_FOREGROUND", MIA16_ACTION_ACTIVE)
    env.setdefault("GUM_INPUT_PROMPT_FOREGROUND", MIA16_HEADER_MAIN)
    env.setdefault("GUM_INPUT_PLACEHOLDER_FOREGROUND", MIA16_BORDER_MUTED)
    env.setdefault("GUM_CHOOSE_CURSOR_FOREGROUND", MIA16_ACTION_ACTIVE)
    env.setdefault("GUM_CHOOSE_SELECTED_FOREGROUND", MIA16_KEY_WARN)
    env.setdefault("GUM_CHOOSE_HEADER_FOREGROUND", MIA16_HEADER_SUB)
    env.setdefault("GUM_CONFIRM_PROMPT_FOREGROUND", MIA16_HEADER_MAIN)
    env.setdefault("GUM_CONFIRM_SELECTED_BACKGROUND", MIA16_ACCENT_BG)
    env.setdefault("GUM_CONFIRM_SELECTED_FOREGROUND", MIA16_TEXT_PRIMARY)
    env.setdefault("GUM_SPIN_SPINNER_FOREGROUND", MIA16_ACTION_ACTIVE)
    env.setdefault("GUM_SPIN_TITLE_FOREGROUND", MIA16_HEADER_SUB)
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
    tone: str | None = None,
    use_color: bool | None = None,
) -> str:
    """Render a prominent Unicode double-bordered warning/notice box with aligned edges.

    Reusable across modules for high-visibility notices (e.g. global config warnings).
    Pass `tone` ('warn'|'error'|'success'|'info') for MIA16 truecolor styling; omit to
    keep the legacy `ansi_style` default ('1;33').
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
    if not should_color:
        return text
    if tone is not None and tone in _NOTICE_TONE_COLORS:
        return f"{_ansi_fg(_NOTICE_TONE_COLORS[tone], bold=True)}{text}\033[0m"
    if ansi_style:
        return f"\033[{ansi_style}m{text}\033[0m"
    return text


def print_notice_box(
    lines: Sequence[str],
    *,
    title: str | None = None,
    ansi_style: str = "1;33",
    tone: str | None = None,
    file=None,
) -> None:
    """Print a prominent Unicode bordered notice box surrounded by blank lines."""
    stream = sys.stdout if file is None else file
    is_tty = bool(getattr(stream, "isatty", lambda: False)())
    box_text = format_notice_box(
        lines,
        title=title,
        ansi_style=ansi_style,
        tone=tone,
        use_color=is_tty,
    )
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


def _compose_fzf_header(
    header: str | None,
    hint: str,
    *,
    header_level: str | None = None,
    column_header: str | None = None,
) -> str:
    """Compose styled main/sub header, blank spacer, 3-layer keycap hint bar, and optional column header."""
    styled_hint = style_fzf_hint(hint)
    parts: list[str] = []
    if header:
        level = header_level
        if level is None:
            level = "main" if header == cli_messages.MENU_TITLE else "sub"
        styled_header = (
            style_fzf_header_main(header) if level == "main" else style_fzf_header_sub(header)
        )
        parts.append(styled_header)
        parts.append("")
    parts.append(styled_hint)
    # Use a single space rather than "" so fzf does not strip a trailing newline
    # and always renders a real blank row separating the hint bar from the menu.
    parts.append(" " if not column_header else "")
    if column_header:
        parts.append(column_header)
    return "\n".join(parts)


DEFAULT_FZF_HEIGHT = "50%"


def resolve_fzf_height(root_dir: Path | None = None) -> str:
    """Read [tui].fzf_height from config/rules.toml, falling back to DEFAULT_FZF_HEIGHT."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules_path = base_dir / "config" / "rules.toml"
    if not rules_path.is_file():
        return DEFAULT_FZF_HEIGHT
    try:
        data = tomllib.loads(rules_path.read_bytes().decode("utf-8"))
        value = str(data.get("tui", {}).get("fzf_height", "")).strip()
        return value or DEFAULT_FZF_HEIGHT
    except Exception:
        return DEFAULT_FZF_HEIGHT


def _build_fzf_select_one_cmd(
    fzf_bin: Path,
    items: list[str],
    *,
    prompt: str,
    prompt_color: str | None = None,
    header: str | None,
    header_level: str | None = None,
    column_header: str | None = None,
    preview_cmd: str | None,
    preview_window: str = "right:52%:wrap",
    tall: bool = False,
    root_dir: Path | None = None,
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
    effective_prompt_color = prompt_color or (MIA16_BRAND_GOLD if prompt.startswith("GradeFlow") else None)
    if effective_prompt_color:
        cmd.extend(["--color", f"prompt:{effective_prompt_color}"])
    fzf_height = resolve_fzf_height(root_dir)
    if preview_cmd:
        cmd.extend(
            [
                f"--height={fzf_height}",
                "--min-height=22",
                "--bind=alt-up:preview-up,alt-down:preview-down",
            ]
        )
    elif tall:
        cmd.extend([f"--height={fzf_height}", "--min-height=22"])
    else:
        cmd.append("--height=~14")
    _append_tab_delimiter_flags(cmd, items)
    hint = cli_messages.FZF_HINT_WITH_PREVIEW if preview_cmd else cli_messages.FZF_HINT_BASIC
    header_text = _compose_fzf_header(
        header,
        hint,
        header_level=header_level,
        column_header=column_header,
    )
    cmd.extend(["--header", header_text])
    if preview_cmd:
        cmd.extend(["--preview", preview_cmd, f"--preview-window={preview_window}"])
    return cmd


def fzf_select_one(
    items: list[str],
    *,
    prompt: str = "> ",
    prompt_color: str | None = None,
    header: str | None = None,
    header_level: str | None = None,
    column_header: str | None = None,
    preview_cmd: str | None = None,
    preview_window: str = "right:52%:wrap",
    tall: bool = False,
    root_dir: Path | None = None,
) -> str:
    """Display a single-select fzf picker styled with MIA16 colors.

    Input:
        items: Choice lines displayed to the user.
        prompt: Input prompt string.
        prompt_color: Optional hex color overriding the default prompt color for this picker.
        header: Optional header line.
        header_level: 'main' for primary ACCENT_BG banner or 'sub' for BG_SURFACE sub-header.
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
        prompt_color=prompt_color,
        header=header,
        header_level=header_level,
        column_header=column_header,
        preview_cmd=preview_cmd,
        preview_window=preview_window,
        tall=tall,
        root_dir=root_dir,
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
        root_dir=root_dir,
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
    header_level: str | None = None,
    column_header: str | None = None,
    preselected_indices: list[int] | None = None,
    tall: bool = False,
    preview_cmd: str | None = None,
    preview_window: str = "right:52%:wrap",
    root_dir: Path | None = None,
) -> list[str]:
    """Display a multi-select fzf picker styled with MIA16 colors.

    Input:
        items: Choice lines displayed to the user.
        prompt: Input prompt string.
        header: Optional header line.
        header_level: 'main' for primary ACCENT_BG banner or 'sub' for BG_SURFACE sub-header.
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
        cmd.extend([f"--height={resolve_fzf_height(root_dir)}", "--min-height=22"])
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
        header_text = _compose_fzf_header(
            header,
            hint,
            header_level=header_level,
            column_header=column_header,
        )
        cmd.extend(["--header", header_text])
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
