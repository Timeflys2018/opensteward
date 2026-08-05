from __future__ import annotations

from unione.core.agent.approval_gate import _is_read_command, _is_bash_smart_override, _PerCallEval


class TestIsReadCommand:
    def test_single_word_reads(self) -> None:
        assert _is_read_command("cat README.md") is True
        assert _is_read_command("ls -la") is True
        assert _is_read_command("head -20 file.txt") is True
        assert _is_read_command("grep -r pattern src/") is True
        assert _is_read_command("pwd") is True
        assert _is_read_command("whoami") is True
        assert _is_read_command("find . -name '*.py'") is True
        assert _is_read_command("wc -l src/main.py") is True
        assert _is_read_command("jq '.name' package.json") is True

    def test_prefix_reads(self) -> None:
        assert _is_read_command("git status") is True
        assert _is_read_command("git log --oneline -20") is True
        assert _is_read_command("git diff HEAD") is True
        assert _is_read_command("git show HEAD:src/main.py") is True
        assert _is_read_command("git branch -a") is True
        assert _is_read_command("python -c 'print(1+1)'") is True
        assert _is_read_command("python3 -c 'import sys; print(sys.version)'") is True
        assert _is_read_command("docker ps") is True
        assert _is_read_command("pip list") is True
        assert _is_read_command("npm list") is True

    def test_write_commands_not_in_whitelist(self) -> None:
        assert _is_read_command("rm -rf /") is False
        assert _is_read_command("rm file.txt") is False
        assert _is_read_command("git push origin main") is False
        assert _is_read_command("git push --force") is False
        assert _is_read_command("git reset --hard") is False
        assert _is_read_command("sudo anything") is False
        assert _is_read_command("chmod 777 /etc/passwd") is False
        assert _is_read_command("mkdir new_dir") is False
        assert _is_read_command("mv old new") is False
        assert _is_read_command("cp -r src dst") is False
        assert _is_read_command("pip install requests") is False
        assert _is_read_command("npm install") is False
        assert _is_read_command("docker run hello-world") is False
        assert _is_read_command("docker build .") is False
        assert _is_read_command("kubectl delete pod foo") is False

    def test_empty_and_whitespace(self) -> None:
        assert _is_read_command("") is False
        assert _is_read_command("   ") is False

    def test_strips_leading_whitespace(self) -> None:
        assert _is_read_command("  cat README.md") is True
        assert _is_read_command("  git status") is True

    def test_pipes_not_in_whitelist(self) -> None:
        assert _is_read_command("echo hi | sh") is True  # echo is read — UX layer, not security
        assert _is_read_command("bash -c 'rm -rf /'") is False  # bash not in whitelist


class TestIsBashSmartOverride:
    def _make_eval(self, canonical_name: str, command: str) -> _PerCallEval:
        return _PerCallEval(
            call={"id": "tc_1", "function": {"name": canonical_name, "arguments": {"command": command}}},
            llm_tool_name=canonical_name,
            raw_args={"command": command},
            canonical_name=canonical_name,
            call_tier="approval",
            tier_source="user-default",
            forced_server=None,
        )

    def test_smart_mode_bash_read_returns_true(self) -> None:
        ev = self._make_eval("bash", "cat README.md")
        assert _is_bash_smart_override(ev, "smart") is True

    def test_smart_mode_bash_write_returns_false(self) -> None:
        ev = self._make_eval("bash", "rm -rf /")
        assert _is_bash_smart_override(ev, "smart") is False

    def test_always_mode_never_overrides(self) -> None:
        ev = self._make_eval("bash", "cat README.md")
        assert _is_bash_smart_override(ev, "always") is False

    def test_never_mode_not_relevant(self) -> None:
        ev = self._make_eval("bash", "rm -rf /")
        assert _is_bash_smart_override(ev, "never") is False

    def test_non_bash_tool_never_overrides(self) -> None:
        ev = self._make_eval("write", "")
        assert _is_bash_smart_override(ev, "smart") is False

    def test_git_status_smart_override(self) -> None:
        ev = self._make_eval("bash", "git status")
        assert _is_bash_smart_override(ev, "smart") is True

    def test_git_push_no_override(self) -> None:
        ev = self._make_eval("bash", "git push origin main")
        assert _is_bash_smart_override(ev, "smart") is False
