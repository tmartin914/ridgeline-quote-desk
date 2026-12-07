"""Plain-text email RFQs: headers, forwarded chains and the candidate item lines."""

import re
from dataclasses import dataclass, field
from typing import Dict, List

_CHAIN_MARKER = re.compile(r"^\s*-{3,}\s*(?:forwarded|original)\s+message\s*-{3,}\s*$", re.I | re.M)
_HEADER = re.compile(r"^([A-Za-z-]+):\s*(.*)$")
_HEADER_NAMES = {"from", "to", "cc", "date", "subject", "sent"}
_BULLET = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+(.*\S)\s*$")
_SIGN_OFF = re.compile(
    r"^\s*(?:thanks|thank you|thx|regards|best|best regards|cheers|sincerely)\b[\s,!.-]*\S{0,20}\s*$"
    r"|^\s*sent from my\b",
    re.I,
)


@dataclass
class EmailMessage:
    headers: Dict[str, str]
    body: str

    @property
    def sender(self) -> str:
        return self.headers.get("from", "")


@dataclass
class EmailRfq:
    messages: List[EmailMessage] = field(default_factory=list)  # newest first

    @property
    def newest(self) -> EmailMessage:
        return self.messages[0]

    @property
    def oldest(self) -> EmailMessage:
        return self.messages[-1]


def _parse_message(text: str) -> EmailMessage:
    headers: Dict[str, str] = {}
    lines = text.strip("\n").splitlines()
    i = 0
    while i < len(lines):
        m = _HEADER.match(lines[i])
        if not m or m.group(1).lower() not in _HEADER_NAMES:
            break
        headers[m.group(1).lower()] = m.group(2).strip()
        i += 1
    return EmailMessage(headers=headers, body="\n".join(lines[i:]).strip("\n"))


def parse_email(text: str) -> EmailRfq:
    """Split a (possibly forwarded) email into its messages, newest first."""
    parts = _CHAIN_MARKER.split(text)
    return EmailRfq([_parse_message(p) for p in parts if p.strip()])


def strip_sign_off(body: str) -> str:
    """Drop everything from the first sign-off line ("Thanks,", "sent from my phone")."""
    kept = []
    for line in body.splitlines():
        if _SIGN_OFF.match(line):
            break
        kept.append(line)
    return "\n".join(kept)


def item_lines(body: str) -> List[str]:
    """Candidate RFQ lines from a message body.

    Bulleted lines win when present. Otherwise the block of lines after an
    introducing line that ends with a colon ("need asap for the rebuild:").
    """
    body = strip_sign_off(body)
    lines = body.splitlines()

    bullets = [m.group(1) for m in map(_BULLET.match, lines) if m]
    if bullets:
        return bullets

    items: List[str] = []
    in_block = False
    for line in lines:
        stripped = line.strip()
        if in_block:
            if not stripped:
                if items:
                    break
                continue
            items.append(stripped)
        elif stripped.endswith(":"):
            in_block = True
    return items
