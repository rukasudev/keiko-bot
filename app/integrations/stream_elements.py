from typing import Any

from app.constants import Commands
from app.integrations import http_get

STREAMELEMENTS_API_URL = "https://api.streamelements.com/kappa/v2"


class StreamElementsClient:
    def get_channel_info(channel_name: str) -> Any:
        url = f"{STREAMELEMENTS_API_URL}/channels/{channel_name}"
        response = http_get(
            "stream_elements", url, timeout=Commands.STREAM_ELEMENTS_TIMEOUT_SECONDS
        )
        return response.json()

    def get_chat_commands(channel_id: str) -> Any:
        url = f"{STREAMELEMENTS_API_URL}/bot/commands/{channel_id}/public"
        response = http_get(
            "stream_elements", url, timeout=Commands.STREAM_ELEMENTS_TIMEOUT_SECONDS
        )
        return response.json()
