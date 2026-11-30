# ABOUTME: Unit tests for loading the factory config (config.toml in the factory home).
# ABOUTME: Uses real files in a temp dir; errors must name the config file.
from pathlib import Path

import pytest

from floop.config import (
    ConfigError,
    IsolationProfile,
    ProjectSettings,
    factory_home,
    load_config,
)

pytestmark = pytest.mark.unit


def write_config(home: Path, text: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(text)


def test_loads_flow_paths_relative_to_home(tmp_path):
    (tmp_path / "flows").mkdir()
    write_config(tmp_path, 'flow_paths = ["flows"]\n')
    config = load_config(tmp_path)
    assert config.flow_paths == [tmp_path / "flows"]
    assert config.home == tmp_path


def test_expands_tilde(tmp_path):
    write_config(tmp_path, 'flow_paths = ["~"]\n')
    assert load_config(tmp_path).flow_paths == [Path.home()]


def test_missing_file_names_path(tmp_path):
    with pytest.raises(ConfigError, match="config.toml"):
        load_config(tmp_path)


def test_invalid_toml_names_path(tmp_path):
    write_config(tmp_path, "flow_paths = [\n")
    with pytest.raises(ConfigError, match="config.toml"):
        load_config(tmp_path)


def test_flow_paths_must_be_list_of_strings(tmp_path):
    write_config(tmp_path, "flow_paths = 3\n")
    with pytest.raises(ConfigError, match="flow_paths"):
        load_config(tmp_path)


def test_missing_flow_dir_names_it(tmp_path):
    write_config(tmp_path, 'flow_paths = ["nope"]\n')
    with pytest.raises(ConfigError, match="nope"):
        load_config(tmp_path)


def test_opener_optional(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).opener is None
    write_config(tmp_path, 'flow_paths = []\nopener = "xdg-open"\n')
    assert load_config(tmp_path).opener == "xdg-open"


def test_home_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOOP_HOME", str(tmp_path))
    assert factory_home() == tmp_path
    monkeypatch.delenv("FLOOP_HOME")
    assert factory_home() == Path.home() / ".floop"


def test_isolation_profiles_map_names_to_executors(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.workspace-readwrite]\nexecutor = "local"\n')
    config = load_config(tmp_path)
    assert config.isolation == {"workspace-readwrite": IsolationProfile(executor="local")}


def test_no_isolation_profiles_by_default(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).isolation == {}


def test_isolation_profile_needs_executor(tmp_path):
    write_config(tmp_path, "flow_paths = []\n[isolation.rw]\n")
    with pytest.raises(ConfigError, match="isolation.rw"):
        load_config(tmp_path)


def test_isolation_profile_unknown_key_refused(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.rw]\nexecutor = "local"\nmout = "ro"\n')
    with pytest.raises(ConfigError, match="mout"):
        load_config(tmp_path)


def test_isolation_executor_not_available_refused(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.rw]\nexecutor = "docker"\n')
    with pytest.raises(ConfigError, match="docker.*local, sbx"):
        load_config(tmp_path)


def test_sbx_profile_with_mount(tmp_path):
    write_config(
        tmp_path,
        'flow_paths = []\n[isolation.ro]\nexecutor = "sbx"\nmount = "readonly"\n'
        '[isolation.rw]\nexecutor = "sbx"\n',
    )
    config = load_config(tmp_path)
    assert config.isolation["ro"] == IsolationProfile(executor="sbx", mount="readonly")
    assert config.isolation["rw"].mount == "readwrite"


def test_mount_must_be_readwrite_or_readonly(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.ro]\nexecutor = "sbx"\nmount = "ro"\n')
    with pytest.raises(ConfigError, match=r"\[isolation.ro\].*mount.*readwrite.*readonly"):
        load_config(tmp_path)


def test_local_executor_cannot_be_readonly(tmp_path):
    # local has no way to make the project read-only; never silently drop isolation.
    write_config(
        tmp_path, 'flow_paths = []\n[isolation.ro]\nexecutor = "local"\nmount = "readonly"\n'
    )
    with pytest.raises(ConfigError, match=r"\[isolation.ro\].*readonly.*sbx"):
        load_config(tmp_path)


def test_template_is_not_an_isolation_setting(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.rw]\nexecutor = "sbx"\ntemplate = "x"\n')
    with pytest.raises(ConfigError, match=r"template.*\[project"):
        load_config(tmp_path)


def test_project_templates_keyed_by_absolute_path(tmp_path):
    write_config(
        tmp_path,
        'flow_paths = []\n[project."~/scratch/floop-demo"]\ntemplate = "floop-java:latest"\n'
        '[project."/abs/py"]\n',
    )
    config = load_config(tmp_path)
    assert config.projects == {
        Path.home() / "scratch" / "floop-demo": ProjectSettings(template="floop-java:latest"),
        Path("/abs/py"): ProjectSettings(template=None),
    }


def test_no_projects_by_default(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).projects == {}


@pytest.mark.parametrize(
    "table, match",
    [
        ('[project."relative/p"]\ntemplate = "t"\n', "absolute"),
        ('[project."/p"]\ntemplate = 1\n', "template must be a string"),
        ('[project."/p"]\ntemplat = "t"\n', "unknown keys: templat"),
        ("project = 1\n", "project must be a table"),
    ],
)
def test_bad_project_tables_refused(tmp_path, table, match):
    write_config(tmp_path, "flow_paths = []\n" + table)
    with pytest.raises(ConfigError, match=match):
        load_config(tmp_path)


def test_template_for_a_workspace(tmp_path):
    write_config(tmp_path, f'flow_paths = []\n[project."{tmp_path}/p"]\ntemplate = "t:1"\n')
    config = load_config(tmp_path)
    assert config.template_for(tmp_path / "p") == "t:1"
    assert config.template_for(tmp_path / "p" / ".." / "p") == "t:1"
    assert config.template_for(tmp_path / "other") is None


def test_min_executor_defaults_to_local(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).min_executor == "local"


def test_min_executor_read(tmp_path):
    write_config(tmp_path, 'flow_paths = []\nmin_executor = "sbx"\n')
    assert load_config(tmp_path).min_executor == "sbx"


def test_min_executor_must_be_a_known_executor(tmp_path):
    write_config(tmp_path, 'flow_paths = []\nmin_executor = "sandbox"\n')
    with pytest.raises(ConfigError, match="min_executor.*local, sbx"):
        load_config(tmp_path)


def test_model_override_optional(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).model_override is None
    write_config(tmp_path, 'flow_paths = []\nmodel_override = "haiku"\n')
    assert load_config(tmp_path).model_override == "haiku"


def test_model_override_must_be_a_string(tmp_path):
    write_config(tmp_path, "flow_paths = []\nmodel_override = 3\n")
    with pytest.raises(ConfigError, match="model_override"):
        load_config(tmp_path)


def test_command_timeout_defaults_to_ten_minutes(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).command_timeout_min == 10
    write_config(tmp_path, "flow_paths = []\ncommand_timeout_min = 2.5\n")
    assert load_config(tmp_path).command_timeout_min == 2.5


@pytest.mark.parametrize("value", ["0", "-1", '"10"', "true"])
def test_command_timeout_must_be_a_positive_number(tmp_path, value):
    write_config(tmp_path, f"flow_paths = []\ncommand_timeout_min = {value}\n")
    with pytest.raises(ConfigError, match="command_timeout_min"):
        load_config(tmp_path)


def test_compaction_thresholds_have_defaults(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    config = load_config(tmp_path)
    assert (config.compact_above_tokens, config.compact_before_gate_above_tokens) == (
        150_000,
        50_000,
    )
    write_config(
        tmp_path,
        "flow_paths = []\ncompact_above_tokens = 1000\ncompact_before_gate_above_tokens = 10\n",
    )
    config = load_config(tmp_path)
    assert (config.compact_above_tokens, config.compact_before_gate_above_tokens) == (1000, 10)


@pytest.mark.parametrize("key", ["compact_above_tokens", "compact_before_gate_above_tokens"])
@pytest.mark.parametrize("value", ["0", "1.5", '"x"', "true"])
def test_compaction_thresholds_must_be_positive_integers(tmp_path, key, value):
    write_config(tmp_path, f"flow_paths = []\n{key} = {value}\n")
    with pytest.raises(ConfigError, match=key):
        load_config(tmp_path)


def test_project_key_matches_through_symlinks_and_letter_case(tmp_path):
    real = tmp_path / "Repos" / "Proj"
    real.mkdir(parents=True)
    (tmp_path / "link").symlink_to(real)
    write_config(tmp_path, f'flow_paths = []\n[project."{tmp_path}/link"]\ntemplate = "t:1"\n')
    config = load_config(tmp_path)
    assert config.template_for(real) == "t:1"
    if (tmp_path / "repos" / "proj").exists():  # case-insensitive disk (macOS default)
        assert config.template_for(tmp_path / "repos" / "proj") == "t:1"


def test_two_project_keys_for_one_folder_refused(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "q").symlink_to(tmp_path / "p")
    write_config(
        tmp_path,
        f'flow_paths = []\n[project."{tmp_path}/p"]\ntemplate = "a"\n'
        f'[project."{tmp_path}/q"]\ntemplate = "b"\n',
    )
    with pytest.raises(ConfigError, match="same folder"):
        load_config(tmp_path)


def test_any_shell_on_local_is_off_by_default(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).allow_any_shell_on_local is False
    write_config(tmp_path, "flow_paths = []\nallow_any_shell_on_local = true\n")
    assert load_config(tmp_path).allow_any_shell_on_local is True
    write_config(tmp_path, 'flow_paths = []\nallow_any_shell_on_local = "yes"\n')
    with pytest.raises(ConfigError, match="allow_any_shell_on_local"):
        load_config(tmp_path)


def test_project_env_parsed_and_missing_is_empty(tmp_path):
    write_config(
        tmp_path,
        'flow_paths = []\n[project."/a"]\nenv = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }\n'
        '[project."/b"]\ntemplate = "t"\n',
    )
    projects = load_config(tmp_path).projects
    assert projects[Path("/a")].env == {"UV_PROJECT_ENVIRONMENT": ".venv-sbx"}
    assert projects[Path("/b")].env == {}


@pytest.mark.parametrize(
    ("env", "match"),
    [
        ('"x"', "env must be a table"),
        ("{ A = 1 }", "env A must be a string"),
        ('{ "A-B" = "x" }', "A-B"),
        ('{ "1A" = "x" }', "1A"),
        ('{ FLOOP_TAG = "x" }', "FLOOP_TAG"),
        ('{ FLOOP_OTHER = "x" }', "FLOOP_OTHER"),
    ],
)
def test_bad_project_env_refused_naming_the_key(tmp_path, env, match):
    write_config(tmp_path, f'flow_paths = []\n[project."/p"]\nenv = {env}\n')
    with pytest.raises(ConfigError, match=match):
        load_config(tmp_path)


def test_env_for_a_workspace_also_through_a_symlink(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "p")
    write_config(tmp_path, f'flow_paths = []\n[project."{tmp_path}/p"]\nenv = {{ A = "1" }}\n')
    config = load_config(tmp_path)
    assert config.env_for(tmp_path / "p") == {"A": "1"}
    assert config.env_for(tmp_path / "link") == {"A": "1"}
    assert config.env_for(tmp_path / "other") == {}


def project_config(tmp_path, body: str, key: str | None = None):
    write_config(tmp_path / "ff", f'flow_paths = []\n[project."{key or tmp_path / "p"}"]\n{body}')
    return load_config(tmp_path / "ff")


def test_mounts_readonly_add_dirs_and_hidden_parsed_and_tilde_expanded(tmp_path):
    body = (
        'mounts_readonly = ["~/.m2/repository", "~/Acme/CLAUDE.md"]\n'
        'add_dirs = ["~/Acme"]\n'
        'hidden = [".env", "config/secret.yml", "~/Acme/CLAUDE.md"]\n'
    )
    config = project_config(tmp_path, body)
    settings = config.settings_for(tmp_path / "p")
    home = Path.home()
    assert settings.mounts_readonly == (home / ".m2/repository", home / "Acme/CLAUDE.md")
    assert settings.add_dirs == (home / "Acme",)
    assert settings.hidden == (Path(".env"), Path("config/secret.yml"), home / "Acme/CLAUDE.md")
    assert config.add_dirs_for(tmp_path / "p") == (home / "Acme",)


def test_add_dirs_may_be_the_project_a_parent_or_contain_a_mount(tmp_path):
    (tmp_path / "parent" / "p").mkdir(parents=True)
    key = tmp_path / "parent" / "p"
    for dirs in (key, tmp_path / "parent"):
        config = project_config(tmp_path, f'add_dirs = ["{dirs}"]\n', key=str(key))
        assert config.add_dirs_for(key) == (dirs,)
    body = f'mounts_readonly = ["{tmp_path}/shared/x"]\nadd_dirs = ["{tmp_path}/shared"]\n'
    assert project_config(tmp_path, body).add_dirs_for(tmp_path / "p") == (tmp_path / "shared",)


@pytest.mark.parametrize(
    "body, match",
    [
        ("mounts_readonly = 1\n", "mounts_readonly must be a list"),
        ("mounts_readonly = [1]\n", "mounts_readonly must be a list"),
        ('mounts_readonly = ["rel/x"]\n', "mounts_readonly entry 'rel/x' must be absolute"),
        ('mounts_readonly = ["/"]\n', "exposes too much"),
        ('mounts_readonly = ["~"]\n', "exposes too much"),
        (f'mounts_readonly = ["{Path.home().parent}"]\n', "exposes too much"),
        ('mounts_readonly = ["{tmp}/ff"]\n', "floop home"),
        ('mounts_readonly = ["{tmp}/ff/masks"]\n', "floop home"),
        ('mounts_readonly = ["{tmp}"]\n', "floop home"),
        ('mounts_readonly = ["{tmp}/p"]\n', "contains the project or is inside it"),
        ('mounts_readonly = ["{tmp}/p/sub"]\n', "contains the project or is inside it"),
        ('mounts_readonly = ["{tmp}/x/../y"]\n', "must not contain"),
        ("add_dirs = 'x'\n", "add_dirs must be a list"),
        ('add_dirs = ["rel"]\n', "add_dirs entry 'rel' must be absolute"),
        ('add_dirs = ["/"]\n', "exposes too much"),
        ('add_dirs = ["~"]\n', "exposes too much"),
        ('add_dirs = ["{tmp}/elsewhere"]\n', "adds nothing"),
        ("hidden = 'x'\n", "hidden must be a list"),
        ('hidden = [""]\n', "hidden entry '' must be a path inside the project"),
        ('hidden = ["."]\n', "hidden entry '.' must be a path inside the project"),
        ('hidden = ["../x"]\n', "hidden entry '../x' must be a path inside the project"),
        ('hidden = ["a/../../x"]\n', "must be a path inside the project"),
        ('hidden = ["/etc/passwd"]\n', "not inside a mounts_readonly path"),
        ('hidden = ["~/other/.env"]\n', "not inside a mounts_readonly path"),
        ("mount = []\n", "unknown keys: mount"),
    ],
)
def test_bad_sandbox_path_settings_refused_naming_the_table(tmp_path, body, match):
    write_config(
        tmp_path / "ff",
        f'flow_paths = []\n[project."{tmp_path}/p"]\n{body.replace("{tmp}", str(tmp_path))}',
    )
    with pytest.raises(ConfigError, match=rf"\[project.*/p\"\].*{match}"):
        load_config(tmp_path / "ff")


def test_hidden_absolute_inside_a_mount_is_accepted(tmp_path):
    body = f'mounts_readonly = ["{tmp_path}/ro"]\nhidden = ["{tmp_path}/ro/.env"]\n'
    config = project_config(tmp_path, body)
    assert config.settings_for(tmp_path / "p").hidden == (tmp_path / "ro" / ".env",)


def test_host_tools_default_empty_and_parsed(tmp_path):
    write_config(tmp_path, "")
    assert load_config(tmp_path).host_tools == ()
    write_config(tmp_path, 'host_tools = ["gh", "acli", "git"]\n')
    assert load_config(tmp_path).host_tools == ("gh", "acli", "git")


@pytest.mark.parametrize("value", ['"gh"', "[1]", '["/usr/bin/gh"]', '["bin/gh"]', '[""]'])
def test_bad_host_tools_are_config_errors(tmp_path, value):
    write_config(tmp_path, f"host_tools = {value}\n")
    with pytest.raises(ConfigError, match="host_tools"):
        load_config(tmp_path)
