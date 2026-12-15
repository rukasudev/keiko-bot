"""The release rehearsal's tools: the guard never lets a production value into the VM
and never prints a value, the deploy steps run as GitHub runs them, and the soak's
verdict reads the growth the alert reads."""

import ast
import base64
import csv
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts.keiko.rehearsal import envcheck, release_steps, soak_report

pytestmark = pytest.mark.unit

CANARY_ID = "111111111111111111"
PRODUCTION_ID = "222222222222222222"
SECRET = "do-not-print-this-value"


def bot_token(bot_id):
    head = base64.urlsafe_b64encode(bot_id.encode()).decode().rstrip("=")
    return f"{head}.Gabcde.{SECRET}"


def canary_env(**overrides):
    values = {
        "APPLICATION_ENVIRONMENT": "dev",
        "DISCORD_BOT_TOKEN": bot_token(CANARY_ID),
        "APPLICATION_ID": CANARY_ID,
        "MONGO_URL": "mongodb://rehearsal-mongo:27017/?replicaSet=rs0",
        "REDIS_URL": "redis://rehearsal-redis:6379/0",
        "RUN_LOCAL_WEBHOOK_API": "true",
        "WEBHOOK_URL": "https://tunnel.example.test/v1/webhooks",
        "TWITCH_CLIENT_ID": "twitch-dev",
        "TWITCH_SECRET": SECRET,
        "TWITCH_HMAC_SECRET": SECRET,
        "HEARTBEAT_URL": "",
        "R2_BUCKET": "keiko-dev",
    }
    values.update(overrides)
    return {key: value for key, value in values.items() if value is not None}


VM_ONLY = {
    key: canary_env()[key]
    for key in (
        "APPLICATION_ENVIRONMENT",
        "MONGO_URL",
        "REDIS_URL",
        "RUN_LOCAL_WEBHOOK_API",
    )
}


@pytest.fixture
def checked(tmp_path, capsys):
    """Writes an env file and a conf, runs the guard as the VM does, and returns its
    exit code and output."""

    def run(env, mode=(), lines=None, conf=f"PROD_BOT_ID={PRODUCTION_ID}\n"):
        env_path = tmp_path / "rehearsal.env"
        env_path.write_text(
            lines
            if lines is not None
            else "".join(f"{key}={value}\n" for key, value in env.items())
        )
        env_path.chmod(0o600)
        conf_path = tmp_path / "rehearsal.conf"
        conf_path.write_text(conf)
        code = envcheck.main(["envcheck.py", str(env_path), str(conf_path), *mode])
        return code, capsys.readouterr().out

    return run


def test_the_guard_passes_the_test_bot_over_the_vm_databases(checked):
    code, out = checked(canary_env())

    assert code == 0, out
    assert f"bot id {CANARY_ID} is not production's {PRODUCTION_ID}" in out


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"APPLICATION_ENVIRONMENT": "prod"}, "APPLICATION_ENVIRONMENT must be dev"),
        (
            {"AWS_ACCESS_KEY_ID": "AKIA"},
            "AWS_ACCESS_KEY_ID must not be in the rehearsal",
        ),
        ({"MONGO_URL_PROD": "x"}, "MONGO_URL_PROD must not be in the rehearsal"),
        (
            {"MONGO_URL": "mongodb+srv://keiko.abcde.mongodb.net/guild"},
            "MONGO_URL names a production host",
        ),
        (
            {"REDIS_URL": "redis://localhost:6379/0"},
            "REDIS_URL must be redis://rehearsal",
        ),
        ({"HEARTBEAT_URL": "https://hc-ping.com/abc"}, "HEARTBEAT_URL must be empty"),
        ({"R2_BUCKET": "keiko-prod"}, "R2_BUCKET must not be keiko-prod"),
        (
            {"WEBHOOK_URL": "https://api.keikobot.com/v1/webhooks"},
            "WEBHOOK_URL names a production host",
        ),
        (
            {"DISCORD_BOT_TOKEN": bot_token(PRODUCTION_ID)},
            "DISCORD_BOT_TOKEN is production Keiko's token",
        ),
        (
            {"APPLICATION_ID": "333333333333333333"},
            "belongs to an app other than APPLICATION_ID",
        ),
        ({"TWITCH_SECRET": None}, "TWITCH_SECRET is missing or empty"),
    ],
)
def test_the_guard_refuses_whatever_could_reach_production(checked, change, refusal):
    code, out = checked(canary_env(**change))

    assert code == 1
    assert refusal in out, out
    assert SECRET not in out, "the guard prints names, never values"


def test_the_guard_wants_production_keikos_id_to_compare_the_token_with(checked):
    code, out = checked(canary_env(), conf="")

    assert code == 1
    assert "PROD_BOT_ID" in out


@pytest.mark.parametrize(
    ("line", "refusal"),
    [
        ('WEBHOOK_URL="https://tunnel.example.test"', "docker keeps the quotes"),
        ("WEBHOOK_URL=https://tunnel.example.test # dev", "docker keeps it"),
        ("export WEBHOOK_URL=https://tunnel.example.test", "not a KEY=VALUE line"),
    ],
)
def test_the_guard_refuses_a_line_docker_reads_otherwise(checked, line, refusal):
    env = canary_env(WEBHOOK_URL=None)
    lines = "".join(f"{key}={value}\n" for key, value in env.items()) + f"{line}\n"

    code, out = checked(env, lines=lines)

    assert code == 1
    assert refusal in out, out


def test_without_secrets_the_guard_wants_only_the_vm_databases(checked):
    assert checked(VM_ONLY, mode=["--no-secrets"])[0] == 0
    code, out = checked(canary_env(), mode=["--no-secrets"])
    assert code == 1
    assert "DISCORD_BOT_TOKEN has no place in this env file" in out
    assert SECRET not in out


def test_a_step_runs_the_vm_image_with_the_vm_env_file_instead_of_aws():
    step = {
        "name": "Check the migrations with the new image",
        "env": {"AWS_REGION": "${{ secrets.AWS_REGION }}", "SETTLE_SECONDS": 30},
        "run": "docker run --rm -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY "
        "-e AWS_REGION ${{ env.REGISTRY }}:${{ env.VERSION }} python -m app.migrations",
    }

    script = release_steps.script(step, {"MEMORY_LIMIT": "1536m"})

    assert (
        'docker run --rm --network "$NETWORK" --env-file "$ENV_FILE" "$IMAGE"' in script
    )
    assert (
        "export MEMORY_LIMIT=1536m" in script and "export SETTLE_SECONDS=30" in script
    )
    assert "AWS" not in script and "secrets." not in script


def test_a_step_that_names_another_secret_is_refused_rather_than_guessed():
    step = {"name": "Push", "run": "docker login -p ${{ secrets.DOCKERHUB_TOKEN }}"}

    with pytest.raises(release_steps.Refused, match="still names"):
        release_steps.script(step, {})


@pytest.mark.parametrize(
    ("condition", "outcomes", "failed", "expected"),
    [
        ("", {}, False, True),
        ("", {}, True, False),
        ("always()", {}, True, True),
        (
            "failure() && steps.ready.outcome == 'failure'",
            {"ready": "failure"},
            True,
            True,
        ),
        (
            "failure() && steps.ready.outcome == 'failure'",
            {"ready": "skipped"},
            True,
            False,
        ),
        ("steps.ready.outcome != 'success'", {"ready": "failure"}, True, False),
        ("${{ !cancelled() && (failure() || success()) }}", {}, True, True),
        (
            "failure() && (steps.replace.outcome == 'failure' "
            "|| steps.ready.outcome == 'failure')",
            {"replace": "success", "ready": "failure"},
            True,
            True,
        ),
    ],
)
def test_a_step_condition_reads_as_github_reads_it(
    condition, outcomes, failed, expected
):
    """Without a status function GitHub reads `success() && (...)`: a step whose
    condition names only outcomes still waits for the job to be green."""
    assert release_steps.holds(condition or "success()", outcomes, failed) is expected


@pytest.mark.parametrize(
    "condition",
    ["contains(github.ref, 'v1')", "steps.ready.outcome ==", "failure() &&& 1"],
)
def test_a_condition_the_rehearsal_cannot_read_is_refused(condition):
    with pytest.raises(release_steps.Refused):
        release_steps.holds(condition, {}, False)


def env_files(tmp_path, env):
    env_path = tmp_path / "vm-only.env"
    env_path.write_text("".join(f"{key}={value}\n" for key, value in env.items()))
    env_path.chmod(0o600)
    conf_path = tmp_path / "rehearsal.conf"
    conf_path.write_text(f"PROD_BOT_ID={PRODUCTION_ID}\n")
    return str(env_path), str(conf_path)


def job(*steps):
    return {"jobs": {"deploy": {"env": {}, "steps": list(steps)}}}


def test_the_job_skips_what_needs_docker_hub_and_follows_the_conditions(
    tmp_path, capfd
):
    workflow = job(
        {"name": "Login to Docker Hub", "uses": "docker/login-action@v3"},
        {"name": "Pull the version", "run": "exit 9"},
        {"name": "Start", "id": "start", "run": "echo started"},
        {"name": "Check", "id": "check", "run": "exit 1"},
        {"name": "Never", "run": "echo never"},
        {
            "name": "Fall back",
            "if": "failure() && steps.check.outcome == 'failure'",
            "run": "echo fell back",
        },
    )

    code = release_steps.run_job(workflow, *env_files(tmp_path, VM_ONLY))

    out = capfd.readouterr().out
    assert code == 1
    assert "skip step Login to Docker Hub: not rehearsed" in out
    assert "skip step Pull the version: not rehearsed" in out
    assert "started" in out and "fail step Check, exit 1" in out
    assert "skip step Never: its condition does not hold" in out
    assert "fell back" in out and "never" not in out.replace("skip step Never", "")


def test_a_step_the_selection_leaves_out_is_said_so(tmp_path, capfd):
    workflow = job({"name": "Clean Redis", "run": "echo cleaned"})

    release_steps.run_job(workflow, *env_files(tmp_path, VM_ONLY), only="migrat")

    assert "skip step Clean Redis: not selected" in capfd.readouterr().out


def test_no_step_starts_on_an_env_file_that_could_reach_production(tmp_path, capfd):
    """The guard is in the runner itself, so no wrapper can hand a step an env file
    holding AWS keys."""
    env = {**VM_ONLY, "AWS_ACCESS_KEY_ID": "AKIAREHEARSAL"}
    workflow = job({"name": "Start", "run": "echo started"})

    with pytest.raises(release_steps.Refused, match="envcheck refused"):
        release_steps.run_job(workflow, *env_files(tmp_path, env))

    out = capfd.readouterr().out
    assert "AWS_ACCESS_KEY_ID must not be in the rehearsal" in out
    assert "started" not in out and "AKIAREHEARSAL" not in out


def test_a_cancel_stops_the_running_step_and_runs_only_what_always_runs(tmp_path):
    """A SIGTERM is the cancel button: the step that runs stops, its outcome is
    `cancelled`, and only a step that asks for `always()` runs after it."""
    workflow = tmp_path / "release.yml"
    workflow.write_text(
        yaml.safe_dump(
            job(
                {"name": "Wait", "id": "wait", "run": "echo waiting; sleep 30"},
                {"name": "Next", "run": "echo next"},
                {
                    "name": "Fall back",
                    "if": "always() && steps.wait.outcome != 'success'",
                    "run": "echo fell back",
                },
            )
        )
    )
    env_file, conf_file = env_files(tmp_path, VM_ONLY)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "scripts.keiko.rehearsal.release_steps",
            str(workflow),
            "--run",
        ],
        cwd=Path(__file__).resolve().parents[2],
        env={"PATH": "/usr/bin:/bin", "ENV_FILE": env_file, "CONF": conf_file},
        stdout=subprocess.PIPE,
        text=True,
    )
    lines = []
    for line in process.stdout:
        lines.append(line)
        if line.startswith("waiting"):
            process.send_signal(signal.SIGTERM)
    process.wait(timeout=20)

    out = "".join(lines)
    assert process.returncode == 1, out
    assert "cancel step Wait, cancelled" in out
    assert "skip step Next: its condition does not hold" in out
    assert "fell back" in out


def test_the_tools_parse_as_the_vms_python_reads_them():
    """The VM runs these files with AlmaLinux 9's Python 3.9."""
    folder = Path(release_steps.__file__).parent
    for path in sorted(folder.glob("*.py")):
        ast.parse(path.read_text(), filename=str(path), feature_version=(3, 9))


def soak_csv(tmp_path, megabytes_a_day, hours=60, restarts=0):
    path = tmp_path / "soak.csv"
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            "ts_utc,epoch,status,restarts,oom_killed,started_at,cgroup_bytes,"
            "rss_bytes,held_entries,guilds,gateway,vm_available_bytes,load1,poke".split(
                ","
            )
        )
        for sample in range(hours * 12):
            seconds = sample * 300
            rss = 260e6 + seconds / 86400 * megabytes_a_day * 1e6
            writer.writerow(
                [
                    "2026-12-16T00:00:00Z",
                    1_800_000_000 + seconds,
                    "running",
                    restarts,
                    "false",
                    "2026-12-15T23:59:00Z",
                    f"{rss + 40e6:.0f}",
                    f"{rss:.0f}",
                    "form_sessions=0;images=12",
                    3,
                    1,
                    2_900_000_000,
                    0.05,
                    200,
                ]
            )
    return str(path)


@pytest.mark.parametrize(
    ("megabytes_a_day", "hours", "verdict"),
    [(2, 60, "PASSED"), (27, 60, "FAILED"), (2, 30, "INCOMPLETE")],
    ids=["flat", "v0.9.0's growth", "too short"],
)
def test_the_soak_passes_only_a_long_flat_curve(
    tmp_path, capsys, megabytes_a_day, hours, verdict
):
    code = soak_report.main([soak_csv(tmp_path, megabytes_a_day, hours)])

    out = capsys.readouterr().out
    assert f"Verdict: {verdict}" in out, out
    assert code == (0 if verdict == "PASSED" else 1)
