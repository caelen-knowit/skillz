"""PreToolUse guard for Bash commands and file edits (Edit, Write, MultiEdit, NotebookEdit) by Claude Code.

Blocks, with exit code 2 and `[<rule>] <reason>` on stderr that Claude reads, by rule:
- no-merge: merging a pull request (`gh pr merge`, merge calls through `gh api`);
- no-force-push-protected (core): force-pushing a protected branch (the comma-separated env var
  AI_PROTECTED_BRANCHES, default main,master);
- secrets (core): a likely secret in a commit's message or added lines, or in the text of
  `gh pr|issue create|edit|comment`;
- self-edit (core): a file tool or Bash write changing the guard hook, its hooks.json, the project
  config (docs/agents/ai.json; /ai:setup changes it through scripts/config.py), Claude Code
  settings or CI pipelines;
- destructive-outside-worktree: `rm -r/-f`, `find -delete`, `git reset --hard`, `git clean -f`
  aimed outside the git worktree of the event's cwd (the system temp directory is allowed);
- conventional-commit: `git commit` with a message (`-m` or `-F <file>`) that is not a
  Conventional Commit;
- conventional-pr-title: `gh pr create|edit --title` with a title that is not a Conventional
  Commit header;
- branch-name: creating a branch (`git switch -c`, `git checkout -b`, `git worktree add -b`,
  `git branch <name>`) whose name does not match AI_BRANCH_PATTERN (a full-match
  Python regex), default `<feature|fix|chore>/<slug>`, the slug optionally starting
  with the issue number.

The project config (docs/agents/ai.json) `guardrails` object adds rules (`rules`: name, pattern,
reason, matched against the Bash command line) and disables default ones (`disable`); core rules
can't be disabled, and a config trying to is ignored for them with a warning (systemMessage).

Each block is appended as a JSON line to `.ai/<branch>/guard-log.jsonl` (the ticket's
git-ignored run state) when that directory exists; otherwise nothing is logged. A `secrets`
block is logged with `<redacted>` in place of the command that held the secret.

Anything it cannot parse is allowed: the hook guards against mistakes, it is
not a sandbox. Branch protection on the server is the real control.
"""

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

TYPES = "feat|fix|refactor|perf|test|docs|build|ci|chore|revert"
HEADER = re.compile(rf"^({TYPES})(\([a-z0-9][a-z0-9._/-]*\))?!?: [a-z0-9`].*[^.]$")
MAX_HEADER = 72
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\|")
DEFAULT_PROTECTED = "main,master"
DEFAULT_BRANCH_PATTERN = r"(feature|fix|chore)/[a-z0-9]([a-z0-9.-]*[a-z0-9])?"
# Options of `git branch` that still create a branch; any other option means it lists, deletes,
# renames or configures instead.
BRANCH_CREATE_OPTIONS = {"-f", "--force", "-t", "--track", "--no-track"}
# git options placed before the subcommand that take a separate value.
GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path"}
# REST merge endpoints (pulls/<n>/merge, repos/<r>/merges) and GraphQL merge mutations.
API_MERGE = re.compile(r"/merges?\b|mergePullRequest|enablePullRequestAutoMerge", re.IGNORECASE)


def protected_branches() -> set[str]:
    raw = os.environ.get("AI_PROTECTED_BRANCHES") or DEFAULT_PROTECTED
    return {b.strip() for b in raw.split(",") if b.strip()}


def git_output(cwd: str, *args: str) -> str:
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=cwd or None,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def current_branch(cwd: str) -> str:
    return git_output(cwd, "rev-parse", "--abbrev-ref", "HEAD")


def git_subcommand(args: list[str], cwd: str) -> tuple[list[str], str]:
    """Strip git's global options. Return ([subcommand, *args], directory git runs in)."""
    if not args or args[0] != "git":
        return [], cwd
    i = 1
    while i < len(args) and args[i].startswith("-"):
        opt = args[i]
        if opt in GIT_GLOBAL_WITH_VALUE and i + 1 < len(args):
            if opt == "-C":
                cwd = str(Path(cwd or ".") / args[i + 1])
            i += 2
        else:
            i += 1
    return args[i:], cwd


def check_merge(command: str) -> str | None:
    if re.search(r"\bgh\s+pr\s+merge\b", command):
        return "Merging a pull request is a human action. Leave the PR for a reviewer to merge."
    if re.search(r"\bgh\s+api\b", command) and API_MERGE.search(command):
        return "Merging through the GitHub API is a human action. Leave the PR for a reviewer to merge."
    return None


def check_force_push(sub: list[str], cwd: str) -> str | None:
    if sub[:1] != ["push"]:
        return None
    forced = any(
        a in ("-f", "--force", "--force-with-lease") or a.startswith("--force-with-lease=") or a.startswith("+")
        for a in sub[1:]
    )
    if not forced:
        return None
    protected = protected_branches()
    refspecs = [a for a in sub[1:] if not a.startswith("-")][1:]  # drop the remote name
    targets = {r.lstrip("+").split(":")[-1].removeprefix("refs/heads/") for r in refspecs}
    if not targets:
        targets = {current_branch(cwd)}
    hit = targets & protected
    if hit:
        return f"Force-pushing {', '.join(sorted(hit))} is not allowed. Protected branches: {', '.join(sorted(protected))}."
    return None


def read_message_file(name: str, cwd: str) -> str | None:
    if name == "-":
        return None
    try:
        return (Path(cwd or ".") / name).read_text()
    except (OSError, UnicodeDecodeError):
        return None


def commit_header(sub: list[str], cwd: str) -> str | None:
    """Return the first line of the message given with -m/--message or -F/--file, if any."""
    for i, a in enumerate(sub):
        msg = None
        if a in ("-m", "--message") and i + 1 < len(sub):
            msg = sub[i + 1]
        elif a.startswith("--message="):
            msg = a.split("=", 1)[1]
        elif a.startswith("-m") and len(a) > 2:
            msg = a[2:]
        elif a in ("-F", "--file") and i + 1 < len(sub):
            msg = read_message_file(sub[i + 1], cwd)
        elif a.startswith("--file="):
            msg = read_message_file(a.split("=", 1)[1], cwd)
        if msg is None:
            continue
        lines = [line for line in msg.strip().splitlines() if not line.startswith("#")]
        # Heredoc form: -m "$(cat <<'EOF'\n<header>\n...\nEOF\n)"
        if lines and lines[0].startswith("$(cat"):
            lines = lines[1:]
        return lines[0].strip() if lines else ""
    return None


def header_problems(header: str) -> list[str]:
    problems = []
    if not HEADER.match(header):
        problems.append(
            f"header must be '<type>(<scope>): <subject>' with type one of {TYPES.replace('|', ', ')}, "
            "subject starting lower case and no trailing period"
        )
    if len(header) > MAX_HEADER:
        problems.append(f"header is {len(header)} characters, the limit is {MAX_HEADER}")
    return problems


def check_commit(sub: list[str], cwd: str) -> str | None:
    if sub[:1] != ["commit"]:
        return None
    header = commit_header(sub, cwd)
    if header is None:
        return None
    problems = header_problems(header)
    if problems:
        return f"Commit message rejected ({'; '.join(problems)}). Got: {header!r}. See the ai plugin conventions.md."
    return None


def option_value(args: list[str], names: tuple[str, ...]) -> str | None:
    """Value of the first of `names` in args: `--opt value`, `--opt=value` or `-xvalue`."""
    for i, a in enumerate(args):
        for name in names:
            if a == name and i + 1 < len(args):
                return args[i + 1]
            if name.startswith("--") and a.startswith(name + "="):
                return a.split("=", 1)[1]
            if not name.startswith("--") and a.startswith(name) and len(a) > len(name):
                return a[len(name) :]
    return None


def gh_subcommand(args: list[str]) -> list[str]:
    """[group, action, *options] of a `gh` command, e.g. ["pr", "create", "--title", "x"], with a
    leading `-R/--repo <repo>` removed; [] when it is not gh."""
    if args[:1] != ["gh"]:
        return []
    rest = args[1:]
    if rest[:1] in (["-R"], ["--repo"]):
        rest = rest[2:]
    return rest


def check_pr_title(args: list[str]) -> str | None:
    sub = gh_subcommand(args)
    if sub[:2] not in (["pr", "create"], ["pr", "edit"]):
        return None
    title = option_value(sub[2:], ("--title", "-t"))
    if title is None:
        return None
    problems = header_problems(title.strip())
    if problems:
        return f"PR title rejected ({'; '.join(problems)}). Got: {title!r}. See the ai plugin conventions.md."
    return None


def new_branch(sub: list[str]) -> str | None:
    """The branch name a git command would create, if it creates one."""
    if sub[:1] == ["switch"]:
        return option_value(sub[1:], ("--create", "--force-create", "-c", "-C"))
    if sub[:1] == ["checkout"]:
        return option_value(sub[1:], ("-b", "-B"))
    if sub[:2] == ["worktree", "add"]:
        return option_value(sub[2:], ("-b", "-B"))
    if sub[:1] == ["branch"]:
        if any(a.startswith("-") and a not in BRANCH_CREATE_OPTIONS for a in sub[1:]):
            return None
        names = [a for a in sub[1:] if not a.startswith("-")]
        return names[0] if names else None
    return None


def check_branch_name(sub: list[str]) -> str | None:
    name = new_branch(sub)
    if name is None:
        return None
    pattern = os.environ.get("AI_BRANCH_PATTERN") or DEFAULT_BRANCH_PATTERN
    try:
        ok = re.fullmatch(pattern, name) is not None
    except re.error:
        return None  # a broken project pattern must not block all work
    if ok:
        return None
    return (
        f"Branch name {name!r} does not match {pattern!r}. Use <feature|fix|chore>/<issue#>-<slug> "
        "(lower case, words joined by -), or /ai:build. See the ai plugin conventions.md."
    )


# Likely secrets: well-known token shapes, private keys, and a long credential-like value assigned to
# a secret-sounding name. Placeholders (`<token>`, `${TOKEN}`, `your-key-here`, `...EXAMPLE`) are
# not secrets.
SECRET_SHAPES = [
    ("AWS access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("API key", re.compile(r"\b(sk-(ant-|proj-)?[A-Za-z0-9_-]{20,}|sk_live_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{35})")),
    ("private key", re.compile(r"-----BEGIN ([A-Z]+ )*PRIVATE KEY-----")),
    ("JSON web token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
]
SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b[a-z0-9_.-]*(password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)"
    r"[a-z0-9_]*['\"]?\s*[:=]\s*['\"]?([A-Za-z0-9_+/=.!@#%^&*~-]{12,})(?=['\"]|\s|$|,|;)"
)
PLACEHOLDER = re.compile(r"(?i)example|placeholder|changeme|your[_-]|dummy|fake|redacted|xxxx|\*\*\*|\.\.\.")


def find_secret(text: str) -> str | None:
    """What kind of likely secret `text` contains, or None."""
    for kind, shape in SECRET_SHAPES:
        for match in shape.finditer(text):
            if not PLACEHOLDER.search(match.group(0)):
                return kind
    for match in SECRET_ASSIGNMENT.finditer(text):
        value = match.group(2)
        if PLACEHOLDER.search(value) or not re.search(r"\d", value) or not re.search(r"[A-Za-z]", value):
            continue
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+", value):
            continue  # a dotted name such as settings.SECRET_KEY2
        return f"{match.group(1).lower()} value"
    return None


def secret_reason(kind: str, where: str) -> str:
    return (
        f"{where} contains what looks like a secret ({kind}). Remove it and use a placeholder such as "
        "<token>, or ask a human if it is a false alarm."
    )


def gh_body_text(args: list[str], cwd: str) -> str | None:
    """Title and body text of a `gh pr|issue create|edit|comment` command, or None for other commands."""
    sub = gh_subcommand(args)
    if sub[:1] not in (["pr"], ["issue"]) or sub[1:2] not in (["create"], ["edit"], ["comment"]):
        return None
    text = " ".join(sub[2:])
    body_file = option_value(sub[2:], ("--body-file", "-F"))
    if body_file:
        text += "\n" + (read_message_file(body_file, cwd) or "")
    return text


def added_lines(cwd: str, *diff_args: str) -> str:
    """Lines a `git diff` adds (the diff is capped so a huge commit can't stall the hook)."""
    diff = git_output(cwd, "diff", "--no-color", "--no-ext-diff", "-U0", *diff_args)[:2_000_000]
    return "\n".join(line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))


def commits_all(sub: list[str]) -> bool:
    """`git commit -a`, `--all` or a short-option cluster such as `-am`."""
    return any(a == "--all" or (re.fullmatch(r"-[a-zA-Z]+", a) and "a" in a.split("m")[0]) for a in sub[1:])


def check_commit_secrets(sub: list[str], cwd: str) -> str | None:
    if sub[:1] != ["commit"]:
        return None
    kind = find_secret(" ".join(sub[1:]))
    if kind:
        return secret_reason(kind, "The commit message")
    if not cwd:
        return None  # no directory to read the staged changes from
    changes = added_lines(cwd, "--cached")
    if commits_all(sub):
        changes += "\n" + added_lines(cwd)
    kind = find_secret(changes)
    if kind:
        return secret_reason(kind, "The commit")
    return None


def check_secrets(segment: "Segment") -> str | None:
    reason = check_commit_secrets(segment.sub, segment.cwd)
    if reason:
        return reason
    text = gh_body_text(segment.args, segment.cwd)
    if text is not None:
        kind = find_secret(text)
        if kind:
            return secret_reason(kind, f"The {gh_subcommand(segment.args)[0]} text")
    return None


# Files only a human changes: the guard hook and its hook config, Claude Code permission settings,
# CI pipelines. Matched against the absolute path.
GUARDED_PATHS = [
    ("the guard hook", re.compile(r"(^|/)hooks/(guard\.py|hooks\.json)$")),
    # Holds guardrails.disable, the preset, checkpoints and agent_merge. /ai:setup changes it
    # through scripts/config.py, which has no option for guardrails.
    ("the project config (change it with /ai:setup)", re.compile(r"(^|/)docs/agents/ai\.json$")),
    ("Claude Code permission settings", re.compile(r"(^|/)\.claude/(settings(\.local)?|managed-settings)\.json$")),
    ("a CI pipeline", re.compile(r"(^|/)(\.github/workflows/[^/]+|\.gitlab-ci\.ya?ml|azure-pipelines\.ya?ml"
                                 r"|Jenkinsfile|\.circleci/.+|bitbucket-pipelines\.yml)$")),
]
# File tools and the input field that holds the path they write.
FILE_TOOLS = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}


def absolute(path: str, cwd: str) -> str:
    return os.path.normpath(os.path.join(cwd or os.getcwd(), os.path.expanduser(path)))


def guarded_file(path: str, cwd: str) -> str | None:
    """What a guarded path is (e.g. 'a CI pipeline'), or None."""
    full = absolute(path, cwd)
    for what, pattern in GUARDED_PATHS:
        if pattern.search(full):
            return what
    return None


def self_edit_reason(path: str, what: str) -> str:
    return (
        f"{path} is {what}. Changes to the guardrails, permission settings and CI are made by a human: "
        "describe the change and ask for it."
    )


def check_self_edit_file(path: str, cwd: str) -> str | None:
    what = guarded_file(path, cwd)
    return self_edit_reason(path, what) if what else None


REDIRECT = re.compile(r"^(\d|&)?>>?\|?(.*)$")
# Commands that write every file they name, or (WRITES_LAST) only the last one.
WRITES_ALL = {"tee", "mv", "rm", "truncate", "chmod", "shred", "unlink"}
WRITES_LAST = {"cp", "install", "ln", "rsync"}


def operands(args: list[str]) -> list[str]:
    return [a for a in args if not a.startswith("-")]


def written_paths(segment: "Segment") -> list[str]:
    """Files a Bash command segment would write, as far as a simple reading of it can tell."""
    args = segment.args
    paths = []
    for i, a in enumerate(args):
        redirect = REDIRECT.match(a)
        if redirect:
            target = redirect.group(2) or (args[i + 1] if i + 1 < len(args) else "")
            if target and not target.startswith("&"):
                paths.append(target)
    name = Path(args[0]).name if args else ""
    if name in WRITES_ALL:
        paths += operands(args[1:])
    elif name in WRITES_LAST and operands(args[1:]):
        paths.append(operands(args[1:])[-1])
    elif name == "sed" and any(a.startswith("-i") or a.startswith("--in-place") for a in args[1:]):
        paths += operands(args[1:])
    sub = segment.sub
    if sub[:1] in (["rm"], ["mv"], ["restore"]):
        paths += operands(sub[1:])
    elif sub[:1] == ["checkout"] and "--" in sub:
        paths += sub[sub.index("--") + 1 :]
    return paths


def check_self_edit(segment: "Segment") -> str | None:
    cwd = segment.cwd if segment.sub else segment.shell_cwd
    for path in written_paths(segment):
        reason = check_self_edit_file(path, cwd)
        if reason:
            return reason
    return None


def short_flags(args: list[str]) -> str:
    return "".join(a[1:] for a in args if re.fullmatch(r"-[A-Za-z]+", a))


def destroyed_paths(segment: "Segment") -> list[str]:
    """Absolute paths a recursive or forced `rm`, `find -delete`, a hard git reset or a forced git clean
    would destroy."""
    args, sub = segment.args, segment.sub
    name = Path(args[0]).name if args else ""

    def expand(path: str) -> str:
        return absolute(os.path.expandvars(path), segment.shell_cwd)

    if name == "rm" and (set(short_flags(args[1:])) & set("rRf") or {"--recursive", "--force"} & set(args)):
        return [expand(a) for a in operands(args[1:])]
    if name == "find" and ("-delete" in args or ("-exec" in args and "rm" in args)):
        roots = []
        for a in args[1:]:
            if a.startswith("-") or a in ("(", "!"):
                break
            roots.append(expand(a))
        return roots or [segment.shell_cwd or os.getcwd()]
    hard_reset = sub[:1] == ["reset"] and "--hard" in sub
    forced_clean = sub[:1] == ["clean"] and ("f" in short_flags(sub[1:]) or "--force" in sub)
    if hard_reset or forced_clean:
        return [segment.cwd or os.getcwd()]
    return []


def inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def check_destructive(segment: "Segment") -> str | None:
    targets = destroyed_paths(segment)
    if not targets:
        return None
    worktree = git_output(segment.event_cwd, "rev-parse", "--show-toplevel")
    if not worktree:
        return None  # not in a git worktree: nothing to compare against
    worktree = os.path.realpath(worktree)
    scratch = os.path.realpath(tempfile.gettempdir())
    for target in targets:
        real = os.path.realpath(target)
        if inside(real, worktree) or (real != scratch and inside(real, scratch)):
            continue
        return (
            f"{' '.join(segment.args)!r} would destroy {target}, outside this worktree ({worktree}). "
            "Work only inside the ticket's worktree; ask a human to clean up anywhere else."
        )
    return None


@dataclass(frozen=True)
class Segment:
    """One command of a Bash line split on &&, ||, ; and |, as the rules see it."""

    args: list[str]  # shell words, leading env assignments removed
    sub: list[str]  # git subcommand and its args, [] when not git
    cwd: str  # directory git runs in
    shell_cwd: str = ""  # directory the command runs in, after any earlier `cd` on the line
    event_cwd: str = ""  # directory Claude Code ran the whole command in: the ticket's worktree


@dataclass(frozen=True)
class Rule:
    """A named check. `check` takes the command line (LINE_RULES) or a Segment (SEGMENT_RULES)
    and returns the reason to block, or None to allow."""

    name: str
    check: Callable[[str], str | None] | Callable[[Segment], str | None]


# Checked against the whole command line, before it is split into segments.
LINE_RULES = [Rule("no-merge", check_merge)]
# Checked against each segment, in this order; the first that blocks wins.
SEGMENT_RULES = [
    Rule("no-force-push-protected", lambda s: check_force_push(s.sub, s.cwd)),
    Rule("secrets", check_secrets),
    Rule("self-edit", check_self_edit),
    Rule("destructive-outside-worktree", check_destructive),
    Rule("conventional-commit", lambda s: check_commit(s.sub, s.cwd)),
    Rule("branch-name", lambda s: check_branch_name(s.sub)),
    Rule("conventional-pr-title", lambda s: check_pr_title(s.args)),
]
RULE_NAMES = [r.name for r in LINE_RULES + SEGMENT_RULES]
# Project config (see conventions.md, Project facts), relative to the git top level. Its `guardrails`
# object adds project rules and can disable default rules, except these core ones.
CONFIG_PATH = "docs/agents/ai.json"
CORE_RULES = ["no-force-push-protected", "secrets", "self-edit"]


@dataclass
class Guardrails:
    """The rules in force for one project: the defaults minus disabled ones, plus the project's own."""

    segment_rules: list[Rule]
    line_rules: list[Rule]
    warnings: list[str]


def project_rule(spec: object, taken: set[str]) -> tuple[Rule | None, str | None]:
    """A Rule from one `guardrails.rules` entry, or the warning that explains why it was skipped."""
    if not isinstance(spec, dict) or not isinstance(spec.get("name"), str) or not spec["name"].strip():
        return None, f"a project rule without a name was skipped: {spec!r}"
    name = spec["name"].strip()
    if name in taken:
        return None, f"project rule {name!r} was skipped: that name is already a rule"
    try:
        pattern = re.compile(spec.get("pattern") or "")
    except (re.error, TypeError) as e:
        return None, f"project rule {name!r} was skipped: bad pattern ({e})"
    if not pattern.pattern:
        return None, f"project rule {name!r} was skipped: it has no pattern"
    reason = str(spec.get("reason") or f"The project's {name} rule blocks this command.")
    return Rule(name, lambda command: reason if pattern.search(command) else None), None


def load_guardrails(cwd: str) -> Guardrails:
    """Read `guardrails` from the project config. A missing or broken config means the defaults."""
    warnings: list[str] = []
    config = {}
    top = git_output(cwd, "rev-parse", "--show-toplevel") if cwd else ""
    if top:
        try:
            config = json.loads((Path(top) / CONFIG_PATH).read_text())
        except (OSError, UnicodeDecodeError, ValueError):
            config = {}
    guardrails = config.get("guardrails") if isinstance(config, dict) else None
    if not isinstance(guardrails, dict):
        guardrails = {}
    disable = guardrails.get("disable") or []
    disable = {str(d) for d in disable} if isinstance(disable, list) else set()
    ignored = sorted(disable & set(CORE_RULES))
    if ignored:
        warnings.append(
            f"{CONFIG_PATH} tries to disable {', '.join(ignored)}; core rules can't be disabled, so they stay on"
        )
    line_rules = [r for r in LINE_RULES if r.name not in disable or r.name in CORE_RULES]
    segment_rules = [r for r in SEGMENT_RULES if r.name not in disable or r.name in CORE_RULES]
    taken = set(RULE_NAMES)
    rules = guardrails.get("rules") or []
    for spec in rules if isinstance(rules, list) else []:
        rule, warning = project_rule(spec, taken)
        if warning:
            warnings.append(f"{CONFIG_PATH}: {warning}")
        if rule:
            line_rules.append(rule)
            taken.add(rule.name)
    return Guardrails(segment_rules, line_rules, warnings)


# Block log, one JSON object per line, in the ticket's run state: .ai/<branch>/guard-log.jsonl.
LOG_NAME = "guard-log.jsonl"
# Rules whose blocked command holds what must not be stored: the log keeps a placeholder instead.
REDACT_RULES = {"secrets"}
REDACTED = "<redacted>"


def segments(command: str, cwd: str):
    event_cwd = cwd
    for segment in SEGMENT_SPLIT.split(command):
        try:
            args = shlex.split(segment)
        except ValueError:
            # An unbalanced quote usually means the split cut through a quoted
            # message; parse the whole command once instead.
            try:
                args = shlex.split(command[command.find(segment.strip()) :])
            except ValueError:
                continue
        # Skip leading env assignments such as GIT_AUTHOR_NAME=x git commit ...
        while args and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", args[0]):
            args = args[1:]
        if args[:1] == ["cd"] and len(args) == 2:
            cwd = absolute(args[1], cwd)
        sub, git_cwd = git_subcommand(args, cwd)
        yield Segment(args, sub, git_cwd, cwd, event_cwd)


def first_block(command: str, cwd: str, guardrails: Guardrails) -> tuple[str, str] | None:
    """(rule name, reason) of the first rule that blocks the command, or None."""
    for rule in guardrails.line_rules:
        reason = rule.check(command)
        if reason:
            return rule.name, reason
    for segment in segments(command, cwd):
        for rule in guardrails.segment_rules:
            reason = rule.check(segment)
            if reason:
                return rule.name, reason
    return None


def log_block(rule: str, command: str, cwd: str, stated_reason: str | None) -> None:
    """Append one entry to .ai/<branch>/guard-log.jsonl in the ticket's worktree.

    Does nothing when that run state directory does not exist (not a ticket worktree) or
    cannot be written: logging must never change whether a command is blocked.
    """
    try:
        top = git_output(cwd, "rev-parse", "--show-toplevel")
        branch = current_branch(cwd)
        if not top or not branch or branch == "HEAD":
            return
        state = Path(top) / ".ai" / branch
        if not state.is_dir():
            return
        try:
            phase = (state / "phase").read_text().split("\n", 1)[0].strip() or None
        except (OSError, UnicodeDecodeError):
            phase = None
        ticket = re.match(r"^[^/]+/(\d+)-", branch)
        entry = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rule": rule,
            "command": REDACTED if rule in REDACT_RULES else command,
            "branch": branch,
            "ticket": int(ticket.group(1)) if ticket else None,
            "phase": phase,
            "reason": stated_reason,
        }
        with (state / LOG_NAME).open("a") as log:
            log.write(json.dumps(entry) + "\n")
    except Exception:  # noqa: BLE001 - logging degrades silently
        return


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    tool_input = event.get("tool_input") or {}
    cwd = event.get("cwd") or ""
    tool = event.get("tool_name") or "Bash"
    guardrails = load_guardrails(cwd)
    if tool in FILE_TOOLS:
        path = tool_input.get(FILE_TOOLS[tool]) or ""
        command = f"{tool} {path}"
        reason = check_self_edit_file(path, cwd) if path else None
        block = ("self-edit", reason) if reason else None
    else:
        command = tool_input.get("command") or ""
        block = first_block(command, cwd, guardrails)
    warnings = "; ".join(guardrails.warnings)
    if block is None:
        if warnings:
            print(json.dumps({"systemMessage": f"ai guard hook: {warnings}"}))
        return 0
    rule, reason = block
    log_block(rule, command, cwd, tool_input.get("description") or None)
    print(f"[{rule}] {reason}", file=sys.stderr)
    if warnings:
        print(f"(guard config warning: {warnings})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
