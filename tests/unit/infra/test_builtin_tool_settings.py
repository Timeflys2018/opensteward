from zeyi.infra.settings import (
    BuiltinToolSettings,
    OfficeReadSettings,
    Settings,
    SkillSettings,
    WebFetchSettings,
)


class TestBuiltinToolSettingsDefaults:
    def test_web_fetch_enabled_default_true(self):
        assert BuiltinToolSettings().web_fetch_enabled is True

    def test_grep_enabled_default_true(self):
        assert BuiltinToolSettings().grep_enabled is True

    def test_glob_enabled_default_true(self):
        assert BuiltinToolSettings().glob_enabled is True

    def test_fetch_mcp_resource_enabled_default_false(self):
        assert BuiltinToolSettings().fetch_mcp_resource_enabled is False

    def test_office_read_enabled_default_false(self):
        assert BuiltinToolSettings().office_read_enabled is False


class TestBuiltinToolSettingsAlias:
    def test_camel_case_alias_parsing(self):
        s = BuiltinToolSettings.model_validate(
            {
                "webFetchEnabled": False,
                "grepEnabled": False,
                "globEnabled": False,
                "fetchMcpResourceEnabled": True,
                "officeReadEnabled": True,
            }
        )
        assert s.web_fetch_enabled is False
        assert s.grep_enabled is False
        assert s.glob_enabled is False
        assert s.fetch_mcp_resource_enabled is True
        assert s.office_read_enabled is True

    def test_snake_case_also_accepted(self):
        s = BuiltinToolSettings.model_validate(
            {"web_fetch_enabled": False, "fetch_mcp_resource_enabled": True}
        )
        assert s.web_fetch_enabled is False
        assert s.fetch_mcp_resource_enabled is True

    def test_office_read_snake_case_accepted(self):
        s = BuiltinToolSettings.model_validate(
            {"office_read_enabled": True}
        )
        assert s.office_read_enabled is True


class TestOfficeReadSettingsDefaults:
    def test_default_max_chars(self):
        assert OfficeReadSettings().max_chars == 200_000

    def test_default_allowed_extensions(self):
        assert OfficeReadSettings().allowed_extensions == [".docx", ".xlsx", ".pptx"]


class TestOfficeReadSettingsAlias:
    def test_camel_case_alias_parsing(self):
        s = OfficeReadSettings.model_validate(
            {
                "maxChars": 50_000,
                "allowedExtensions": [".docx"],
            }
        )
        assert s.max_chars == 50_000
        assert s.allowed_extensions == [".docx"]


class TestOfficeReadSettingsValidation:
    def test_max_chars_must_be_positive(self):
        import pytest
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            OfficeReadSettings(max_chars=0)
        with pytest.raises(ValidationError):
            OfficeReadSettings(max_chars=-1)


class TestWebFetchSettingsDefaults:
    def test_default_timeout(self):
        assert WebFetchSettings().timeout_seconds == 30.0

    def test_default_max_chars(self):
        assert WebFetchSettings().max_chars == 200_000

    def test_default_allowed_schemes_https_only(self):
        assert WebFetchSettings().allowed_schemes == ["https"]

    def test_default_allowed_domains_empty(self):
        assert WebFetchSettings().allowed_domains == []


class TestWebFetchSettingsAlias:
    def test_camel_case_alias_parsing(self):
        s = WebFetchSettings.model_validate(
            {
                "timeoutSeconds": 5.0,
                "maxChars": 50_000,
                "allowedSchemes": ["https", "http"],
                "allowedDomains": ["docs.python.org"],
            }
        )
        assert s.timeout_seconds == 5.0
        assert s.max_chars == 50_000
        assert s.allowed_schemes == ["https", "http"]
        assert s.allowed_domains == ["docs.python.org"]


class TestWebFetchSettingsValidation:
    def test_timeout_must_be_positive(self):
        from pydantic import ValidationError
        import pytest

        with pytest.raises(ValidationError):
            WebFetchSettings(timeout_seconds=0.0)
        with pytest.raises(ValidationError):
            WebFetchSettings(timeout_seconds=-1.0)

    def test_max_chars_must_be_positive(self):
        from pydantic import ValidationError
        import pytest

        with pytest.raises(ValidationError):
            WebFetchSettings(max_chars=0)


class TestSkillSettingsClaudePaths:
    def test_personal_claude_default(self):
        assert SkillSettings().personal_claude_skills_dir == "~/.claude/skills"

    def test_project_claude_default(self):
        assert SkillSettings().project_claude_skills_dir == ".claude/skills"

    def test_existing_paths_preserved(self):
        s = SkillSettings()
        assert s.workspace_skills_dir == "skills"
        assert s.project_agents_skills_dir == ".agents/skills"
        assert s.managed_skills_dir == "~/.opensteward/skills"
        assert s.personal_agents_skills_dir == "~/.agents/skills"
        assert s.bundled_skills_dir is None

    def test_claude_paths_overridable(self):
        s = SkillSettings.model_validate(
            {
                "personal_claude_skills_dir": "/custom/personal",
                "project_claude_skills_dir": "custom/project",
            }
        )
        assert s.personal_claude_skills_dir == "/custom/personal"
        assert s.project_claude_skills_dir == "custom/project"


class TestSettingsRootMounting:
    def test_default_settings_includes_builtin_tools(self):
        s = Settings()
        assert isinstance(s.builtin_tools, BuiltinToolSettings)
        assert s.builtin_tools.web_fetch_enabled is True
        assert s.builtin_tools.fetch_mcp_resource_enabled is False
        assert s.builtin_tools.office_read_enabled is False

    def test_default_settings_includes_web_fetch(self):
        s = Settings()
        assert isinstance(s.web_fetch, WebFetchSettings)
        assert s.web_fetch.allowed_schemes == ["https"]

    def test_default_settings_includes_office_read(self):
        s = Settings()
        assert isinstance(s.office_read, OfficeReadSettings)
        assert s.office_read.max_chars == 200_000
        assert s.office_read.allowed_extensions == [".docx", ".xlsx", ".pptx"]

    def test_root_alias_builtin_tools_camel_case(self):
        s = Settings.model_validate(
            {
                "builtinTools": {
                    "webFetchEnabled": False,
                    "fetchMcpResourceEnabled": True,
                    "officeReadEnabled": True,
                },
                "webFetch": {"timeoutSeconds": 10.0},
                "officeRead": {"maxChars": 50_000},
            }
        )
        assert s.builtin_tools.web_fetch_enabled is False
        assert s.builtin_tools.fetch_mcp_resource_enabled is True
        assert s.builtin_tools.office_read_enabled is True
        assert s.web_fetch.timeout_seconds == 10.0
        assert s.office_read.max_chars == 50_000
