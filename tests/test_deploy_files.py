"""Guard rails on the deploy files (Docker is not installed on the dev machine, so these are
plain-text checks of the promises made to the owner of the shared VM)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tc.common.config import Settings

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = (ROOT / "docker" / "compose.yaml").read_text(encoding="utf-8")
DOCKERFILE = (ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8")


def _active_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]


def test_compose_publishes_no_port_at_all():
    active = "\n".join(_active_lines(COMPOSE))
    assert not re.search(r"^\s*ports\s*:", active, re.M)
    assert "expose" not in active.lower()
    assert "network_mode" not in active and "privileged" not in active
    assert not re.search(r"^\s*EXPOSE\b", DOCKERFILE, re.M | re.I)


def test_compose_caps_cpu_memory_and_logs():
    lines = _active_lines(COMPOSE)
    assert 'cpus: "0.5"' in lines
    assert "mem_limit: 768m" in lines
    assert "restart: unless-stopped" in lines
    assert "driver: json-file" in lines
    assert 'max-size: "10m"' in lines and 'max-file: "3"' in lines


def test_compose_is_valid_yaml_with_the_expected_structure():
    yaml = pytest.importorskip("yaml")  # present transitively; not a project dependency
    doc = yaml.safe_load(COMPOSE)
    svc = doc["services"]["collector"]
    assert doc["name"] == "tc-collector" and list(doc["services"]) == ["collector"]
    assert "ports" not in svc and "expose" not in svc
    assert (svc["cpus"], svc["mem_limit"], svc["restart"]) == ("0.5", "768m", "unless-stopped")
    assert svc["logging"]["options"] == {"max-size": "10m", "max-file": "3"}
    assert svc["healthcheck"]["test"][-1] == "tc.health"
    assert svc["cap_drop"] == ["ALL"]


def test_compose_healthcheck_volume_and_env_file():
    lines = _active_lines(COMPOSE)
    assert any("tc.health" in ln for ln in lines)
    assert "env_file: ../.env" in lines
    volumes = [ln for ln in lines if ln.startswith("- ../data:/app/data")]
    assert len(volumes) == 1  # the only mount: no docker.sock, no host paths outside data/
    assert "docker.sock" not in COMPOSE


def test_dockerfile_is_slim_non_root_and_lf():
    assert re.search(r"^FROM python:3\.12-slim\s*$", DOCKERFILE, re.M)
    users = re.findall(r"^USER\s+(\S+)", DOCKERFILE, re.M)
    assert users and users[-1] not in ("root", "0")
    assert 'CMD ["python", "-m", "tc"]' in DOCKERFILE
    for path in (ROOT / "docker" / "Dockerfile", ROOT / "docker" / "compose.yaml"):
        assert b"\r\n" not in path.read_bytes(), f"{path.name} must use LF endings"


VM_SH = ROOT / "scripts" / "vm.sh"


def _git_bash() -> str | None:
    bash = shutil.which("bash")
    if bash is None or "system32" in bash.lower():  # WSL launcher, not a real bash here
        return None
    return bash


def test_vm_script_is_lf_and_only_drives_its_own_compose_project():
    text = VM_SH.read_text(encoding="utf-8")
    assert b"\r\n" not in VM_SH.read_bytes()
    code = [ln.split("#")[0] for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    code = "\n".join(code)
    # every compose call goes through dc(), pinned to docker/compose.yaml
    assert code.count("compose -f") == 1 and '"$ROOT/docker/compose.yaml"' in code
    for forbidden in ("prune", "docker rm ", "docker stop", "ufw", "iptables", "sysctl",
                      "crontab", "HF_TOKEN\")\"\n"):  # fmt: skip
        assert forbidden not in code, forbidden
    assert 'echo "$v"' not in code and "printf '%s' \"$v\"" not in code  # token never printed
    # system changes live only in prepare(), which first refuses while calls are active
    prepare = code.split("\nprepare() {", 1)[1].split("\n}\n", 1)[0]
    assert prepare.index("calls_active") < prepare.index("apt-get")
    outside = code.replace(prepare, "")
    assert "apt-get" not in outside and "systemctl enable" not in outside
    assert "calls_active" in code.split("\ncheck_prereqs() {", 1)[1].split("\n}\n", 1)[0]


OCI_SH = ROOT / "scripts" / "oci_create_vm.sh"


def test_oci_script_only_creates_one_always_free_vm():
    text = OCI_SH.read_text(encoding="utf-8")
    assert b"\r\n" not in OCI_SH.read_bytes()
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    calls = re.findall(r"\boci (?:compute|search|iam|network)[\w .-]*", code)
    verbs = {c.split()[1] + " " + c.split()[2] for c in calls if len(c.split()) > 2}
    allowed = {"compute instance", "compute image", "search resource"}
    assert verbs <= allowed, verbs
    destructive = (
        r"\b(instance (terminate|action|update)|delete|security-list|vcn update|--force)\b"
    )
    assert not re.search(destructive, code), re.search(destructive, code)
    shapes = set(re.findall(r"VM\.Standard\.[\w.]+", code))
    assert shapes == {"VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"}  # Always Free only
    assert '"ocpus": 1, "memoryInGBs": 6' in code
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text)  # no IP in the repo
    assert "PRIVATE KEY" not in text


START_SH = ROOT / "scripts" / "oci_start_vm.sh"


def test_oci_start_script_only_starts_the_collector_vm():
    text = START_SH.read_text(encoding="utf-8")
    assert b"\r\n" not in START_SH.read_bytes()
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    actions = re.findall(r"--action (\w+)", code)
    assert actions == ["START"], actions  # never STOP, RESET or SOFTRESET
    assert not re.search(r"\b(terminate|update|delete|--force)\b", code)
    assert "NAME=tc-collector" in code and "siwel" not in code
    assert not re.search(r"ocid1\.", text)  # finds the VM by name, no id in the repo
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text)


STOPGAP_SH = ROOT / "scripts" / "stopgap_collect.sh"
STOPGAP_WF = ROOT / ".github" / "workflows" / "stopgap-collector.yml"


def test_stopgap_never_uploads_and_never_drops_the_last_save():
    code = STOPGAP_SH.read_text(encoding="utf-8")
    assert b"\r\n" not in STOPGAP_SH.read_bytes()
    assert 'export HF_TOKEN="" HF_REPO=""' in code  # dry run: no Hugging Face upload
    save = code.split("save() {", 1)[1].split("\n}\n", 1)[0]
    assert save.index("release upload") < save.index("delete-asset")  # delete only after upload
    assert '[ "$a" = "$name" ] ||' in save
    assert "--clobber" not in code
    restore = code.split("last_saved=$(assets", 1)[1].split('echo "restored', 1)[0]
    assert restore.count("|| exit 1") == 2  # a failed download or untar stops the run
    wf = STOPGAP_WF.read_text(encoding="utf-8")
    assert "cancel-in-progress: false" in wf and "group: stopgap-collector" in wf
    assert "bash scripts/stopgap_collect.sh" in wf
    chain = wf.split("bash scripts/stopgap_collect.sh", 1)[1]  # next run queued last
    assert "gh workflow run stopgap-collector.yml" in chain and "actions: write" in wf
    assert "always()" not in wf  # never after a failure: no restart loop


@pytest.mark.parametrize(
    "script", [OCI_SH, START_SH, STOPGAP_SH], ids=["create", "start", "stopgap"]
)
def test_oci_script_syntax(script):
    bash = _git_bash()
    if bash is None:
        pytest.skip("bash not available")
    res = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_vm_script_syntax():
    bash = _git_bash()
    if bash is None:
        pytest.skip("bash not available")
    res = subprocess.run([bash, "-n", str(VM_SH)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize(
    ("verb", "unit", "refused"),
    [("none", "none", False), ("is-active", "coturn", True), ("is-enabled", "siwel-push", True)],
)
def test_vm_script_refuses_only_while_the_calls_are_on(verb, unit, refused):
    bash = _git_bash()
    if bash is None:
        pytest.skip("bash not available")
    fake = f'systemctl() {{ [ "$1" = "{verb}" ] && [ "$3" = "{unit}" ]; }}'
    script = (
        f'source "{VM_SH.as_posix()}"; {fake}; if calls_active; then echo yes; else echo no; fi'
    )
    res = subprocess.run([bash, "-c", script], capture_output=True, text=True)
    assert res.stdout.strip() == ("yes" if refused else "no"), res.stderr


def test_vm_script_set_env_replaces_values_without_printing_them(tmp_path):
    bash = _git_bash()
    if bash is None:
        pytest.skip("bash not available")
    (tmp_path / ".env").write_text("HF_REPO=\nHF_TOKEN=\nPOLL_SECONDS=120\n", encoding="utf-8")
    script = (
        f'source "{VM_SH.as_posix()}"; ROOT="{tmp_path.as_posix()}"; '
        r"set_env HF_TOKEN 'hf_abc/+=&\x'; set_env HF_REPO 'me/ds'; set_env NEW_KEY 1; "
        'printf "%s|%s" "$(get_env HF_REPO)" "$(get_env POLL_SECONDS)"'
    )
    res = subprocess.run([bash, "-c", script], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert res.stdout == "me/ds|120"
    lines = (tmp_path / ".env").read_text(encoding="utf-8").splitlines()
    assert lines == ["HF_REPO=me/ds", r"HF_TOKEN=hf_abc/+=&\x", "POLL_SECONDS=120", "NEW_KEY=1"]
    assert list(tmp_path.iterdir()) == [tmp_path / ".env"]  # no temp file left


def test_env_example_lists_every_documented_variable_with_the_right_defaults():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    values = dict(re.findall(r"^([A-Z_]+)=(.*)$", text, re.M))
    for key in (
        "POLL_SECONDS", "HF_REPO", "HF_TOKEN", "CONTACT_EMAIL", "MAX_LOCAL_MB",
        "RAW_SAMPLE_EVERY_MIN", "RUN_FOR_MINUTES", "TRIP_UPDATES_URL", "ALERTS_URL",
        "STATIC_GTFS_URL",
    ):  # fmt: skip
        assert key in values, key
    defaults = Settings(_env_file=None)
    assert int(values["POLL_SECONDS"]) == defaults.poll_seconds == 120
    assert int(values["MAX_LOCAL_MB"]) == defaults.max_local_mb == 2048
    assert int(values["RAW_SAMPLE_EVERY_MIN"]) == defaults.raw_sample_every_min == 60
    assert int(values["RUN_FOR_MINUTES"]) == defaults.run_for_minutes == 0
    assert values["TRIP_UPDATES_URL"] == defaults.trip_updates_url
    assert values["HF_TOKEN"] == ""  # never ship a secret in the example


def test_github_workflows_are_valid_yaml():
    """A step name with ': ' once made GitHub reject the nightly workflow silently."""
    import yaml

    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
        doc = yaml.safe_load(wf.read_text(encoding="utf-8"))
        assert doc["jobs"], wf.name


def test_nightly_runs_unless_the_newest_archived_day_is_already_used():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "nightly_fresh", ROOT / "scripts" / "nightly_fresh.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.up_to_date("2026-12-13", "2026-12-13", True)  # nothing new: skip
    assert not mod.up_to_date("2026-12-13", "2026-12-12", True)  # a new day was archived: run
    assert not mod.up_to_date("2026-12-13", "2026-12-13", False)  # timetables to refresh: run
    assert not mod.up_to_date(None, "2026-12-13", True) and not mod.up_to_date(
        "2026-12-13", None, True
    )
    wf = (ROOT / ".github" / "workflows" / "nightly-model.yml").read_text(encoding="utf-8")
    assert "python3 scripts/nightly_fresh.py" in wf
    demo = (ROOT / "src" / "tc" / "learn" / "demo_model.py").read_text(encoding="utf-8")
    assert '"archive.json"' in demo and "newest_day" in demo
