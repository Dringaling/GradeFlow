"""GradeFlow CLI entrypoint using a Vietnamese-localized argparse subclass."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import sys
from typing import Sequence

from gradeflow.calculator import calculate_class_report
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    ensure_class_config,
    ensure_local_configs,
    load_class_config,
    load_courses_catalog,
    load_rules_config,
    read_app_version,
    resolve_db_path,
    save_courses_catalog,
    sync_class_input_courses,
    update_class_curriculum,
    update_course_settings,
    update_ungraded_policy,
)
from gradeflow.db import (
    connect_database,
    initialize_schema,
    list_courses,
    list_unresolved_anomalies,
    upsert_manual_override,
)
from gradeflow.errors import ExportError, GradeFlowError, ImportError_, ParserError, UserCancelledError
from gradeflow.exporter import export_class_report
from gradeflow.importer import (
    ConflictItem,
    CourseCodeConflict,
    apply_import_plan,
    detect_conflicts,
    resolve_conflicts,
    sync_courses_catalog_from_sheets,
)
from gradeflow.messages import cli as cli_messages
from gradeflow.messages import exporter as exporter_messages
from gradeflow.messages import importer as importer_messages
from gradeflow.parsers import is_temp_office_file, normalize_match_key
from gradeflow.parsers.output_example import (
    CreditConflict,
    extract_example_credits,
    plan_example_credit_updates,
    validate_example_against_template,
)
from gradeflow.parsers.roster import parse_roster
from gradeflow.parsers.score_sheet import parse_score_sheet
from gradeflow.tui_fzf import (
    build_inline_preview_cmd,
    encode_fzf_preview,
    format_aligned_columns,
    format_aligned_row,
    fzf_select_one,
    fzf_select_one_live,
    fzf_select_multi,
    gum_choose,
    gum_confirm,
    gum_input,
    open_directory_in_file_manager,
    print_notice_box,
)


class VietnameseArgumentParser(argparse.ArgumentParser):
    """ArgumentParser subclass emitting usage and errors in Vietnamese."""

    def format_usage(self) -> str:
        """Replace English 'usage:' prefix with Vietnamese."""
        return super().format_usage().replace("usage: ", cli_messages.CLI_USAGE_PREFIX, 1)

    def error(self, message: str) -> None:
        """Translate common argparse error messages into Vietnamese and exit 2."""
        localized = message
        if "the following arguments are required:" in message:
            missing = message.split(":", 1)[1].strip()
            localized = cli_messages.ARG_REQUIRED_ERROR.format(missing=missing)
        elif "invalid choice:" in message:
            localized = f"Lựa chọn không hợp lệ ({message})."
        elif "unrecognized arguments:" in message:
            extra = message.split(":", 1)[1].strip()
            localized = cli_messages.ARG_UNRECOGNIZED.format(args=extra)
        self.print_usage(sys.stderr)
        self.exit(2, f"{cli_messages.CLI_ERROR_PREFIX}{localized}\n")


def build_parser() -> VietnameseArgumentParser:
    """Build the top-level GradeFlow CLI parser with 5 subcommands."""
    parser = VietnameseArgumentParser(
        prog="gradeflow",
        description=cli_messages.CLI_DESCRIPTION,
        add_help=True,
    )
    subparsers = parser.add_subparsers(dest="command", title="Lệnh")

    all_parser = subparsers.add_parser(
        "all", help="Chạy trọn bộ A-Z: import -> extract-example -> check -> export"
    )
    all_parser.add_argument("class_key", help="Tên thư mục lớp trong input/")
    all_parser.add_argument(
        "--mode",
        choices=["values", "formula"],
        default=None,
        help="Chế độ xuất: 'values' (số thuần) hoặc 'formula' (công thức Excel)",
    )
    all_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Tự động chấp nhận khớp tương đối duy nhất (1-1) và cập nhật ĐVHT khi chạy không tương tác",
    )
    all_parser.add_argument(
        "--no-open",
        action="store_true",
        help="Không hỏi mở thư mục chứa báo cáo sau khi xuất xong",
    )

    import_parser = subparsers.add_parser("import", help="Nạp bảng điểm học phần vào SQLite")
    import_parser.add_argument("class_key", help="Tên thư mục lớp trong input/")

    extract_parser = subparsers.add_parser(
        "extract-example", help="Trích Số ĐVHT từ thư mục output_example/"
    )
    extract_parser.add_argument("class_key", help="Tên thư mục lớp trong input/")
    extract_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Tự động chấp nhận khớp tương đối duy nhất (1-1) và cập nhật ĐVHT khi chạy không tương tác",
    )

    check_parser = subparsers.add_parser("check", help="Rà soát cảnh báo chưa xử lý")
    check_parser.add_argument("class_key", help="Tên thư mục lớp trong input/")

    export_parser = subparsers.add_parser("export", help="Xuất bảng điểm tổng hợp (.xlsx)")
    export_parser.add_argument("class_key", help="Tên thư mục lớp trong input/")
    export_parser.add_argument(
        "--mode",
        choices=["values", "formula"],
        default=None,
        help="Chế độ xuất: 'values' (số thuần) hoặc 'formula' (công thức Excel)",
    )
    export_parser.add_argument(
        "--no-open",
        action="store_true",
        help="Không hỏi mở thư mục chứa báo cáo sau khi xuất xong",
    )

    courses_parser = subparsers.add_parser(
        "courses", help="Cấu hình loại điểm (numeric/pass_fail) và ngưỡng Đạt theo từng môn"
    )
    courses_parser.add_argument("class_key", help="Tên thư mục lớp trong input/ hoặc config/classes/")
    courses_parser.add_argument("--course", default=None, help="Mã môn học cần chỉnh (chế độ không tương tác)")
    courses_parser.add_argument(
        "--score-type",
        choices=["numeric", "pass_fail"],
        default=None,
        help="Loại điểm: 'numeric' (tính TBC) hoặc 'pass_fail' (Đ/KĐ, không tính TBC)",
    )
    courses_parser.add_argument(
        "--pass-threshold",
        default=None,
        help="Ngưỡng điểm Đạt 0..10 (nhận ',' hoặc '.'), hoặc 'default' để về mặc định rules.toml",
    )
    courses_parser.add_argument(
        "--credits",
        default=None,
        help="Số ĐVHT (tín chỉ) phải là số nguyên dương (vd: 1, 2, 3)",
    )
    courses_parser.add_argument(
        "--output-alias",
        default=None,
        help="Tên môn hiển thị trên báo cáo đầu ra (hoặc 'default' để dùng lại tên gốc)",
    )

    curriculum_parser = subparsers.add_parser(
        "curriculum", help="Cấu hình danh sách môn học theo học kỳ (HK1 / HK2) cho từng lớp"
    )
    curriculum_parser.add_argument("class_key", help="Tên thư mục lớp trong input/ hoặc config/classes/")
    curriculum_parser.add_argument(
        "--hk1",
        default=None,
        help="Danh sách mã môn HK1 cách nhau bởi dấu phẩy theo thứ tự xuất (truyền '' để xóa trắng)",
    )
    curriculum_parser.add_argument(
        "--hk2",
        default=None,
        help="Danh sách mã môn HK2 cách nhau bởi dấu phẩy theo thứ tự xuất (truyền '' để xóa trắng)",
    )
    return parser


EXAMPLE_CLASS_DIR_NAME = "class_example"
_VALID_NEW_CLASS_RE = re.compile(r"^[A-Z0-9]+$")


def validate_new_class_name(raw_name: str) -> tuple[bool, str]:
    """Validate and auto-uppercase a new class folder name (ASCII letters and digits only)."""
    cleaned = raw_name.strip().upper()
    if not cleaned or cleaned == EXAMPLE_CLASS_DIR_NAME.upper().replace("_", ""):
        return False, cleaned
    if not _VALID_NEW_CLASS_RE.fullmatch(cleaned):
        return False, cleaned
    return True, cleaned


def _copy_class_guides(root_dir: Path, input_dir_name: str, class_dir: Path) -> None:
    """Copy starter HUONG_DAN.txt guides from input/class_example/ into class_dir when absent."""
    example_root = root_dir / input_dir_name / EXAMPLE_CLASS_DIR_NAME
    (class_dir / "output_example").mkdir(parents=True, exist_ok=True)
    for rel in (Path("HUONG_DAN.txt"), Path("output_example") / "HUONG_DAN.txt"):
        src = example_root / rel
        dst = class_dir / rel
        if src.is_file() and not dst.exists():
            shutil.copy2(src, dst)


def _handle_add_new_class(root_dir: Path, input_dir_name: str) -> str | None:
    """Prompt for a new class name (alphanumeric, auto-upcased), create its folder, and offer to open it."""
    while True:
        try:
            raw_name = gum_input(
                cli_messages.ADD_CLASS_INPUT_PROMPT,
                placeholder="VD: PHCNK3",
                root_dir=root_dir,
            )
        except UserCancelledError:
            return None

        ok, class_key = validate_new_class_name(raw_name)
        if not ok:
            print(cli_messages.ADD_CLASS_INVALID_NAME.format(value=raw_name), file=sys.stderr)
            continue
        break

    class_dir = root_dir / input_dir_name / class_key
    existed = class_dir.is_dir()
    class_dir.mkdir(parents=True, exist_ok=True)
    _copy_class_guides(root_dir, input_dir_name, class_dir)

    if existed:
        print(cli_messages.ADD_CLASS_ALREADY_EXISTS.format(class_key=class_key, path=class_dir))
    else:
        print(cli_messages.ADD_CLASS_CREATED.format(class_key=class_key, path=class_dir))

    try:
        should_open = gum_confirm(
            cli_messages.ADD_CLASS_OPEN_CONFIRM.format(path=class_dir),
            default=True,
            root_dir=root_dir,
        )
    except UserCancelledError:
        should_open = False

    if should_open:
        if not open_directory_in_file_manager(class_dir):
            print(cli_messages.OPEN_FOLDER_FALLBACK.format(path=class_dir))
    return class_key


def _list_class_score_sheets(class_dir: Path) -> list[Path]:
    """Return sorted score sheet .xlsx files directly inside class_dir (excluding temp locks and roster.xlsx)."""
    if not class_dir.is_dir():
        return []
    return sorted(
        p
        for p in class_dir.glob("*.xlsx")
        if p.is_file() and not is_temp_office_file(p) and p.name.lower() != "roster.xlsx"
    )


def _list_available_classes(root_dir: Path, input_dir_name: str) -> list[str]:
    """List valid class subdirectory names under input/.

    Excludes hidden directories (starting with '.'), the starter `class_example` directory,
    and any folder that does not contain at least one valid .xlsx score sheet.
    """
    input_dir = root_dir / input_dir_name
    if not input_dir.is_dir():
        return []
    return sorted(
        p.name
        for p in input_dir.iterdir()
        if (
            p.is_dir()
            and not p.name.startswith(".")
            and p.name != EXAMPLE_CLASS_DIR_NAME
            and bool(_list_class_score_sheets(p))
        )
    )


def _interactive_conflict_resolver(conflicts: list[ConflictItem]) -> dict[str, str]:
    """Resolve import conflicts interactively using gum without holding a DB transaction."""
    print(f"Phát hiện {len(conflicts)} xung đột dữ liệu cấp sinh viên:")
    for item in conflicts[:10]:
        print(f"  - {item.message_vi}")
    if len(conflicts) > 10:
        print(f"  ... và {len(conflicts) - 10} xung đột khác.")

    choice = gum_choose(
        [
            "Chấp nhận bản mới cho tất cả (đặt bản cũ is_active = 0)",
            "Giữ bản cũ cho tất cả",
            "Giữ cả hai bản (xếp như lần thi tiếp theo)",
            "Tạm bỏ qua để kiểm tra sau",
        ],
        header="Chọn cách xử lý theo lô:",
    )
    action_map = {
        "Chấp nhận bản mới": "accept_new",
        "Giữ bản cũ": "keep_old",
        "Giữ cả hai bản": "keep_as_next_attempt",
        "Tạm bỏ qua": "skip",
    }
    action = "skip"
    for prefix, mapped in action_map.items():
        if choice.startswith(prefix):
            action = mapped
            break
    return {item.conflict_id: action for item in conflicts}


def _load_optional_roster(class_input_dir: Path) -> list:
    """Locate and parse roster.{xlsx,xls,csv} inside class_input_dir if present."""
    for candidate_name in ("roster.xlsx", "roster.xls", "roster.csv"):
        candidate = class_input_dir / candidate_name
        if candidate.is_file() and not is_temp_office_file(candidate):
            return parse_roster(candidate)
    return []


def _peek_example_credits_for_sheets(
    base_dir: Path,
    rules,
    class_key: str,
    parsed_sheets: list,
) -> dict[str, tuple[float | None, str | None]]:
    """Best-effort peek of output_example credits for incoming sheets (used for 4a/4b prompts)."""
    if not rules.output_example.enabled:
        return {}
    example_dir = base_dir / rules.paths.input_dir / class_key / rules.output_example.subdir_name
    if not example_dir.is_dir():
        return {}
    files = sorted(p for p in example_dir.glob("*.xlsx") if not is_temp_office_file(p))
    if not files:
        return {}
    template_path = base_dir / rules.paths.template_path
    try:
        if template_path.is_file():
            extracted = validate_example_against_template(
                files[0],
                template_path,
                credit_label_regex=rules.output_example.credit_label_regex,
            )
        else:
            extracted = extract_example_credits(
                files[0],
                credit_label_regex=rules.output_example.credit_label_regex,
            )
    except Exception:
        return {}

    temp_catalog: dict[str, CourseEntry] = {}
    for sheet in parsed_sheets:
        code = sheet.course_code.strip()
        name = sheet.official_name.strip()
        if code and name and code not in temp_catalog:
            temp_catalog[code] = CourseEntry(
                course_code=code,
                official_name=name,
                display_name=name,
                aliases=[name],
                credits=None,
                score_type=sheet.score_type,
                is_gpa_counted=(sheet.score_type == "numeric"),
            )
    if not temp_catalog:
        return {}
    plan = plan_example_credit_updates(
        extracted,
        temp_catalog,
        class_course_codes=set(temp_catalog),
    )
    hints: dict[str, tuple[float | None, str | None]] = {}
    for fill in plan.auto_fills:
        if fill.example_credits is not None:
            hints[fill.course_code] = (fill.example_credits, fill.example_name)
    for rel in plan.relative_matches:
        if len(rel.candidate_codes) == 1 and rel.example_entry.credits is not None:
            hints.setdefault(
                rel.candidate_codes[0],
                (rel.example_entry.credits, rel.example_entry.raw_name),
            )
    return hints


def _interactive_catalog_conflict_resolver(
    conflict: CourseCodeConflict,
    *,
    root_dir: Path,
) -> bool:
    """Confirm replacing an existing course_code whose official_name differs (4a/4b + unreadable guard)."""
    if conflict.suggested_credits is not None:
        credits_label = importer_messages.CATALOG_CREDITS_SUGGESTED_LABEL.format(
            credits=_format_credits_label(conflict.suggested_credits),
            example_name=conflict.suggested_example_name or "",
        )
    else:
        credits_label = importer_messages.CATALOG_CREDITS_UNSET_LABEL

    if conflict.affected_classes:
        classes_text = ", ".join(conflict.affected_classes)
        prompt = importer_messages.CATALOG_CODE_CONFLICT_4B_PROMPT.format(
            code=conflict.course_code,
            classes=classes_text,
            old_name=conflict.existing_official_name,
            new_name=conflict.incoming_official_name,
            credits_label=credits_label,
        )
        title = importer_messages.CATALOG_CODE_CONFLICT_4B_TITLE
        tone = "error"
    else:
        prompt = importer_messages.CATALOG_CODE_CONFLICT_4A_PROMPT.format(
            code=conflict.course_code,
            old_name=conflict.existing_official_name,
            new_name=conflict.incoming_official_name,
            credits_label=credits_label,
        )
        title = importer_messages.CATALOG_CODE_CONFLICT_4A_TITLE
        tone = "warn"

    if conflict.unreadable_files:
        unreadable_text = ", ".join(f"{cls}/{fname}" for cls, fname in conflict.unreadable_files)
        prompt += importer_messages.CATALOG_CODE_CONFLICT_UNREADABLE_SUFFIX.format(
            files=unreadable_text
        )

    if conflict.affected_classes or conflict.unreadable_files:
        print_notice_box(prompt.splitlines(), title=title, tone=tone)

    if not sys.stdin.isatty():
        if not conflict.default_confirm:
            print(
                importer_messages.CATALOG_CODE_CONFLICT_ABORTED_NON_TTY.format(
                    code=conflict.course_code,
                    old_name=conflict.existing_official_name,
                    new_name=conflict.incoming_official_name,
                ),
                file=sys.stderr,
            )
        return conflict.default_confirm
    return gum_confirm(prompt, default=conflict.default_confirm, root_dir=root_dir)


def handle_import(*, class_key: str, root_dir: Path | None = None) -> int:
    """Scan, detect conflicts, resolve outside transaction, and import score sheets."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    class_input_dir = base_dir / rules.paths.input_dir / class_key
    if not class_input_dir.is_dir():
        print(cli_messages.INPUT_DIR_NOT_FOUND.format(path=class_input_dir), file=sys.stderr)
        return 1

    sheet_paths = _list_class_score_sheets(class_input_dir)
    if not sheet_paths:
        print(cli_messages.NO_SCORE_SHEETS_FOUND.format(path=class_input_dir), file=sys.stderr)
        return 1

    catalog_path = base_dir / rules.paths.courses_catalog
    roster_students = _load_optional_roster(class_input_dir)
    parsed_sheets = [
        parse_score_sheet(
            p,
            verify_component_formula=rules.parsing.verify_component_formula,
            score_decimals=rules.parsing.score_decimals,
        )
        for p in sheet_paths
    ]
    existing_catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}
    existing_codes_before = set(existing_catalog)
    suggested_credits = _peek_example_credits_for_sheets(base_dir, rules, class_key, parsed_sheets)
    try:
        catalog, catalog_changes = sync_courses_catalog_from_sheets(
            catalog_path,
            parsed_sheets,
            input_dir=base_dir / rules.paths.input_dir,
            active_class_key=class_key,
            conflict_resolver=lambda c: _interactive_catalog_conflict_resolver(c, root_dir=base_dir),
            suggested_credits_by_code=suggested_credits,
            verify_component_formula=rules.parsing.verify_component_formula,
            score_decimals=rules.parsing.score_decimals,
        )
    except ImportError_ as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except UserCancelledError:
        print(UserCancelledError())
        return 0
    for note in catalog_changes:
        print(f"  [Cập nhật catalog] {note}")

    db_path = resolve_db_path(rules, class_key, root_dir=base_dir)
    conn = connect_database(db_path)
    try:
        initialize_schema(conn)
        plan = detect_conflicts(
            conn,
            class_key,
            parsed_sheets,
            roster_students=roster_students,
            catalog=catalog,
        )
        resolved = resolve_conflicts(plan, _interactive_conflict_resolver)
        if resolved is None:
            print(UserCancelledError())
            return 0
        summary = apply_import_plan(conn, resolved)
        class_cfg_path = base_dir / rules.paths.classes_dir / f"{class_key}.toml"
        input_course_codes = [sheet.course_code for sheet in parsed_sheets]
        if not class_cfg_path.exists():
            course_pairs: list[tuple[str, str]] = []
            for sheet in parsed_sheets:
                entry = catalog.get(sheet.course_code)
                effective_type = entry.score_type if entry else sheet.score_type
                course_pairs.append((sheet.course_code, effective_type))
            _cfg, created = ensure_class_config(
                class_cfg_path, class_key, course_types=course_pairs
            )
            if created:
                print(
                    f"  [Cấu hình lớp] Đã tự tạo '{class_cfg_path.name}' "
                    f"(bạn có thể chỉnh nhóm hk1/hk2 trong {rules.paths.classes_dir}/{class_key}.toml)."
                )
        else:
            _cfg, removed_codes = sync_class_input_courses(
                class_cfg_path, class_key, input_course_codes
            )
            if removed_codes:
                _print_pruned_courses_notice(class_key, removed_codes)
        print(
            importer_messages.IMPORT_SUMMARY.format(
                class_key=class_key,
                files_imported=summary.files_imported,
                files_skipped=summary.files_skipped,
                records_inserted=summary.records_inserted,
                records_deactivated=summary.records_deactivated,
                anomalies_logged=summary.anomalies_logged,
            )
        )
    finally:
        conn.close()

    # For newly added or replaced courses lacking credits, offer output_example matching right away.
    needs_example_credits = any(
        (code not in existing_codes_before or catalog[code].credits is None)
        and catalog[code].score_type != "pass_fail"
        and code in suggested_credits
        for code in {s.course_code.strip() for s in parsed_sheets if s.course_code.strip()}
        if code in catalog
    )
    if needs_example_credits:
        handle_extract_example(class_key=class_key, root_dir=base_dir, auto_yes=False)
    return 0


_POSITIVE_INT_RE = re.compile(r"^[0-9]+$")


def _parse_credits_arg(raw_value: str) -> tuple[bool, float | None]:
    """Parse strictly positive integer credit value (1, 2, 3, ...)."""
    cleaned = raw_value.strip()
    if not cleaned or not _POSITIVE_INT_RE.fullmatch(cleaned):
        return False, None
    parsed = int(cleaned)
    if parsed <= 0:
        return False, None
    return True, float(parsed)


def _print_course_global_notice(setting_label: str, code: str, name: str) -> None:
    """Print the shared global-scope warning box for a courses.toml setting change."""
    lines = [
        line.format(setting_label=setting_label, code=code, name=name)
        for line in cli_messages.COURSES_GLOBAL_NOTICE_LINES
    ]
    print_notice_box(lines, title=cli_messages.COURSES_GLOBAL_NOTICE_TITLE, tone="warn")


def _prompt_credits_loop(base_dir: Path, *, placeholder: str = "2") -> float | None:
    """Prompt via gum_input in a retry loop until a valid positive integer is entered or Esc cancels."""
    while True:
        try:
            raw_cr = gum_input(
                cli_messages.COURSES_CREDITS_PROMPT,
                placeholder=placeholder,
                root_dir=base_dir,
            )
        except UserCancelledError:
            return None
        ok_cr, parsed_cr = _parse_credits_arg(raw_cr)
        if ok_cr and parsed_cr is not None:
            return parsed_cr
        print(cli_messages.COURSES_CREDITS_INVALID.format(value=raw_cr), file=sys.stderr)


def _format_credits_label(credits: float | None) -> str:
    if credits is None:
        return cli_messages.COURSES_CREDITS_UNSET_LABEL
    return str(int(credits)) if float(credits).is_integer() else f"{credits:g}"


def _format_output_alias_label(output_alias: str | None, fallback_name: str) -> str:
    if output_alias and output_alias.strip():
        return output_alias.strip()
    return cli_messages.COURSES_OUTPUT_ALIAS_DEFAULT_LABEL.format(name=fallback_name)


def _prompt_missing_credits_interactive(
    base_dir: Path,
    catalog_path: Path,
    class_key: str,
    missing_codes: list[str],
    catalog: dict[str, CourseEntry],
) -> None:
    """Interactively ask user to fill credits or switch to pass_fail for courses missing ĐVHT."""
    if not missing_codes or not sys.stdin.isatty():
        return
    print(f"Còn {len(missing_codes)} môn tính TBC của lớp {class_key} chưa có Số ĐVHT:")
    for code in missing_codes:
        entry = catalog.get(code)
        name = entry.official_name if entry else code
        print(f"  - {code} ({name})")
        try:
            action = gum_choose(
                [
                    "Nhập Số ĐVHT ngay",
                    "Chuyển môn sang pass_fail (Đ/KĐ, không tính TBC)",
                    "Bỏ qua (tự sửa sau ở mục 6. Cấu hình môn học)",
                ],
                header=f"Môn {code} ({name}) chưa có Số ĐVHT. Chọn cách xử lý:",
                root_dir=base_dir,
            )
        except UserCancelledError:
            return

        if action.startswith("Nhập Số ĐVHT"):
            _print_course_global_notice("Số ĐVHT (tín chỉ)", code, name)
            parsed_cr = _prompt_credits_loop(base_dir, placeholder="2")
            if parsed_cr is None:
                continue
            updated = update_course_settings(
                catalog_path,
                code,
                credits=parsed_cr,
                update_credits=True,
                fallback_name=name,
            )
            catalog[code] = updated
            print(f"  [ĐVHT] Đã lưu {code} = {_format_credits_label(updated.credits)} ĐVHT.")
        elif action.startswith("Chuyển môn sang pass_fail"):
            _print_course_global_notice("loại điểm (pass_fail)", code, name)
            updated = update_course_settings(
                catalog_path,
                code,
                score_type="pass_fail",
                fallback_name=name,
            )
            catalog[code] = updated
            print(f"  [Loại điểm] Đã chuyển {code} sang pass_fail (không tính TBC).")


def handle_extract_example(
    *,
    class_key: str,
    root_dir: Path | None = None,
    auto_yes: bool = False,
) -> int:
    """Extract course credits from output_example/, auto-fill Tier-1 matches, and confirm Tier-2/conflicts."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    example_dir = base_dir / rules.paths.input_dir / class_key / rules.output_example.subdir_name
    if not example_dir.is_dir():
        print(cli_messages.EXAMPLE_DIR_MISSING.format(path=example_dir), file=sys.stderr)
        return 1

    files = sorted(p for p in example_dir.glob("*.xlsx") if not is_temp_office_file(p))
    if not files:
        print(cli_messages.NO_EXAMPLE_FILES.format(path=example_dir), file=sys.stderr)
        return 1

    chosen_file = (
        files[0]
        if len(files) == 1
        else Path(fzf_select_one([str(p) for p in files], prompt="Chọn file mẫu: ", root_dir=base_dir))
    )
    template_path = base_dir / rules.paths.template_path
    try:
        if template_path.is_file():
            extracted = validate_example_against_template(
                chosen_file,
                template_path,
                credit_label_regex=rules.output_example.credit_label_regex,
            )
        else:
            extracted = extract_example_credits(
                chosen_file,
                credit_label_regex=rules.output_example.credit_label_regex,
            )
    except ParserError as exc:
        print_notice_box(
            [
                line.format(
                    file_name=chosen_file.name,
                    reason=str(exc),
                    template_name=template_path.name,
                )
                for line in cli_messages.EXAMPLE_SKIPPED_NOTICE_LINES
            ],
            title=cli_messages.EXAMPLE_SKIPPED_NOTICE_TITLE,
            tone="warn",
        )
        return 0
    catalog_path = base_dir / rules.paths.courses_catalog
    catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}

    class_courses = _load_class_courses_union(base_dir, rules, class_key)
    class_course_codes = {code for code, _ in class_courses if code in catalog}
    plan = plan_example_credit_updates(
        extracted,
        catalog,
        class_course_codes=class_course_codes or None,
    )

    print(f"Đã trích {len(extracted)} môn từ '{chosen_file.name}':")
    for item in extracted:
        print(f"  - {item.raw_name}: ĐVHT={item.credits}")

    catalog_dirty = False
    conflicts: list[CreditConflict] = list(plan.conflicts)

    # Tier 1: Auto-fill missing credits and output_alias for unambiguous exact matches.
    for fill in plan.auto_fills:
        entry = catalog[fill.course_code]
        notes: list[str] = []
        if fill.example_credits is not None and entry.credits is None:
            entry.credits = fill.example_credits
            notes.append(f"ĐVHT={_format_credits_label(entry.credits)}")
            catalog_dirty = True
        if (
            entry.output_alias is None
            and fill.example_name.strip()
            and fill.example_name.strip() != entry.official_name.strip()
        ):
            entry.output_alias = fill.example_name.strip()
            notes.append(f"output_alias='{entry.output_alias}'")
            catalog_dirty = True
        if notes:
            print(f"  [Tự khớp] {fill.course_code} <- '{fill.example_name}' ({', '.join(notes)})")

    # Tier 2: Relative or ambiguous matches — always ask user interactively (or accept 1-1 with --yes).
    is_tty = sys.stdin.isatty()
    for rel in plan.relative_matches:
        ex_item = rel.example_entry
        chosen_code: str | None = None
        if len(rel.candidate_codes) == 1:
            cand_code = rel.candidate_codes[0]
            cand_entry = catalog[cand_code]
            prompt_msg = cli_messages.EXAMPLE_RELATIVE_MATCH_CONFIRM.format(
                code=cand_code,
                input_name=cand_entry.official_name,
                example_name=ex_item.raw_name,
            )
            if auto_yes:
                chosen_code = cand_code
            elif is_tty:
                try:
                    if gum_confirm(prompt_msg, root_dir=base_dir):
                        chosen_code = cand_code
                except UserCancelledError:
                    chosen_code = None
            else:
                print(
                    f"  [Cảnh báo] {prompt_msg} "
                    "(Chạy tương tác hoặc truyền --yes để xác nhận khớp.)"
                )
        else:
            if is_tty:
                options = [
                    f"{c}\t{c} — {catalog[c].official_name}" for c in rel.candidate_codes
                ]
                options.append("skip\tBỏ qua — Không khớp môn này")
                try:
                    picked = fzf_select_one(
                        options,
                        prompt="Chọn mã môn khớp > ",
                        header=f"Cột mẫu '{ex_item.raw_name}' (ĐVHT={ex_item.credits}) khớp nhiều mã môn:",
                        root_dir=base_dir,
                    )
                    key = picked.split("\t", 1)[0].strip()
                    if key in catalog:
                        chosen_code = key
                except UserCancelledError:
                    chosen_code = None
            else:
                print(
                    f"  [Cảnh báo] Cột mẫu '{ex_item.raw_name}' khớp nhiều mã môn "
                    f"({', '.join(rel.candidate_codes)}); bỏ qua ở chế độ không tương tác."
                )

        if chosen_code is not None:
            entry = catalog[chosen_code]
            ex_name = ex_item.raw_name.strip()
            if rules.output_example.auto_update_courses_aliases and all(
                normalize_match_key(a) != normalize_match_key(ex_name) for a in entry.aliases
            ):
                entry.aliases.append(ex_name)
                catalog_dirty = True
            if entry.output_alias is None and ex_name:
                entry.output_alias = ex_name
                catalog_dirty = True
            if ex_item.credits is not None:
                if entry.credits is None:
                    entry.credits = ex_item.credits
                    catalog_dirty = True
                    print(
                        f"  [Đã khớp] {chosen_code} <- '{ex_name}' "
                        f"(ĐVHT={_format_credits_label(entry.credits)}, output_alias='{entry.output_alias}')"
                    )
                elif entry.credits != ex_item.credits:
                    conflicts.append(
                        CreditConflict(
                            course_code=chosen_code,
                            example_name=ex_name,
                            example_credits=ex_item.credits,
                            catalog_credits=entry.credits,
                        )
                    )
                else:
                    print(f"  [Đã khớp] {chosen_code} <- '{ex_name}' (output_alias='{entry.output_alias}')")

    if catalog_dirty and catalog_path.parent.exists():
        save_courses_catalog(catalog_path, catalog)

    if conflicts:
        print(f"Phát hiện {len(conflicts)} môn lệch ĐVHT so với courses.toml:")
        for c in conflicts:
            print(f"  * {c.course_code}: mẫu={c.example_credits}, catalog={c.catalog_credits}")
        should_update_conflicts = auto_yes or (
            catalog_path.exists()
            and is_tty
            and gum_confirm("Cập nhật các giá trị ĐVHT từ file mẫu vào courses.toml?", root_dir=base_dir)
        )
        if catalog_path.exists() and should_update_conflicts:
            for c in conflicts:
                catalog[c.course_code].credits = c.example_credits
            save_courses_catalog(catalog_path, catalog)
            print("Đã cập nhật config/courses.toml.")

    # Interactive prompt ONLY for real courses present in courses.toml (from input) that still lack credits.
    # Courses absent from courses.toml (never imported from input) are NOT added to courses.toml.
    class_cfg_path = base_dir / rules.paths.classes_dir / f"{class_key}.toml"
    class_overrides = (
        load_class_config(class_cfg_path).credit_overrides if class_cfg_path.exists() else {}
    )
    still_missing: list[str] = []
    seen_missing: set[str] = set()
    for code, _ in class_courses:
        if code in seen_missing or code not in catalog:
            continue
        entry = catalog[code]
        if entry.score_type == "pass_fail":
            continue
        if code in class_overrides and class_overrides[code] > 0:
            continue
        if entry.credits is not None and entry.credits > 0:
            continue
        seen_missing.add(code)
        still_missing.append(code)
    if still_missing:
        if is_tty:
            _prompt_missing_credits_interactive(base_dir, catalog_path, class_key, still_missing, catalog)
        else:
            print(
                f"  [Lưu ý] Các môn sau chưa có Số ĐVHT (không có trong file mẫu): {', '.join(still_missing)}. "
                f"Dùng 'gradeflow courses {class_key} --course <MÃ> --credits <ĐVHT>' hoặc mục 6. Cấu hình môn học."
            )
    return 0


def handle_check(
    *,
    class_key: str,
    root_dir: Path | None = None,
    prompt_override: bool = True,
) -> int:
    """Display unresolved anomalies for a class and optionally record manual override."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    db_path = resolve_db_path(rules, class_key, root_dir=base_dir)
    conn = connect_database(db_path)
    try:
        initialize_schema(conn)
        anomalies = list_unresolved_anomalies(conn, class_key)
        if not anomalies:
            print(cli_messages.NO_ANOMALIES.format(class_key=class_key))
        else:
            print(f"Có {len(anomalies)} cảnh báo chưa xử lý cho lớp {class_key}:")
            for row in anomalies:
                print(f"  [{row['severity']}] {row['message_vi']}")
        if prompt_override and sys.stdin.isatty() and gum_confirm("Bạn có muốn thêm ghi đè thủ công (vd. nhập 'K') không?"):
            student_id = gum_input("Mã SV: ")
            course_code = gum_input("Mã môn: ")
            attempt_no = int(gum_input("Lần thi (mặc định 1): ", placeholder="1") or "1")
            reason = gum_input("Lý do ghi đè: ")
            upsert_manual_override(
                conn,
                class_key=class_key,
                student_id=student_id,
                course_code=course_code,
                attempt_no=attempt_no,
                override_score=None,
                override_status="special_k",
                reason=reason or "Nhập tay qua CLI",
            )
            conn.commit()
            print("Đã lưu manual_override.")
    finally:
        conn.close()
    return 0


def handle_export(
    *,
    class_key: str,
    mode_override: str | None = None,
    root_dir: Path | None = None,
    no_open: bool = False,
) -> Path | None:
    """Calculate GPA and export the class summary workbook."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    class_config_path = base_dir / rules.paths.classes_dir / f"{class_key}.toml"
    catalog_path = base_dir / rules.paths.courses_catalog
    catalog: dict[str, CourseEntry] = load_courses_catalog(catalog_path) if catalog_path.exists() else {}

    db_path = resolve_db_path(rules, class_key, root_dir=base_dir)
    conn = connect_database(db_path)
    try:
        initialize_schema(conn)
        if not class_config_path.exists():
            db_courses = list_courses(conn)
            course_pairs = [
                (
                    code,
                    catalog[code].score_type if code in catalog else str(row["score_type"]),
                )
                for code, row in sorted(db_courses.items())
            ]
            class_cfg, created = ensure_class_config(
                class_config_path, class_key, course_types=course_pairs
            )
            if created:
                print(
                    f"  [Cấu hình lớp] Đã tự tạo '{class_config_path.name}' "
                    f"(bạn có thể chỉnh nhóm hk1/hk2 trong {rules.paths.classes_dir}/{class_key}.toml)."
                )
        else:
            class_cfg = load_class_config(class_config_path)

        db_courses_map = list_courses(conn)
        assigned_codes = set(class_cfg.hk1) | set(class_cfg.hk2)
        unassigned_codes = sorted(code for code in db_courses_map if code not in assigned_codes)
        if unassigned_codes:
            item_lines = []
            for u_code in unassigned_codes:
                if u_code in catalog:
                    u_name = catalog[u_code].display_name or catalog[u_code].official_name
                else:
                    row = db_courses_map[u_code]
                    u_name = str(row["display_name"] or row["official_name"] or u_code)
                item_lines.append(f"- {u_code} — {u_name}")
            if not sys.stdin.isatty():
                raise ExportError(
                    cli_messages.EXPORT_UNASSIGNED_COURSES_CLI_ERROR.format(
                        class_key=class_key,
                        codes=", ".join(unassigned_codes),
                    )
                )
            notice_lines = [
                cli_messages.EXPORT_UNASSIGNED_COURSES_LINES[0].format(class_key=class_key),
                *item_lines,
                cli_messages.EXPORT_UNASSIGNED_COURSES_LINES[2],
                cli_messages.EXPORT_UNASSIGNED_COURSES_LINES[3],
            ]
            print_notice_box(
                notice_lines,
                title=cli_messages.EXPORT_UNASSIGNED_COURSES_TITLE,
                tone="warn",
            )
            conn.close()
            handle_curriculum(class_key=class_key, root_dir=base_dir)
            return None

        roster_ids: set[str] | None = None
        if class_cfg.filter_by_roster:
            roster_rows = _load_optional_roster(base_dir / rules.paths.input_dir / class_key)
            roster_ids = {row.student_id for row in roster_rows}

        blank_unconfigured_courses: set[str] = set()
        if sys.stdin.isatty():
            missing_catalog_codes: list[str] = []
            unconfigured_invalid_codes: list[str] = []
            seen_export_missing: set[str] = set()
            for code in [*class_cfg.hk1, *class_cfg.hk2]:
                if code in seen_export_missing:
                    continue
                entry = catalog.get(code)
                if entry is not None and entry.score_type == "pass_fail":
                    continue
                if code in class_cfg.credit_overrides and class_cfg.credit_overrides[code] > 0:
                    continue
                if entry is not None and entry.credits is not None and entry.credits > 0:
                    continue
                if code in db_courses_map and db_courses_map[code]["credits"] is not None:
                    continue
                seen_export_missing.add(code)
                if code in catalog or code in db_courses_map:
                    missing_catalog_codes.append(code)
                else:
                    unconfigured_invalid_codes.append(code)

            if missing_catalog_codes:
                _prompt_missing_credits_interactive(
                    base_dir, catalog_path, class_key, missing_catalog_codes, catalog
                )
                catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}

            if unconfigured_invalid_codes:
                for u_code in unconfigured_invalid_codes:
                    print(
                        exporter_messages.UNCONFIGURED_COURSE_MISSING_CREDITS.format(
                            course_code=u_code,
                            class_key=class_key,
                        ),
                        file=sys.stderr,
                    )
                try:
                    allow_blank = gum_confirm(
                        cli_messages.EXPORT_UNCONFIGURED_BLANK_CONFIRM.format(
                            codes=", ".join(unconfigured_invalid_codes)
                        ),
                        default=True,
                        root_dir=base_dir,
                    )
                except UserCancelledError:
                    allow_blank = False
                if allow_blank:
                    blank_unconfigured_courses.update(unconfigured_invalid_codes)

        report = calculate_class_report(
            conn,
            class_cfg,
            catalog,
            history_cfg=rules.history_column,
            gpa_cfg=rules.gpa,
            roster_filter_ids=roster_ids,
        )
    finally:
        conn.close()

    output_path = export_class_report(
        report,
        base_dir / rules.paths.template_path,
        base_dir / rules.paths.output_dir,
        rules.output,
        mode_override=mode_override,
        blank_unconfigured_courses=blank_unconfigured_courses or None,
    )
    print(
        exporter_messages.EXPORT_SUMMARY.format(
            path=output_path,
            student_count=len(report.students),
            hk1_credits=report.hk1_credits,
            hk2_credits=report.hk2_credits,
            year_credits=report.year_credits,
            mode=mode_override or rules.output.value_mode,
            anomaly_count=len(report.anomalies),
        )
    )
    if not no_open and sys.stdin.isatty():
        try:
            should_open = gum_confirm(
                cli_messages.EXPORT_OPEN_FOLDER_CONFIRM.format(path=output_path.parent),
                default=True,
                root_dir=base_dir,
            )
        except UserCancelledError:
            should_open = False
        if should_open:
            if not open_directory_in_file_manager(output_path.parent):
                print(cli_messages.OPEN_FOLDER_FALLBACK.format(path=output_path.parent))
    return output_path


def handle_all(
    *,
    class_key: str,
    mode_override: str | None = None,
    root_dir: Path | None = None,
    auto_yes: bool = False,
    no_open: bool = False,
) -> int:
    """Run the full end-to-end workflow from a clean SQLite DB rebuilt from input/."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    policy_label = cli_messages.POLICY_LABELS.get(rules.gpa.ungraded_policy, rules.gpa.ungraded_policy)
    print(cli_messages.ALL_POLICY_NOTICE.format(label=policy_label))

    db_path = resolve_db_path(rules, class_key, root_dir=base_dir)
    for target in (db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
        if target.exists():
            target.unlink()

    rc = handle_import(class_key=class_key, root_dir=root_dir)
    if rc != 0:
        return rc
    # Missing output_example/ is optional in the end-to-end workflow.
    example_dir = base_dir / rules.paths.input_dir / class_key / rules.output_example.subdir_name
    if example_dir.is_dir():
        handle_extract_example(class_key=class_key, root_dir=root_dir, auto_yes=auto_yes)
    handle_check(class_key=class_key, root_dir=root_dir, prompt_override=False)
    handle_export(
        class_key=class_key,
        mode_override=mode_override,
        root_dir=root_dir,
        no_open=no_open,
    )
    return 0


def _build_policy_preview_cmd() -> str:
    """Build a cross-platform fzf --preview command using the active Python interpreter."""
    py = sys.executable.replace("\\", "/")
    return (
        f'"{py}" -c "import sys; from gradeflow.messages import cli; '
        f'k=sys.argv[1].split(chr(9))[0].strip(); '
        f'print(cli.POLICY_PREVIEWS.get(k, k))" {{}}'
    )


def _build_dict_preview_cmd(attr_name: str) -> str:
    """Build a cross-platform fzf --preview command reading a dict from gradeflow.messages.cli."""
    py = sys.executable.replace("\\", "/")
    return (
        f'"{py}" -c "import sys; from gradeflow.messages import cli; '
        f'k=sys.argv[1].split(chr(9))[0].strip(); '
        f'print(getattr(cli, {attr_name!r}).get(k, k))" {{}}'
    )


def _parse_pass_threshold_arg(raw_value: str) -> tuple[bool, float | None]:
    """Parse CLI/input threshold string into (valid, float_or_none_for_default)."""
    cleaned = raw_value.strip()
    if not cleaned or cleaned.lower() == "default":
        return True, None
    try:
        parsed = float(cleaned.replace(",", "."))
    except ValueError:
        return False, None
    if parsed < 0.0 or parsed > 10.0:
        return False, None
    return True, parsed


def _format_threshold_label(pass_threshold: float | None, default_threshold: float) -> str:
    if pass_threshold is None:
        return cli_messages.COURSES_THRESHOLD_DEFAULT_LABEL.format(value=f"{default_threshold:.1f}")
    return cli_messages.COURSES_THRESHOLD_CUSTOM_LABEL.format(value=f"{pass_threshold:.1f}")


def _print_pruned_courses_notice(class_key: str, removed_codes: list[str]) -> None:
    """Print a prominent MIA16 notice box listing stale courses pruned from hk1/hk2."""
    if not removed_codes:
        return
    lines = [
        cli_messages.CLASS_INPUT_COURSES_PRUNED_LINES[0].format(class_key=class_key),
        cli_messages.CLASS_INPUT_COURSES_PRUNED_LINES[1].format(items=", ".join(removed_codes)),
        cli_messages.CLASS_INPUT_COURSES_PRUNED_LINES[2].format(class_key=class_key),
    ]
    print_notice_box(lines, title=cli_messages.CLASS_INPUT_COURSES_PRUNED_TITLE, tone="warn")


def _ensure_class_input_courses(root_dir: Path, rules, class_key: str) -> ClassConfig:
    """Ensure {class}.toml carries input_courses; auto-scan input/ if missing, and prune stale hk1/hk2."""
    class_cfg_path = root_dir / rules.paths.classes_dir / f"{class_key}.toml"
    cls_cfg, _ = ensure_class_config(class_cfg_path, class_key)
    if not cls_cfg.input_courses:
        class_input_dir = root_dir / rules.paths.input_dir / class_key
        sheet_paths = _list_class_score_sheets(class_input_dir)
        if sheet_paths:
            parsed_codes = [
                parse_score_sheet(
                    p,
                    verify_component_formula=rules.parsing.verify_component_formula,
                    score_decimals=rules.parsing.score_decimals,
                ).course_code
                for p in sheet_paths
            ]
            cls_cfg, removed = sync_class_input_courses(class_cfg_path, class_key, parsed_codes)
            _print_pruned_courses_notice(class_key, removed)
    else:
        allowed = set(cls_cfg.input_courses)
        if any(c not in allowed for c in [*cls_cfg.hk1, *cls_cfg.hk2]):
            cls_cfg, removed = sync_class_input_courses(
                class_cfg_path, class_key, cls_cfg.input_courses
            )
            _print_pruned_courses_notice(class_key, removed)
    return cls_cfg


def _load_class_courses_union(root_dir: Path, rules, class_key: str) -> list[tuple[str, str]]:
    """Return ordered (course_code, display_name) scoped strictly to the class's input_courses."""
    cls_cfg = _ensure_class_input_courses(root_dir, rules, class_key)
    if not cls_cfg.input_courses:
        return []

    catalog_path = root_dir / rules.paths.courses_catalog
    catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}

    db_names: dict[str, str] = {}
    db_path = resolve_db_path(rules, class_key, root_dir=root_dir)
    if db_path.exists():
        conn = connect_database(db_path)
        try:
            for code, row in list_courses(conn).items():
                db_names[code] = str(row["display_name"] or code)
        finally:
            conn.close()

    result: list[tuple[str, str]] = []
    for code in cls_cfg.input_courses:
        if code in catalog:
            name = catalog[code].display_name
        elif code in db_names:
            name = db_names[code]
        else:
            name = code
        result.append((code, name))
    return result


def _print_course_updated(updated: CourseEntry, default_threshold: float) -> None:
    print(
        cli_messages.COURSES_UPDATED.format(
            code=updated.course_code,
            score_type_label=cli_messages.COURSES_SCORE_TYPE_LABELS[updated.score_type],
            credits_label=_format_credits_label(updated.credits),
            threshold_label=_format_threshold_label(updated.pass_threshold, default_threshold),
            output_alias_label=_format_output_alias_label(updated.output_alias, updated.display_name),
        )
    )


def handle_courses(
    *,
    class_key: str,
    course_code: str | None = None,
    score_type: str | None = None,
    pass_threshold_raw: str | None = None,
    credits_raw: str | None = None,
    output_alias_raw: str | None = None,
    root_dir: Path | None = None,
) -> int:
    """Configure shared per-course score_type, pass_threshold, credits, and output_alias."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    catalog_path = base_dir / rules.paths.courses_catalog
    default_threshold = rules.gpa.pass_threshold

    if any(
        val is not None
        for val in (course_code, score_type, pass_threshold_raw, credits_raw, output_alias_raw)
    ):
        if not course_code:
            print(cli_messages.ARG_REQUIRED_ERROR.format(missing="--course"), file=sys.stderr)
            return 2
        update_threshold = pass_threshold_raw is not None
        threshold_val: float | None = None
        if pass_threshold_raw is not None:
            ok, threshold_val = _parse_pass_threshold_arg(pass_threshold_raw)
            if not ok:
                print(
                    cli_messages.COURSES_THRESHOLD_INVALID.format(value=pass_threshold_raw),
                    file=sys.stderr,
                )
                return 2
        update_credits = credits_raw is not None
        credits_val: float | None = None
        if credits_raw is not None:
            ok_cr, credits_val = _parse_credits_arg(credits_raw)
            if not ok_cr:
                print(
                    cli_messages.COURSES_CREDITS_INVALID.format(value=credits_raw),
                    file=sys.stderr,
                )
                return 2
        update_output_alias = output_alias_raw is not None
        alias_val: str | None = None
        if output_alias_raw is not None:
            cleaned_alias = output_alias_raw.strip()
            alias_val = None if (not cleaned_alias or cleaned_alias.lower() == "default") else cleaned_alias

        updated = update_course_settings(
            catalog_path,
            course_code,
            score_type=score_type,
            pass_threshold=threshold_val,
            update_threshold=update_threshold,
            credits=credits_val,
            update_credits=update_credits,
            output_alias=alias_val,
            update_output_alias=update_output_alias,
            fallback_name=course_code,
        )
        _print_course_updated(updated, default_threshold)
        return 0

    class_courses = _load_class_courses_union(base_dir, rules, class_key)
    if not class_courses:
        print(cli_messages.COURSES_NO_COURSES_FOUND.format(class_key=class_key))
        return 0

    while True:
        catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}
        name_by_code: dict[str, str] = {}
        table_rows: list[tuple[str, str, str, str, str]] = []
        preview_payloads: list[str] = []
        ordered_course_codes: list[str] = []
        for code, display_name in class_courses:
            name_by_code[code] = display_name
            ordered_course_codes.append(code)
            entry = catalog.get(code)
            cur_type = entry.score_type if entry else "numeric"
            cur_thr = entry.pass_threshold if entry else None
            cur_cr = entry.credits if entry else None
            cur_alias = entry.output_alias if entry else None
            shown_name = cur_alias or display_name
            official_full = (entry.official_name if entry and entry.official_name else display_name)
            short_type = (
                cli_messages.COURSE_TYPE_SHORT_PASS_FAIL
                if cur_type == "pass_fail"
                else cli_messages.COURSE_TYPE_SHORT_NUMERIC
            )
            thr_str = _format_threshold_label(cur_thr, default_threshold)
            cr_str = _format_credits_label(cur_cr)
            table_rows.append((shown_name, code, short_type, cr_str, thr_str))
            alias_label = _format_output_alias_label(cur_alias, official_full)
            full_type_label = cli_messages.COURSES_SCORE_TYPE_LABELS.get(cur_type, cur_type)
            preview_payloads.append(
                encode_fzf_preview(
                    f"Tên gốc   : {official_full}\n"
                    f"Tên đầu ra: {alias_label}  |  Mã môn: {code}\n"
                    f"Loại điểm : {full_type_label}\n"
                    f"Số ĐVHT   : {cr_str}  |  Ngưỡng Đạt: {thr_str}"
                )
            )
        aligned_rows = format_aligned_columns(table_rows, COURSES_LIST_WIDTHS)
        list_items = [
            f"{code}\t{aligned}\t{preview}"
            for code, aligned, preview in zip(ordered_course_codes, aligned_rows, preview_payloads)
        ]
        list_items.append(
            f"{cli_messages.COURSES_BACK_TO_MAIN}\t{encode_fzf_preview(cli_messages.COURSES_BACK_PREVIEW)}"
        )
        courses_col_header = format_aligned_row(cli_messages.COURSES_TABLE_HEADERS, COURSES_LIST_WIDTHS)

        try:
            picked_line = fzf_select_one(
                list_items,
                prompt="Chọn môn > ",
                header=cli_messages.COURSES_LIST_HEADER.format(class_key=class_key),
                column_header=courses_col_header,
                preview_cmd=build_inline_preview_cmd(),
                preview_window=COURSE_PREVIEW_WINDOW,
                tall=True,
                root_dir=base_dir,
            )
        except UserCancelledError:
            return 0

        picked_code = picked_line.split("\t", 1)[0].strip()
        if picked_code == "back":
            return 0

        picked_name = name_by_code.get(picked_code, picked_code)
        while True:
            catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}
            entry = catalog.get(picked_code)
            cur_type = entry.score_type if entry else "numeric"
            cur_thr = entry.pass_threshold if entry else None
            cur_cr = entry.credits if entry else None
            cur_alias = entry.output_alias if entry else None
            cur_type_label = cli_messages.COURSES_SCORE_TYPE_LABELS[cur_type]
            cur_thr_label = _format_threshold_label(cur_thr, default_threshold)
            cur_cr_label = _format_credits_label(cur_cr)
            cur_alias_label = _format_output_alias_label(cur_alias, picked_name)

            detail_items = [
                cli_messages.COURSES_OPT_SCORE_TYPE_FMT.format(label=cur_type_label),
                cli_messages.COURSES_OPT_THRESHOLD_FMT.format(label=cur_thr_label),
                cli_messages.COURSES_OPT_CREDITS_FMT.format(label=cur_cr_label),
                cli_messages.COURSES_OPT_OUTPUT_ALIAS_FMT.format(label=cur_alias_label),
                cli_messages.COURSES_BACK_TO_LIST,
            ]
            try:
                opt_line = fzf_select_one(
                    detail_items,
                    prompt=f"{picked_code} > ",
                    header=cli_messages.COURSES_DETAIL_HEADER.format(
                        code=picked_code,
                        name=picked_name,
                        score_type_label=cur_type_label,
                        threshold_label=cur_thr_label,
                    ),
                    preview_cmd=_build_dict_preview_cmd("COURSES_DETAIL_PREVIEWS"),
                    root_dir=base_dir,
                )
            except UserCancelledError:
                break

            opt_key = opt_line.split("\t", 1)[0].strip()
            if opt_key == "back":
                break
            if opt_key == "score_type":
                type_items = [
                    f"numeric\t{cli_messages.COURSES_SCORE_TYPE_LABELS['numeric']}"
                    + (" [Đang dùng]" if cur_type == "numeric" else ""),
                    f"pass_fail\t{cli_messages.COURSES_SCORE_TYPE_LABELS['pass_fail']}"
                    + (" [Đang dùng]" if cur_type == "pass_fail" else ""),
                    cli_messages.COURSES_BACK_TO_DETAIL,
                ]
                try:
                    type_line = fzf_select_one(
                        type_items,
                        prompt="Loại điểm > ",
                        header=cli_messages.COURSES_SCORE_TYPE_HEADER.format(
                            code=picked_code, name=picked_name
                        ),
                        preview_cmd=_build_dict_preview_cmd("COURSES_SCORE_TYPE_PREVIEWS"),
                        root_dir=base_dir,
                    )
                except UserCancelledError:
                    continue
                new_type = type_line.split("\t", 1)[0].strip()
                if new_type in ("numeric", "pass_fail"):
                    _print_course_global_notice(f"loại điểm ({new_type})", picked_code, picked_name)
                    new_credits: float | None = None
                    should_update_credits = False
                    skipped_missing_credits = False
                    if new_type == "numeric" and cur_cr is None:
                        print(
                            cli_messages.COURSES_NUMERIC_NEEDS_CREDITS_NOTICE.format(
                                code=picked_code, name=picked_name
                            )
                        )
                        entered_cr = _prompt_credits_loop(base_dir, placeholder="2")
                        if entered_cr is not None:
                            new_credits = entered_cr
                            should_update_credits = True
                        else:
                            skipped_missing_credits = True
                    updated = update_course_settings(
                        catalog_path,
                        picked_code,
                        score_type=new_type,
                        credits=new_credits,
                        update_credits=should_update_credits,
                        fallback_name=picked_name,
                    )
                    _print_course_updated(updated, default_threshold)
                    if skipped_missing_credits:
                        print(
                            cli_messages.COURSES_NUMERIC_SKIPPED_CREDITS_WARNING.format(
                                code=picked_code
                            )
                        )
            elif opt_key == "pass_threshold":
                _print_course_global_notice("mức điểm coi là Đạt", picked_code, picked_name)
                placeholder = f"{cur_thr:.1f}" if cur_thr is not None else ""
                try:
                    raw_thr = gum_input(
                        cli_messages.COURSES_THRESHOLD_PROMPT.format(default=f"{default_threshold:.1f}"),
                        placeholder=placeholder,
                        root_dir=base_dir,
                    )
                except UserCancelledError:
                    continue
                ok, parsed_thr = _parse_pass_threshold_arg(raw_thr)
                if not ok:
                    print(cli_messages.COURSES_THRESHOLD_INVALID.format(value=raw_thr), file=sys.stderr)
                    continue
                updated = update_course_settings(
                    catalog_path,
                    picked_code,
                    pass_threshold=parsed_thr,
                    update_threshold=True,
                    fallback_name=picked_name,
                )
                _print_course_updated(updated, default_threshold)
            elif opt_key == "credits":
                _print_course_global_notice("Số ĐVHT (tín chỉ)", picked_code, picked_name)
                placeholder = _format_credits_label(cur_cr) if cur_cr is not None else "2"
                parsed_cr = _prompt_credits_loop(base_dir, placeholder=placeholder)
                if parsed_cr is None:
                    continue
                updated = update_course_settings(
                    catalog_path,
                    picked_code,
                    credits=parsed_cr,
                    update_credits=True,
                    fallback_name=picked_name,
                )
                _print_course_updated(updated, default_threshold)
            elif opt_key == "output_alias":
                _print_course_global_notice("tên môn trên báo cáo đầu ra", picked_code, picked_name)
                placeholder = cur_alias or picked_name
                try:
                    raw_alias = gum_input(
                        cli_messages.COURSES_OUTPUT_ALIAS_PROMPT,
                        placeholder=placeholder,
                        root_dir=base_dir,
                    )
                except UserCancelledError:
                    continue
                cleaned_alias = raw_alias.strip()
                new_alias = None if (not cleaned_alias or cleaned_alias.lower() == "default") else cleaned_alias
                updated = update_course_settings(
                    catalog_path,
                    picked_code,
                    output_alias=new_alias,
                    update_output_alias=True,
                    fallback_name=picked_name,
                )
                _print_course_updated(updated, default_threshold)


COURSES_LIST_WIDTHS = (36, 10, 13, 9, 18)
CURRICULUM_PICKER_WIDTHS = (44, 10, 13)
COURSE_PREVIEW_WINDOW = "down:6:wrap"


def _format_curriculum_confirm_table(
    semester_num: int,
    codes: list[str],
    name_by_code: dict[str, str],
    *,
    name_width: int = 38,
) -> str:
    """Format a 2-column aligned Vietnamese summary table (left: course name, right: course code)."""
    lines = [f"Danh sách môn của HK{semester_num}:"]
    if not codes:
        lines.append("  (Trống — không có môn nào)")
        return "\n".join(lines)
    code_width = max(12, max(len(c) for c in codes))
    rows = [(name_by_code.get(code, code).strip() or code, code) for code in codes]
    for formatted in format_aligned_columns(rows, (name_width, code_width), sep="  "):
        lines.append(f"  {formatted}")
    return "\n".join(lines)


def _load_all_known_courses(root_dir: Path, rules, class_key: str) -> tuple[dict[str, str], dict[str, str]]:
    """Return (name_by_code, score_type_by_code) scoped strictly to the class's input_courses."""
    cls_cfg = _ensure_class_input_courses(root_dir, rules, class_key)
    if not cls_cfg.input_courses:
        return {}, {}

    catalog_path = root_dir / rules.paths.courses_catalog
    catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}

    db_rows: dict[str, tuple[str, str]] = {}
    db_path = resolve_db_path(rules, class_key, root_dir=root_dir)
    if db_path.exists():
        conn = connect_database(db_path)
        try:
            for code, row in list_courses(conn).items():
                db_rows[code] = (
                    str(row["official_name"] or row["display_name"] or code),
                    str(row["score_type"] or "numeric"),
                )
        finally:
            conn.close()

    name_by_code: dict[str, str] = {}
    type_by_code: dict[str, str] = {}
    for code in cls_cfg.input_courses:
        if code in catalog:
            entry = catalog[code]
            if (
                entry.output_alias
                and entry.output_alias.strip()
                and entry.output_alias.strip() != entry.official_name.strip()
            ):
                name_by_code[code] = f"{entry.official_name} ({entry.output_alias})"
            else:
                name_by_code[code] = entry.official_name or entry.display_name or code
            type_by_code[code] = entry.score_type
        elif code in db_rows:
            name_by_code[code], type_by_code[code] = db_rows[code]
        else:
            name_by_code[code] = code
            type_by_code[code] = "numeric"

    return name_by_code, type_by_code


def _parse_csv_course_codes(raw_value: str) -> list[str]:
    """Parse comma-separated course codes into an ordered deduplicated list."""
    result: list[str] = []
    seen: set[str] = set()
    for part in raw_value.split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def handle_curriculum(
    *,
    class_key: str,
    hk1_raw: str | None = None,
    hk2_raw: str | None = None,
    root_dir: Path | None = None,
) -> int:
    """Configure per-class HK1/HK2 course assignments and column order (interactive or CLI)."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    class_cfg_path = base_dir / rules.paths.classes_dir / f"{class_key}.toml"

    if hk1_raw is not None or hk2_raw is not None:
        hk1_list = _parse_csv_course_codes(hk1_raw) if hk1_raw is not None else None
        hk2_list = _parse_csv_course_codes(hk2_raw) if hk2_raw is not None else None
        if hk1_list is not None and hk2_list is not None:
            overlap = sorted(set(hk1_list) & set(hk2_list))
            if overlap:
                print(
                    cli_messages.CURRICULUM_OVERLAP_ERROR.format(codes=", ".join(overlap)),
                    file=sys.stderr,
                )
                return 2
        updated = update_class_curriculum(class_cfg_path, class_key, hk1=hk1_list, hk2=hk2_list)
        if hk1_list is not None:
            print(cli_messages.CURRICULUM_SAVED.format(semester=1, class_key=class_key, count=len(updated.hk1)))
        if hk2_list is not None:
            print(cli_messages.CURRICULUM_SAVED.format(semester=2, class_key=class_key, count=len(updated.hk2)))
        return 0

    name_by_code, type_by_code = _load_all_known_courses(base_dir, rules, class_key)
    if not name_by_code:
        print(cli_messages.CURRICULUM_NO_COURSES)
        return 0

    while True:
        cls_cfg, _ = ensure_class_config(class_cfg_path, class_key)
        submenu_items = [
            cli_messages.CURRICULUM_OPT_HK1_FMT.format(count=len(cls_cfg.hk1)),
            cli_messages.CURRICULUM_OPT_HK2_FMT.format(count=len(cls_cfg.hk2)),
            cli_messages.CURRICULUM_OPT_RESET_HK1,
            cli_messages.CURRICULUM_OPT_RESET_HK2,
            cli_messages.CURRICULUM_BACK_TO_MAIN,
        ]
        try:
            picked_line = fzf_select_one(
                submenu_items,
                prompt=f"{class_key} > ",
                header=cli_messages.CURRICULUM_SUBMENU_HEADER.format(
                    class_key=class_key,
                    hk1_count=len(cls_cfg.hk1),
                    hk2_count=len(cls_cfg.hk2),
                ),
                preview_cmd=_build_dict_preview_cmd("CURRICULUM_SUBMENU_PREVIEWS"),
                root_dir=base_dir,
            )
        except UserCancelledError:
            return 0

        sem_key = picked_line.split("\t", 1)[0].strip()
        if sem_key == "back":
            return 0
        if sem_key in ("reset_hk1", "reset_hk2"):
            reset_num = 1 if sem_key == "reset_hk1" else 2
            prompt_msg = cli_messages.CURRICULUM_RESET_CONFIRM_PROMPT.format(semester=reset_num)
            try:
                confirmed = gum_confirm(prompt_msg, default=True, root_dir=base_dir)
            except UserCancelledError:
                confirmed = False
            if not confirmed:
                print(cli_messages.CURRICULUM_CANCELLED_CONFIRM)
                continue
            if reset_num == 1:
                updated = update_class_curriculum(class_cfg_path, class_key, hk1=[])
                print(cli_messages.CURRICULUM_SAVED.format(semester=1, class_key=class_key, count=len(updated.hk1)))
            else:
                updated = update_class_curriculum(class_cfg_path, class_key, hk2=[])
                print(cli_messages.CURRICULUM_SAVED.format(semester=2, class_key=class_key, count=len(updated.hk2)))
            continue
        if sem_key not in ("hk1", "hk2"):
            continue

        sem_num = 1 if sem_key == "hk1" else 2
        other_num = 2 if sem_num == 1 else 1
        current_list = list(cls_cfg.hk1 if sem_num == 1 else cls_cfg.hk2)
        other_set = set(cls_cfg.hk2 if sem_num == 1 else cls_cfg.hk1)

        # Build ordered picker list: saved courses at pos 1..k (pre-selected), remaining sorted by code.
        current_in_scope = [c for c in current_list if c not in other_set]
        remaining_codes = sorted(c for c in name_by_code if c not in other_set and c not in current_in_scope)
        ordered_codes = [*current_in_scope, *remaining_codes]
        if not ordered_codes:
            print(
                f"Không còn môn nào khả dụng cho Học kỳ {sem_num} "
                f"(tất cả đã nằm ở Học kỳ {other_num}; hãy bỏ chọn hoặc Reset HK {other_num} trước)."
            )
            continue

        picker_rows: list[tuple[str, str, str]] = []
        picker_previews: list[str] = []
        current_scope_set = set(current_in_scope)
        for code in ordered_codes:
            full_name = name_by_code.get(code, code)
            cur_type = type_by_code.get(code, "numeric")
            short_type = (
                cli_messages.COURSE_TYPE_SHORT_PASS_FAIL
                if cur_type == "pass_fail"
                else cli_messages.COURSE_TYPE_SHORT_NUMERIC
            )
            full_type_label = cli_messages.COURSES_SCORE_TYPE_LABELS.get(cur_type, cur_type)
            status_label = f"Đang nằm trong HK{sem_num}" if code in current_scope_set else "Chưa gán học kỳ"
            picker_rows.append((full_name, code, short_type))
            picker_previews.append(
                encode_fzf_preview(
                    f"Tên đầy đủ: {full_name}\n"
                    f"Mã môn    : {code}  |  Trạng thái: {status_label}\n"
                    f"Loại điểm : {full_type_label}"
                )
            )

        aligned_picker_rows = format_aligned_columns(picker_rows, CURRICULUM_PICKER_WIDTHS)
        picker_items = [
            f"{code}\t{aligned}\t{preview}"
            for code, aligned, preview in zip(ordered_codes, aligned_picker_rows, picker_previews)
        ]
        curriculum_col_header = format_aligned_row(
            cli_messages.CURRICULUM_TABLE_HEADERS,
            CURRICULUM_PICKER_WIDTHS,
        )

        preselected_indices = list(range(1, 1 + len(current_in_scope))) if current_in_scope else None

        try:
            chosen_lines = fzf_select_multi(
                picker_items,
                prompt=f"HK{sem_num} ({class_key}) > ",
                header=cli_messages.CURRICULUM_PICKER_HEADER.format(
                    semester=sem_num,
                    class_key=class_key,
                    other_semester=other_num,
                ),
                column_header=curriculum_col_header,
                preselected_indices=preselected_indices,
                tall=True,
                preview_cmd=build_inline_preview_cmd(),
                preview_window=COURSE_PREVIEW_WINDOW,
                root_dir=base_dir,
            )
        except UserCancelledError:
            continue

        new_codes: list[str] = []
        seen_chosen: set[str] = set()
        for line in chosen_lines:
            key = line.split("\t", 1)[0].strip()
            if key and key not in seen_chosen:
                seen_chosen.add(key)
                new_codes.append(key)

        # Print 2-column aligned confirmation table and ask default-Yes before saving.
        print()
        print(_format_curriculum_confirm_table(sem_num, new_codes, name_by_code))
        print()
        try:
            confirmed = gum_confirm(
                cli_messages.CURRICULUM_CONFIRM_PROMPT.format(semester=sem_num, class_key=class_key),
                default=True,
                root_dir=base_dir,
            )
        except UserCancelledError:
            confirmed = False

        if not confirmed:
            print(cli_messages.CURRICULUM_CANCELLED_CONFIRM)
            continue

        if sem_num == 1:
            updated = update_class_curriculum(class_cfg_path, class_key, hk1=new_codes)
            print(cli_messages.CURRICULUM_SAVED.format(semester=1, class_key=class_key, count=len(updated.hk1)))
        else:
            updated = update_class_curriculum(class_cfg_path, class_key, hk2=new_codes)
            print(cli_messages.CURRICULUM_SAVED.format(semester=2, class_key=class_key, count=len(updated.hk2)))


def _run_policy_submenu(root_dir: Path, current_policy: str) -> None:
    """Open the fzf submenu to switch gpa.ungraded_policy in config/rules.toml."""
    current_label = cli_messages.POLICY_LABELS.get(current_policy, current_policy)
    items: list[str] = []
    for key in ("treat_as_zero", "exclude_from_denom", "exclude_class_ungraded"):
        label = cli_messages.POLICY_LABELS[key]
        marker = " [Đang dùng]" if key == current_policy else ""
        items.append(f"{key}\t{label}{marker}")

    try:
        chosen_line = fzf_select_one(
            items,
            prompt="Cách tính điểm > ",
            header=cli_messages.POLICY_SUBMENU_HEADER.format(label=current_label),
            preview_cmd=_build_policy_preview_cmd(),
            root_dir=root_dir,
        )
    except UserCancelledError:
        return

    new_policy = chosen_line.split("\t", 1)[0].strip()
    if new_policy in cli_messages.POLICY_LABELS:
        update_ungraded_policy(root_dir / "config" / "rules.toml", new_policy)
        print(cli_messages.POLICY_UPDATED.format(label=cli_messages.POLICY_LABELS[new_policy]))


def _format_fixed_menu_row(raw_item: str, *, key_width: int = 10) -> str:
    """Keep the full command key in field 1 (for parsing/preview) and show a fixed-width truncated column."""
    if "\t" not in raw_item:
        return raw_item
    key, label = raw_item.split("\t", 1)
    if len(key) > key_width:
        display_key = key[: key_width - 1] + "…"
    else:
        display_key = key.ljust(key_width)
    return f"{key}\t{display_key}  {label}"


def _build_class_picker_preview_cmd() -> str:
    """Build fzf preview command showing add-class guide or class summary."""
    py = sys.executable.replace("\\", "/")
    return (
        f'"{py}" -c "import sys; from gradeflow.messages import cli; '
        f'k=sys.argv[1].split(chr(9))[0].strip(); '
        f'print(cli.CLASS_PICKER_PREVIEWS.get(k, f\'Lớp: {{k}}\\n\\nNhấn Enter để chọn lớp {{k}} và tiếp tục.\'))" {{}}'
    )


def _run_interactive_menu(root_dir: Path) -> int:
    """Launch the interactive fzf/gum main menu."""
    rules_path = root_dir / "config" / "rules.toml"
    while True:
        rules = load_rules_config(rules_path)
        current_policy = rules.gpa.ungraded_policy
        policy_label = cli_messages.POLICY_LABELS.get(current_policy, current_policy)

        menu_items = [
            _format_fixed_menu_row(item)
            for item in (
                cli_messages.MENU_ALL,
                cli_messages.MENU_IMPORT,
                cli_messages.MENU_EXTRACT,
                cli_messages.MENU_CHECK,
                cli_messages.MENU_EXPORT,
                cli_messages.MENU_POLICY_FMT.format(label=policy_label),
                cli_messages.MENU_COURSES,
                cli_messages.MENU_CURRICULUM,
                cli_messages.MENU_EXIT,
            )
        ]
        app_version = read_app_version(root_dir)
        action_line = fzf_select_one(
            menu_items,
            prompt=f"GradeFlow v{app_version} > ",
            header=cli_messages.MENU_TITLE,
            preview_cmd=_build_dict_preview_cmd("MENU_PREVIEWS"),
            root_dir=root_dir,
        )
        action = action_line.split("\t", 1)[0].strip()
        if action == "exit":
            return 0
        if action == "policy":
            _run_policy_submenu(root_dir, current_policy)
            continue

        classes = _list_available_classes(root_dir, rules.paths.input_dir)
        if action in ("all", "import"):
            initial_picker_items = [
                cli_messages.CLASS_PICKER_ADD_NEW,
                *(f"{c}\t{c}" for c in classes),
                cli_messages.CLASS_PICKER_BACK,
            ]
            try:
                picked_line = fzf_select_one_live(
                    initial_picker_items,
                    lambda: [f"{c}\t{c}" for c in _list_available_classes(root_dir, rules.paths.input_dir)],
                    poll_interval=3.0,
                    prompt="Chọn lớp > ",
                    header=cli_messages.CLASS_PICKER_HEADER_ADD,
                    preview_cmd=_build_class_picker_preview_cmd(),
                    root_dir=root_dir,
                )
            except UserCancelledError:
                continue
            picked_key = picked_line.split("\t", 1)[0].strip()
            if picked_key == "back":
                continue
            if picked_key == "add_class":
                _handle_add_new_class(root_dir, rules.paths.input_dir)
                continue
            class_key = picked_key
        else:
            if not classes:
                print(cli_messages.NO_CLASSES_FOUND.format(path=root_dir / rules.paths.input_dir))
                continue
            try:
                class_key = fzf_select_one(classes, prompt="Chọn lớp > ", root_dir=root_dir)
            except UserCancelledError:
                continue

        if action == "all":
            try:
                mode_line = fzf_select_one(
                    [cli_messages.EXPORT_MODE_VALUES, cli_messages.EXPORT_MODE_FORMULA],
                    prompt="Chế độ xuất > ",
                    preview_cmd=_build_dict_preview_cmd("EXPORT_MODE_PREVIEWS"),
                    root_dir=root_dir,
                )
            except UserCancelledError:
                continue
            mode = mode_line.split("\t", 1)[0].strip()
            handle_all(class_key=class_key, mode_override=mode, root_dir=root_dir)
            continue
        if action == "import":
            handle_import(class_key=class_key, root_dir=root_dir)
            continue
        if action == "extract-example":
            handle_extract_example(class_key=class_key, root_dir=root_dir)
            continue
        if action == "check":
            handle_check(class_key=class_key, root_dir=root_dir)
            continue
        if action == "export":
            try:
                mode_line = fzf_select_one(
                    [cli_messages.EXPORT_MODE_VALUES, cli_messages.EXPORT_MODE_FORMULA],
                    prompt="Chế độ xuất > ",
                    preview_cmd=_build_dict_preview_cmd("EXPORT_MODE_PREVIEWS"),
                    root_dir=root_dir,
                )
            except UserCancelledError:
                continue
            mode = mode_line.split("\t", 1)[0].strip()
            handle_export(class_key=class_key, mode_override=mode, root_dir=root_dir)
            continue
        if action == "courses":
            handle_courses(class_key=class_key, root_dir=root_dir)
            continue
        if action == "curriculum":
            handle_curriculum(class_key=class_key, root_dir=root_dir)
            continue
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint registered in pyproject.toml.

    Input:
        argv: Optional list of CLI arguments (defaults to sys.argv[1:]).
    Output:
        Integer process exit code (0 on success, non-zero on error).
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    ensure_local_configs(Path.cwd())
    try:
        if args.command is None:
            return _run_interactive_menu(Path.cwd())
        if args.command == "all":
            return handle_all(
                class_key=args.class_key,
                mode_override=args.mode,
                auto_yes=bool(getattr(args, "yes", False)),
                no_open=bool(getattr(args, "no_open", False)),
            )
        if args.command == "import":
            return handle_import(class_key=args.class_key)
        if args.command == "extract-example":
            return handle_extract_example(
                class_key=args.class_key,
                auto_yes=bool(getattr(args, "yes", False)),
            )
        if args.command == "check":
            return handle_check(class_key=args.class_key)
        if args.command == "export":
            handle_export(
                class_key=args.class_key,
                mode_override=args.mode,
                no_open=bool(getattr(args, "no_open", False)),
            )
            return 0
        if args.command == "courses":
            return handle_courses(
                class_key=args.class_key,
                course_code=args.course,
                score_type=args.score_type,
                pass_threshold_raw=args.pass_threshold,
                credits_raw=args.credits,
                output_alias_raw=args.output_alias,
            )
        if args.command == "curriculum":
            return handle_curriculum(
                class_key=args.class_key,
                hk1_raw=args.hk1,
                hk2_raw=args.hk2,
            )
    except UserCancelledError as exc:
        print(str(exc))
        return 0
    except GradeFlowError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
