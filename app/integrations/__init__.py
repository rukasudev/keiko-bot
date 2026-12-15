"""What every integration shares: the switch that turns a client off, and the one way
Keiko calls a service over HTTP, never waiting forever and always timed.

Every call waits at most `Dependencies.HTTP_CONNECT_TIMEOUT_SECONDS` to connect and
`Dependencies.HTTP_READ_TIMEOUT_SECONDS` between two reads, unless it gives its own
`timeout`, and is counted in `keiko_dependency_latency_seconds` under the dependency
it names (docs/releasing.md, "Operational metrics").
"""

from collections.abc import Callable
from http import HTTPStatus
from typing import Any, Concatenate, ParamSpec, TypeVar

import requests

from app.constants import Dependencies
from app.core import metrics
from app.types.integration import IntegrationBase

Params = ParamSpec("Params")
Result = TypeVar("Result")
IntegrationT = TypeVar("IntegrationT", bound=IntegrationBase)


def check_integration_enabled(
    func: Callable[Concatenate[IntegrationT, Params], Result],
) -> Callable[Concatenate[IntegrationT, Params], Result | None]:
    """The call, skipped with None while the integration is off."""

    def wrapper(
        self: IntegrationT, /, *args: Params.args, **kwargs: Params.kwargs
    ) -> Result | None:
        if not self.enabled:
            return None
        return func(self, *args, **kwargs)

    return wrapper


def http_get(dependency: str, url: str, **options: Any) -> requests.Response:
    """GET `url` from `dependency`."""
    with metrics.timed(dependency):
        return requests.get(url, **_bounded(options))


def http_post(dependency: str, url: str, **options: Any) -> requests.Response:
    """POST to `url` on `dependency`."""
    with metrics.timed(dependency):
        return requests.post(url, **_bounded(options))


def http_put(dependency: str, url: str, **options: Any) -> requests.Response:
    """PUT `url` on `dependency`."""
    with metrics.timed(dependency):
        return requests.put(url, **_bounded(options))


def http_patch(dependency: str, url: str, **options: Any) -> requests.Response:
    """PATCH `url` on `dependency`."""
    with metrics.timed(dependency):
        return requests.patch(url, **_bounded(options))


def http_delete(dependency: str, url: str, **options: Any) -> requests.Response:
    """DELETE `url` on `dependency`."""
    with metrics.timed(dependency):
        return requests.delete(url, **_bounded(options))


def followed_account(platform: str, field: str, value: Any) -> str | None:
    """The name a server follows on `platform` for the account Keiko stored `value`
    under `field` when it subscribed, from a thread; None when it stored none or the
    database did not answer, since a lookup never costs the event."""
    from app.data import data, wait

    try:
        return wait(data().keiko_subscriptions.find_account(platform, field, value))
    except Exception:
        return None


def failure_reason(status: int | None) -> str:
    """The word a subscription event records for a call a service refused or never
    answered, read from the status it answered with."""
    if status is None:
        return "unreachable"

    if status == HTTPStatus.NOT_FOUND:
        return "not_found"

    if status == HTTPStatus.TOO_MANY_REQUESTS:
        return "rate_limited"

    if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        return "server_error"
    return "refused"


def _bounded(options: dict[str, Any]) -> dict[str, Any]:
    return {
        "timeout": (
            Dependencies.HTTP_CONNECT_TIMEOUT_SECONDS,
            Dependencies.HTTP_READ_TIMEOUT_SECONDS,
        ),
        **options,
    }
