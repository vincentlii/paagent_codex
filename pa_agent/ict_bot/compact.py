"""Lossless JSON record tables; a representation change, never a summary."""

from pa_agent.ict_bot.paging import canonical


def compact_value(value):
    if isinstance(value, dict):
        return {"type": "object", "fields": {k: compact_value(v) for k, v in value.items()}}
    if isinstance(value, list):
        ordinary = {"type": "array", "items": [compact_value(v) for v in value]}
        if value and all(isinstance(row, dict) and row.keys() == value[0].keys() for row in value):
            columns = sorted(value[0])
            constants = {
                k: compact_value(value[0][k])
                for k in columns
                if all(canonical(row[k]) == canonical(value[0][k]) for row in value)
            }
            variable = [k for k in columns if k not in constants]
            table = {
                "type": "table",
                "columns": variable,
                "constants": constants,
                "rows": [[compact_value(row[k]) for k in variable] for row in value],
            }
            if len(canonical(table)) < len(canonical(ordinary)):
                return table
        return ordinary
    return value


def expand_value(node):
    if not isinstance(node, dict):
        return node
    kind = node.get("type")
    if kind == "object":
        return {k: expand_value(v) for k, v in node["fields"].items()}
    if kind == "array":
        return [expand_value(v) for v in node["items"]]
    if kind == "table":
        columns = node["columns"]
        constants = node["constants"]
        if len(set(columns)) != len(columns) or set(columns) & constants.keys():
            raise ValueError("invalid table field identities")
        result = []
        for row in node["rows"]:
            if len(row) != len(columns):
                raise ValueError("table row width differs from columns")
            result.append(
                {
                    **{k: expand_value(v) for k, v in constants.items()},
                    **{k: expand_value(v) for k, v in zip(columns, row, strict=True)},
                }
            )
        return result
    raise ValueError("unknown compact representation")
