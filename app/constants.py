from pathlib import Path
from typing import Any, Final

import discord

ASSETS_ROOT: Final[Path] = Path(__file__).resolve().parent / "assets"


class Style:
    BLANK_FIELD_NAME: Final[str] = "\u200b"
    WORD_JOINER: Final[str] = "\u2060"
    PLATFORM_LOGOS_ROOT: Final[Path] = ASSETS_ROOT / "platforms"
    FONT: Final[str] = "Poppins-Bold.ttf"


class DBConfigs:
    SSM_REGION: Final[str] = "sa-east-1"

    KEIKO_ACTIVITY: Final[str] = "activity"
    KEIKO_STATUS: Final[str] = "status"
    KEIKO_DESCRIPTION: Final[str] = "description"
    KEIKO_ROTATES: Final[str] = "rotates"
    KEIKO_OWNER_ID: Final[str] = "owner_id"
    KEIKO_PREFIX: Final[str] = "prefix"
    KEIKO_PRESENCE: Final[str] = "presence"
    KEIKO_OPERATOR: Final[str] = "operator"

    INTEGRATION_NOTION: Final[str] = "notion"
    INTEGRATION_NOTION_ENABLED: Final[bool] = "enabled"
    INTEGRATION_NOTION_DATABASE_ID: Final[str] = "database_id"

    ADMIN_GUILD_ID: Final[str] = "admin_guild_id"
    ADMIN_REPORTS_CHANNEL_ID: Final[str] = "admin_reports_channel_id"
    ADMIN_LOGS_CHANNEL_ID: Final[str] = "admin_logs_channel_id"
    ADMIN_LOGS_COMMAND_CALL_ID: Final[str] = "admin_logs_command_call_id"
    ADMIN_LOGS_ERROR_CHANNEL_ID: Final[str] = "admin_logs_error_channel_id"
    ADMIN_LOGS_FILES_CHANNEL_ID: Final[str] = "admin_logs_files_channel_id"
    ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID: Final[str] = "admin_logs_bot_actions_channel_id"
    ADMIN_DUMP_CHANNEL_ID: Final[str] = "admin_dump_channel_id"

    REDIS_SOCKET_TIMEOUT_SECONDS: Final[float] = 5.0
    MONGO_SERVER_SELECTION_TIMEOUT_SECONDS: Final[float] = 5.0
    MONGO_CONNECT_TIMEOUT_SECONDS: Final[float] = 5.0
    MONGO_SOCKET_TIMEOUT_SECONDS: Final[float] = 20.0
    MONGO_BOOT_WAIT_SECONDS: Final[float] = 30.0
    MONGO_THREAD_WAIT_SECONDS: Final[float] = 30.0
    MONGO_THREAD_BATCH: Final[int] = 500
    FATAL_START_BACKOFF_SECONDS: Final[int] = 300
    FATAL_START_PHRASE: Final[str] = "Discord refused to start the bot"
    FATAL_START_CLOSE_CODES: Final[frozenset[int]] = frozenset(
        {4004, 4010, 4011, 4012, 4013}
    )
    READY_PHRASE: Final[str] = "Keiko is connected to Discord and ready"
    IMAGE_DOWNLOAD_TIMEOUT_SECONDS: Final[float] = 10.0
    IMAGE_DOWNLOAD_CHUNK_BYTES: Final[int] = 64 * 1024
    IMAGE_MAX_BYTES: Final[int] = 10 * 1024 * 1024
    IMAGE_MAX_PIXELS: Final[int] = 4096 * 4096
    IMAGE_MAX_OPEN_PIXELS: Final[int] = 8192 * 8192
    IMAGE_CACHE_SIZE: Final[int] = 32
    IMAGE_MAX_SIZE: Final[tuple[int, int]] = (1024, 1024)
    IMAGE_FORMATS: Final[tuple[str, ...]] = ("PNG", "JPEG", "GIF", "WEBP")
    IMAGE_EMOJI_FONTS: Final[tuple[tuple[str, int], ...]] = (
        ("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109),
        ("/System/Library/Fonts/Apple Color Emoji.ttc", 160),
    )
    IMAGE_UNMAPPED_CHARACTER: Final[str] = "\U0010ffff"

    COG_CACHE_TTL_SECONDS: Final[int] = 60 * 5
    COG_CACHE_MISSING_TTL_SECONDS: Final[int] = 60
    COG_CACHE_LAST_KNOWN_SIZE: Final[int] = 1024
    ACCOUNT_LOOKUP_SECONDS: Final[int] = 3600
    ACCOUNT_LOOKUP_SIZE: Final[int] = 1024
    CACHE_COG_KEY: Final[str] = "cache:cog:{guild_id}:{cog}"
    CACHE_PICTURE_KEY: Final[str] = "cache:picture:{digest}"
    SETTINGS_MEMO_KEY: Final[str] = "settings:{guild_id}"
    COG_MEMO_KEY: Final[str] = "cog:{guild_id}:{cog}"
    LANGUAGES_MEMO_KEY: Final[str] = "languages"
    PRESENCE_MEMO_KEY: Final[str] = "presence"
    SETTINGS_MEMO_SIZE: Final[int] = 1024
    COG_CACHE_RETRY_SECONDS: Final[int] = 30
    COG_CACHE_WARN_SECONDS: Final[int] = 60 * 5

    AGE_HEADER_BYTES: Final[int] = 1024
    AGE_CHUNK_BYTES: Final[int] = 64 * 1024
    AGE_TAG_BYTES: Final[int] = 16

    BACKUP_COLLECTIONS: Final[dict[str, tuple[str, ...] | None]] = {
        "analytics": None,
        "audit": None,
        "configs": ("admin", "data"),
        "events": None,
        "guild": None,
        "keiko": None,
        "migrations": ("changelog",),
        "notifications": None,
        "reminders": None,
    }
    BACKUP_SKIPPED_COLLECTIONS: Final[tuple[str, ...]] = (
        "audit.errors",
        "configs.integrations",
        "guild.logs",
        "keiko.integrations",
    )

    ADMIN_CHANNELS: Final[tuple[str, ...]] = (
        ADMIN_LOGS_CHANNEL_ID,
        ADMIN_LOGS_COMMAND_CALL_ID,
        ADMIN_LOGS_ERROR_CHANNEL_ID,
        ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID,
        ADMIN_LOGS_FILES_CHANNEL_ID,
        ADMIN_REPORTS_CHANNEL_ID,
        ADMIN_DUMP_CHANNEL_ID,
    )
    ADMIN_CONFIGS_LIST: Final[list] = [ADMIN_GUILD_ID, *ADMIN_CHANNELS]


class Migrations:
    """How the migrations runner holds its lock, times a version and accepts a server."""

    LOCK_SECONDS: Final[int] = 15 * 60
    TRANSACTION_BUDGET_SECONDS: Final[float] = 30.0
    TRANSACTION_COMMIT_SECONDS: Final[float] = 10.0
    COMMIT_RETRY_PAUSE_SECONDS: Final[float] = 0.2
    DAY_SECONDS: Final[int] = 60 * 60 * 24
    MIN_SERVER_VERSION: Final[tuple[int, int]] = (5, 0)
    SYSTEM_DATABASES: Final[frozenset[str]] = frozenset({"admin", "config", "local"})
    REDIS_ROLE_PREFIXES: Final[tuple[str, ...]] = (
        "cache:",
        "claim:",
        "throttle:",
        "window:",
    )
    REDIS_RETIRED_PATTERNS: Final[tuple[str, ...]] = (
        "command.call:*",
        "command.error:*",
        "guild:*:block_links:*",
        "guild:*:analytics:*",
        "guild:*:cog.*",
        "twitch:stream:*:notified",
        "youtube:video:*:notified",
        "stream_elements:*",
        "streamelements:*",
    )
    REDIS_SCAN_BATCH: Final[int] = 500
    REDIS_CHECK_SAMPLE: Final[int] = 20


class Dependencies:
    """What Keiko waits on without running it: its names, how long it waits, who waits."""

    NAMES: Final[tuple[str, ...]] = (
        "mongo",
        "redis",
        "discord",
        "twitch",
        "youtube",
        "reminders",
        "notion",
        "translate",
        "stream_elements",
        "kick",
        "loki",
        "r2",
        "rooms",
    )
    LATENCY_BUCKETS: Final[tuple[float, ...]] = (
        0.001,
        0.005,
        0.025,
        0.1,
        0.25,
        0.5,
        1.0,
        2.5,
        5.0,
        10.0,
        20.0,
    )
    LANGUAGE_DETECTION_TIMEOUT_SECONDS: Final[float] = 5.0
    HTTP_CONNECT_TIMEOUT_SECONDS: Final[float] = 5.0
    HTTP_READ_TIMEOUT_SECONDS: Final[float] = 15.0
    BLOCKING_IO_THREADS: Final[int] = 32
    LOOP_IO_THREADS: Final[int] = 4
    BLOCKING_IO_STOP_WAIT_SECONDS: Final[float] = 5.0
    FIRST_ANSWER_AGE_BUCKETS: Final[tuple[float, ...]] = (
        0.25,
        0.5,
        1.0,
        1.5,
        2.0,
        2.5,
        3.0,
        5.0,
        10.0,
    )
    INTERACTION_REQUESTS_BUCKETS: Final[tuple[float, ...]] = (0, 1, 2, 3, 4, 6, 8, 12)
    DISCORD_ROUTES: Final[tuple[tuple[str, str, str], ...]] = (
        ("callback", "POST", r"/interactions/\d+/[^/]+/callback$"),
        ("original_get", "GET", r"/webhooks/\d+/[^/]+/messages/@original$"),
        ("followup_send", "POST", r"/webhooks/\d+/[^/]+$"),
        ("followup_edit", "PATCH", r"/webhooks/\d+/[^/]+/messages/[^/]+$"),
        ("followup_delete", "DELETE", r"/webhooks/\d+/[^/]+/messages/[^/]+$"),
        ("channel_send", "POST", r"/channels/\d+/messages$"),
        ("attachments_refresh", "POST", r"/attachments/refresh-urls$"),
    )


class Observability:
    """Where Keiko's log lines go and how long each copy stays: Grafana Cloud Loki,
    the hourly files on disk and in Cloudflare R2."""

    GRAFANA_URL: Final[str] = ""
    GRAFANA_LOGS_DATASOURCE: Final[str] = ""
    LOKI_APP_LABEL: Final[str] = "keiko"
    LOKI_BACKOFF_SECONDS: Final[tuple[float, float]] = (5.0, 60.0)
    DROPS_WINDOW_MINUTES: Final[int] = 60
    LOKI_SILENT_MINUTES: Final[int] = 15
    LOGS_DIRECTORY: Final[str] = "logs"
    LOG_FILE_STEM: Final[str] = "keiko_logs_%Y-%m-%dT%H"
    LOG_FILES_UPLOADED_FOLDER: Final[str] = "uploaded"
    LOG_FILES_UPLOAD_MINUTE: Final[int] = 2
    LOG_FILES_KEPT_HOURS: Final[int] = 48
    LOG_FILES_UNSENT_DAYS: Final[int] = 7
    R2_LINK_SECONDS: Final[int] = 7 * 24 * 60 * 60
    BACKUPS_KEPT_DAYS: Final[int] = 30  # the bucket lock on backups/
    R2_ATTEMPTS: Final[int] = 3


class FeaturePermissions:
    SENDS_TO_A_CHANNEL: Final[tuple[str, ...]] = (
        "view_channel",
        "send_messages",
        "embed_links",
    )
    MODERATES_THE_SERVER: Final[tuple[str, ...]] = (
        "administrator",
        "manage_guild",
        "manage_roles",
        "ban_members",
    )


class Commands:
    ENABLED_KEY: Final[str] = "enabled"
    EDITED_KEY: Final[str] = "edited"
    PAUSED_KEY: Final[str] = "paused"
    UNPAUSED_KEY: Final[str] = "unpaused"
    DISABLED_KEY: Final[str] = "disabled"
    ADDED_KEY: Final[str] = "added"
    REMOVED_KEY: Final[str] = "removed"

    MEMBERS_RECENT_SIZE: Final[int] = 5000
    MEMBERS_RECENT_SECONDS: Final[float] = 10 * 60

    # block links
    BLOCK_LINKS_ALLOWED_CHATS_KEY: Final[str] = "allowed_chats"
    BLOCK_LINKS_ALLOWED_ROLES_KEY: Final[str] = "allowed_roles"
    BLOCK_LINKS_ALLOWED_LINKS_KEY: Final[str] = "allowed_links"
    BLOCK_LINKS_ANSWER_KEY: Final[str] = "answer"
    BLOCK_LINKS_MODE_KEY: Final[str] = "mode"
    BLOCK_LINKS_CUSTOM_LINKS_KEY: Final[str] = "custom_links"
    BLOCK_LINKS_LINK_KEY: Final[str] = "link"
    BLOCK_LINKS_MATCH_TYPE_KEY: Final[str] = "match_type"
    BLOCK_LINKS_ADD_CUSTOM_KEY: Final[str] = "add_custom"

    BLOCK_LINKS_DIAGNOSTIC_MAX_LINKS: Final[int] = 5
    BLOCK_LINKS_EVENTS_MAX_PER_MESSAGE: Final[int] = 3
    BLOCK_LINKS_EVENTS_READ_LIMIT: Final[int] = 200

    # analytics
    ANALYTICS_EVENTS_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 90
    EVENTS_ACTIVITY_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 90
    EVENTS_INTERACTIONS_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 90
    EVENTS_HISTORY_READ_LIMIT: Final[int] = 200
    ANALYTICS_MONTHLY_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 400
    ANALYTICS_PROFILE_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 365
    ANALYTICS_QUEUE_MAXSIZE: Final[int] = 5000
    ANALYTICS_FLUSH_SECONDS: Final[float] = 5.0
    ANALYTICS_FLUSH_BATCH: Final[int] = 200
    ANALYTICS_FLUSH_MAX_BATCHES: Final[int] = 25
    ANALYTICS_MAX_PROPS: Final[int] = 16
    ANALYTICS_MAX_VALUE_LENGTH: Final[int] = 64
    ANALYTICS_PRIVATE_VALUE_LENGTH: Final[int] = 100
    ANALYTICS_TIMELINE_READ_LIMIT: Final[int] = 25
    ANALYTICS_REPORT_READ_LIMIT: Final[int] = 10000
    RETENTION_DAYS: Final[int] = 400
    RETENTION_SERVERS_PER_NIGHT: Final[int] = 200
    RETENTION_DELETE_BATCH: Final[int] = 5000
    ANALYTICS_DIGEST_HOUR: Final[int] = 9
    ANALYTICS_DIGEST_WEEKDAY: Final[int] = 0
    ANALYTICS_DIGEST_WINDOW_DAYS: Final[int] = 7
    ANALYTICS_ARCHIVE_HOUR: Final[int] = 1
    ANALYTICS_ARCHIVE_MINUTE: Final[int] = 30
    ANALYTICS_ARCHIVE_FIELDS: Final[tuple[str, ...]] = (
        "_id",
        "ts",
        "type",
        "cog",
        "actor",
        "session_id",
        "props",
        "v",
    )
    ANALYTICS_RECOVERY_WINDOW_SECONDS: Final[int] = 60 * 60
    ANALYTICS_RECOVERY_MAX_PENDING: Final[int] = 256
    ANALYTICS_LIFETIME_ADMINS_MAX: Final[int] = 25
    ANALYTICS_OVERVIEW_DAYS: Final[int] = 30
    ADMIN_FIND_SERVERS: Final[int] = 20
    ADMIN_FIND_PEOPLE: Final[int] = 5
    ADMIN_FIND_LENGTH: Final[int] = 100
    ADMIN_LATEST_EVENTS: Final[int] = 5
    ADMIN_EXACT_DATE_DAYS: Final[int] = 14
    ADMIN_BACKUP_LOOKBACK_HOURS: Final[int] = 26
    COMMAND_LATENCY_EDGES_MS: Final[tuple[int, ...]] = (250, 500, 1000, 2000, 5000)
    TRACE_RUNS_SLOW_MS: Final[int] = 2000
    TRACE_RUNS_SLOW_SESSION_MS: Final[int] = 15 * 60 * 1000
    TRACE_RUNS_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 30
    TRACE_RUNS_QUEUE_MAXSIZE: Final[int] = 1000
    TALLIES_FLUSH_SECONDS: Final[float] = 10.0
    TALLIES_BULK_SIZE: Final[int] = 100
    TALLIES_CEILING: Final[int] = 10000
    TALLIES_FLUSH_KEYS_BUCKETS: Final[tuple[float, ...]] = (
        1,
        5,
        10,
        25,
        50,
        100,
        250,
        1000,
        10000,
    )
    STREAM_ELEMENTS_TIMEOUT_SECONDS: Final[float] = 5.0
    REDIS_REPORT_WINDOW: Final[str] = "window:report:{user_id}"

    DEBUG_LOGS_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 30

    DEBUG_LOGS_QUEUE_MAXSIZE: Final[int] = 5000
    DEBUG_LOGS_FLUSH_BATCH: Final[int] = 200
    DEBUG_LOGS_FLUSH_MAX_BATCHES: Final[int] = 25
    DEBUG_LOGS_MESSAGE_MAX_LENGTH: Final[int] = 8000
    DEBUG_LOGS_TRACEBACK_MAX_LENGTH: Final[int] = 16000
    BACKUP_HOUR: Final[int] = 1
    BACKUP_MINUTE: Final[int] = 0
    BACKUP_RETENTION_DAYS: Final[int] = 30
    DAILY_LOGS_RETENTION_DAYS: Final[int] = 90
    LOGS_FILES_DELETES_PER_PASS: Final[int] = 100

    HEARTBEAT_SECONDS: Final[int] = 60
    HEARTBEAT_TIMEOUT_SECONDS: Final[float] = 10.0
    HEARTBEAT_LAG_BUCKETS: Final[tuple[float, ...]] = (
        0.25,
        1.0,
        5.0,
        15.0,
        60.0,
        300.0,
    )

    BIRTHDAY_RECONCILE_MINUTES: Final[int] = 30
    BIRTHDAY_RECONCILE_BATCH: Final[int] = 50

    SCHEDULES_CHECK_SECONDS: Final[int] = 30
    SCHEDULES_DUE_LIMIT: Final[int] = 100

    # webhooks
    WEBHOOK_MAX_BODY_BYTES: Final[int] = 1024 * 1024
    YOUTUBE_NOTIFIED_VIDEO_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 7
    YOUTUBE_TIMEOUT_SECONDS: Final[float] = 10.0
    YOUTUBE_RENEWAL_INTERVAL_SECONDS: Final[int] = 4 * 24 * 60 * 60
    YOUTUBE_RENEWAL_RETRY_SECONDS: Final[int] = 60 * 60
    YOUTUBE_RENEWAL_ROW_SECONDS: Final[int] = 60 * 24 * 60 * 60
    YOUTUBE_RENEWAL_REMINDER_TITLE: Final[str] = "youtube_notification"
    YOUTUBE_HUB_LEASE_SECONDS: Final[int] = 5 * 24 * 60 * 60
    YOUTUBE_HUB_LEASE_MARGIN_SECONDS: Final[int] = 12 * 60 * 60
    YOUTUBE_CALLBACK_TOKEN_LENGTH: Final[int] = 32
    REDIS_YOUTUBE_VIDEO_CLAIM: Final[str] = "claim:youtube:video:{video_id}"
    YOUTUBE_NOTIFIED_LIVE_TTL_SECONDS: Final[int] = 60 * 60 * 24 * 7
    REDIS_YOUTUBE_LIVE_CLAIM: Final[str] = "claim:youtube:live:{video_id}"
    REDIS_YOUTUBE_LIVE_END_CLAIM: Final[str] = "claim:youtube:live_end:{video_id}"
    YOUTUBE_LIVE_RETRY_MINUTES: Final[tuple[int, ...]] = (2, 5, 10, 20, 40, 80)
    REDIS_YOUTUBE_UNSEEN_WINDOW: Final[str] = "window:youtube:unseen:{video_id}"
    YOUTUBE_UNSEEN_RETRIES: Final[int] = 5
    YOUTUBE_UNSEEN_WINDOW_SECONDS: Final[int] = 60 * 60 * 24
    YOUTUBE_VIDEOS_PER_READ: Final[int] = 50

    # kick
    KICK_TOKEN_URL: Final[str] = "https://id.kick.com/oauth/token"
    KICK_API_URL: Final[str] = "https://api.kick.com/public/v1"
    KICK_SUBSCRIPTIONS_URL: Final[str] = f"{KICK_API_URL}/events/subscriptions"
    KICK_USER_AGENT: Final[str] = "KeikoBot/1.0"
    KICK_TIMEOUT_SECONDS: Final[float] = 10.0
    KICK_TOKEN_MARGIN_SECONDS: Final[int] = 60
    KICK_TOKEN_DEFAULT_SECONDS: Final[int] = 60 * 60
    KICK_PUBLIC_KEY_RETRY_SECONDS: Final[int] = 60
    KICK_CHANNELS_PER_REQUEST: Final[int] = 50
    KICK_SLUG_MAX_LENGTH: Final[int] = 25
    KICK_LIVE_STATUS_EVENT: Final[str] = "livestream.status.updated"
    KICK_LIVE_STATUS_VERSION: Final[int] = 1
    KICK_EVENT_TTL_SECONDS: Final[int] = 60 * 60 * 24
    REDIS_KICK_EVENT_CLAIM: Final[str] = "claim:kick:event:{message_id}"
    KICK_NOTIFIED_LIVE_TTL_SECONDS: Final[int] = 60 * 60 * 24
    REDIS_KICK_LIVE_CLAIM: Final[str] = "claim:kick:live:{streamer}:{started_at}"
    KICK_RESYNC_HOURS: Final[int] = 24

    # moderations
    WELCOME_BANNER_SIZE: Final[tuple[int, int]] = (800, 400)
    WELCOME_BANNER_FILENAME: Final[str] = "banner.png"
    WELCOME_CUSTOM_ONLY_PREVIEW: Final[Path] = (
        ASSETS_ROOT / "welcome" / "custom_only_preview.gif"
    )
    WELCOME_AVATAR_SIZE: Final[int] = 256
    WELCOME_BANNER_FONT: Final[str] = str(ASSETS_ROOT / "fonts" / Style.FONT)
    WELCOME_BANNER_FONT_SIZE: Final[int] = 24
    DEFAULT_ROLES_BOT_KEY: Final[str] = "default_roles_bot"
    DEFAULT_ROLES_COUNTED_MEMBERS_MAX: Final[int] = 5000
    DEFAULT_ROLES_LADDER_SERVERS_AT_ONCE: Final[int] = 4
    REACTION_ROLES_MENUS_MAX: Final[int] = 3
    REACTION_ROLES_ROLES_MAX: Final[int] = 10
    CLEAR_MESSAGES_WINDOWS: Final[tuple[int, ...]] = (10, 50, 100, 500, 1000)
    CLEAR_MESSAGES_WINDOW: Final[int] = 100  # how many messages the card reads at first
    CLEAR_MESSAGES_READ_MAX: Final[int] = 10000  # the ids one cleanup keeps, ~1 MB
    CLEAR_MESSAGES_SECONDS: Final[int] = (
        780  # deleting stops under a click's 15 minutes
    )
    CLEAR_MESSAGES_PATIENCE: Final[int] = (
        60  # one-by-one deletes before "takes a while"
    )
    CLEAR_MESSAGES_TOP_AUTHORS: Final[int] = 3
    CLEAR_MESSAGES_TEXT_LENGTH: Final[int] = 100

    # screen share
    SCREEN_SHARE_HOURS: Final[int] = 6  # every free room ends this long after it opens
    SCREEN_SHARE_DAILY_HOURS: Final[int] = 6  # a member's room time a day, free plan
    SCREEN_SHARE_SEATS: Final[tuple[int, ...]] = (5, 10)
    SCREEN_SHARE_DEFAULT_SEATS: Final[int] = 10
    SCREEN_SHARE_FREE_QUALITY: Final[str] = "1080p60"
    SCREEN_SHARE_PREMIUM_QUALITY: Final[str] = "1440p30"
    SCREEN_SHARE_ENDLESS_TOKEN_SECONDS: Final[int] = 60 * 60 * 24 * 7
    SCREEN_SHARE_TOKEN_GRACE_SECONDS: Final[int] = 60 * 60
    SCREEN_SHARE_PASSWORD_LENGTH: Final[tuple[int, int]] = (4, 32)
    SCREEN_SHARE_SUBJECT_LENGTH: Final[int] = 80
    SCREEN_SHARE_NAME_LENGTH: Final[int] = 32
    SCREEN_SHARE_HISTORY_SHOWN: Final[int] = 10
    SCREEN_SHARE_ASK_SECONDS: Final[int] = 60 * 10
    REDIS_SCREEN_SHARE_ASK_CLAIM: Final[str] = "claim:rooms:ask:{room}:{user_id}"
    REDIS_SCREEN_SHARE_DAY_WINDOW: Final[str] = "window:rooms:day:{guild_id}:{user_id}"
    ROOMS_PEOPLE_BUCKETS: Final[tuple[float, ...]] = (1, 2, 3, 5, 8, 10, 20)
    ROOMS_MINUTE_BUCKETS: Final[tuple[float, ...]] = (
        5,
        15,
        30,
        60,
        120,
        240,
        360,
        720,
    )
    ROOMS_REPORT_SKEW_SECONDS: Final[int] = 300
    ROOMS_REPORT_CLAIM_SECONDS: Final[int] = 60 * 60 * 24
    REDIS_ROOMS_REPORT_CLAIM: Final[str] = "claim:rooms:{room}:{event}:{at}"

    # community
    LEVELS_MESSAGE_XP: Final[tuple[int, int]] = (15, 25)
    LEVELS_MESSAGE_COOLDOWN_SECONDS: Final[float] = 60.0
    LEVELS_VOICE_JOIN_XP: Final[int] = 50
    LEVELS_VOICE_MINUTE_XP: Final[int] = 5
    LEVELS_VOICE_CHECKPOINT_SECONDS: Final[float] = 300.0
    LEVELS_VOICE_MEMBERS_CEILING: Final[int] = 20000
    LEVELS_VOICE_DAYS_CEILING: Final[int] = 20000
    LEVELS_WEIGHT_MULTIPLIER: Final[float] = 1.5
    LEVELS_CURVE: Final[tuple[int, int, int]] = (5, 50, 100)
    LEVELS_MILESTONES: Final[tuple[int, ...]] = (1, 3, 5, 7, 10)
    LEVELS_MILESTONE_EVERY: Final[int] = 5
    LEVELS_BRACKETS: Final[tuple[int, ...]] = (1, 5, 20, 50, 75, 100)
    LEVELS_COOLDOWNS_CEILING: Final[int] = 20000
    LEVELS_CLIMBERS_MAX: Final[int] = 200
    LEVELS_LADDER_MEMBERS_MAX: Final[int] = 10000
    LEVELS_SERVERS_AT_ONCE: Final[int] = 4
    LEVELS_PROFILE_WIDTH: Final[int] = 600
    LEVELS_PICTURE_WIDTH: Final[int] = 720
    LEVELS_PICTURE_SERVER_ICON: Final[int] = 36
    LEVELS_LEVEL_UP_FILENAME: Final[str] = "level-up.png"
    LEVELS_DIGEST_FILENAME: Final[str] = "digest.png"
    LEVELS_PODIUM_FILENAME: Final[str] = "podium.png"
    LEVELS_DIGEST_FACES: Final[int] = 14
    LEVELS_DIGEST_MENTIONS: Final[int] = 50
    LEVELS_DIGEST_EVERYONE_MAX: Final[int] = 1000
    LEVELS_RANKING_PODIUM: Final[int] = 3
    LEVELS_PROFILE_FILENAME: Final[str] = "profile.png"
    LEVELS_PROFILE_AVATAR_SIZE: Final[int] = 256
    LEVELS_PROFILE_ICON_SIZE: Final[int] = 64
    LEVELS_PROFILE_ROLES: Final[int] = 3
    LEVELS_PROFILE_ABOUT_LINES: Final[int] = 3
    LEVELS_RANKING_MAX: Final[int] = 100
    LEVELS_NEW_MEMBER_DAYS: Final[int] = 20
    LEVELS_ABOUT_MAX: Final[int] = 150

    # notifications
    NOTIFICATIONS_KEY: Final[str] = "notifications"

    TWITCH_NOTIFIED_STREAM_TTL_SECONDS: Final[int] = 60 * 60 * 24
    REDIS_TWITCH_LIVE_CLAIM: Final[str] = "claim:twitch:live:{streamer}:{started_at}"

    CACHE_STREAM_ELEMENTS_COMMANDS: Final[str] = (
        "cache:stream_elements:commands:{channel_id}"
    )
    REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE: Final[str] = (
        "throttle:stream_elements:channel:{streamer}"
    )
    REDIS_STREAM_ELEMENTS_WARNED_THROTTLE: Final[str] = (
        "throttle:stream_elements:warned:{streamer}"
    )
    STREAM_ELEMENTS_COMMANDS_CACHE_SECONDS: Final[int] = 60 * 60 * 24
    STREAM_ELEMENTS_NO_COMMANDS_CACHE_SECONDS: Final[int] = 60 * 5
    STREAM_ELEMENTS_CHANNEL_FAILED_SECONDS: Final[int] = 60 * 5
    STREAM_ELEMENTS_FAILURE_SECONDS: Final[int] = 60 * 30

    REMINDERS_BIRTHDAY_REACTION: Final[str] = "🎉"
    MENTION_REACTION: Final[str] = "🐶"
    MENTION_WOOF_CHANCE: Final[float] = 0.1
    REMINDER_API_TITLE_BIRTHDAY: Final[str] = "birthday_reminder"

    SELF_BIRTHDAY_EDIT_LIMIT: Final[int] = 1

    SERVER_SETTINGS_KEY: Final[str] = "settings"
    SERVER_LANGUAGE_KEY: Final[str] = "language"
    SERVER_TIMEZONE_KEY: Final[str] = "timezone"
    SERVER_PREFIX_KEY: Final[str] = "prefix"
    SERVER_MANAGERS_KEY: Final[str] = "managers"
    SERVER_SETTING_KEYS: Final[tuple[str, ...]] = (
        SERVER_LANGUAGE_KEY,
        SERVER_TIMEZONE_KEY,
        SERVER_PREFIX_KEY,
    )
    SERVER_SETTING_DEFAULTS: Final[dict[str, Any]] = {
        SERVER_MANAGERS_KEY: (),
    }
    SERVER_PREFIXES: Final[tuple[str, ...]] = (
        "k!",
        "ke!",
        "ke?",
        "ke$",
        "kb!",
        "kb?",
        "kb$",
        "k?",
        "k$",
    )
    SERVER_GUESSED_TIMEZONE: Final[str] = "UTC"
    SERVER_GUESSED_TIMEZONES: Final[dict[str, str]] = {
        discord.Locale.brazil_portuguese.value: "America/Sao_Paulo",
        discord.Locale.british_english.value: "Europe/London",
    }
    SERVER_INVITER_AUDIT_READ_LIMIT: Final[int] = 5

    FEATURE_STATS_DAYS: Final[int] = 7
    SERVER_TIMEZONES: Final[dict[str, str]] = {
        "America/Sao_Paulo": "brazil",
        "America/Argentina/Buenos_Aires": "argentina",
        "America/New_York": "united_states",
        "Europe/Lisbon": "portugal",
        "Europe/London": "united_kingdom",
        "Europe/Madrid": "spain",
        "Europe/Berlin": "germany",
        "Asia/Tokyo": "japan",
        "UTC": "utc",
    }
    SUPPORT_SERVER_URL: Final[str] = "https://discord.gg/Hdg239Cvbd"
    INVITE_URL: Final[str] = "https://api.keikobot.com/v1/invite"
    INVITE_PLACE_PATTERN: Final[str] = r"[a-z0-9_-]{1,64}"
    INVITE_CLICKS_WINDOW_SECONDS: Final[int] = 60
    INVITE_CLICKS_RECORDED_PER_WINDOW: Final[int] = 120
    INVITE_NOTICE_CHANCE: Final[float] = 0.1

    # status
    STATUS_ROTATION_SECONDS: Final[tuple[int, int]] = (5 * 60, 10 * 60)
    STATUS_LANGUAGES_SECONDS: Final[int] = 6 * 60 * 60

    # report
    REPORT_TEXT_MAX: Final[int] = 1000
    REPORT_TITLE_MAX: Final[int] = 80
    REPORT_DAILY_LIMIT: Final[int] = 5
    REPORT_DAILY_WINDOW_SECONDS: Final[int] = 60 * 60 * 24
    REPORT_STATUSES: Final[dict[str, str]] = {
        "review": "Em análise",
        "resolved": "Resolvido",
        "details": "Preciso de detalhes",
    }


class CogsConstants:
    CORE_COGS: Final[list[str]] = ["events", "errors", "jobs", "monitoring", "groups"]


class FormConstants:
    TIME_SPAN_AMOUNT_MIN: Final[int] = 1
    TIME_SPAN_AMOUNT_MAX: Final[int] = 999
    TIME_SPAN_YEARS_MAX: Final[int] = 10
    CARD_BRANCHES_MAX: Final[int] = 256
    ASSETS_ROOT: Final[Path] = ASSETS_ROOT
    MEDIA_FALLBACK_LOCALE: Final[str] = "pt-br"


class ViewConstants:
    """Timing and sizing standards shared by every interactive view and modal."""

    LONG_TIMEOUT_SECONDS: Final[int] = 1800
    SHORT_TIMEOUT_SECONDS: Final[int] = 300
    ACTION_COOLDOWN_SECONDS: Final[int] = 10
    SYNC_COOLDOWN_SECONDS: Final[int] = 60
    ACTION_NOTICE_SECONDS: Final[int] = 5
    ACTION_REFUSAL_SECONDS: Final[int] = 30  # a refusal with a button, time to press it
    PROGRESS_EDIT_SECONDS: Final[float] = (
        2.0  # a progress card is drawn again at most this often
    )
    COMPOSITION_PREVIEW_LIMIT: Final[int] = 10
    COMMANDS_PREVIEW_LIMIT: Final[int] = 5
    DEFER_AFTER_SECONDS: Final[float] = 1.5
    DISCORD_CALL_SECONDS: Final[float] = 10.0  # an effect's calls to Discord, at most
    READ_BEFORE_ANSWER_SECONDS: Final[float] = 1.0
    GROUP_ITEMS_SHOWN: Final[int] = 3
    QUESTION_GROUPS_SHOWN: Final[int] = 3
    TYPED_CONFIRM_MAX_LENGTH: Final[int] = 40
    QUESTION_GROUP_ITEMS_SHOWN: Final[int] = 5
    WORDS_SHOWN: Final[int] = 20  # the words a list draws before "and N more"
    COMMANDS_PAGE_SIZE: Final[int] = 5
    SETUP_PAGE_SIZE: Final[int] = 4
    HELP_PAGE_SIZE: Final[int] = 2
    MEMBER_HELP_PAGE_SIZE: Final[int] = 1
    GROUPED_RECORDS_PAGE_SIZE: Final[int] = (
        1  # a page is one field, its records grouped
    )
    EDIT_BY_ITEM_MAX: Final[int] = 3
    CHOICE_BUTTONS_PER_ROW: Final[int] = 4
    FORM_SWEEP_SECONDS: Final[int] = 60
    PREVIEW_WAIT_SECONDS: Final[int] = 2  # a click waits this long for a card's picture
    GALLERY_WAIT_SECONDS: Final[int] = 8  # a gallery is the picture, so it waits longer
    PICTURE_PHONE_WIDTH: Final[int] = 291  # how wide a phone shows a picture in a chat
    PICTURE_SMALLEST_TEXT: Final[int] = 11  # the smallest text a phone may show
    STEP_STRIP_SIZE: Final[tuple[int, int]] = (720, 48)
    STEP_STRIP_SCALE: Final[int] = 2  # written at twice its size, crisp on a phone
    KEPT_REPLY_SECONDS: Final[int] = 14 * 60  # under the 15 minutes of a click's token
    REDIS_KEPT_REPLY: Final[str] = "cache:reply:{guild_id}:{subject}:{user_id}"


class DiscordLimits:
    """Hard API limits. Exceeding one makes Discord reject the whole message,
    which only shows up at runtime, so the renderers guard against them."""

    EMBED_TOTAL: Final[int] = 6000
    MODAL_INPUTS: Final[int] = 5
    MODAL_TITLE: Final[int] = 45
    MODAL_INPUT_LABEL: Final[int] = 45
    MODAL_INPUT_DESCRIPTION: Final[int] = 100
    EMBED_DESCRIPTION: Final[int] = 4096
    MESSAGE_CONTENT: Final[int] = 2000
    LAYOUT_TEXT: Final[int] = 4000
    EMBED_FIELDS: Final[int] = 25
    EMBED_FIELD_NAME: Final[int] = 256
    EMBED_FIELD_VALUE: Final[int] = 1024
    SELECT_OPTION_TEXT: Final[int] = 100
    SELECT_OPTIONS: Final[int] = 25
    SELECT_VALUES: Final[int] = 25
    AUTOCOMPLETE_CHOICES: Final[int] = 25
    CHOICE_NAME: Final[int] = 100
    BUTTONS_PER_ROW: Final[int] = 5
    BUTTON_LABEL: Final[int] = 80
    INTERACTION_TOKEN_SECONDS: Final[int] = 900
    CUSTOM_ID: Final[int] = 100
    THREAD_NAME: Final[int] = 100
    ATTACHMENT_URL_SECONDS: Final[int] = 86400
    ATTACHMENT_URL_REFRESH_SECONDS: Final[int] = 82800  # an hour before the link dies
    FILES_PER_MESSAGE: Final[int] = 10
    UPLOAD_BYTES: Final[int] = 8 * 1024 * 1024  # under the 10 MiB a message may carry
    TEXT_INPUT: Final[int] = 4000
    AUTOMOD_KEYWORDS: Final[int] = 1000
    AUTOMOD_KEYWORD_LENGTH: Final[int] = 60
    AUTOMOD_WORD_LENGTH: Final[int] = 58  # a keyword, less the * a match adds each side
    AUTOMOD_KEYWORD_RULES: Final[int] = 6  # keyword rules a server may hold
    AUTOMOD_EXEMPT_ROLES: Final[int] = 20
    AUTOMOD_EXEMPT_CHANNELS: Final[int] = 50
    AUTOMOD_BLOCK_MESSAGE: Final[int] = 150
    BULK_DELETE_MESSAGES: Final[int] = 100
    BULK_DELETE_DAYS: Final[int] = 14  # older messages cannot be bulk deleted


class LogChannels:
    """How the cards of the admin log channels are posted, edited and capped."""

    DAY_CARD_EDIT_SECONDS: Final[int] = 600
    DAY_CARD_LOOP_SECONDS: Final[int] = 60
    DAY_PAGE_FLOWS: Final[int] = 15  # the flows a page of the day card lists
    DAY_CARD_TEXT: Final[int] = 3600  # what a page may write, less its header
    REPORT_PROBLEMS: Final[int] = 5  # the problems an item of the daily report quotes
    DAY_CARD_KEPT_DAYS: Final[int] = 90  # how long a day card's message id is kept
    DAY_THREAD_ARCHIVE_MINUTES: Final[int] = 1440  # hides a thread after a quiet day
    ERROR_REPEAT_WINDOW_SECONDS: Final[int] = 3600
    ERROR_CARDS_HELD: Final[int] = 256  # error signatures held for their repeats
    ERROR_FRAMES: Final[int] = 4  # the last frames of a traceback the error card shows
    ERROR_FRAME_LINE: Final[int] = 120  # a traceback line, cut beyond this
    RUN_CARD_LINES: Final[int] = 20  # the timed lines a flow's card lists
    FLOW_HOURS: Final[int] = 24  # how long after it began a flow takes actions
    FLOW_CARD_EDIT_SECONDS: Final[int] = 10  # between two edits of a flow's card
    FLOWS_HELD: Final[int] = 256  # flows held for their next action
    FLOW_LINKS_HELD: Final[int] = 4096  # interactions and messages held with their flow
    SINCE_START_PAGE: Final[int] = 20  # the lines of one page of "Since the start"
    DAILY_REPORT_HOUR: Final[int] = 0
    DAILY_REPORT_MINUTE: Final[int] = 5
    TOO_MANY_EDITS_CODE: Final[int] = 30046  # Discord refuses an edit of an old message
    ARCHIVED_THREAD_CODE: Final[int] = 50083  # or of a message in an archived thread
    SUBJECT: Final[str] = "logs"  # what guild.messages keeps the log cards under


class LogTypes:
    APPLICATION_STARTUP_TYPE: Final[str] = "application.startup"
    APPLICATION_STARTUP_TITLE: Final[str] = "🚀 Application Startup"

    APPLICATION_ERROR_TYPE: Final[str] = "application.error"
    APPLICATION_ERROR_TITLE: Final[str] = "💀 Application Error"

    EVENT_JOIN_GUILD_TYPE: Final[str] = "event.join_guild"
    EVENT_JOIN_GUILD_TITLE: Final[str] = "➡️ Joined Guild"

    EVENT_LEFT_GUILD_TYPE: Final[str] = "event.left_guild"
    EVENT_LEFT_GUILD_TITLE: Final[str] = "🚪 Left Guild"

    COMMAND_CALL_TYPE: Final[str] = "command.call"
    COMMAND_CALL_TITLE: Final[str] = "▶️ Command Call"

    COMMAND_INFO_TYPE: Final[str] = "command.info"
    COMMAND_INFO_TITLE: Final[str] = "ℹ️ Command Info"

    BOT_ACTION_TYPE: Final[str] = "bot.action"
    BOT_ACTION_TITLE: Final[str] = "🤖 Bot Action"

    COMMAND_WARN_TYPE: Final[str] = "command.warn"
    COMMAND_WARN_TITLE: Final[str] = "⚠️ Command Warning"

    COMMAND_ERROR_TYPE: Final[str] = "command.error"
    COMMAND_ERROR_TITLE: Final[str] = "❌ Command Error"

    TRACE_TYPE: Final[str] = "trace"
    TRACE_TITLE: Final[str] = "🧵 Trace"

    # A line of one of these types publishes the trace that carries it.
    REPORTED_EVENT_TYPES: Final[frozenset] = frozenset(
        {
            EVENT_JOIN_GUILD_TYPE,
            EVENT_LEFT_GUILD_TYPE,
        }
    )

    TRACE_MAX_LINES: Final[int] = 20
    TRACE_LINE_MAX_LENGTH: Final[int] = 180
    TRACE_RESULT_SUCCESS: Final[str] = "success"
    TRACE_RESULT_FAILURE: Final[str] = "failure"

    LOG_TYPE_MAP: Final[dict] = {
        APPLICATION_STARTUP_TYPE: (
            APPLICATION_STARTUP_TITLE,
            discord.Color.teal(),
        ),
        APPLICATION_ERROR_TYPE: (
            APPLICATION_ERROR_TITLE,
            discord.Color.from_rgb(0, 0, 0),
        ),
        EVENT_JOIN_GUILD_TYPE: (
            EVENT_JOIN_GUILD_TITLE,
            discord.Color.green(),
        ),
        EVENT_LEFT_GUILD_TYPE: (
            EVENT_LEFT_GUILD_TITLE,
            discord.Color.dark_gray(),
        ),
        COMMAND_CALL_TYPE: (
            COMMAND_CALL_TITLE,
            discord.Color.blue(),
        ),
        COMMAND_INFO_TYPE: (
            COMMAND_INFO_TITLE,
            discord.Color.light_grey(),
        ),
        BOT_ACTION_TYPE: (
            BOT_ACTION_TITLE,
            discord.Color.purple(),
        ),
        COMMAND_WARN_TYPE: (
            COMMAND_WARN_TITLE,
            discord.Color.gold(),
        ),
        COMMAND_ERROR_TYPE: (
            COMMAND_ERROR_TITLE,
            discord.Color.red(),
        ),
        TRACE_TYPE: (
            TRACE_TITLE,
            discord.Color.blurple(),
        ),
    }
    UNKNOWN_COMMAND: Final[str] = "unknown_command"


class Emojis:
    FRISBEE_EMOJI: Final[str] = ":flying_disc:"
    LEVEL_UP: Final[str] = "\U0001f525"
    STATUS_ICONS: Final[dict[bool, str]] = {True: "\u2705", False: "\u274c"}
    KEYCAPS: Final[tuple[str, ...]] = (
        "1\ufe0f\u20e3",
        "2\ufe0f\u20e3",
        "3\ufe0f\u20e3",
        "4\ufe0f\u20e3",
        "5\ufe0f\u20e3",
        "6\ufe0f\u20e3",
        "7\ufe0f\u20e3",
        "8\ufe0f\u20e3",
        "9\ufe0f\u20e3",
        "\U0001f51f",
    )


supported_locales = [
    discord.Locale.american_english.value,
    discord.Locale.brazil_portuguese.value,
]
