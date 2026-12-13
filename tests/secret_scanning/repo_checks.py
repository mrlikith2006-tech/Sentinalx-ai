"""Secure repository configuration checks (8 verification areas).

Each check returns a dict: {"id", "title", "status": pass|fail|review,
"details": [...], "recommendation": str|None}. Failures are reported with
masked metadata only.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND = REPO_ROOT / "frontend"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"

PLACEHOLDER_RE = re.compile(
    r"(?i)(example|placeholder|change[-_ ]?me|your[-_]|xxx|dummy|sample|"
    r"test[-_ ]?only|not[-_ ]?real|fake|todo|fixme|replace|"
    r"^fx_|^fx[-_]|fixture|"
    r"^<|^\$|^\{|redacted|none|null|localhost|127\.0\.0\.1|"
    r"00000000-0000|user:pass|user:password)"
)
SECRET_NAME_RE = re.compile(
    r"(?i)(password|passwd|secret|token|api[_-]?key|private[_-]?key|"
    r"credential|access[_-]?key|client[_-]?secret|auth[_-]?(?:token|key|secret))"
)
SECRET_VALUE_RE = re.compile(
    r"(?:sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}|"
    r"ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,}|"
    r"AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9\-]{10,}|"
    r"AIza[0-9A-Za-z_\-]{35}|SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY)"
)
TRACKED_SENSITIVE_RE = re.compile(
    r"(^|/)(\.env($|\.)|.*\.(pem|key|p12|pfx|keystore|jks)|"
    r"id_rsa|id_ed25519|id_ecdsa|credentials.*\.json|.*\.secret)$"
)
ENV_EXAMPLE_ALLOW = re.compile(r"^\.?env.*example|\.env\.example")


def _result(cid: str, title: str, status: str, details: list[str],
            recommendation: str | None = None) -> dict:
    return {
        "id": cid,
        "title": title,
        "status": status,
        "details": details,
        "recommendation": recommendation,
    }


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _git_ls_files(pattern: str | None = None) -> list[str]:
    args = [shutil.which("git") or "git", "ls-files"]
    if pattern:
        args += ["--", pattern]
    proc = subprocess.run(
        args, cwd=REPO_ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60,
    )
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def check_env_example() -> dict:
    """RC-1: *.env.example files contain placeholders only."""
    files = [*REPO_ROOT.rglob("*.env.example"), REPO_ROOT / ".env.example"]
    files = [p for p in set(files) if p.is_file()]
    problems = []
    if not files:
        return _result("RC-1", ".env.example placeholders only", "fail",
                       ["no .env.example files found"])
    for f in files:
        rel = f.relative_to(REPO_ROOT).as_posix()
        for i, line in enumerate(_read(f).splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            value = value.strip().strip('"').strip("'")
            if SECRET_VALUE_RE.search(value):
                problems.append(f"{rel}:{i} {key.strip()} = <secret-format value>")
            elif (
                SECRET_NAME_RE.search(key)
                and value
                and not PLACEHOLDER_RE.search(value)
                and not re.search(r"[\$<{(]", value)  # var refs are fine
            ):
                problems.append(f"{rel}:{i} {key.strip()} = <non-placeholder literal>")
    status = "pass" if not problems else "fail"
    return _result(
        "RC-1", ".env.example contains placeholders only", status, problems,
        "Replace literal values with placeholders; inject real values via "
        "secret store at runtime." if problems else None,
    )


def check_env_gitignore() -> dict:
    """RC-2: sensitive env files excluded and not tracked."""
    gitignore = _read(REPO_ROOT / ".gitignore")
    details = []
    has_env = re.search(r"^\s*\.env\s*$", gitignore, re.MULTILINE)
    has_env_star = re.search(r"^\s*\.env\.\*\s*$", gitignore, re.MULTILINE)
    has_example_neg = "!.env.example" in gitignore
    if not (has_env and has_env_star and has_example_neg):
        details.append(".gitignore missing .env / .env.* / !.env.example rules")

    tracked = [
        f
        for f in _git_ls_files()
        if (TRACKED_SENSITIVE_RE.search("/" + f) or TRACKED_SENSITIVE_RE.search(f))
        and not ENV_EXAMPLE_ALLOW.search(f)
    ]
    details.extend(f"tracked sensitive-looking file: {f}" for f in tracked)
    status = "pass" if not details else "fail"
    return _result(
        "RC-2", "Sensitive env files excluded & untracked", status, details,
        "Remove tracked secrets from history (requires owner-approved "
        "history rewrite) and rotate exposed credentials." if tracked else None,
    )


def check_fixtures_fictional() -> dict:
    """RC-3: test fixtures/mocks contain fictional values only."""
    fixture_paths = [
        f for f in _git_ls_files()
        if re.search(r"(?i)(test|fixture|mock|conftest|example|fake|dummy)", f)
        and not f.startswith(("docs/", "frontend/node_modules"))
    ]
    details = []
    checked = 0
    for rel in fixture_paths:
        path = REPO_ROOT / rel
        if not path.is_file() or path.suffix.lower() not in {
            ".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".yaml", ".yml",
            ".toml", ".env", ".txt", ".md",
        }:
            continue
        checked += 1
        text = _read(path)
        for m in re.finditer(
            r"(?i)(password|secret|token|api[_-]?key|private[_-]?key)"
            r"[\w.\-]*\s*[:=]\s*['\"]([^'\"\n]{8,})['\"]",
            text,
        ):
            value = m.group(2)
            if PLACEHOLDER_RE.search(value) or (SECRET_VALUE_RE.search(value) is None and len(value) < 24):
                continue
            details.append(f"{rel}: suspicious credential literal (masked)")
    status = "pass" if not details else "review"
    return _result(
        "RC-3", "Test fixtures contain fictional values", status, details,
        "Verify flagged literals are synthetic; rotate if any are real." if details else None,
    )


def check_docker_no_creds() -> dict:
    """RC-4: Docker images/compose do not embed credentials."""
    targets = [p for p in REPO_ROOT.rglob("Dockerfile*") if "node_modules" not in p.parts]
    targets += list(REPO_ROOT.rglob("docker-compose*.y*ml"))
    details = []
    for f in targets:
        rel = f.relative_to(REPO_ROOT).as_posix()
        for i, line in enumerate(_read(f).splitlines(), 1):
            s = line.strip()
            if re.match(r"(?i)(ARG|ENV)\s+\w*(PASS|SECRET|TOKEN|KEY|CRED)\w*\s*=", s):
                _, _, value = s.partition("=")
                value = value.strip().strip('"').strip("'")
                if value and not re.search(r"[${(<]", value) and not PLACEHOLDER_RE.search(value):
                    details.append(f"{rel}:{i} embedded credential-looking value (masked)")
            if re.match(r"(?i)(COPY|ADD)\s+.*\.env", s):
                details.append(f"{rel}:{i} copies env file into image: {s.split()[1]}")
    status = "pass" if not details else "fail"
    return _result(
        "RC-4", "Docker images require no embedded credentials", status, details,
        "Move credentials to runtime secret injection; never bake into images." if details else None,
    )


def check_github_actions() -> dict:
    """RC-5/6: workflow permissions least-privilege; no secret echoing."""
    details = []
    files = sorted(WORKFLOWS.glob("*.y*ml")) if WORKFLOWS.is_dir() else []
    if not files:
        return _result("RC-5", "GHA permissions & secret hygiene", "fail",
                       ["no workflow files found"])
    for f in files:
        rel = f.relative_to(REPO_ROOT).as_posix()
        text = _read(f)
        if not re.search(r"(?m)^permissions:", text):
            details.append(f"{rel}: no top-level permissions block (defaults permissive)")
        perm = re.search(r"permissions:\s*(\S+)", text)
        if perm and perm.group(1) in {"write-all", "read-all"}:
            details.append(f"{rel}: permissions: {perm.group(1)}")
        for i, line in enumerate(text.splitlines(), 1):
            if re.search(r"(?i)(echo|printf|cat)\b.*\$\{\{\s*secrets\.", line):
                details.append(f"{rel}:{i} echoes a secret context value to logs")
            if SECRET_VALUE_RE.search(line) and "secrets." not in line:
                details.append(f"{rel}:{i} hardcoded secret-format string")
    status = "pass" if not details else "review"
    return _result(
        "RC-5", "GHA permissions least-privilege; secrets not echoed", status, details,
        "Add explicit least-privilege permissions; never print secret contexts." if details else None,
    )


def check_research_artifacts() -> dict:
    """RC-7: research artifacts exclude sensitive information."""
    targets = []
    for base in ("docs", "ml_engine", "research", "notebooks"):
        p = REPO_ROOT / base
        if p.is_dir():
            targets += [f for f in p.rglob("*") if f.is_file()
                        and f.suffix.lower() in {".md", ".py", ".json", ".yaml",
                                                 ".yml", ".ipynb", ".txt"}]
    targets += [REPO_ROOT / f for f in _git_ls_files("*registry*.json")]
    details = []
    for f in targets:
        rel = f.relative_to(REPO_ROOT).as_posix()
        text = _read(f)
        for i, line in enumerate(text.splitlines(), 1):
            if SECRET_VALUE_RE.search(line):
                details.append(f"{rel}:{i} secret-format string in research/doc artifact")
            if re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY", line):
                details.append(f"{rel}:{i} private key material in artifact")
    status = "pass" if not details else "review"
    return _result(
        "RC-7", "Research artifacts exclude sensitive information", status, details,
        "Scrub artifacts; keep only hashes/metadata for model provenance." if details else None,
    )


def check_frontend_config() -> dict:
    """RC-8: frontend config excludes backend secrets."""
    details = []
    tracked_env = set(_git_ls_files("frontend/.env*"))
    env_files = [p for p in FRONTEND.rglob(".env*") if p.is_file()
                 and p.relative_to(REPO_ROOT).as_posix() in tracked_env]
    env_files += [FRONTEND / ".env.example"] if (FRONTEND / ".env.example").is_file() else []
    for f in env_files:
        rel = f.relative_to(REPO_ROOT).as_posix()
        if f.name != ".env.example" and ".example" not in f.name:
            details.append(f"{rel}: non-example env file tracked in git")
        for i, line in enumerate(_read(f).splitlines(), 1):
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            key = s.split("=", 1)[0].strip()
            if re.match(r"NEXT_PUBLIC_", key) and SECRET_NAME_RE.search(key):
                details.append(
                    f"{rel}:{i} NEXT_PUBLIC_{key.split('NEXT_PUBLIC_')[-1]} "
                    "exposes a secret-named value to the browser"
                )
            if re.match(r"(?i)(database_url|redis_url|secret_key|private_key|"
                        r"service_role|admin_token)", key):
                details.append(f"{rel}:{i} backend-secret-named var in frontend env")
    # next.config / runtime exposure of backend env
    for cfg in FRONTEND.glob("next.config.*"):
        text = _read(cfg)
        for m in re.finditer(r"env:\s*\{([^}]*)\}", text):
            for kv in m.group(1).split(","):
                k = kv.split(":")[0].strip().strip('"\'')
                if SECRET_NAME_RE.search(k) and not k.startswith("NEXT_PUBLIC_"):
                    details.append(f"{cfg.name}: non-public secret env '{k}' in config env block")
    status = "pass" if not details else "fail"
    return _result(
        "RC-8", "Frontend configuration excludes backend secrets", status, details,
        "Only NEXT_PUBLIC_ non-secret values may ship to the browser." if details else None,
    )


def run_all() -> list[dict]:
    return [
        check_env_example(),
        check_env_gitignore(),
        check_fixtures_fictional(),
        check_docker_no_creds(),
        check_github_actions(),
        check_research_artifacts(),
        check_frontend_config(),
    ]
