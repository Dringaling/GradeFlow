"""TOML configuration loaders, validators, and writers for GradeFlow."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.metadata import version as pkg_version
from pathlib import Path
import re
import shutil
import tomllib
from typing import Any

import tomli_w

from gradeflow.errors import ConfigError
from gradeflow.messages import config as config_messages

VALID_SCORE_TYPES = frozenset({"numeric", "pass_fail"})
VALID_UNGRADED_POLICIES = frozenset({"treat_as_zero", "exclude_from_denom", "exclude_class_ungraded"})
VALID_VALUE_MODES = frozenset({"values", "formula"})


@dataclass(frozen=True)
class PathsConfig:
    """Relative directory and file paths configured in rules.toml."""

    input_dir: str
    output_dir: str
    db_path: str
    template_path: str
    courses_catalog: str
    classes_dir: str


@dataclass(frozen=True)
class ParsingConfig:
    """Parsing normalization and cross-check rules."""

    decimal_input_separators: list[str]
    special_codes: list[str]
    pass_values: list[str]
    fail_values: list[str]
    verify_component_formula: bool
    round_mode: str
    score_decimals: int


@dataclass(frozen=True)
class OutputExampleConfig:
    """Settings for extracting credit values from output_example workbooks."""

    enabled: bool
    subdir_name: str
    credit_label_regex: str
    auto_update_courses_aliases: bool


@dataclass(frozen=True)
class HistoryColumnConfig:
    """Display rules for the left-hand exam attempt history column."""

    mode: str
    separator: str
    decimal_separator: str
    show_when_single_attempt: bool
    special_display: str
    sort_by: list[str]


@dataclass(frozen=True)
class GpaConfig:
    """GPA rounding and special-status calculation rules."""

    pass_threshold: float
    round_gpa_decimals: int
    ungraded_policy: str
    special_k_policy: str


@dataclass(frozen=True)
class OutputConfig:
    """Workbook export formatting and sorting rules."""

    value_mode: str
    recalc_with_libreoffice: bool
    filename_pattern: str
    sheet_name_pattern: str
    include_audit_sheet: bool
    sort_students_by: list[str]


@dataclass(frozen=True)
class TuiConfig:
    """Interactive TUI display settings configured in rules.toml."""

    fzf_height: str = "50%"


@dataclass(frozen=True)
class RulesConfig:
    """Top-level configuration parsed from config/rules.toml."""

    paths: PathsConfig
    parsing: ParsingConfig
    output_example: OutputExampleConfig
    history_column: HistoryColumnConfig
    gpa: GpaConfig
    output: OutputConfig
    tui: TuiConfig = field(default_factory=TuiConfig)


@dataclass
class CourseEntry:
    """Shared course catalog definition stored in config/courses.toml."""

    course_code: str
    official_name: str
    display_name: str
    aliases: list[str] = field(default_factory=list)
    credits: float | None = None
    score_type: str = "numeric"
    is_gpa_counted: bool = True
    pass_threshold: float | None = None
    output_alias: str | None = None
    last_used: str | None = None


@dataclass
class ClassConfig:
    """Per-class curriculum and export overrides stored in config/classes/<class_key>.toml."""

    class_key: str
    display_title: str = ""
    cohort_label: str = ""
    filter_by_roster: bool = False
    output_filename: str = ""
    hk1_header: str = "TBC Kỳ 1"
    hk2_header: str = "TBC Kỳ 2"
    year_header: str = "Cả năm"
    hk1: list[str] = field(default_factory=list)
    hk2: list[str] = field(default_factory=list)
    input_courses: list[str] = field(default_factory=list)
    credit_overrides: dict[str, float] = field(default_factory=dict)


def _read_toml_file(file_path: Path) -> dict[str, Any]:
    """Read and decode a TOML file, raising ConfigError with Vietnamese context.

    Input:
        file_path: Path to the TOML file to load.
    Output:
        Decoded top-level dictionary. Raises ConfigError when missing or malformed.
    """
    if not file_path.exists():
        raise ConfigError(config_messages.CONFIG_FILE_NOT_FOUND.format(path=file_path))
    raw_bytes = file_path.read_bytes()
    try:
        return tomllib.loads(raw_bytes.decode("utf-8"))
    except tomllib.TOMLDecodeError as exc:
        line_number = getattr(exc, "lineno", "?")
        column_number = getattr(exc, "colno", "?")
        raise ConfigError(
            config_messages.TOML_SYNTAX_ERROR.format(
                path=file_path,
                line=line_number,
                col=column_number,
                detail=str(exc),
            )
        ) from exc


def _validate_single_brace_pattern(key_name: str, pattern_value: str, file_path: Path) -> None:
    """Reject accidental double curly braces like {{class_key}} in format patterns.

    Input:
        key_name: Dotted TOML key name for error reporting.
        pattern_value: Format string value from config.
        file_path: Source TOML path.
    Output:
        None. Raises ConfigError when double braces are detected.
    """
    if "{{" in pattern_value or "}}" in pattern_value:
        raise ConfigError(
            config_messages.DOUBLE_BRACE_PATTERN_ERROR.format(
                key=key_name,
                path=file_path,
                value=pattern_value,
            )
        )


def read_app_version(root_dir: Path | None = None) -> str:
    """Read [project].version from pyproject.toml, falling back to package metadata / __version__."""
    candidates: list[Path] = []
    if root_dir is not None:
        candidates.append(root_dir / "pyproject.toml")
    candidates.append(Path(__file__).resolve().parents[2] / "pyproject.toml")
    for pyproject_path in candidates:
        if not pyproject_path.is_file():
            continue
        try:
            data = tomllib.loads(pyproject_path.read_bytes().decode("utf-8"))
            value = str(data.get("project", {}).get("version", "")).strip()
            if value:
                return value
        except Exception:
            continue
    try:
        return pkg_version("gradeflow")
    except Exception:
        from gradeflow import __version__

        return __version__


def load_rules_config(rules_path: Path) -> RulesConfig:
    """Load and validate global business rules from config/rules.toml.

    Input:
        rules_path: Path to rules.toml.
    Output:
        Validated RulesConfig dataclass.
    """
    data = _read_toml_file(rules_path)
    paths_raw = data.get("paths", {})
    parsing_raw = data.get("parsing", {})
    example_raw = data.get("output_example", {})
    history_raw = data.get("history_column", {})
    gpa_raw = data.get("gpa", {})
    output_raw = data.get("output", {})
    tui_raw = data.get("tui", {})

    db_path_pattern = str(paths_raw.get("db_path", "data/{class_key}/grades.db"))
    filename_pattern = str(output_raw.get("filename_pattern", "{class_key}_{date}_{count:02d}.xlsx"))
    sheet_name_pattern = str(output_raw.get("sheet_name_pattern", "{class_key}"))

    _validate_single_brace_pattern("paths.db_path", db_path_pattern, rules_path)
    _validate_single_brace_pattern("output.filename_pattern", filename_pattern, rules_path)
    _validate_single_brace_pattern("output.sheet_name_pattern", sheet_name_pattern, rules_path)

    ungraded_policy = str(gpa_raw.get("ungraded_policy", "treat_as_zero"))
    if ungraded_policy not in VALID_UNGRADED_POLICIES:
        raise ConfigError(
            config_messages.INVALID_UNGRADED_POLICY.format(value=ungraded_policy, path=rules_path)
        )

    value_mode = str(output_raw.get("value_mode", "values"))
    if value_mode not in VALID_VALUE_MODES:
        raise ConfigError(
            config_messages.INVALID_VALUE_MODE.format(value=value_mode, path=rules_path)
        )

    return RulesConfig(
        paths=PathsConfig(
            input_dir=str(paths_raw.get("input_dir", "input")),
            output_dir=str(paths_raw.get("output_dir", "output")),
            db_path=db_path_pattern,
            template_path=str(paths_raw.get("template_path", "templates/output_template.xlsx")),
            courses_catalog=str(paths_raw.get("courses_catalog", "config/courses.toml")),
            classes_dir=str(paths_raw.get("classes_dir", "config/classes")),
        ),
        parsing=ParsingConfig(
            decimal_input_separators=list(parsing_raw.get("decimal_input_separators", [",", "."])),
            special_codes=list(parsing_raw.get("special_codes", ["K", "VT", "CT"])),
            pass_values=list(parsing_raw.get("pass_values", ["Đ", "DAT", "Đạt", "P"])),
            fail_values=list(parsing_raw.get("fail_values", ["KĐ", "KDAT", "Không đạt", "F"])),
            verify_component_formula=bool(parsing_raw.get("verify_component_formula", True)),
            round_mode=str(parsing_raw.get("round_mode", "ROUND_HALF_UP")),
            score_decimals=int(parsing_raw.get("score_decimals", 1)),
        ),
        output_example=OutputExampleConfig(
            enabled=bool(example_raw.get("enabled", True)),
            subdir_name=str(example_raw.get("subdir_name", "output_example")),
            credit_label_regex=str(example_raw.get("credit_label_regex", r"(?i)(đvht|đvhp|tín\s*chỉ)")),
            auto_update_courses_aliases=bool(example_raw.get("auto_update_courses_aliases", True)),
        ),
        history_column=HistoryColumnConfig(
            mode=str(history_raw.get("mode", "all_attempts")),
            separator=str(history_raw.get("separator", "; ")),
            decimal_separator=str(history_raw.get("decimal_separator", ".")),
            show_when_single_attempt=bool(history_raw.get("show_when_single_attempt", False)),
            special_display=str(history_raw.get("special_display", "keep_code")),
            sort_by=list(history_raw.get("sort_by", ["exam_date", "attempt_no"])),
        ),
        gpa=GpaConfig(
            pass_threshold=float(gpa_raw.get("pass_threshold", 4.0)),
            round_gpa_decimals=int(gpa_raw.get("round_gpa_decimals", 1)),
            ungraded_policy=ungraded_policy,
            special_k_policy=str(gpa_raw.get("special_k_policy", "zero_in_gpa")),
        ),
        output=OutputConfig(
            value_mode=value_mode,
            recalc_with_libreoffice=bool(output_raw.get("recalc_with_libreoffice", True)),
            filename_pattern=filename_pattern,
            sheet_name_pattern=sheet_name_pattern,
            include_audit_sheet=bool(output_raw.get("include_audit_sheet", True)),
            sort_students_by=list(output_raw.get("sort_students_by", ["group_no", "full_name", "student_id"])),
        ),
        tui=TuiConfig(
            fzf_height=str(tui_raw.get("fzf_height", "50%")).strip() or "50%",
        ),
    )


def load_courses_catalog(catalog_path: Path) -> dict[str, CourseEntry]:
    """Load the shared course catalog from config/courses.toml.

    Input:
        catalog_path: Path to courses.toml.
    Output:
        Dictionary mapping course_code to CourseEntry.
    """
    data = _read_toml_file(catalog_path)
    entries: dict[str, CourseEntry] = {}
    for course_code, raw_entry in data.items():
        if not isinstance(raw_entry, dict):
            continue
        score_type = str(raw_entry.get("score_type", "numeric"))
        if score_type not in VALID_SCORE_TYPES:
            raise ConfigError(
                config_messages.INVALID_SCORE_TYPE.format(
                    value=score_type,
                    course_code=course_code,
                    path=catalog_path,
                )
            )
        raw_credits = raw_entry.get("credits")
        credits_value = float(raw_credits) if raw_credits is not None else None
        raw_threshold = raw_entry.get("pass_threshold")
        pass_threshold: float | None = None
        if raw_threshold is not None:
            try:
                pass_threshold = float(raw_threshold)
            except (TypeError, ValueError) as exc:
                raise ConfigError(
                    config_messages.INVALID_PASS_THRESHOLD.format(
                        value=raw_threshold,
                        course_code=course_code,
                        path=catalog_path,
                    )
                ) from exc
            if pass_threshold < 0.0 or pass_threshold > 10.0:
                raise ConfigError(
                    config_messages.INVALID_PASS_THRESHOLD.format(
                        value=raw_threshold,
                        course_code=course_code,
                        path=catalog_path,
                    )
                )
        raw_output_alias = raw_entry.get("output_alias")
        output_alias = str(raw_output_alias).strip() if raw_output_alias is not None else ""
        raw_last_used = raw_entry.get("last_used")
        last_used = str(raw_last_used).strip() if raw_last_used is not None else ""
        entries[course_code] = CourseEntry(
            course_code=course_code,
            official_name=str(raw_entry.get("official_name", course_code)),
            display_name=str(raw_entry.get("display_name", raw_entry.get("official_name", course_code))),
            aliases=[str(alias) for alias in raw_entry.get("aliases", [])],
            credits=credits_value,
            score_type=score_type,
            is_gpa_counted=bool(raw_entry.get("is_gpa_counted", score_type == "numeric")),
            pass_threshold=pass_threshold,
            output_alias=output_alias or None,
            last_used=last_used or None,
        )
    return entries


def save_courses_catalog(catalog_path: Path, entries: dict[str, CourseEntry]) -> None:
    """Write the course catalog dictionary to TOML using tomli-w.

    Input:
        catalog_path: Destination TOML path.
        entries: Mapping of course_code to CourseEntry.
    Output:
        None. Creates parent directories if missing and writes UTF-8 TOML.
    """
    payload: dict[str, dict[str, Any]] = {}
    for course_code, entry in sorted(entries.items()):
        entry_dict: dict[str, Any] = {
            "official_name": entry.official_name,
            "display_name": entry.display_name,
            "aliases": list(entry.aliases),
            "score_type": entry.score_type,
            "is_gpa_counted": entry.is_gpa_counted,
        }
        # tomli-w cannot serialize None; omit credits, pass_threshold, and output_alias when unset.
        if entry.credits is not None:
            entry_dict["credits"] = int(entry.credits) if entry.credits.is_integer() else entry.credits
        if entry.pass_threshold is not None:
            entry_dict["pass_threshold"] = (
                int(entry.pass_threshold)
                if float(entry.pass_threshold).is_integer()
                else entry.pass_threshold
            )
        if entry.output_alias is not None and entry.output_alias.strip():
            entry_dict["output_alias"] = entry.output_alias.strip()
        if entry.last_used is not None and entry.last_used.strip():
            entry_dict["last_used"] = entry.last_used.strip()
        payload[course_code] = entry_dict
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_bytes(tomli_w.dumps(payload).encode("utf-8"))


def load_class_config(class_config_path: Path) -> ClassConfig:
    """Load per-class curriculum and override settings from classes/<class_key>.toml.

    Automatically strips legacy `no_gpa` keys on load (folding any courses not yet listed in
    hk1/hk2 into hk1 when hk2 is empty, or into hk2 otherwise) and rewrites the file cleanly
    so `no_gpa` is derived purely at runtime from config/courses.toml.

    Input:
        class_config_path: Path to the class TOML file.
    Output:
        Validated ClassConfig dataclass.
    """
    data = _read_toml_file(class_config_path)
    meta = data.get("meta", {})
    class_key = str(meta.get("class_key", "")).strip()
    if not class_key:
        raise ConfigError(config_messages.MISSING_CLASS_KEY.format(path=class_config_path))

    curriculum = data.get("curriculum", {})
    raw_overrides = data.get("credit_overrides", {})
    credit_overrides = {str(code): float(value) for code, value in raw_overrides.items()}

    hk1 = [str(code) for code in curriculum.get("hk1", [])]
    hk2 = [str(code) for code in curriculum.get("hk2", [])]
    input_courses = [str(code) for code in curriculum.get("input_courses", [])]
    has_legacy_no_gpa = "no_gpa" in curriculum
    if has_legacy_no_gpa:
        legacy_no_gpa = [str(code) for code in curriculum.get("no_gpa", [])]
        existing = set(hk1) | set(hk2)
        target_group = hk2 if hk2 else hk1
        for code in legacy_no_gpa:
            if code and code not in existing:
                target_group.append(code)
                existing.add(code)

    cfg = ClassConfig(
        class_key=class_key,
        display_title=str(meta.get("display_title", "")),
        cohort_label=str(meta.get("cohort_label", "")),
        filter_by_roster=bool(meta.get("filter_by_roster", False)),
        output_filename=str(meta.get("output_filename", "")),
        hk1_header=str(meta.get("hk1_header", "TBC Kỳ 1")),
        hk2_header=str(meta.get("hk2_header", "TBC Kỳ 2")),
        year_header=str(meta.get("year_header", "Cả năm")),
        hk1=hk1,
        hk2=hk2,
        input_courses=input_courses,
        credit_overrides=credit_overrides,
    )
    if has_legacy_no_gpa:
        try:
            save_class_config(class_config_path, cfg)
        except OSError:
            pass
    return cfg


def save_class_config(class_config_path: Path, class_config: ClassConfig) -> None:
    """Persist a ClassConfig dataclass to classes/<class_key>.toml (omitting legacy no_gpa).

    Input:
        class_config_path: Destination TOML path.
        class_config: ClassConfig instance to serialize.
    Output:
        None. Writes UTF-8 TOML, creating parent directories if missing.
    """
    overrides_payload = {
        code: (int(val) if val.is_integer() else val)
        for code, val in sorted(class_config.credit_overrides.items())
    }
    payload = {
        "meta": {
            "class_key": class_config.class_key,
            "display_title": class_config.display_title,
            "cohort_label": class_config.cohort_label,
            "filter_by_roster": class_config.filter_by_roster,
            "output_filename": class_config.output_filename,
            "hk1_header": class_config.hk1_header,
            "hk2_header": class_config.hk2_header,
            "year_header": class_config.year_header,
        },
        "curriculum": {
            "input_courses": list(class_config.input_courses),
            "hk1": list(class_config.hk1),
            "hk2": list(class_config.hk2),
        },
        "credit_overrides": overrides_payload,
    }
    class_config_path.parent.mkdir(parents=True, exist_ok=True)
    class_config_path.write_bytes(tomli_w.dumps(payload).encode("utf-8"))


def ensure_class_config(
    class_config_path: Path,
    class_key: str,
    *,
    course_types: list[tuple[str, str]] | None = None,
) -> tuple[ClassConfig, bool]:
    """Load an existing class config or auto-create a starter TOML if absent.

    Places all newly imported courses (both numeric and pass_fail) into hk1 by default;
    pass_fail courses are separated into hk1_no_gpa/hk2_no_gpa at runtime via courses.toml.
    Never overwrites an existing file.
    """
    if class_config_path.exists():
        return load_class_config(class_config_path), False

    hk1: list[str] = []
    seen: set[str] = set()
    for code, _score_type in course_types or []:
        if not code or code in seen:
            continue
        seen.add(code)
        hk1.append(code)

    created_cfg = ClassConfig(
        class_key=class_key,
        display_title=f"Bảng điểm lớp {class_key}",
        cohort_label="",
        filter_by_roster=False,
        output_filename="",
        hk1_header="TBC Kỳ 1",
        hk2_header="TBC Kỳ 2",
        year_header="Cả năm",
        hk1=hk1,
        hk2=[],
        input_courses=list(hk1),
        credit_overrides={},
    )
    save_class_config(class_config_path, created_cfg)
    return created_cfg, True


def update_class_curriculum(
    class_config_path: Path,
    class_key: str,
    *,
    hk1: list[str] | None = None,
    hk2: list[str] | None = None,
) -> ClassConfig:
    """Update hk1 and/or hk2 course lists in classes/<class_key>.toml preserving order."""
    cfg, _ = ensure_class_config(class_config_path, class_key)

    def _dedup(codes: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for c in codes:
            cleaned = c.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
        return out

    if hk1 is not None:
        cfg.hk1 = _dedup(hk1)
        hk1_set = set(cfg.hk1)
        cfg.hk2 = [c for c in cfg.hk2 if c not in hk1_set]
    if hk2 is not None:
        cfg.hk2 = _dedup(hk2)
        hk2_set = set(cfg.hk2)
        cfg.hk1 = [c for c in cfg.hk1 if c not in hk2_set]
    save_class_config(class_config_path, cfg)
    return cfg


def sync_class_input_courses(
    class_config_path: Path,
    class_key: str,
    input_courses: list[str],
) -> tuple[ClassConfig, list[str]]:
    """Replace input_courses in classes/<class_key>.toml and prune hk1/hk2 to match.

    Returns (updated_config, removed_from_curriculum_codes).
    """
    cfg, _ = ensure_class_config(class_config_path, class_key)
    deduped: list[str] = []
    seen: set[str] = set()
    for code in input_courses:
        cleaned = str(code).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            deduped.append(cleaned)

    allowed = set(deduped)
    removed: list[str] = []
    seen_removed: set[str] = set()
    for code in [*cfg.hk1, *cfg.hk2]:
        if code not in allowed and code not in seen_removed:
            seen_removed.add(code)
            removed.append(code)

    cfg.input_courses = deduped
    cfg.hk1 = [c for c in cfg.hk1 if c in allowed]
    cfg.hk2 = [c for c in cfg.hk2 if c in allowed]
    save_class_config(class_config_path, cfg)
    return cfg, removed


def ensure_local_configs(root_dir: Path) -> list[Path]:
    """Bootstrap local config/*.toml files from *.example.toml if absent (never overwrites).

    Input:
        root_dir: GradeFlow project root directory.
    Output:
        List of newly created local config Paths.
    """
    created: list[Path] = []
    config_dir = root_dir / "config"
    pairs = (
        (config_dir / "rules.example.toml", config_dir / "rules.toml"),
        (config_dir / "courses.example.toml", config_dir / "courses.toml"),
    )
    for example_path, local_path in pairs:
        if example_path.is_file() and not local_path.exists():
            local_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(example_path, local_path)
            created.append(local_path)
    return created


def update_ungraded_policy(rules_path: Path, new_policy: str) -> None:
    """Update gpa.ungraded_policy inside config/rules.toml in-place while preserving comments.

    Input:
        rules_path: Path to config/rules.toml.
        new_policy: One of VALID_UNGRADED_POLICIES.
    Output:
        None. Writes updated UTF-8 file or raises ConfigError.
    """
    if new_policy not in VALID_UNGRADED_POLICIES:
        raise ConfigError(
            config_messages.INVALID_UNGRADED_POLICY.format(value=new_policy, path=rules_path)
        )
    if not rules_path.exists():
        raise ConfigError(config_messages.CONFIG_FILE_NOT_FOUND.format(path=rules_path))

    raw_text = rules_path.read_text(encoding="utf-8")
    lines = raw_text.splitlines(keepends=True)
    in_gpa_section = False
    replaced = False
    pattern = re.compile(r'^(\s*ungraded_policy\s*=\s*)(["\'])([^"\']*)(\2)(.*)$')

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_gpa_section = stripped == "[gpa]"
            continue
        if in_gpa_section:
            match = pattern.match(line.rstrip("\r\n"))
            if match:
                newline = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
                lines[idx] = f'{match.group(1)}"{new_policy}"{match.group(5)}{newline}'
                replaced = True
                break

    if not replaced:
        suffix = "\n" if raw_text and not raw_text.endswith("\n") else ""
        if "[gpa]" in raw_text:
            lines.append(f'{suffix}ungraded_policy = "{new_policy}"\n')
        else:
            lines.append(f'{suffix}\n[gpa]\nungraded_policy = "{new_policy}"\n')

    rules_path.write_text("".join(lines), encoding="utf-8")


def update_course_settings(
    catalog_path: Path,
    course_code: str,
    *,
    score_type: str | None = None,
    pass_threshold: float | None = None,
    update_threshold: bool = False,
    credits: float | None = None,
    update_credits: bool = False,
    output_alias: str | None = None,
    update_output_alias: bool = False,
    fallback_name: str | None = None,
) -> CourseEntry:
    """Update shared per-course settings in config/courses.toml.

    Keeps score_type and is_gpa_counted strictly 1-1:
    - numeric   <=> is_gpa_counted = True
    - pass_fail <=> is_gpa_counted = False

    Passing update_threshold=True with pass_threshold=None resets to default (rules.toml).
    Passing update_output_alias=True with output_alias=None clears output_alias.
    """
    catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}
    entry = catalog.get(course_code)
    if entry is None:
        if fallback_name is None:
            raise ConfigError(
                config_messages.COURSE_NOT_FOUND_IN_CATALOG.format(
                    course_code=course_code,
                    path=catalog_path,
                )
            )
        entry = CourseEntry(
            course_code=course_code,
            official_name=fallback_name,
            display_name=fallback_name,
            aliases=[fallback_name],
        )
        catalog[course_code] = entry

    if score_type is not None:
        if score_type not in VALID_SCORE_TYPES:
            raise ConfigError(
                config_messages.INVALID_SCORE_TYPE.format(
                    value=score_type,
                    course_code=course_code,
                    path=catalog_path,
                )
            )
        entry.score_type = score_type
        entry.is_gpa_counted = score_type == "numeric"

    if update_threshold or pass_threshold is not None:
        if pass_threshold is not None and (pass_threshold < 0.0 or pass_threshold > 10.0):
            raise ConfigError(
                config_messages.INVALID_PASS_THRESHOLD.format(
                    value=pass_threshold,
                    course_code=course_code,
                    path=catalog_path,
                )
            )
        entry.pass_threshold = pass_threshold

    if update_credits or credits is not None:
        if credits is not None and credits <= 0.0:
            raise ConfigError(
                config_messages.INVALID_CREDITS.format(
                    value=credits,
                    course_code=course_code,
                    path=catalog_path,
                )
            )
        entry.credits = credits

    if update_output_alias or output_alias is not None:
        cleaned_alias = output_alias.strip() if output_alias is not None else ""
        entry.output_alias = cleaned_alias or None

    save_courses_catalog(catalog_path, catalog)
    return entry


def resolve_db_path(rules: RulesConfig, class_key: str, root_dir: Path | None = None) -> Path:
    """Resolve the per-class SQLite path relative to the GradeFlow project root.

    Input:
        rules: Loaded RulesConfig.
        class_key: Class directory key (e.g., "XNTHK3").
        root_dir: Base directory for relative paths (defaults to cwd).
    Output:
        Resolved Path pointing to data/{class_key}/grades.db.
    """
    base_dir = root_dir if root_dir is not None else Path.cwd()
    try:
        relative_path = rules.paths.db_path.format(class_key=class_key)
    except (KeyError, ValueError) as exc:
        raise ConfigError(
            config_messages.INVALID_FORMAT_PATTERN.format(
                key="paths.db_path",
                value=rules.paths.db_path,
                path="rules.toml",
                detail=str(exc),
            )
        ) from exc
    return base_dir / relative_path
