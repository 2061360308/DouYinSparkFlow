"""消息模板的标准块模型、Jinja2 序列化与解析。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from jinja2 import Environment, TemplateSyntaxError, nodes

from core.msg_builder import (
    TemplateMessage,
    build_messages,
    expression_requires_network,
    render_expression_text,
)

FIELD_LABELS = {
    "friend": "好友",
    "remark": "备注",
    "nickname": "昵称",
    "douyin_id": "抖音号",
    "uid": "uid",
    "account_unique_id": "账号ID",
    "weekday": "星期",
    "date": "日期",
    "hour": "小时",
    "month": "月份",
}
FRIEND_FIELDS = {"friend", "remark", "nickname", "douyin_id", "uid"}
ACCOUNT_FIELDS = {"account_unique_id"}
WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
NOW_FIELDS = {"weekday", "date", "hour", "month"}
_ALLOWED_OPS = {
    "eq",
    "ne",
    "in",
    "not_in",
    "contains",
    "not_contains",
    "regex",
    "not_regex",
}


class TemplateModelError(ValueError):
    pass


def _literal(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _const(node) -> Any:
    if isinstance(node, nodes.Const):
        return node.value
    if isinstance(node, nodes.List):
        return [_const(item) for item in node.items]
    if isinstance(node, nodes.Tuple):
        return [_const(item) for item in node.items]
    if isinstance(node, nodes.Concat):
        return "".join(str(_const(item)) for item in node.nodes)
    if isinstance(node, nodes.BinExpr) and isinstance(node.op, nodes.Add):
        return _const(node.left) + _const(node.right)
    raise TemplateModelError("模板参数必须是固定值")


def _call_name(node) -> str:
    if not isinstance(node, nodes.Call):
        return ""
    target = node.node
    if isinstance(target, nodes.Name):
        return target.name
    if isinstance(target, nodes.Getattr):
        return target.attr
    return ""


def _call_kwargs(node) -> dict:
    result = {}
    for keyword in getattr(node, "kwargs", []) or []:
        key = getattr(keyword, "key", "")
        if key:
            result[key] = keyword.value
    return result


def _call_args(node) -> list:
    return list(getattr(node, "args", []) or [])


def _expr_source(node) -> str:
    if isinstance(node, nodes.Const):
        value = node.value
        if value is None:
            return "none"
        if value is True:
            return "true"
        if value is False:
            return "false"
        if isinstance(value, str):
            return _literal(value)
        return repr(value)
    if isinstance(node, nodes.Name):
        return node.name
    if isinstance(node, nodes.Concat):
        return " ~ ".join(f"({_expr_source(item)})" for item in node.nodes)
    if isinstance(node, nodes.BinExpr):
        if isinstance(node.op, nodes.Add):
            return f"({_expr_source(node.left)} + {_expr_source(node.right)})"
        raise TemplateModelError("不支持的表达式运算")
    if isinstance(node, nodes.Call):
        name = _expr_source(node.node)
        args = [_expr_source(item) for item in _call_args(node)]
        for keyword in getattr(node, "kwargs", []) or []:
            key = getattr(keyword, "key", "")
            if key:
                args.append(f"{key}={_expr_source(keyword.value)}")
        return f"{name}({', '.join(args)})"
    if isinstance(node, nodes.Getattr):
        return f"{_expr_source(node.node)}.{node.attr}"
    if isinstance(node, nodes.Filter):
        args = [_expr_source(item) for item in _call_args(node)]
        for keyword in getattr(node, "kwargs", []) or []:
            key = getattr(keyword, "key", "")
            if key:
                args.append(f"{key}={_expr_source(keyword.value)}")
        suffix = f"({', '.join(args)})" if args else ""
        return f"{_expr_source(node.node)} | {node.name}{suffix}"
    if isinstance(node, nodes.List):
        return "[" + ", ".join(_expr_source(item) for item in node.items) + "]"
    if isinstance(node, nodes.Tuple):
        return "(" + ", ".join(_expr_source(item) for item in node.items) + ")"
    if isinstance(node, nodes.Not):
        return f"not ({_expr_source(node.node)})"
    raise TemplateModelError("不支持的高级表达式")


def _is_blank_segments(segments: list[dict]) -> bool:
    return all(
        segment.get("type") == "text" and not str(segment.get("value") or "").strip()
        for segment in segments
    )


def _merge_text(segments: list[dict], value: str) -> None:
    if not value:
        return
    if segments and segments[-1].get("type") == "text":
        segments[-1]["value"] = str(segments[-1].get("value") or "") + value
    else:
        segments.append({"type": "text", "value": value})


def _split_legacy_api(segments: list[dict], value: str) -> None:
    parts = str(value or "").split("[API]")
    for index, part in enumerate(parts):
        _merge_text(segments, part)
        if index < len(parts) - 1:
            segments.append({"type": "expr", "value": "hitokoto()"})


def _text_segments(node) -> list[dict]:
    segments: list[dict] = []

    def add(item):
        if isinstance(item, nodes.Const):
            _split_legacy_api(segments, "" if item.value is None else str(item.value))
            return
        if isinstance(item, nodes.Concat):
            for child in item.nodes:
                add(child)
            return
        if isinstance(item, nodes.BinExpr) and isinstance(item.op, nodes.Add):
            add(item.left)
            add(item.right)
            return
        segments.append({"type": "expr", "value": _expr_source(item)})

    add(node)
    return segments


def _condition_field(node) -> str:
    if isinstance(node, nodes.Name) and node.name in FIELD_LABELS:
        return node.name
    if isinstance(node, nodes.Call) and _call_name(node) == "now":
        args = _call_args(node)
        if args:
            kind = str(_const(args[0]))
            if kind in NOW_FIELDS:
                return kind
    return ""


def _condition_values(node) -> list[str]:
    value = _const(node)
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def _invert_op(op: str) -> str:
    return {
        "eq": "ne",
        "ne": "eq",
        "in": "not_in",
        "not_in": "in",
        "contains": "not_contains",
        "not_contains": "contains",
        "regex": "not_regex",
        "not_regex": "regex",
    }.get(op, op)


def _condition_from_compare(node) -> list[dict]:
    if not isinstance(node, nodes.Compare):
        raise TemplateModelError("不支持的筛选表达式")
    results = []
    for operand in node.ops:
        left = node.expr
        op = str(getattr(operand, "op", ""))
        right = operand.expr
        field = _condition_field(left)
        values: list[str] = []
        mapped = ""
        if field and op in {"eq", "ne", "in", "notin"}:
            values = _condition_values(right)
            mapped = {"eq": "eq", "ne": "ne", "in": "in", "notin": "not_in"}[op]
        elif field and op in {"eq", "ne"}:
            values = _condition_values(right)
            mapped = op
        else:
            field = _condition_field(right)
            if field and op in {"in", "notin"}:
                values = _condition_values(left)
                mapped = "contains" if op == "in" else "not_contains"
        if not field or not values or mapped not in _ALLOWED_OPS:
            raise TemplateModelError("不支持的筛选条件")
        results.append(
            {
                "field": field,
                "op": mapped,
                "values": values,
            }
        )
    return results


def _condition_from_filter(node, invert=False) -> list[dict]:
    if not isinstance(node, nodes.Filter) or node.name != "match":
        raise TemplateModelError("不支持的筛选函数")
    field = _condition_field(node.node)
    args = _call_args(node)
    if not field or not args:
        raise TemplateModelError("不支持的筛选函数")
    values = _condition_values(args[0])
    return [
        {
            "field": field,
            "op": "not_regex" if invert else "regex",
            "values": values,
        }
    ]


def _parse_conditions(node) -> tuple[list[dict], str]:
    if isinstance(node, nodes.And):
        left, left_mode = _parse_conditions(node.left)
        right, right_mode = _parse_conditions(node.right)
        if left_mode != right_mode:
            raise TemplateModelError("暂不支持混合且/或条件")
        return left + right, left_mode
    if isinstance(node, nodes.Or):
        left, left_mode = _parse_conditions(node.left)
        right, right_mode = _parse_conditions(node.right)
        if left_mode != right_mode:
            raise TemplateModelError("暂不支持混合且/或条件")
        return left + right, "any"
    if isinstance(node, nodes.Compare):
        return _condition_from_compare(node), "all"
    if isinstance(node, nodes.Filter):
        return _condition_from_filter(node), "all"
    if isinstance(node, nodes.Not):
        inner = node.node
        if isinstance(inner, nodes.Filter):
            return _condition_from_filter(inner, invert=True), "all"
        if isinstance(inner, nodes.Compare):
            items = _condition_from_compare(inner)
            for item in items:
                item["op"] = _invert_op(item["op"])
            return items, "all"
    raise TemplateModelError("不支持的筛选条件")


def _message_block(node) -> dict | None:
    if not isinstance(node, nodes.Call):
        return None
    name = _call_name(node)
    if name not in {"text", "image", "video", "sticker"}:
        return None
    args = _call_args(node)
    kwargs = _call_kwargs(node)
    if name == "text":
        content = args[0] if args else kwargs.get("content")
        if content is None:
            segments = []
        else:
            segments = _text_segments(content)
        return {"type": "text", "segments": segments}
    if name == "image":
        path_node = args[0] if args else kwargs.get("path")
        if path_node is None:
            raise TemplateModelError("image 缺少 path")
        return {
            "type": "image",
            "path": str(_const(path_node)),
            "alt": str(_const(kwargs["alt"])) if "alt" in kwargs else "",
        }
    if name == "video":
        url_node = args[0] if args else kwargs.get("url")
        tags_node = kwargs.get("tags")
        tags = _const(tags_node) if tags_node is not None else []
        if isinstance(tags, str):
            tags = [item.strip() for item in re.split(r"[,，]", tags) if item.strip()]
        elif isinstance(tags, list):
            tags = [str(item) for item in tags if str(item).strip()]
        else:
            tags = []
        return {
            "type": "video",
            "url": str(_const(url_node)) if url_node is not None else "",
            "video_type": str(_const(kwargs["type"])) if "type" in kwargs else "",
            "tags": tags,
            "count": int(_const(kwargs["count"])) if "count" in kwargs else 1,
        }
    if name == "sticker":
        sticker_node = args[0] if args else kwargs.get("name")
        if sticker_node is None:
            raise TemplateModelError("sticker 缺少 name")
        return {
            "type": "sticker",
            "name": str(_const(sticker_node)),
            "category": str(_const(kwargs["category"])) if "category" in kwargs else "",
            "accessible_name": (
                str(_const(kwargs["accessible_name"]))
                if "accessible_name" in kwargs
                else str(_const(sticker_node))
            ),
            "fallback_index": (
                int(_const(kwargs["fallback_index"]))
                if "fallback_index" in kwargs and kwargs["fallback_index"] is not None
                else None
            ),
        }
    return None


def _parse_sequence(items, counter: list[int]) -> list[dict]:
    blocks: list[dict] = []
    pending: list[dict] = []

    def flush():
        nonlocal pending
        if pending and not _is_blank_segments(pending):
            blocks.append(
                {
                    "id": f"b{counter[0]}",
                    "type": "text",
                    "segments": pending,
                    "conditions": [],
                    "condition_mode": "all",
                }
            )
        pending = []

    for item in items:
        if isinstance(item, nodes.TemplateData):
            _split_legacy_api(pending, item.data)
            continue
        if isinstance(item, nodes.Output):
            for child in item.nodes:
                if isinstance(child, nodes.TemplateData):
                    _split_legacy_api(pending, child.data)
                    continue
                block = _message_block(child)
                if block is not None:
                    flush()
                    counter[0] += 1
                    block.update(
                        {
                            "id": f"b{counter[0]}",
                            "conditions": [],
                            "condition_mode": "all",
                        }
                    )
                    blocks.append(block)
                else:
                    pending.append({"type": "expr", "value": _expr_source(child)})
            continue
        if isinstance(item, nodes.If):
            flush()
            if item.elif_ or item.else_:
                raise TemplateModelError("暂不支持 elif/else")
            conditions, mode = _parse_conditions(item.test)
            inner = _parse_sequence(item.body, counter)
            if not inner:
                continue
            for block in inner:
                if block.get("conditions"):
                    raise TemplateModelError("暂不支持嵌套筛选")
                block["conditions"] = conditions
                block["condition_mode"] = mode
            blocks.extend(inner)
            continue
        raise TemplateModelError(f"不支持模板节点：{type(item).__name__}")
    flush()
    return blocks


def parse_template(template: str) -> dict:
    source = str(template or "")
    try:
        ast = Environment().parse(source)
        blocks = _parse_sequence(ast.body, [0])
    except (TemplateSyntaxError, TemplateModelError, ValueError) as exc:
        return {"ok": False, "blocks": [], "error": str(exc)}
    return {"ok": True, "blocks": blocks, "error": ""}


def _field_var(field: str) -> str:
    if field in {"weekday", "date", "hour", "month"}:
        return f"now({_literal(field)})"
    if field in FIELD_LABELS:
        return field
    raise TemplateModelError(f"未知筛选字段：{field}")


def condition_expression(condition: dict) -> str:
    field = str(condition.get("field") or "")
    op = str(condition.get("op") or "")
    values = [str(item) for item in condition.get("values") or [] if str(item).strip()]
    if not field or not values or op not in _ALLOWED_OPS:
        raise TemplateModelError("筛选条件不完整")
    var = _field_var(field)
    literals = [json.dumps(item, ensure_ascii=False) for item in values]
    if op in {"eq", "ne", "in", "not_in"}:
        if op == "eq" and len(values) == 1:
            return f"{var} == {literals[0]}"
        if op == "ne" and len(values) == 1:
            return f"{var} != {literals[0]}"
        if op in {"eq", "ne"}:
            base = f"{var} in [{', '.join(literals)}]"
            return base if op == "eq" else f"not ({base})"
        base = f"{var} in [{', '.join(literals)}]"
        return base if op == "in" else f"not ({base})"
    if op in {"contains", "not_contains"}:
        base = " or ".join(f"{literal} in {var}" for literal in literals)
        return base if op == "contains" else f"not ({base})"
    if op in {"regex", "not_regex"}:
        base = " or ".join(f"{var} | match({literal})" for literal in literals)
        return base if op == "regex" else f"not ({base})"
    raise TemplateModelError("未知筛选操作")


def block_condition_expression(block: dict) -> str:
    conditions = block.get("conditions") or []
    if not conditions:
        return ""
    parts = [f"({condition_expression(item)})" for item in conditions]
    operator = " or " if block.get("condition_mode") == "any" else " and "
    return operator.join(parts)


def _condition_summary(condition: dict) -> str:
    raw_field = str(condition.get("field") or "")
    field = FIELD_LABELS.get(raw_field, raw_field)
    op = str(condition.get("op") or "")
    values = [str(item) for item in condition.get("values") or [] if str(item).strip()]
    joined = "、".join(values)
    if raw_field in ACCOUNT_FIELDS:
        if op == "in":
            return f"指定账号：{joined}"
        if op == "not_in":
            return f"排除账号：{joined}"
        if op == "eq":
            return f"账号为：{joined}"
        if op == "ne":
            return f"账号不为：{joined}"
    if raw_field in FRIEND_FIELDS:
        if op == "in":
            return f"可见好友：{joined}"
        if op == "not_in":
            return f"不可见好友：{joined}"
        if op == "eq":
            return f"仅当{field}为：{joined}"
        if op == "ne":
            return f"{field}不为：{joined}"
        if op == "contains":
            return f"{field}包含：{joined}"
        if op == "not_contains":
            return f"{field}不包含：{joined}"
        if op == "regex":
            return f"{field}匹配：{joined}"
        if op == "not_regex":
            return f"{field}不匹配：{joined}"
    if raw_field == "weekday":
        return f"{'仅在' if op == 'in' else '不在'}：{joined}"
    if raw_field in {"date", "hour", "month"}:
        if op == "eq":
            return f"{field}等于：{joined}"
        if op == "ne":
            return f"{field}不等于：{joined}"
        return f"{'仅在' if op == 'in' else '不在'}{field}：{joined}"
    return f"{field}：{joined}"


def condition_summary(block: dict) -> str:
    conditions = block.get("conditions") or []
    if not conditions:
        return ""
    parts = [_condition_summary(item) for item in conditions]
    operator = " 或 " if block.get("condition_mode") == "any" else " 且 "
    return operator.join(parts)


def _text_expression(segments: list[dict]) -> str:
    parts = []
    for segment in segments:
        kind = segment.get("type")
        value = segment.get("value")
        if kind == "text":
            if value:
                parts.append(_literal(value))
        elif kind == "expr":
            expr = str(value or "").strip()
            if expr.startswith("{{") and expr.endswith("}}"):
                expr = expr[2:-2].strip()
            if expr:
                parts.append(f"({expr})")
    if not parts:
        raise TemplateModelError("文本消息为空")
    return " ~ ".join(parts)


def block_template(block: dict, with_conditions: bool = True) -> str:
    block_type = str(block.get("type") or "")
    if block_type == "text":
        body = f"{{{{ text({_text_expression(block.get('segments') or [])}, strip=False) }}}}"
    elif block_type == "image":
        path = str(block.get("path") or "").strip()
        if not path:
            raise TemplateModelError("图片消息缺少 path")
        alt = str(block.get("alt") or "")
        body = f"{{{{ image(path={_literal(path)}, alt={_literal(alt)}) }}}}"
    elif block_type == "video":
        url = str(block.get("url") or "").strip()
        video_type = str(block.get("video_type") or "")
        tags = block.get("tags") or []
        if isinstance(tags, str):
            tags = [item.strip() for item in re.split(r"[,，]", tags) if item.strip()]
        tag_text = ",".join(str(item) for item in tags if str(item).strip())
        count = max(1, min(10, int(block.get("count") or 1)))
        body = (
            f"{{{{ video(url={_literal(url)}, type={_literal(video_type)}, "
            f"tags={_literal(tag_text)}, count={count}) }}}}"
        )
    elif block_type == "sticker":
        name = str(block.get("name") or "").strip()
        if not name:
            raise TemplateModelError("表情消息缺少名称")
        category = str(block.get("category") or "")
        body = f"{{{{ sticker({_literal(name)}, category={_literal(category)}) }}}}"
    else:
        raise TemplateModelError(f"未知消息类型：{block_type}")
    condition = block_condition_expression(block) if with_conditions else ""
    if condition:
        return f"{{% if {condition} %}}\n{body}\n{{% endif %}}"
    return body


def serialize_blocks(blocks: list[dict]) -> str:
    lines = []
    for block in blocks or []:
        lines.append(block_template(block, with_conditions=True))
    return "\n".join(lines)


def _message_dict(
    message: TemplateMessage,
    block: dict | None = None,
    prefix: str = "",
) -> dict:
    data = {"kind": message.kind}
    if message.kind == "text":
        data["text"] = message.content
    elif message.kind == "image":
        data["path"] = message.path
        data["url"] = message.url
        data["alt"] = str(message.meta.get("alt") or "")
        data["source"] = str(message.meta.get("source") or "")
    elif message.kind == "video":
        data["url"] = message.url
        data["video_type"] = message.video_type
        data["tags"] = list(message.tags)
        data["count"] = int(message.meta.get("count") or 1)
    elif message.kind == "sticker":
        data["name"] = message.content
        data["category"] = str(message.meta.get("category") or "")
        data["accessible_name"] = str(message.meta.get("accessible_name") or message.content)
        data["fallback_index"] = message.meta.get("fallback_index")
    if block is not None:
        data["conditions"] = list(block.get("conditions") or [])
        data["condition_mode"] = str(block.get("condition_mode") or "all")
        data["condition_summary"] = condition_summary(block)
        try:
            data["condition_expression"] = block_condition_expression(block)
        except TemplateModelError:
            data["condition_expression"] = ""
    if prefix:
        data["key"] = prefix
    return data


def _render_text_parts(
    block: dict,
    context: dict,
    now,
    hitokoto_text=None,
    news_text=None,
    weather_text=None,
) -> list[dict]:
    parts: list[dict] = []
    for segment in block.get("segments") or []:
        kind = str(segment.get("type") or "")
        value = segment.get("value")
        if kind == "text":
            text = "" if value is None else str(value)
            if text:
                parts.append({"type": "text", "text": text})
        elif kind == "expr":
            expr = str(value or "").strip()
            if expr.startswith("{{") and expr.endswith("}}"):
                expr = expr[2:-2].strip()
            if not expr:
                continue
            output = render_expression_text(
                expr,
                context=context,
                now=now,
                hitokoto_value=hitokoto_text,
                news_value=news_text,
                weather_value=weather_text,
            )
            part = {"type": "expr", "expr": expr, "text": output}
            if expression_requires_network(expr):
                part["network"] = True
            parts.append(part)
    return parts


def _render_block(
    block: dict,
    context: dict,
    now,
    hitokoto_text=None,
    news_text=None,
    weather_text=None,
    apply_conditions=False,
    diagnostics=None,
) -> list[dict]:
    template = block_template(block, with_conditions=apply_conditions)
    messages = build_messages(
        template=template,
        context=context,
        now=now,
        max_messages=1,
        download_images=False,
        hitokoto_value=hitokoto_text,
        news_value=news_text,
        weather_value=weather_text,
        diagnostics=diagnostics,
    )
    rendered = [_message_dict(message, block) for message in messages]
    if block.get("type") == "text" and rendered:
        parts = _render_text_parts(block, context, now, hitokoto_text, news_text, weather_text)
        joined = "".join(str(part.get("text") or "") for part in parts)
        for item in rendered:
            if item.get("kind") == "text" and item.get("text") == joined:
                item["parts"] = parts
    return rendered


def preview_template(
    template: str = "",
    blocks: list[dict] | None = None,
    context: dict | None = None,
    now=None,
    hitokoto_text=None,
    news_text=None,
    weather_text=None,
    apply_conditions=False,
) -> dict:
    ctx = dict(context or {})
    warnings: list[str] = []
    warning_items: list[dict] = []
    if blocks is None:
        parsed = parse_template(template)
        if not parsed["ok"]:
            messages = build_messages(
                template=template,
                context=ctx,
                now=now,
                max_messages=20,
                download_images=False,
                hitokoto_value=hitokoto_text,
                news_value=news_text,
                weather_value=weather_text,
            )
            warning_message = f"模板包含高级语法：{parsed['error']}"
            return {
                "template": str(template or ""),
                "messages": [_message_dict(item) for item in messages],
                "warnings": [warning_message],
                "warning_items": [
                    {
                        "id": "template",
                        "title": "模板",
                        "message": warning_message,
                        "detail": str(parsed.get("error") or warning_message),
                        "block_index": None,
                        "block_id": "",
                        "kind": "advanced",
                    }
                ],
                "error": "",
                "standard": False,
            }
        blocks = parsed["blocks"]
        source_template = str(template or "")
        standard = True
    else:
        serialized_lines = []
        for block in blocks:
            try:
                serialized_lines.append(block_template(block, with_conditions=True))
            except TemplateModelError:
                continue
        source_template = "\n".join(serialized_lines)
        standard = True

    def add_block_warning(index: int, block: dict, summary: str, detail: str, kind: str) -> str:
        block_id = block.get("id") or f"b{index + 1}"
        warning_id = f"block-{index}"
        title = f"第 {index + 1} 条消息"
        message = f"{title}：{summary}" if kind == "render" else f"{title}{summary}"
        warnings.append(message)
        warning_items.append({
            "id": warning_id,
            "title": title,
            "message": detail,
            "detail": detail,
            "block_index": index,
            "block_id": block_id,
            "kind": kind,
        })
        return warning_id

    messages: list[dict] = []
    for index, block in enumerate(blocks):
        block_id = block.get("id") or f"b{index + 1}"
        render_diagnostics: list[str] = []
        try:
            rendered = _render_block(
                block,
                ctx,
                now,
                hitokoto_text=hitokoto_text,
                news_text=news_text,
                weather_text=weather_text,
                apply_conditions=apply_conditions,
                diagnostics=render_diagnostics,
            )
        except TemplateModelError as exc:
            detail = str(exc) or "消息渲染失败"
            warning_id = add_block_warning(index, block, detail, detail, "render")
            messages.append({
                "kind": "warning",
                "warning_id": warning_id,
                "warning_title": f"第 {index + 1} 条消息",
                "warning_message": detail,
                "block_index": index,
                "block_id": block_id,
            })
            continue
        if not rendered:
            if not apply_conditions:
                detail = "；".join(dict.fromkeys(render_diagnostics)) or "消息渲染结果为空"
                warning_id = add_block_warning(
                    index, block, "无法渲染", detail, "empty"
                )
                messages.append({
                    "kind": "warning",
                    "warning_id": warning_id,
                    "warning_title": f"第 {index + 1} 条消息",
                    "warning_message": detail,
                    "block_index": index,
                    "block_id": block_id,
                })
            continue
        for item in rendered:
            item["block_index"] = index
            item["block_id"] = block_id
        messages.extend(rendered)
    return {
        "template": source_template,
        "messages": messages,
        "warnings": warnings,
        "warning_items": warning_items,
        "error": "",
        "standard": standard,
    }


__all__ = [
    "TemplateModelError",
    "block_condition_expression",
    "block_template",
    "condition_expression",
    "condition_summary",
    "parse_template",
    "preview_template",
    "serialize_blocks",
]

