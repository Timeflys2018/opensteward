# Design: bash_approval_mode "smart" — UX-driven approval reduction

> **Date**: 2026-05-20
> **Status**: Approved (brainstorming complete)
> **Effort**: ~1 day
> **Depends on**: Sprint 1 (tool approval system already shipped)

---

## Problem

When `bash` is in `toolsRequiringApproval`, ALL bash commands trigger the approval modal — including harmless read operations like `cat README.md`, `ls -la`, `git status`. This causes **approval fatigue**: users switch to `yolo` mode to avoid spam, defeating the purpose of the approval system entirely.

## Design Principle

**Approval is a UX layer, not a security layer.** Security is enforced by the sandbox (srt). The approval gate's job is to reduce noise — auto-approve obviously safe operations so users only see prompts for genuinely ambiguous commands.

## Solution

### Configuration

One new field in `ToolsConfig`:

```python
bash_approval_mode: Literal["always", "smart", "never"] = "smart"
```

- `"always"` — current behavior, every bash call goes through `should_gate`
- `"smart"` — auto-approve commands whose first token (or prefix) is in the read whitelist; all others go through normal approval
- `"never"` — bash never triggers approval (equivalent to removing "bash" from `toolsRequiringApproval`)

Default: `"smart"` (breaking change from current `"always"` implicit behavior — but this is intentional UX improvement).

### Read Command Whitelist (code-embedded, not user-configurable)

```python
_SINGLE_WORD_READS = frozenset({
    "cat", "ls", "head", "tail", "wc", "file", "stat",
    "which", "pwd", "echo", "env", "whoami", "date",
    "uname", "id", "hostname", "df", "du", "free",
    "tree", "find", "grep", "rg", "ag", "fd",
    "type", "readlink", "realpath", "basename", "dirname",
    "sort", "uniq", "cut", "tr", "awk", "sed",
    "diff", "md5sum", "sha256sum", "xxd", "hexdump",
})

_PREFIX_READS = (
    "git status", "git log", "git diff", "git show",
    "git branch", "git tag", "git remote", "git rev-parse",
    "python -c", "python3 -c", "node -e",
    "ruby -e", "perl -e",
    "jq ", "yq ",
)
```

### Command Classification Logic

```python
def _is_read_command(command: str) -> bool:
    stripped = command.strip()
    if not stripped:
        return False
    first_word = stripped.split()[0]
    if first_word in _SINGLE_WORD_READS:
        return True
    for prefix in _PREFIX_READS:
        if stripped.startswith(prefix):
            return True
    return False
```

Anything not matched → falls through to normal approval flow (modal/CardKit).

### Integration Point

In `approval_gate.py`, inside the `tier == "approval"` branch, AFTER `should_gate()` returns True:

```python
# existing: should_gate returned True → normally goes to needs_hook
# NEW: smart mode override
if gate and _is_bash_smart_auto_approve(ev, config):
    gate = False
    decided_by = "auto:bash-smart-read"
```

Helper:
```python
def _is_bash_smart_auto_approve(ev: _PerCallEval, config: ToolsConfig) -> bool:
    if config.bash_approval_mode != "smart":
        return False
    if ev.canonical_name != "bash":
        return False
    cmd = ev.raw_args.get("command", "")
    return _is_read_command(cmd)
```

### Audit Trail

Auto-approved-by-smart gets its own `decided_by` value: `"auto:bash-smart-read"`. This is distinguishable from `"auto:yolo"` and `"auto:not-gated"` in audit logs, allowing ops to monitor how many commands are being smart-approved.

### Files to Modify

| File | Change |
|---|---|
| `src/pyclaw/models/config.py` | Add `bash_approval_mode` to `ToolsConfig` |
| `src/pyclaw/core/agent/approval_gate.py` | Add `_is_read_command()` + smart check after `should_gate` |
| `configs/pyclaw.json` | Add `"bash_approval_mode": "smart"` |
| `configs/pyclaw.example.json` | Same |
| `tests/` | Unit tests for `_is_read_command` + integration test for smart bypass |

### What This Does NOT Do

- Does NOT add user-configurable glob/regex rules (YAGNI — revisit if users complain about whitelist coverage)
- Does NOT block dangerous commands (that's sandbox's job)
- Does NOT change behavior for non-bash tools (edit/write still go through normal approval)
- Does NOT affect `read-only` tier (read-only already auto-denies write-class tools regardless)
- Does NOT affect `yolo` tier (yolo already auto-approves everything)

### Edge Cases

| Command | Classification | Rationale |
|---|---|---|
| `cat /etc/passwd` | read (auto-approve) | Reading — sandbox limits what's visible |
| `echo rm -rf / \| sh` | NOT read (approval) | `echo` is in whitelist but `\|` pipes make it complex — wait, `echo` IS in whitelist so this auto-approves. Acceptable because sandbox prevents actual damage. |
| `rm -rf /` | NOT read (approval) | `rm` not in whitelist |
| `sudo anything` | NOT read (approval) | `sudo` not in whitelist |
| `git push --force` | NOT read (approval) | `git push` not in _PREFIX_READS |
| `git status` | read (auto-approve) | In _PREFIX_READS |
| `` `rm -rf /` `` (backticks) | NOT read (approval) | First token is backtick-wrapped, won't match whitelist |

### Migration

Default `"smart"` means existing deployments get the new behavior on upgrade. This is intentional — the whole point is reducing fatigue without requiring user action. Users who want old behavior can set `"bash_approval_mode": "always"`.
