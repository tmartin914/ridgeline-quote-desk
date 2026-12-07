"""Changes to an RFQ list made in later messages of an email thread.

Replies are split into clauses; a clause is tied to the line it shares
product words with ("motor", "gaskets"), then one of a few change patterns
is applied. Anything that mentions a line but can't be applied is flagged on
that line instead of guessed; changed lines always go to review.
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional

from .lines import ParsedLine
from .matching import content_words

_NUM = r"(\d+(?:\.\d+)?)"
_SWAP = re.compile(
    rf"\b{_NUM}\s*([a-z#\"]+)?\s+(?:not|instead of|rather than)\s+(?:the\s+)?{_NUM}\s*([a-z#\"]+)?", re.I
)
_QUANTITY = re.compile(
    rf"\b(?:bump|make|change|increase|raise|up|lower|drop|reduce|set|go|need)\b[^.,;]*?\bto\s+{_NUM}\b"
    rf"|\bqty\s*(?:to|of|=|:)?\s*{_NUM}\b",
    re.I,
)
_NO_CHANGE = re.compile(r"\b(?:fine|ok(?:ay)?|good)\s+as\s+is\b|\bno\s+change\b|\bunchanged\b|\bleave\b.*\bas\s+is\b", re.I)
_REMOVE = re.compile(r"\b(?:remove|cancel|delete|scratch|skip)\b|\bdon'?t need\b|\bno longer need\b|\bdrop the\b", re.I)
_CLAUSE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+|,\s*|;\s*|\s+and\s+", re.I)
_GREETING = re.compile(r"^[A-Z][a-z]+\s*[-:]\s+")   # "Nina - make the motor ..."
_IGNORED_WORDS = {"make", "bump", "line", "lines", "quote", "change", "changes", "below", "send", "look", "right"}


@dataclass
class ThreadMessage:
    author: str
    body: str


@dataclass
class AmendmentResult:
    unattached: List[str] = field(default_factory=list)   # change requests no line could be tied to


def author_name(sender: str) -> str:
    name = sender.split("<")[0].strip().strip('"')
    return name or sender


def _target(clause: str, lines: List[ParsedLine]) -> Optional[int]:
    words = set(content_words(clause)) - _IGNORED_WORDS
    if not words:
        return None
    scores = [len(words & set(content_words(l.description))) for l in lines]
    best = max(scores)
    if best == 0 or scores.count(best) > 1:
        return None
    return scores.index(best)


def _apply_swap(line: ParsedLine, m: "re.Match") -> Optional[str]:
    new, new_unit, old, old_unit = m.group(1), m.group(2), m.group(3), m.group(4)
    unit = new_unit or old_unit
    if unit:
        target = re.search(rf"(?<![\d.])({re.escape(old)})\s*{re.escape(unit)}\b", line.description, re.I)
    else:
        target = re.search(rf"(?<![\d.])({re.escape(old)})(?![\d.])", line.description)
    if not target:
        return None
    line.description = line.description[: target.start(1)] + new + line.description[target.end(1):]
    return f"{old}{' ' + unit if unit else ''} changed to {new}{' ' + unit if unit else ''}"


def apply_thread_changes(lines: List[ParsedLine], messages: List[ThreadMessage]) -> AmendmentResult:
    """Apply changes from `messages` (oldest first) to `lines` in place."""
    result = AmendmentResult()
    for message in messages:
        for clause in _CLAUSE_SPLIT.split(message.body):
            clause = _GREETING.sub("", clause.strip(" -")).rstrip(" .!")
            if not clause:
                continue
            swap, qty = _SWAP.search(clause), _QUANTITY.search(clause)
            no_change, remove = _NO_CHANGE.search(clause), _REMOVE.search(clause)
            if not (swap or qty or no_change or remove):
                continue
            i = _target(clause, lines)
            if i is None:
                if not no_change:
                    result.unattached.append(f'{message.author}: "{clause}"')
                continue
            line = lines[i]
            said = f'{message.author} wrote "{clause}"'
            if no_change:
                line.thread_notes.append(f"{said}; no change.")
                continue
            if remove:
                line.thread_unclear = True
                line.thread_notes.append(f"{said}; the line may be cancelled, confirm before quoting.")
                continue
            changes = []
            if swap:
                applied = _apply_swap(line, swap)
                if applied:
                    changes.append(applied)
                else:
                    line.thread_unclear = True
                    line.thread_notes.append(f"{said}; could not apply it to this line.")
            if qty:
                new_qty = float(qty.group(1) or qty.group(2))
                new_qty = int(new_qty) if new_qty.is_integer() else new_qty
                changes.append(f"quantity {line.quantity} changed to {new_qty}")
                line.quantity = new_qty
            if changes:
                line.thread_changed = True
                line.thread_notes.append(f"{said}: {'; '.join(changes)}.")
    return result
