"""T0 route checks: package import smoke, CI config, pyproject, CLAUDE.md, skill, gitignore."""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_package_import_smoke():
    import fra

    assert "src" in Path(fra.__file__).parts


def test_pyproject_markers_and_extras():
    cfg = tomllib.loads(read("pyproject.toml"))
    markers = " ".join(cfg["tool"]["pytest"]["ini_options"]["markers"])
    assert "slow" in markers and "gui" in markers
    extras = cfg["project"]["optional-dependencies"]
    assert {"gui", "package", "dev"} <= set(extras)
    assert "mypy" in cfg["tool"]


def test_ci_pins_windows_2025_and_is_cheap():
    ci = read(".github/workflows/ci.yml")
    assert "windows-2025" in ci
    assert "windows-latest" not in ci
    assert "cancel-in-progress: true" in ci
    assert len(re.findall(r"timeout-minutes:\s*10\b", ci)) >= 2
    assert "pull_request" in ci and "push" in ci and "main" in ci
    assert "matrix" not in ci
    assert "schedule" not in ci
    assert "Windows Server" in ci and "approximates Windows 11" in ci


def test_readme_development_section():
    readme = read("README.md")
    assert "Development" in readme and "approximates Windows 11" in readme


def test_claude_md_declares_sysmledge_mode():
    text = read("CLAUDE.md")
    assert "dso-x2014a-fra" in text
    low = text.lower()
    assert "sysml-models/" in text and ("not edited" in low or "never edit" in low)
    assert not re.search(r"atb_|session:", text)


def test_repo_skill_present_and_short():
    skill = ROOT / ".claude/skills/sysmledge-mode/SKILL.md"
    assert skill.is_file()
    assert len(skill.read_text(encoding="utf-8").splitlines()) < 80


def test_gitignore_has_config_dir():
    assert "fra-config/" in read(".gitignore")


def test_conftest_has_no_instrument_fixtures():
    text = read("tests/conftest.py")
    assert "SimInstrument" not in text and "running_sim" not in text
