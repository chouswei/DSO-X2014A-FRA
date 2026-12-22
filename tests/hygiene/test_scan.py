"""T0 route check: public-hygiene scan (planted inputs prove it bites).

Contract the T0 implementation must provide in tests/hygiene/scan.py:
  scan_text(text, path="x.txt", deny_words=()) -> list of findings (empty = clean)
  scan_repo(root, deny_words=()) -> list of findings
  ALLOWED_HOSTS (iterable of str, one allowlist in this directory)
"""
from pathlib import Path

import pytest

from scan import ALLOWED_HOSTS, scan_repo, scan_text

ROOT = Path(__file__).resolve().parents[2]


def bad(text, path="x.txt", **kw):
    return scan_text(text, path=path, **kw)


def test_allowlist_contents():
    hosts = set(ALLOWED_HOSTS)
    assert {"localhost", "127.0.0.1", "::1", "keysight.com", "github.com", "pypi.org"} <= hosts


def test_repo_as_it_is_is_clean():
    assert scan_repo(ROOT) == []


@pytest.mark.parametrize("text", [
    "token atb_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4",           # ticket-like
    "key = " + "q8Zr2LmN4vXw7YtB1cD5eF9gH3jK6pS0uV",          # long random token
    "see https://build.corp.internal/job/1",                  # private hostname
    "server at 10.20.30.40",                                  # IPv4
    "ping 192.168.0.7",                                       # IPv4
    "addr 2001:db8::1",                                       # IPv6
    "https://keysight.com.example/x",                         # look-alike
    "https://notkeysight.com/x",                              # look-alike
])
def test_planted_input_fails(text):
    assert bad(text), text


def test_deny_list_word_fails():
    assert bad("hello acmecorp world", deny_words=["acmecorp"])
    assert not bad("hello world", deny_words=["acmecorp"])


@pytest.mark.parametrize("text", [
    "https://www.keysight.com/us/en/assets/x.pdf",
    "https://github.com/chouswei/DSO-X2014A-FRA",
    "https://pypi.org/project/pytest/",
    "http://localhost:8000 and 127.0.0.1 and ::1",
])
def test_allowlisted_passes(text):
    assert bad(text) == []


@pytest.mark.parametrize("path", ["CLAUDE.md", ".claude/skills/sysmledge-mode/SKILL.md"])
def test_session_name_fails_in_claude_md_and_skill(path):
    assert bad("run in session dso-x2014a-fra-v01-code", path=path)
