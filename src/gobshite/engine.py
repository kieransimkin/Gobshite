from __future__ import annotations

from .backends import Backend
from .prompt import messages
from .style import Style
from .validate import validate


def rewrite(source: str, style: Style, backend: Backend, *, candidates: int = 1) -> list[dict]:
    if not 1 <= candidates <= 20:
        raise ValueError("candidates must be between 1 and 20")
    prompt = messages(source, style)
    outputs = []
    for _ in range(candidates):
        text = backend.generate(prompt)
        outputs.append({"output": text, "validation": validate(source, text, style).to_dict()})
    return outputs
