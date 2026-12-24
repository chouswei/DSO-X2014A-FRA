"""FRA-CLI-02: the CLI command words are exactly the desk CliCommand names.

Desk: ``enum def CliCommand { identify; sweep; selfCheck; exportResults; status; }``. The hyphenated
spellings ``self-check`` and ``export-results`` are not commands. ``--help`` is not implemented by the CLI
(add_help is off); "parses" here means the command word is accepted, so the refusal is not about the word.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fra.contracts import CliCommand, CliExitCode
from tests.cli.helpers import cli_api

SRC = str(Path(__file__).resolve().parents[2] / "src")
DESK_WORDS = ["identify", "sweep", "selfCheck", "exportResults", "status"]
USAGE = 2  # PROVISIONAL_EXIT_CODES[usageError]; the number is open, read from the spec below


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    env = {"PYTHONPATH": SRC, "PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
    return subprocess.run([sys.executable, "-m", "fra", "cli", *args], env=env, capture_output=True,
                          text=True, timeout=60)


def _usage_code() -> int:
    return int(cli_api().PROVISIONAL_SPEC.exit_codes[CliExitCode.usageError])


def test_fra_cli_02_the_command_words_of_the_spec_table_are_the_desk_names() -> None:
    commands = cli_api().PROVISIONAL_SPEC.commands
    assert [commands[c] for c in CliCommand] == DESK_WORDS
    assert [c.value for c in CliCommand] == DESK_WORDS


@pytest.mark.parametrize("word", ["selfCheck", "exportResults"])
def test_fra_cli_02_python_m_fra_cli_accepts_the_desk_command_word_with_help(word: str) -> None:
    proc = _run(word, "--help")
    assert "invalid choice" not in proc.stderr + proc.stdout, proc.stderr
    assert json.loads(proc.stdout).get("detail", "").find("invalid choice") < 0


@pytest.mark.parametrize("word", ["self-check", "export-results"])
def test_fra_cli_02_the_hyphenated_spellings_are_refused_with_the_usage_exit_code(word: str) -> None:
    proc = _run(word, "--help")
    assert proc.returncode == _usage_code()
    doc = json.loads(proc.stdout)
    assert doc["exitCode"] == proc.returncode and doc["ok"] is False
    assert "invalid choice" in doc["detail"]  # refused as an unknown command, not for another reason


@pytest.mark.parametrize("word", ["self-check", "export-results"])
def test_fra_cli_02_the_hyphenated_spellings_are_not_in_the_spec_table(word: str) -> None:
    assert word not in cli_api().PROVISIONAL_SPEC.commands.values()
