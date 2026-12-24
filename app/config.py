import logging
import os
from os.path import dirname, join
from typing import Any

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

from app.constants import DBConfigs as constants


def app_version() -> str:
    """The release this process runs, as the deploy names it, or `dev`."""
    return os.getenv("APP_VERSION") or "dev"


def is_production() -> bool:
    """Whether this process runs as production, as the image's environment says."""
    return (os.getenv("APPLICATION_ENVIRONMENT") or "").upper() == "PROD"


def ssm_client() -> Any:
    """The SSM client production reads its parameters with."""
    return boto3.client("ssm", region_name=constants.SSM_REGION)


def mongo_url(ssm: Any | None = None) -> str:
    """The Mongo URL alone: SSM's in production, else the environment's or `.env`'s."""
    return _url("/keiko/mongo/url", "MONGO_URL", ssm)


def redis_url(ssm: Any | None = None) -> str:
    """The Redis URL alone: SSM's in production, else the environment's or `.env`'s."""
    return _url("/keiko/redis/url", "REDIS_URL", ssm)


def _url(parameter_name: str, variable: str, ssm: Any | None) -> str:
    if is_production():
        parameter = (ssm or ssm_client()).get_parameter(
            Name=parameter_name, WithDecryption=True
        )
        return parameter["Parameter"]["Value"]

    if not os.getenv(variable):
        load_dotenv(join(dirname(__file__), "..", ".env"))
    return os.getenv(variable) or ""


class AppConfig:
    """
    Represents an in-memory copy of the configuration .json file for the bot
    """

    def __init__(self):
        dotenv_path = join(dirname(__file__), "..", ".env")
        load_dotenv(dotenv_path, override=True)

        self.ENVIRONMENT = os.getenv("APPLICATION_ENVIRONMENT")
        self.APP_VERSION = app_version()
        self.DEBUG = os.getenv("DEBUG")
        self.ANALYTICS_ENABLED = (
            os.getenv("ANALYTICS_ENABLED", "true").lower() != "false"
        )
        self.DEBUG_LOGS_ENABLED = (
            os.getenv("DEBUG_LOGS_ENABLED", "true").lower() != "false"
        )
        self.get_ssm_configs() if self.is_prod() else self.get_local_configs()

    def get_local_configs(self):
        self.BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")
        self.MONGO_URL = os.getenv("MONGO_URL")
        self.TWITCH_CLIENT_ID = os.getenv("TWITCH_CLIENT_ID")
        self.TWITCH_SECRET = os.getenv("TWITCH_SECRET")
        self.TWITCH_HMAC_SECRET = os.getenv("TWITCH_HMAC_SECRET")
        self.KICK_CLIENT_ID = os.getenv("KICK_CLIENT_ID", "")
        self.KICK_CLIENT_SECRET = os.getenv("KICK_CLIENT_SECRET", "")
        self.REDIS_URL = os.getenv("REDIS_URL")
        self.APPLICATION_ID = os.getenv("APPLICATION_ID")
        self.NOTION_TOKEN = os.getenv("NOTION_TOKEN")
        self.DETECT_LANGUAGE_API_KEY = os.getenv("DETECT_LANGUAGE_API_KEY")
        self.RUN_LOCAL_WEBHOOK_API = os.getenv("RUN_LOCAL_WEBHOOK_API")
        self.WEBHOOK_URL = os.getenv("WEBHOOK_URL")
        self.YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")
        self.YOUTUBE_HUB_SECRET = os.getenv("YOUTUBE_HUB_SECRET")
        self.REMINDER_APPLICATION_ID = os.getenv("REMINDER_APPLICATION_ID")
        self.REMINDER_AUTH_PASSWORD = os.getenv("REMINDER_AUTH_PASSWORD")
        self.REMINDER_API_KEY = os.getenv("REMINDER_API_KEY")
        self.HEARTBEAT_URL = os.getenv("HEARTBEAT_URL", "")
        self.BACKUP_AGE_PUBLIC_KEY = os.getenv("BACKUP_AGE_PUBLIC_KEY", "")
        self.LOKI_URL = os.getenv("LOKI_URL", "")
        self.LOKI_USER = os.getenv("LOKI_USER", "")
        self.LOKI_TOKEN = os.getenv("LOKI_TOKEN", "")
        self.R2_ENDPOINT = os.getenv("R2_ENDPOINT", "")
        self.R2_BUCKET = os.getenv("R2_BUCKET", "")
        self.R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "")
        self.R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "")
        self.ROOMS_URL = os.getenv("ROOMS_URL", "")
        self.ROOMS_SECRET = os.getenv("ROOMS_SECRET", "")

    def get_ssm_configs(self):
        ssm = ssm_client()

        self.APPLICATION_ID = ssm.get_parameter(Name="/keiko/discord/application_id")[
            "Parameter"
        ]["Value"]
        self.RUN_LOCAL_WEBHOOK_API = ssm.get_parameter(
            Name="/keiko/discord/run_local_webhook_api"
        )["Parameter"]["Value"]
        self.WEBHOOK_URL = ssm.get_parameter(Name="/keiko/webhook/url")["Parameter"][
            "Value"
        ]
        self.BOT_TOKEN = ssm.get_parameter(
            Name="/keiko/discord/bot_token", WithDecryption=True
        )["Parameter"]["Value"]
        self.MONGO_URL = mongo_url(ssm)
        self.TWITCH_CLIENT_ID = ssm.get_parameter(
            Name="/keiko/twitch/client_id", WithDecryption=True
        )["Parameter"]["Value"]
        self.TWITCH_SECRET = ssm.get_parameter(
            Name="/keiko/twitch/secret", WithDecryption=True
        )["Parameter"]["Value"]
        self.TWITCH_HMAC_SECRET = ssm.get_parameter(
            Name="/keiko/twitch/hmac_secret", WithDecryption=True
        )["Parameter"]["Value"]
        self.KICK_CLIENT_ID = self.get_optional_parameter(ssm, "/keiko/kick/client_id")
        self.KICK_CLIENT_SECRET = self.get_optional_parameter(
            ssm, "/keiko/kick/client_secret"
        )
        self.YOUTUBE_API_KEY = ssm.get_parameter(
            Name="/keiko/youtube/api_key", WithDecryption=True
        )["Parameter"]["Value"]
        try:
            self.YOUTUBE_HUB_SECRET = ssm.get_parameter(
                Name="/keiko/youtube/hub_secret", WithDecryption=True
            )["Parameter"]["Value"]
        except ClientError as error:
            logging.getLogger(__name__).warning(
                f"/keiko/youtube/hub_secret could not be read ({error.response['Error']['Code']}): "
                "YouTube notices are refused and nothing is subscribed until it can"
            )
            self.YOUTUBE_HUB_SECRET = None
        self.REDIS_URL = redis_url(ssm)
        self.NOTION_TOKEN = ssm.get_parameter(
            Name="/keiko/notion/token", WithDecryption=True
        )["Parameter"]["Value"]
        self.DETECT_LANGUAGE_API_KEY = ssm.get_parameter(
            Name="/keiko/detect_language/api_key", WithDecryption=True
        )["Parameter"]["Value"]
        self.REMINDER_APPLICATION_ID = ssm.get_parameter(
            Name="/keiko/reminder/application_id", WithDecryption=True
        )["Parameter"]["Value"]
        self.REMINDER_AUTH_PASSWORD = ssm.get_parameter(
            Name="/keiko/reminder/auth_password", WithDecryption=True
        )["Parameter"]["Value"]
        self.REMINDER_API_KEY = ssm.get_parameter(
            Name="/keiko/reminder/api_key", WithDecryption=True
        )["Parameter"]["Value"]
        self.HEARTBEAT_URL = self.get_optional_parameter(ssm, "/keiko/heartbeat/url")
        self.BACKUP_AGE_PUBLIC_KEY = self.get_optional_parameter(
            ssm, "/keiko/backup/age_public_key"
        )
        self.LOKI_URL = self.get_optional_parameter(ssm, "/keiko/loki/url")
        self.LOKI_USER = self.get_optional_parameter(ssm, "/keiko/loki/user")
        self.LOKI_TOKEN = self.get_optional_parameter(ssm, "/keiko/loki/token")
        self.R2_ENDPOINT = self.get_optional_parameter(ssm, "/keiko/r2/endpoint")
        self.R2_BUCKET = self.get_optional_parameter(ssm, "/keiko/r2/bucket")
        self.R2_ACCESS_KEY_ID = self.get_optional_parameter(
            ssm, "/keiko/r2/access_key_id"
        )
        self.R2_SECRET_ACCESS_KEY = self.get_optional_parameter(
            ssm, "/keiko/r2/secret_access_key"
        )
        self.ROOMS_URL = self.get_optional_parameter(ssm, "/keiko/rooms/url")
        self.ROOMS_SECRET = self.get_optional_parameter(ssm, "/keiko/rooms/secret")

    def get_optional_parameter(self, ssm, name: str) -> str:
        """A parameter the bot runs without: empty when it is missing or cannot be read."""
        try:
            return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"][
                "Value"
            ]
        except ClientError:
            return ""

    async def load_db_configs(self, store: Any) -> None:
        """Read Keiko's settings and the Notion integration from `store`, the boot's
        repositories."""
        db_configs = await store.keiko_settings.find_keiko_settings()
        presence = db_configs[constants.KEIKO_PRESENCE]
        admin_configs = db_configs[constants.KEIKO_OPERATOR]

        self.STATUS = presence[constants.KEIKO_STATUS]
        self.DESCRIPTION = presence[constants.KEIKO_DESCRIPTION]
        self.ACTIVITY = presence[constants.KEIKO_ACTIVITY]
        self.OWNER_ID = db_configs[constants.KEIKO_OWNER_ID]
        self.PREFIX = db_configs[constants.KEIKO_PREFIX]

        notion_configs = await store.keiko_integrations.find_integration(
            constants.INTEGRATION_NOTION
        )
        self.NOTION_ENABLED = notion_configs.get(constants.INTEGRATION_NOTION_ENABLED)
        self.NOTION_DATABASE_ID = notion_configs.get(
            constants.INTEGRATION_NOTION_DATABASE_ID
        )

        self.ADMIN_GUILD_ID = int(admin_configs[constants.ADMIN_GUILD_ID])
        self.ADMIN_REPORTS_CHANNEL_ID = int(
            admin_configs[constants.ADMIN_REPORTS_CHANNEL_ID]
        )
        self.ADMIN_LOGS_CHANNEL_ID = int(admin_configs[constants.ADMIN_LOGS_CHANNEL_ID])
        self.ADMIN_LOGS_COMMAND_CALL_ID = int(
            admin_configs[constants.ADMIN_LOGS_COMMAND_CALL_ID]
        )
        self.ADMIN_LOGS_ERROR_CHANNEL_ID = int(
            admin_configs[constants.ADMIN_LOGS_ERROR_CHANNEL_ID]
        )
        self.ADMIN_LOGS_FILES_CHANNEL_ID = int(
            admin_configs[constants.ADMIN_LOGS_FILES_CHANNEL_ID]
        )
        self.ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID = int(
            admin_configs.get(constants.ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID, 0)
        )
        self.ADMIN_DUMP_CHANNEL_ID = int(admin_configs[constants.ADMIN_DUMP_CHANNEL_ID])

    def is_dev(self) -> bool:
        return self.ENVIRONMENT.upper() == "DEV"

    def is_prod(self) -> bool:
        return is_production()

    def is_debug(self) -> bool:
        return False if self.DEBUG is None else self.DEBUG.lower() == "true"

    def run_local_webhook_api(self) -> bool:
        return self.RUN_LOCAL_WEBHOOK_API.lower() == "true"

    def webhook_api_port(self) -> int:
        return int(os.getenv("WEBHOOK_API_PORT") or 5000)
