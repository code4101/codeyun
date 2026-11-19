"""Evaluate sheet formulas and render a textual grid for exports and maintenance."""
from __future__ import annotations

import re
from backend.core.notes.sheet_document import (
    _coerce_formula_number,
    _excel_column_index,
    _extract_document_grid_rows,
    _normalize_sheet_row,
    is_formula_expression as _is_formula_expression,
    normalize_document_data_start_row as _normalize_document_data_start_row,
)
from datetime import (
    date,
    datetime,
)
from math import floor
from sqlmodel import func
from typing import Any


FORMULA_DEFINED_NAME_CACHE_KEY = (-1, -1)


FORMULA_CELL_REFERENCE_ONLY_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")


def _parse_table_formula_cell_reference(value: str) -> tuple[int, int] | None:
    match = FORMULA_CELL_REFERENCE_ONLY_RE.fullmatch(value.strip())
    if not match:
        return None
    column_index = _excel_column_index(match.group(1))
    row_number = int(match.group(2))
    if column_index is None or row_number < 1:
        return None
    return row_number - 1, column_index


def _split_formula_top_level(value: str, separator: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    in_string = False
    index = 0
    while index < len(value):
        char = value[index]
        if char == '"':
            current.append(char)
            if in_string and index + 1 < len(value) and value[index + 1] == '"':
                current.append(value[index + 1])
                index += 2
                continue
            in_string = not in_string
            index += 1
            continue
        if not in_string:
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(depth - 1, 0)
            elif char == separator and depth == 0:
                parts.append("".join(current).strip())
                current = []
                index += 1
                continue
        current.append(char)
        index += 1
    parts.append("".join(current).strip())
    return parts


def _split_formula_top_level_operators(value: str, operators: set[str]) -> tuple[list[str], list[str]]:
    parts: list[str] = []
    found_operators: list[str] = []
    current: list[str] = []
    depth = 0
    in_string = False
    for index, char in enumerate(value):
        if char == '"':
            in_string = not in_string
        if not in_string:
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(depth - 1, 0)
            elif char in operators and depth == 0 and current:
                if char in "+-":
                    previous = value[index - 1] if index > 0 else ""
                    if previous in "+-*/(":
                        current.append(char)
                        continue
                parts.append("".join(current).strip())
                found_operators.append(char)
                current = []
                continue
        current.append(char)
    if found_operators:
        parts.append("".join(current).strip())
    return parts, found_operators


def _strip_formula_outer_parentheses(value: str) -> str:
    text = value.strip()
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        in_string = False
        balanced_outer = True
        for index, char in enumerate(text):
            if char == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and index != len(text) - 1:
                    balanced_outer = False
                    break
        if not balanced_outer or depth != 0:
            return text
        text = text[1:-1].strip()
    return text


def _split_formula_args(value: str) -> list[str]:
    return _split_formula_top_level(value, ",")


def _parse_formula_function(value: str) -> tuple[str, list[str]] | None:
    match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*$", value, re.S)
    if not match:
        return None
    return match.group(1).upper(), _split_formula_args(match.group(2))


def _format_formula_number(value: float) -> int | float:
    rounded = round(value)
    if abs(value - rounded) < 1e-9:
        return int(rounded)
    return value


def _parse_formula_string_literal(value: str) -> str | None:
    text = value.strip()
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        return None
    return text[1:-1].replace('""', '"')


def _parse_table_formula_range_reference(value: str) -> tuple[int, int, int, int] | None:
    match = re.match(
        r"^\s*\$?([A-Za-z]{1,3})\$?(\d+)\s*:\s*\$?([A-Za-z]{1,3})\$?(\d+)\s*$",
        value,
    )
    if not match:
        return None
    start_column = _excel_column_index(match.group(1))
    end_column = _excel_column_index(match.group(3))
    if start_column is None or end_column is None:
        return None
    start_row = int(match.group(2)) - 1
    end_row = int(match.group(4)) - 1
    return (
        min(start_row, end_row),
        min(start_column, end_column),
        max(start_row, end_row),
        max(start_column, end_column),
    )


def _get_formula_defined_name_cache(cache: dict[tuple[int, int], Any]) -> dict[str, Any]:
    value = cache.get(FORMULA_DEFINED_NAME_CACHE_KEY)
    if isinstance(value, dict):
        return value
    value = {}
    cache[FORMULA_DEFINED_NAME_CACHE_KEY] = value
    return value


def _get_formula_grid_cell(
    grid_rows: list[list[Any]],
    row_index: int,
    column_index: int,
    cache: dict[tuple[int, int], Any],
    defined_names: dict[str, str] | None = None,
) -> Any:
    if row_index < 0 or column_index < 0 or row_index >= len(grid_rows):
        return ""
    row = grid_rows[row_index]
    if column_index >= len(row):
        return ""
    return _evaluate_table_formula_text_value(
        row[column_index],
        grid_rows=grid_rows,
        row_index=row_index,
        column_index=column_index,
        cache=cache,
        defined_names=defined_names,
    )


def _get_formula_grid_range(
    grid_rows: list[list[Any]],
    range_ref: tuple[int, int, int, int],
    cache: dict[tuple[int, int], Any],
    defined_names: dict[str, str] | None = None,
) -> list[Any]:
    start_row, start_col, end_row, end_col = range_ref
    values: list[Any] = []
    for row_index in range(start_row, end_row + 1):
        for column_index in range(start_col, end_col + 1):
            values.append(_get_formula_grid_cell(grid_rows, row_index, column_index, cache, defined_names))
    return values


def _evaluate_formula_comparison(
    expr: str,
    *,
    grid_rows: list[list[Any]],
    cache: dict[tuple[int, int], Any],
    defined_names: dict[str, str] | None = None,
    name_stack: tuple[str, ...] = (),
) -> bool | None:
    text = expr.strip()
    in_string = False
    depth = 0
    operators = (">=", "<=", "<>", "=", ">", "<")
    index = 0
    while index < len(text):
        char = text[index]
        if char == '"':
            in_string = not in_string
            index += 1
            continue
        if in_string:
            index += 1
            continue
        if char == "(":
            depth += 1
            index += 1
            continue
        if char == ")":
            depth = max(depth - 1, 0)
            index += 1
            continue
        if depth == 0:
            for operator in operators:
                if text.startswith(operator, index):
                    left = _evaluate_table_formula_expr(
                        text[:index],
                        grid_rows=grid_rows,
                        cache=cache,
                        defined_names=defined_names,
                        name_stack=name_stack,
                    )
                    right = _evaluate_table_formula_expr(
                        text[index + len(operator):],
                        grid_rows=grid_rows,
                        cache=cache,
                        defined_names=defined_names,
                        name_stack=name_stack,
                    )
                    left_number = _coerce_formula_number(left)
                    right_number = _coerce_formula_number(right)
                    if left_number is not None and right_number is not None:
                        left_value: Any = left_number
                        right_value: Any = right_number
                    else:
                        left_value = str(left or "")
                        right_value = str(right or "")
                    if operator == ">=":
                        return left_value >= right_value
                    if operator == "<=":
                        return left_value <= right_value
                    if operator == "<>":
                        return left_value != right_value
                    if operator == "=":
                        return left_value == right_value
                    if operator == ">":
                        return left_value > right_value
                    if operator == "<":
                        return left_value < right_value
        index += 1
    return None


def _evaluate_formula_arithmetic(
    expr: str,
    *,
    grid_rows: list[list[Any]],
    cache: dict[tuple[int, int], Any],
    defined_names: dict[str, str] | None = None,
    name_stack: tuple[str, ...] = (),
) -> Any | None:
    terms, operators = _split_formula_top_level_operators(expr, {"+", "-"})
    if operators:
        first = _evaluate_table_formula_expr(
            terms[0],
            grid_rows=grid_rows,
            cache=cache,
            defined_names=defined_names,
            name_stack=name_stack,
        )
        result = _coerce_formula_number(first)
        if result is None:
            return None
        for operator, term in zip(operators, terms[1:]):
            value = _evaluate_table_formula_expr(
                term,
                grid_rows=grid_rows,
                cache=cache,
                defined_names=defined_names,
                name_stack=name_stack,
            )
            number = _coerce_formula_number(value)
            if number is None:
                return None
            result = result + number if operator == "+" else result - number
        return _format_formula_number(result)

    multiply_parts, multiply_operators = _split_formula_top_level_operators(expr, {"*", "/"})
    if multiply_operators:
        first = _evaluate_table_formula_expr(
            multiply_parts[0],
            grid_rows=grid_rows,
            cache=cache,
            defined_names=defined_names,
            name_stack=name_stack,
        )
        result = _coerce_formula_number(first)
        if result is None:
            return None
        for operator, part in zip(multiply_operators, multiply_parts[1:]):
            value = _evaluate_table_formula_expr(
                part,
                grid_rows=grid_rows,
                cache=cache,
                defined_names=defined_names,
                name_stack=name_stack,
            )
            number = _coerce_formula_number(value)
            if number is None:
                return None
            if operator == "*":
                result *= number
            else:
                if number == 0:
                    return None
                result /= number
        return _format_formula_number(result)
    return None


def _evaluate_table_formula_expr(
    expr: str,
    *,
    grid_rows: list[list[Any]],
    cache: dict[tuple[int, int], Any],
    defined_names: dict[str, str] | None = None,
    name_stack: tuple[str, ...] = (),
) -> Any:
    text = _strip_formula_outer_parentheses(expr)
    if not text:
        return ""

    concat_parts = _split_formula_top_level(text, "&")
    if len(concat_parts) > 1:
        return "".join(str(_evaluate_table_formula_expr(
            part,
            grid_rows=grid_rows,
            cache=cache,
            defined_names=defined_names,
            name_stack=name_stack,
        )) for part in concat_parts)

    literal = _parse_formula_string_literal(text)
    if literal is not None:
        return literal

    upper = text.upper()
    if upper in {"TRUE", "TRUE()"}:
        return True
    if upper in {"FALSE", "FALSE()"}:
        return False
    if upper == "TODAY()":
        return date.today()
    if upper == "NOW()":
        return datetime.now()

    cell_ref = _parse_table_formula_cell_reference(text)
    if cell_ref is not None:
        return _get_formula_grid_cell(grid_rows, cell_ref[0], cell_ref[1], cache, defined_names)

    range_ref = _parse_table_formula_range_reference(text)
    if range_ref is not None:
        return _get_formula_grid_range(grid_rows, range_ref, cache, defined_names)

    try:
        numeric = float(text)
    except ValueError:
        numeric = None
    if numeric is not None:
        return _format_formula_number(numeric)

    name_key = text.lower()
    if defined_names and name_key in defined_names and name_key not in name_stack:
        name_cache = _get_formula_defined_name_cache(cache)
        if name_key in name_cache:
            return name_cache[name_key]
        name_formula = defined_names[name_key]
        result = _evaluate_table_formula_expr(
            name_formula[1:] if name_formula.startswith("=") else name_formula,
            grid_rows=grid_rows,
            cache=cache,
            defined_names=defined_names,
            name_stack=(*name_stack, name_key),
        )
        name_cache[name_key] = result
        return result

    comparison = _evaluate_formula_comparison(
        text,
        grid_rows=grid_rows,
        cache=cache,
        defined_names=defined_names,
        name_stack=name_stack,
    )
    if comparison is not None:
        return comparison

    arithmetic = _evaluate_formula_arithmetic(
        text,
        grid_rows=grid_rows,
        cache=cache,
        defined_names=defined_names,
        name_stack=name_stack,
    )
    if arithmetic is not None:
        return arithmetic

    func = _parse_formula_function(text)
    if func is not None:
        name, args = func
        if name == "IF" and len(args) >= 2:
            condition = bool(_evaluate_table_formula_expr(
                args[0],
                grid_rows=grid_rows,
                cache=cache,
                defined_names=defined_names,
                name_stack=name_stack,
            ))
            return _evaluate_table_formula_expr(
                args[1] if condition else (args[2] if len(args) > 2 else ""),
                grid_rows=grid_rows,
                cache=cache,
                defined_names=defined_names,
                name_stack=name_stack,
            )
        if name == "IFERROR" and args:
            try:
                return _evaluate_table_formula_expr(
                    args[0],
                    grid_rows=grid_rows,
                    cache=cache,
                    defined_names=defined_names,
                    name_stack=name_stack,
                )
            except Exception:
                return _evaluate_table_formula_expr(
                    args[1] if len(args) > 1 else "",
                    grid_rows=grid_rows,
                    cache=cache,
                    defined_names=defined_names,
                    name_stack=name_stack,
                )
        if name == "AND":
            return all(bool(_evaluate_table_formula_expr(
                arg,
                grid_rows=grid_rows,
                cache=cache,
                defined_names=defined_names,
                name_stack=name_stack,
            )) for arg in args)
        if name == "OR":
            return any(bool(_evaluate_table_formula_expr(
                arg,
                grid_rows=grid_rows,
                cache=cache,
                defined_names=defined_names,
                name_stack=name_stack,
            )) for arg in args)
        if name == "LEN" and args:
            return len(str(_evaluate_table_formula_expr(
                args[0],
                grid_rows=grid_rows,
                cache=cache,
                defined_names=defined_names,
                name_stack=name_stack,
            ) or ""))
        if name == "INT" and args:
            value = _evaluate_table_formula_expr(args[0], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
            number = _coerce_formula_number(value)
            return floor(number) if number is not None else text
        if name == "VALUE" and args:
            value = _evaluate_table_formula_expr(args[0], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
            number = _coerce_formula_number(value)
            return _format_formula_number(number) if number is not None else text
        if name == "DATE" and len(args) >= 3:
            year = int(_coerce_formula_number(_evaluate_table_formula_expr(args[0], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)) or 0)
            month = int(_coerce_formula_number(_evaluate_table_formula_expr(args[1], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)) or 0)
            day = int(_coerce_formula_number(_evaluate_table_formula_expr(args[2], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)) or 0)
            return date(year, month, day)
        if name in {"TEXTJOIN", "TEXTJOIN_COMPAT"} and len(args) >= 3:
            delimiter = str(_evaluate_table_formula_expr(args[0], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack))
            ignore_empty = bool(_evaluate_table_formula_expr(args[1], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack))
            values = [
                _evaluate_table_formula_expr(arg, grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
                for arg in args[2:]
            ]
            parts = [str(value) for value in values if not ignore_empty or str(value) != ""]
            return delimiter.join(parts)
        if name in {"DATEDIF", "DATEDIF_COMPAT"} and len(args) >= 3:
            start_value = _evaluate_table_formula_expr(args[0], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
            end_value = _evaluate_table_formula_expr(args[1], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
            unit = str(_evaluate_table_formula_expr(args[2], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)).lower()
            start_date = date.fromisoformat(str(start_value))
            if isinstance(end_value, date):
                end_date = end_value
            else:
                end_date = date.fromisoformat(str(end_value))
            if unit == "d":
                return (end_date - start_date).days
            return text
        if name == "COUNTIF" and len(args) >= 2:
            values = _evaluate_table_formula_expr(args[0], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
            pattern = str(_evaluate_table_formula_expr(args[1], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack))
            needle = pattern.strip("*")
            if not isinstance(values, list):
                values = [values]
            if pattern.startswith("*") and pattern.endswith("*"):
                return sum(1 for value in values if needle in str(value or ""))
            return sum(1 for value in values if str(value or "") == pattern)
        if name in {"MIN", "MAX", "SUM"} and args:
            numbers: list[float] = []
            for arg in args:
                value = _evaluate_table_formula_expr(arg, grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
                values = value if isinstance(value, list) else [value]
                for item in values:
                    number = _coerce_formula_number(item)
                    if number is not None:
                        numbers.append(number)
            if not numbers:
                return 0
            if name == "MIN":
                return _format_formula_number(min(numbers))
            if name == "MAX":
                return _format_formula_number(max(numbers))
            return _format_formula_number(sum(numbers))
        if name == "SWITCH" and len(args) >= 3:
            target = _evaluate_table_formula_expr(args[0], grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
            pairs = args[1:]
            default_value = None
            if len(pairs) % 2 == 1:
                default_value = pairs[-1]
                pairs = pairs[:-1]
            for condition_expr, value_expr in zip(pairs[0::2], pairs[1::2]):
                condition = _evaluate_table_formula_expr(condition_expr, grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
                if condition == target:
                    return _evaluate_table_formula_expr(value_expr, grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack)
            return _evaluate_table_formula_expr(default_value, grid_rows=grid_rows, cache=cache, defined_names=defined_names, name_stack=name_stack) if default_value is not None else ""

    return text


def _evaluate_table_formula_text_value(
    value: Any,
    *,
    grid_rows: list[list[Any]],
    row_index: int,
    column_index: int,
    cache: dict[tuple[int, int], Any],
    defined_names: dict[str, str] | None = None,
) -> Any:
    if not _is_formula_expression(value):
        return value
    key = (row_index, column_index)
    if key in cache:
        return cache[key]
    cache[key] = ""
    try:
        result = _evaluate_table_formula_expr(
            str(value)[1:],
            grid_rows=grid_rows,
            cache=cache,
            defined_names=defined_names,
        )
    except Exception:
        result = value
    cache[key] = result
    return result


def _build_table_text_grid(
    normalized: dict[str, Any],
    *,
    columns: list[str],
    rows: list[Any],
    defined_names: dict[str, str] | None = None,
) -> list[list[Any]]:
    data_start_row = _normalize_document_data_start_row(normalized)
    raw_grid_rows = _extract_document_grid_rows(normalized)
    prefix_rows = raw_grid_rows[:data_start_row] if raw_grid_rows else [[""] * len(columns) for _ in range(data_start_row)]
    source_grid = [
        _normalize_sheet_row(row, len(columns))
        for row in [*prefix_rows, *rows]
    ]
    cache: dict[tuple[int, int], Any] = {}
    return [
        [
            _evaluate_table_formula_text_value(
                cell,
                grid_rows=source_grid,
                row_index=row_index,
                column_index=column_index,
                cache=cache,
                defined_names=defined_names,
            )
            for column_index, cell in enumerate(row)
        ]
        for row_index, row in enumerate(source_grid)
    ]
