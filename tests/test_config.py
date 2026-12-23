"""What the configuration reads, and what the bot can boot without.

The heartbeat URL is optional: a deploy that never created the parameter, or
whose role may not read it, must still start, with the heartbeat off. So are
the application emojis the notices' buttons wear, and the seven parameters of
Loki and R2: without them the logs stay on stdout and in the hourly files, and the
backup and the archive go to the logs files channel. The version comes from the
environment the deploy sets, and reads `dev` anywhere else. The webhook API listens
on 5000 unless `WEBHOOK_API_PORT` names another port, for a Mac whose AirPlay holds it.
"""

from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from app.config import AppConfig, app_version
from app.integrations import loki, r2
from tests.helpers.config import production_config

pytestmark = pytest.mark.unit

HEARTBEAT = "/keiko/heartbeat/url"
KICK_ID = "/keiko/kick/client_id"
KICK_SECRET = "/keiko/kick/client_secret"
ROOMS = {"ROOMS_URL": "/keiko/rooms/url", "ROOMS_SECRET": "/keiko/rooms/secret"}
OBSERVABILITY = {
    "LOKI_URL": "/keiko/loki/url",
    "LOKI_USER": "/keiko/loki/user",
    "LOKI_TOKEN": "/keiko/loki/token",
    "R2_ENDPOINT": "/keiko/r2/endpoint",
    "R2_BUCKET": "/keiko/r2/bucket",
    "R2_ACCESS_KEY_ID": "/keiko/r2/access_key_id",
    "R2_SECRET_ACCESS_KEY": "/keiko/r2/secret_access_key",
}


def test_a_heartbeat_parameter_never_created_leaves_the_heartbeat_off(monkeypatch):
    config, _ = production_config(monkeypatch, missing={HEARTBEAT})

    assert config.HEARTBEAT_URL == ""


def test_a_heartbeat_parameter_the_bot_may_not_read_leaves_the_heartbeat_off(
    monkeypatch,
):
    config, _ = production_config(monkeypatch, denied={HEARTBEAT})

    assert config.HEARTBEAT_URL == ""


def test_production_reads_the_heartbeat_url_from_ssm(monkeypatch):
    config, ssm = production_config(monkeypatch)

    assert config.HEARTBEAT_URL == f"value of {HEARTBEAT}"
    assert HEARTBEAT in ssm.asked


def test_production_reads_the_kick_credentials_from_ssm(monkeypatch):
    config, _ = production_config(monkeypatch)

    assert config.KICK_CLIENT_ID == f"value of {KICK_ID}"
    assert config.KICK_CLIENT_SECRET == f"value of {KICK_SECRET}"


def test_kick_parameters_never_created_leave_kick_off_and_the_bot_starts(monkeypatch):
    config, _ = production_config(monkeypatch, missing={KICK_ID, KICK_SECRET})

    assert (config.KICK_CLIENT_ID, config.KICK_CLIENT_SECRET) == ("", "")


def test_production_reads_the_rooms_service_from_ssm(monkeypatch):
    config, _ = production_config(monkeypatch)

    assert {name: getattr(config, name) for name in ROOMS} == {
        name: f"value of {parameter}" for name, parameter in ROOMS.items()
    }


def test_rooms_parameters_never_created_close_the_rooms_and_the_bot_starts(
    monkeypatch,
):
    config, _ = production_config(monkeypatch, missing=set(ROOMS.values()))

    assert (config.ROOMS_URL, config.ROOMS_SECRET) == ("", "")


def test_a_mandatory_parameter_that_is_missing_still_stops_the_boot(monkeypatch):
    with pytest.raises(ClientError):
        production_config(monkeypatch, missing={"/keiko/discord/bot_token"})


def test_the_local_heartbeat_url_defaults_to_empty(monkeypatch):
    monkeypatch.delenv("HEARTBEAT_URL", raising=False)
    config = AppConfig.__new__(AppConfig)

    config.get_local_configs()

    assert config.HEARTBEAT_URL == ""


def test_the_webhook_api_listens_on_5000_unless_the_environment_names_a_port(
    monkeypatch,
):
    config = AppConfig.__new__(AppConfig)

    monkeypatch.delenv("WEBHOOK_API_PORT", raising=False)
    assert config.webhook_api_port() == 5000

    monkeypatch.setenv("WEBHOOK_API_PORT", "5055")
    assert config.webhook_api_port() == 5055


def test_the_version_is_the_one_the_deploy_names(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "v1.0.0")

    assert app_version() == "v1.0.0"


def test_the_version_reads_dev_when_the_deploy_names_none(monkeypatch):
    monkeypatch.delenv("APP_VERSION", raising=False)

    assert app_version() == "dev"


def test_the_boot_never_asks_ssm_for_an_openai_key(monkeypatch):
    """The integration that read it was imported by nothing, and is gone."""
    config, ssm = production_config(monkeypatch)

    assert "/keiko/openai/api_key" not in ssm.asked
    assert not hasattr(config, "OPENAI_API_KEY")


def test_production_reads_loki_and_r2_from_their_seven_parameters(monkeypatch):
    config, ssm = production_config(monkeypatch)

    for name, parameter in OBSERVABILITY.items():
        assert getattr(config, name) == f"value of {parameter}"
    assert loki.settings(config) == loki.Settings(
        "value of /keiko/loki/url",
        "value of /keiko/loki/user",
        "value of /keiko/loki/token",
    )
    assert r2.settings(config).bucket == "value of /keiko/r2/bucket"


@pytest.mark.parametrize("refusal", ["missing", "denied"])
def test_loki_and_r2_parameters_never_created_leave_both_off_and_the_bot_starts(
    monkeypatch, refusal
):
    config, _ = production_config(monkeypatch, **{refusal: set(OBSERVABILITY.values())})

    assert all(getattr(config, name) == "" for name in OBSERVABILITY)
    assert loki.settings(config) is None
    assert r2.settings(config) is None


def test_one_missing_r2_value_leaves_r2_off(monkeypatch):
    config, _ = production_config(monkeypatch, missing={"/keiko/r2/secret_access_key"})

    assert r2.settings(config) is None
    assert loki.settings(config) is not None


def test_a_local_run_reads_loki_and_r2_from_the_environment(monkeypatch):
    for name in OBSERVABILITY:
        monkeypatch.setenv(name, f"local {name}")
    config = AppConfig.__new__(AppConfig)

    config.get_local_configs()

    assert all(getattr(config, name) == f"local {name}" for name in OBSERVABILITY)


def test_the_bot_never_names_the_laptops_read_tokens():
    """The read tokens of the log reader live on the maintainer's laptop alone: no
    module of the bot reads them, so neither SSM nor the image ever holds one."""
    root = Path(__file__).resolve().parents[1] / "app"
    named = [
        str(path.relative_to(root.parent))
        for path in root.rglob("*.py")
        if "LOKI_READ_TOKEN" in path.read_text(encoding="utf-8")
        or "R2_READ_" in path.read_text(encoding="utf-8")
    ]

    assert named == []
