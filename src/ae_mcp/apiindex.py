"""Search the hand-written After Effects API index (data/api.txt)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.resources import files

_WORD = re.compile(r"[A-Za-z0-9]+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")


@dataclass
class Block:
    name: str  # "CompItem" or "guide:text"
    description: str
    lines: list[str] = field(default_factory=list)

    @property
    def is_guide(self) -> bool:
        return self.name.startswith("guide:")

    def header(self) -> str:
        return f"## {self.name} — {self.description}"


def _tokens(text: str) -> set[str]:
    out: set[str] = set()
    for word in _WORD.findall(text):
        out.add(word.lower())
        for part in _CAMEL.findall(word):
            if len(part) > 1:
                out.add(part.lower())
    return out


def parse(text: str) -> list[Block]:
    blocks: list[Block] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.startswith("# "):
            continue
        if line.startswith("## "):
            name, _, desc = line[3:].partition("::")
            blocks.append(Block(name.strip(), desc.strip()))
        elif blocks:
            blocks[-1].lines.append(line.strip())
    return blocks


@lru_cache(maxsize=1)
def blocks() -> tuple[Block, ...]:
    return tuple(parse(files("ae_mcp").joinpath("data/api.txt").read_text(encoding="utf-8")))


def overview() -> str:
    classes = [b for b in blocks() if not b.is_guide]
    guides = [b for b in blocks() if b.is_guide]
    out = ["After Effects ExtendScript API. Query a class name for all its members, a guide name for the whole guide, or keywords."]
    out.append("\nGuides:")
    out += [f"  {b.name} — {b.description}" for b in guides]
    out.append("\nClasses:")
    out += [f"  {b.name} — {b.description}" for b in classes]
    return "\n".join(out)


def search(query: str, limit: int = 30) -> str:
    query = (query or "").strip()
    if not query or query.lower() in {"overview", "classes", "index", "help", "list"}:
        return overview()

    # Exact class or guide name: the whole block.
    wanted = query.lower().removeprefix("guide:")
    for b in blocks():
        if b.name.lower() in (query.lower(), wanted, "guide:" + wanted):
            return b.header() + "\n" + "\n".join(b.lines)

    q = _tokens(query)
    if not q:
        return overview()
    scored: list[tuple[float, int, Block, str | None]] = []
    order = 0
    for b in blocks():
        name_tokens = _tokens(b.name)
        head_hits = len(q & name_tokens) * 3 + len(q & _tokens(b.description))
        if b.is_guide:
            body = " ".join(b.lines)
            body_tokens = _tokens(body)
            score = head_hits * 2 + len(q & body_tokens)
            if score and q <= (body_tokens | name_tokens | _tokens(b.description)):
                score += 4
            if score:
                scored.append((score, order, b, None))
                order += 1
            continue
        for line in b.lines:
            member, _, desc = line.partition(" — ")
            member_tokens = _tokens(member)
            score = len(q & member_tokens) * 3 + len(q & _tokens(desc)) + head_hits
            if score and q <= (member_tokens | _tokens(desc) | name_tokens):
                score += 4  # every query word is covered
            if score > head_hits or (head_hits and len(q) == 1):
                scored.append((score, order, b, line))
            order += 1
    if not scored:
        return f"No match for {query!r}.\n\n" + overview()

    scored.sort(key=lambda s: (-s[0], s[1]))
    top = scored[:limit]
    out: list[str] = []
    shown_guides = 0
    by_block: dict[str, list[str]] = {}
    block_of: dict[str, Block] = {}
    for _, _, b, line in top:
        if line is None:
            if shown_guides < 2:  # whole guides are long: at most two per answer
                out.append(b.header() + "\n" + "\n".join(b.lines))
                shown_guides += 1
            continue
        by_block.setdefault(b.name, []).append(line)
        block_of[b.name] = b
    for name, lines in by_block.items():
        out.append(block_of[name].header() + "\n" + "\n".join(lines))
    more = len(scored) - len(top)
    if more > 0:
        out.append(f"({more} more matches; refine the query or ask for a class name.)")
    return "\n\n".join(out)
