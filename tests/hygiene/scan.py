"""Public-repo hygiene scan: tickets, keys, private hosts, IPs, session names, deny-list words."""
from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path

# The one allowlist of host names. Matching is on the full host, suffix on a dot boundary.
ALLOWED_HOSTS = (
    "localhost",
    "127.0.0.1",
    "::1",
    "keysight.com",
    "github.com",
    "pypi.org",
)

LOOPBACK = {"127.0.0.1", "::1"}
SESSION_NAME_FILES = ("CLAUDE.md", "SKILL.md")
SESSION_NAME_RE = re.compile(r"\bdso-x2014a-fra-[a-z0-9-]+", re.I)
TICKET_RE = re.compile(r"\batb_[A-Za-z0-9_-]{8,}")
URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://([^\s/\"'<>)\]]+)")
PRIVATE_SUFFIX_RE = re.compile(
    r"\b[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:internal|local|corp|intranet|home|private)\b", re.I
)
IPV4_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
IPV6_RE = re.compile(r"(?<![\w:])[0-9A-Fa-f:]*:[0-9A-Fa-f:]*:[0-9A-Fa-f:.]*(?![\w:])")
TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_/+=.-])[A-Za-z0-9_+/=-]{32,}(?![A-Za-z0-9_/+=-])")
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".ruff_cache",
             "node_modules", "build", "dist", "fra-config"}
TEXT_SUFFIXES = {".py", ".md", ".toml", ".yml", ".yaml", ".sysml", ".txt", ".cfg", ".ini", ".json",
                 ".spec", ".gitignore", ""}


def _host_allowed(host: str) -> bool:
    host = host.lower().rstrip(".")
    names = [a for a in ALLOWED_HOSTS if not a[0].isdigit() and ":" not in a]
    return any(host == a or host.endswith("." + a) for a in names)


def _split_host(netloc: str) -> str:
    if "@" in netloc:
        netloc = netloc.rsplit("@", 1)[1]
    if netloc.startswith("["):
        return netloc[1:].split("]", 1)[0]
    return netloc.rsplit(":", 1)[0] if netloc.count(":") == 1 else netloc


def _looks_random(tok: str) -> bool:
    return (any(c.isdigit() for c in tok) and any(c.islower() for c in tok)
            and any(c.isupper() for c in tok))


def scan_text(text: str, path: str = "x.txt", deny_words=()) -> list[str]:
    out: list[str] = []
    name = Path(path).name
    for m in TICKET_RE.finditer(text):
        out.append(f"{path}: ticket-like token")
    for m in TOKEN_RE.finditer(text):
        if _looks_random(m.group()):
            out.append(f"{path}: key-like token")
    for m in URL_RE.finditer(text):
        host = _split_host(m.group(1))
        if host in LOOPBACK or _host_allowed(host):
            continue
        out.append(f"{path}: host not allowlisted: {host}")
    for m in PRIVATE_SUFFIX_RE.finditer(text):
        if not _host_allowed(m.group()):
            out.append(f"{path}: private host name: {m.group()}")
    for m in IPV4_RE.finditer(text):
        if m.group() in LOOPBACK:
            continue
        try:
            ipaddress.IPv4Address(m.group())
        except ValueError:
            continue
        out.append(f"{path}: IP address {m.group()}")
    for m in IPV6_RE.finditer(text):
        s = m.group()
        if s in LOOPBACK or not any(c.isdigit() for c in s):
            continue
        try:
            ip = ipaddress.IPv6Address(s)
        except ValueError:
            continue
        if ip.is_loopback:
            continue
        out.append(f"{path}: IP address {s}")
    if name in SESSION_NAME_FILES or path in SESSION_NAME_FILES:
        for m in SESSION_NAME_RE.finditer(text):
            out.append(f"{path}: session name {m.group()}")
    low = text.lower()
    for w in deny_words:
        if w and w.lower() in low:
            out.append(f"{path}: deny-list word")
    return out


def load_deny_words(root: Path) -> list[str]:
    words = [w.strip() for w in os.environ.get("FRA_DENY_WORDS", "").split(",")]
    f = root / ".hygiene-deny.txt"  # untracked, owner-local
    if f.is_file():
        words += [ln.strip() for ln in f.read_text(encoding="utf-8").splitlines()]
    return [w for w in words if w and not w.startswith("#")]


def scan_repo(root, deny_words=None) -> list[str]:
    root = Path(root)
    if deny_words is None:
        deny_words = load_deny_words(root)
    out: list[str] = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if not p.is_file() or SKIP_DIRS & set(rel.parts) or p.suffix not in TEXT_SUFFIXES:
            continue
        if rel.parts[:2] == ("tests", "hygiene"):
            continue  # this scanner holds planted examples and patterns
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        out += scan_text(text, path=rel.as_posix(), deny_words=deny_words)
    return out
