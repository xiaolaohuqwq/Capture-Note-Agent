from __future__ import annotations

import re
from collections.abc import Mapping

DEFAULT_TEMPLATE = """## {{captured_at}}

{{summary}}

- Screenshot: ![]({{screenshot_file}})
- OCR text: [open text]({{text_file}})
"""

SUPPORTED_VARIABLES = frozenset(
    {"summary", "screenshot_file", "text_file", "captured_at", "ocr_model"}
)
_VARIABLE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}")


class NoteTemplateValidator:
    @staticmethod
    def validate(template: str) -> None:
        if not template.strip():
            raise ValueError("note template cannot be empty")
        unknown = sorted(set(_VARIABLE.findall(template)) - SUPPORTED_VARIABLES)
        if unknown:
            raise ValueError(f"unknown template variables: {', '.join(unknown)}")
        without_valid_tags = _VARIABLE.sub("", template)
        if "{{" in without_valid_tags or "}}" in without_valid_tags:
            raise ValueError("note template contains a malformed variable")


class NoteTemplateRenderer:
    @staticmethod
    def render(template: str, values: Mapping[str, str]) -> str:
        NoteTemplateValidator.validate(template)

        def replace(match: re.Match[str]) -> str:
            key = match.group(1)
            if key not in values:
                raise ValueError(f"missing template value: {key}")
            return values[key]

        return _VARIABLE.sub(replace, template).rstrip() + "\n"
