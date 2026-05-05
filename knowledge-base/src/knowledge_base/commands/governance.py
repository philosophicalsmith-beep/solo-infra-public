"""CKR governance policy CLI — preview and apply policy evaluations."""

from services.app.knowledge_pipeline.ko_governance_policy import (
    format_apply_report,
    format_preview_report,
)


def register_parsers(subparsers) -> None:
    preview_parser = subparsers.add_parser(
        "ckr-governance-preview",
        help="预览 B1 KO 治理策略效果 (dry-run, 不写库)",
    )
    preview_parser.add_argument(
        "--sample-limit",
        type=int,
        default=5,
        help="每类显示多少条样本 (默认 5)",
    )

    apply_parser = subparsers.add_parser(
        "ckr-governance-apply",
        help="应用 B1 KO 治理策略 (真写入 governance_status)",
    )
    apply_parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="最多处理多少条候选 KO (默认 50, safety cap)",
    )
    apply_parser.add_argument(
        "--reviewed-by",
        type=str,
        default="operator",
        help="操作者标识 (默认 operator)",
    )


def run_cli(args, *, handlers, conn, collection, config, build_filters) -> bool:
    del collection, config, build_filters
    if args.command == "ckr-governance-preview":
        report = handlers.handle_ckr_governance_preview(
            conn=conn,
            sample_limit=args.sample_limit,
        )
        print(format_preview_report(report))
        return True
    if args.command == "ckr-governance-apply":
        report = handlers.handle_ckr_governance_apply(
            conn=conn,
            limit=args.limit,
            reviewed_by=args.reviewed_by,
        )
        print(format_apply_report(report))
        return True
    return False
