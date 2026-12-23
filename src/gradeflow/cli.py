"""GradeFlow CLI entrypoint using a Vietnamese-localized argparse subclass."""

from __future__ import annotations

import argparse
from pathlib import Path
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
    resolve_db_path,
    save_courses_catalog,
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
from gradeflow.errors import GradeFlowError, UserCancelledError
from gradeflow.exporter import export_class_report
from gradeflow.importer import (
    ConflictItem,
    apply_import_plan,
    detect_conflicts,
    resolve_conflicts,
    sync_courses_catalog_from_sheets,
)
from gradeflow.messages import cli as cli_messages
from gradeflow.messages import exporter as exporter_messages
from gradeflow.messages import importer as importer_messages
from gradeflow.parsers import is_temp_office_file
from gradeflow.parsers.output_example import detect_credit_conflicts, extract_example_credits
from gradeflow.parsers.roster import parse_roster
from gradeflow.parsers.score_sheet import parse_score_sheet
from gradeflow.tui_fzf import fzf_select_one, gum_choose, gum_confirm, gum_input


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

    import_parser = subparsers.add_parser("import", help="Nạp bảng điểm học phần vào SQLite")
    import_parser.add_argument("class_key", help="Tên thư mục lớp trong input/")

    extract_parser = subparsers.add_parser(
        "extract-example", help="Trích Số ĐVHT từ thư mục output_example/"
    )
    extract_parser.add_argument("class_key", help="Tên thư mục lớp trong input/")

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
    return parser


EXAMPLE_CLASS_DIR_NAME = "class_example"


def _list_available_classes(root_dir: Path, input_dir_name: str) -> list[str]:
    """List class subdirectory names found under input/, excluding the starter template."""
    input_dir = root_dir / input_dir_name
    if not input_dir.is_dir():
        return []
    return sorted(
        p.name for p in input_dir.iterdir() if p.is_dir() and p.name != EXAMPLE_CLASS_DIR_NAME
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


def handle_import(*, class_key: str, root_dir: Path | None = None) -> int:
    """Scan, detect conflicts, resolve outside transaction, and import score sheets."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    class_input_dir = base_dir / rules.paths.input_dir / class_key
    if not class_input_dir.is_dir():
        print(cli_messages.INPUT_DIR_NOT_FOUND.format(path=class_input_dir), file=sys.stderr)
        return 1

    sheet_paths = sorted(
        p for p in class_input_dir.glob("*.xlsx") if not is_temp_office_file(p)
    )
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
    catalog, catalog_changes = sync_courses_catalog_from_sheets(catalog_path, parsed_sheets)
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
                    f"(bạn có thể chỉnh nhóm hk1/hk2/no_gpa trong {rules.paths.classes_dir}/{class_key}.toml)."
                )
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
    return 0


def handle_extract_example(*, class_key: str, root_dir: Path | None = None) -> int:
    """Extract course credits from output_example/ and report conflicts vs courses.toml."""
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

    chosen_file = files[0] if len(files) == 1 else Path(fzf_select_one([str(p) for p in files], prompt="Chọn file mẫu: "))
    extracted = extract_example_credits(chosen_file, credit_label_regex=rules.output_example.credit_label_regex)
    catalog_path = base_dir / rules.paths.courses_catalog
    catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}
    conflicts = detect_credit_conflicts(extracted, catalog)

    print(f"Đã trích {len(extracted)} môn từ '{chosen_file.name}':")
    for item in extracted:
        print(f"  - {item.raw_name}: ĐVHT={item.credits}")
    if conflicts:
        print(f"Phát hiện {len(conflicts)} môn lệch ĐVHT so với courses.toml:")
        for c in conflicts:
            print(f"  * {c.course_code}: mẫu={c.example_credits}, catalog={c.catalog_credits}")
        if catalog_path.exists() and gum_confirm("Cập nhật các giá trị ĐVHT từ file mẫu vào courses.toml?"):
            for c in conflicts:
                catalog[c.course_code].credits = c.example_credits
            save_courses_catalog(catalog_path, catalog)
            print("Đã cập nhật config/courses.toml.")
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
) -> Path:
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
                    f"(bạn có thể chỉnh nhóm hk1/hk2/no_gpa trong {rules.paths.classes_dir}/{class_key}.toml)."
                )
        else:
            class_cfg = load_class_config(class_config_path)

        roster_ids: set[str] | None = None
        if class_cfg.filter_by_roster:
            roster_rows = _load_optional_roster(base_dir / rules.paths.input_dir / class_key)
            roster_ids = {row.student_id for row in roster_rows}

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
    return output_path


def handle_all(
    *,
    class_key: str,
    mode_override: str | None = None,
    root_dir: Path | None = None,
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
        handle_extract_example(class_key=class_key, root_dir=root_dir)
    handle_check(class_key=class_key, root_dir=root_dir, prompt_override=False)
    handle_export(class_key=class_key, mode_override=mode_override, root_dir=root_dir)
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


def _load_class_courses_union(root_dir: Path, rules, class_key: str) -> list[tuple[str, str]]:
    """Return ordered (course_code, display_name) union of class TOML and SQLite DB courses."""
    catalog_path = root_dir / rules.paths.courses_catalog
    catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}

    ordered_codes: list[str] = []
    seen: set[str] = set()
    db_names: dict[str, str] = {}

    class_cfg_path = root_dir / rules.paths.classes_dir / f"{class_key}.toml"
    if class_cfg_path.exists():
        class_cfg = load_class_config(class_cfg_path)
        for code in [*class_cfg.hk1, *class_cfg.hk2, *class_cfg.no_gpa]:
            if code not in seen:
                seen.add(code)
                ordered_codes.append(code)

    db_path = resolve_db_path(rules, class_key, root_dir=root_dir)
    if db_path.exists():
        conn = connect_database(db_path)
        try:
            for code, row in sorted(list_courses(conn).items()):
                db_names[code] = str(row["display_name"] or code)
                if code not in seen:
                    seen.add(code)
                    ordered_codes.append(code)
        finally:
            conn.close()

    result: list[tuple[str, str]] = []
    for code in ordered_codes:
        if code in catalog:
            name = catalog[code].display_name
        elif code in db_names:
            name = db_names[code]
        else:
            name = code
        result.append((code, name))
    return result


def handle_courses(
    *,
    class_key: str,
    course_code: str | None = None,
    score_type: str | None = None,
    pass_threshold_raw: str | None = None,
    root_dir: Path | None = None,
) -> int:
    """Configure shared per-course score_type and pass_threshold (interactive or non-interactive)."""
    base_dir = root_dir if root_dir is not None else Path.cwd()
    rules = load_rules_config(base_dir / "config" / "rules.toml")
    catalog_path = base_dir / rules.paths.courses_catalog
    default_threshold = rules.gpa.pass_threshold

    if course_code is not None or score_type is not None or pass_threshold_raw is not None:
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
        updated = update_course_settings(
            catalog_path,
            course_code,
            score_type=score_type,
            pass_threshold=threshold_val,
            update_threshold=update_threshold,
            fallback_name=course_code,
        )
        print(
            cli_messages.COURSES_UPDATED.format(
                code=updated.course_code,
                score_type_label=cli_messages.COURSES_SCORE_TYPE_LABELS[updated.score_type],
                threshold_label=_format_threshold_label(updated.pass_threshold, default_threshold),
            )
        )
        return 0

    class_courses = _load_class_courses_union(base_dir, rules, class_key)
    if not class_courses:
        print(cli_messages.COURSES_NO_COURSES_FOUND.format(class_key=class_key))
        return 0

    while True:
        catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}
        list_items: list[str] = []
        name_by_code: dict[str, str] = {}
        for code, display_name in class_courses:
            name_by_code[code] = display_name
            entry = catalog.get(code)
            cur_type = entry.score_type if entry else "numeric"
            cur_thr = entry.pass_threshold if entry else None
            short_type = "numeric (tính TBC)" if cur_type == "numeric" else "pass_fail (Đ/KĐ)"
            thr_str = _format_threshold_label(cur_thr, default_threshold)
            list_items.append(f"{code}\t{display_name} | {short_type} | Đạt >= {thr_str}")
        list_items.append(cli_messages.COURSES_BACK_TO_MAIN)

        try:
            picked_line = fzf_select_one(
                list_items,
                prompt="Chọn môn > ",
                header=cli_messages.COURSES_LIST_HEADER.format(class_key=class_key),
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
            cur_type_label = cli_messages.COURSES_SCORE_TYPE_LABELS[cur_type]
            cur_thr_label = _format_threshold_label(cur_thr, default_threshold)

            detail_items = [
                cli_messages.COURSES_OPT_SCORE_TYPE_FMT.format(label=cur_type_label),
                cli_messages.COURSES_OPT_THRESHOLD_FMT.format(label=cur_thr_label),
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
                    updated = update_course_settings(
                        catalog_path,
                        picked_code,
                        score_type=new_type,
                        fallback_name=picked_name,
                    )
                    print(
                        cli_messages.COURSES_UPDATED.format(
                            code=updated.course_code,
                            score_type_label=cli_messages.COURSES_SCORE_TYPE_LABELS[updated.score_type],
                            threshold_label=_format_threshold_label(
                                updated.pass_threshold, default_threshold
                            ),
                        )
                    )
            elif opt_key == "pass_threshold":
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
                print(
                    cli_messages.COURSES_UPDATED.format(
                        code=updated.course_code,
                        score_type_label=cli_messages.COURSES_SCORE_TYPE_LABELS[updated.score_type],
                        threshold_label=_format_threshold_label(
                            updated.pass_threshold, default_threshold
                        ),
                    )
                )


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
                cli_messages.MENU_EXIT,
            )
        ]
        action_line = fzf_select_one(
            menu_items,
            prompt="GradeFlow > ",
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
        if not classes:
            print(cli_messages.NO_CLASSES_FOUND.format(path=root_dir / rules.paths.input_dir))
            return 1

        class_key = fzf_select_one(classes, prompt="Chọn lớp > ", root_dir=root_dir)
        if action == "all":
            mode_line = fzf_select_one(
                [cli_messages.EXPORT_MODE_VALUES, cli_messages.EXPORT_MODE_FORMULA],
                prompt="Chế độ xuất > ",
                preview_cmd=_build_dict_preview_cmd("EXPORT_MODE_PREVIEWS"),
                root_dir=root_dir,
            )
            mode = mode_line.split("\t", 1)[0].strip()
            return handle_all(class_key=class_key, mode_override=mode, root_dir=root_dir)
        if action == "import":
            return handle_import(class_key=class_key, root_dir=root_dir)
        if action == "extract-example":
            return handle_extract_example(class_key=class_key, root_dir=root_dir)
        if action == "check":
            return handle_check(class_key=class_key, root_dir=root_dir)
        if action == "export":
            mode_line = fzf_select_one(
                [cli_messages.EXPORT_MODE_VALUES, cli_messages.EXPORT_MODE_FORMULA],
                prompt="Chế độ xuất > ",
                preview_cmd=_build_dict_preview_cmd("EXPORT_MODE_PREVIEWS"),
                root_dir=root_dir,
            )
            mode = mode_line.split("\t", 1)[0].strip()
            handle_export(class_key=class_key, mode_override=mode, root_dir=root_dir)
            return 0
        if action == "courses":
            handle_courses(class_key=class_key, root_dir=root_dir)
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
            return handle_all(class_key=args.class_key, mode_override=args.mode)
        if args.command == "import":
            return handle_import(class_key=args.class_key)
        if args.command == "extract-example":
            return handle_extract_example(class_key=args.class_key)
        if args.command == "check":
            return handle_check(class_key=args.class_key)
        if args.command == "export":
            handle_export(class_key=args.class_key, mode_override=args.mode)
            return 0
        if args.command == "courses":
            return handle_courses(
                class_key=args.class_key,
                course_code=args.course,
                score_type=args.score_type,
                pass_threshold_raw=args.pass_threshold,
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
