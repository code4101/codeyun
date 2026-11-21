"""One-time conversion of separate stage and progress fields."""
from backend.core.notes.progress import normalize_completion_progress_expr


def migrate_note_progress_expression(stage: str | None, value: str | None) -> str | None:
    expr = normalize_completion_progress_expr(value)
    stage = (stage or "idea").strip().lower()
    if expr in {"0", "-0"}:
        # These were numeric zero before the new editor assigned them a meaning.
        expr = f"{expr}%"
    if stage == "delete":
        return f"{expr}x" if expr and not expr.lower().endswith("x") else expr or "x"
    if expr:
        return expr
    return {"todo": "-0", "doing": "0", "done": "100%", "predone": "100%"}.get(stage)
