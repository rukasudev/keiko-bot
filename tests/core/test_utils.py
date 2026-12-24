"""The helpers of app/core/utils.py: links, lists, message splitting, durations,
HMAC, `ml`/`parse_locale` agreeing with the form platform, who configures Keiko, a
DM and a re-posted upload, a text kept inside a quote, a moment with no zone, a step
with no key and a traceback cut to its end."""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest

from app.core.utils import (
    check_two_lists_intersection,
    describe_step,
    find_user,
    format_datetime_output,
    format_relative_time,
    format_traceback_message,
    get_message_links,
    inside_quote,
    kept_messages,
    postable_file,
    quoted_lines,
    send_dm,
    split_messages,
    verify_hmac_sha256,
)


def test_a_moment_with_no_zone_is_read_as_utc():
    """A date Mongo hands back without its zone counts from the same instant as the
    same date in UTC."""
    now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    week_ago = datetime(2026, 12, 4, 12)

    assert format_relative_time(week_ago, now) == format_relative_time(
        week_ago.replace(tzinfo=timezone.utc), now
    )


@pytest.mark.parametrize(
    ("before", "said"),
    [
        (timedelta(hours=3), "3 hours ago"),
        (timedelta(hours=1), "1 hour ago"),
        (timedelta(days=800), "2 years ago"),
        (timedelta(days=400), "1 year ago"),
    ],
)
def test_a_moment_reads_in_the_largest_unit_it_fills(before, said):
    """Hours below a day and years past twelve months, each in the singular for one."""
    now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)

    assert format_relative_time(now - before, now) == said


async def test_a_user_in_the_cache_is_found_without_asking_discord():
    """The client's cache answers first, so a known user costs no call to Discord."""
    known = SimpleNamespace(id=7)
    client = SimpleNamespace(
        get_user=lambda user_id: known if user_id == 7 else None,
        fetch_user=MagicMock(side_effect=AssertionError("Discord was asked")),
    )

    assert await find_user(client, 7) is known


def test_a_step_with_no_key_is_described_by_a_dash():
    """A report row whose session stopped before any step names it by a dash."""
    assert describe_step("block_links", "") == "—"


def test_a_traceback_keeps_its_last_frames_within_the_card():
    """The error card keeps the end of a traceback: no traceback when there was no
    exception, the last 15 lines of a long one, and its last 3,000 characters when
    those lines are longer."""
    many = "\n".join(f"frame {index}" for index in range(20))
    wide = "\n".join(f"frame {index} " + "x" * 300 for index in range(20))

    kept = format_traceback_message(wide)

    assert format_traceback_message("NoneType: None\n") is None
    assert format_traceback_message(many).split("\n") == many.split("\n")[-15:]
    assert kept.startswith("...\n") and kept.endswith(wide[-3000:])


class TestGetMessageLinks:
    def test_detects_https_link(self):
        """An HTTPS link in a message is found."""
        content = "Check https://example.com"

        links = get_message_links(content)

        assert len(links) == 1
        assert "example.com" in links[0]

    def test_detects_http_link(self):
        """An HTTP link without TLS is found."""
        content = "Old site http://old.com"

        links = get_message_links(content)

        assert len(links) == 1
        assert "old.com" in links[0]

    def test_detects_link_with_path_and_query(self):
        """A link is found whole, with its path and query string."""
        content = "https://site.com/path/to/page?query=1&other=2"

        links = get_message_links(content)

        assert len(links) == 1
        assert "site.com" in links[0]
        assert "path" in links[0]

    def test_detects_multiple_links(self):
        """Every link in one message is found."""
        content = "Links: https://a.com and https://b.com"

        links = get_message_links(content)

        assert len(links) == 2

    def test_returns_empty_when_no_links(self):
        """A message without a link yields no link."""
        content = "No links here, just text."

        links = get_message_links(content)

        assert len(links) == 0

    def test_handles_links_in_sentence(self):
        """A link in the middle of a sentence is found."""
        content = "Veja esse video https://youtube.com/watch?v=123 que legal"

        links = get_message_links(content)

        assert len(links) == 1
        assert "youtube.com" in links[0]

    def test_converts_to_lowercase(self):
        """A link written in capitals comes back in lowercase."""
        content = "Check HTTPS://EXAMPLE.COM/PATH"

        links = get_message_links(content)

        assert len(links) == 1
        assert links[0] == links[0].lower()


class TestCheckTwoListsIntersection:
    def test_returns_true_when_intersection_exists(self):
        """Two lists that share an item intersect."""
        list_a = ["a", "b", "c"]
        list_b = ["b", "d", "e"]

        result = check_two_lists_intersection(list_a, list_b)

        assert result is True

    def test_returns_false_when_no_intersection(self):
        """Two lists with no item in common do not intersect."""
        list_a = ["a", "b", "c"]
        list_b = ["d", "e", "f"]

        result = check_two_lists_intersection(list_a, list_b)

        assert result is False

    def test_handles_empty_lists(self):
        """An empty list intersects no other list."""
        list_a = []
        list_b = ["a", "b"]

        result = check_two_lists_intersection(list_a, list_b)

        assert result is False

    def test_handles_both_empty_lists(self):
        """Two empty lists do not intersect."""
        list_a = []
        list_b = []

        result = check_two_lists_intersection(list_a, list_b)

        assert result is False


class TestSplitJoinedMessages:
    """Messages saved as one text joined by semicolons."""

    def test_splits_by_semicolon(self):
        """A text joined by semicolons reads as one message per part."""
        messages = "Msg1;Msg2;Msg3"

        result = split_messages(messages)

        assert len(result) == 3
        assert result[0] == "Msg1"
        assert result[1] == "Msg2"
        assert result[2] == "Msg3"

    def test_handles_single_message(self):
        """A text without a semicolon reads as one message."""
        messages = "Single message"

        result = split_messages(messages)

        assert len(result) == 1
        assert result[0] == "Single message"


class TestSplitMessages:
    """The messages of a saved value, a list or a text joined by semicolons."""

    @pytest.mark.parametrize(
        "stored",
        [["Msg1", " Msg2"], ("Msg1", "Msg2"), "Msg1; Msg2", "Msg1;;Msg2;"],
        ids=["list", "tuple", "joined", "blanks"],
    )
    def test_every_stored_shape_reads_as_its_messages(self, stored):
        assert split_messages(stored) == ["Msg1", "Msg2"]

    @pytest.mark.parametrize("stored", [None, "", [], [" "]])
    def test_nothing_saved_reads_as_no_message(self, stored):
        assert split_messages(stored) == []


class TestKeptMessages:
    """Step 52 round 3: a sender posts Keiko's default while the saved mode keeps
    it, the admin's own messages otherwise; a notice saved before the mode existed
    keeps posting what it saved."""

    def test_the_default_mode_posts_keiko_s_message_whatever_was_saved(self):
        assert kept_messages(["Bora!"], "default", "Ao vivo!") == ["Ao vivo!"]

    @pytest.mark.parametrize("mode", ["custom", None])
    def test_the_saved_messages_are_posted_otherwise(self, mode):
        assert kept_messages("Bora!;Vem!", mode, "Ao vivo!") == ["Bora!", "Vem!"]

    def test_nothing_saved_posts_keiko_s_message(self):
        assert kept_messages(None, "custom", "Ao vivo!") == ["Ao vivo!"]


class TestFormatDatetimeOutput:
    """How a duration is written."""

    def test_formats_seconds_only(self):
        """A duration under a minute is written in seconds, as `45s`."""
        delta = timedelta(seconds=45)

        result = format_datetime_output(delta)

        assert result == "45s"

    def test_formats_minutes_and_seconds(self):
        """A duration under an hour is written as `5m 30s`."""
        delta = timedelta(minutes=5, seconds=30)

        result = format_datetime_output(delta)

        assert result == "5m 30s"

    def test_formats_hours_minutes_seconds(self):
        """A duration under a day is written as `2h 30m 15s`."""
        delta = timedelta(hours=2, minutes=30, seconds=15)

        result = format_datetime_output(delta)

        assert result == "2h 30m 15s"

    def test_formats_days_hours_minutes(self):
        """A duration of a day or more is written as `1d 5h 30m`."""
        delta = timedelta(days=1, hours=5, minutes=30)

        result = format_datetime_output(delta)

        assert result == "1d 5h 30m"

    def test_formats_zero_duration(self):
        """A zero duration is written as `0s`."""
        delta = timedelta(seconds=0)

        result = format_datetime_output(delta)

        assert result == "0s"


class TestEnsureList:
    """ensure_list coerces the scalar-collapsed {style, values} envelopes."""

    def test_none_becomes_empty_list(self):
        from app.core.utils import ensure_list

        assert ensure_list(None) == []

    def test_scalar_is_wrapped(self):
        from app.core.utils import ensure_list

        assert ensure_list("201") == ["201"]

    def test_list_is_returned_as_list(self):
        from app.core.utils import ensure_list

        assert ensure_list(["a", "b"]) == ["a", "b"]

    def test_tuple_and_set_become_lists(self):
        from app.core.utils import ensure_list

        assert ensure_list(("a",)) == ["a"]
        assert sorted(ensure_list({"a", "b"})) == ["a", "b"]


class TestGetMessageLinksSchemeless:
    """Conservative schemeless detection: www.* hosts and domain.tld/path."""

    def test_detects_www_host_without_scheme(self):
        assert get_message_links("olha www.spam-site.com ai") == ["www.spam-site.com"]

    def test_detects_bare_domain_with_path(self):
        assert get_message_links("entra em discord.gg/abc123") == ["discord.gg/abc123"]

    def test_bare_domain_without_path_is_ignored(self):
        assert get_message_links("gosto de youtube.com e pronto") == []

    def test_common_dotted_words_are_not_links(self):
        assert get_message_links("uso node.js e li o package.json na v1.2.3") == []

    def test_trailing_punctuation_is_trimmed(self):
        assert get_message_links("corre em bit.ly/promo!") == ["bit.ly/promo"]

    def test_email_is_not_a_link(self):
        assert get_message_links("fala com a gente em contato@site.com") == []

    def test_http_link_is_not_double_extracted(self):
        assert get_message_links("veja https://youtube.com/watch?v=a") == [
            "https://youtube.com/watch?v=a"
        ]


class TestVerifyHmacSha256:
    def test_accepts_the_prefixed_digest_and_refuses_any_other(self):
        signature = "sha256=" + hmac.new(b"secret", b"body", hashlib.sha256).hexdigest()

        assert verify_hmac_sha256("secret", "body", signature, prefix="sha256=")
        assert not verify_hmac_sha256("other", "body", signature, prefix="sha256=")
        assert not verify_hmac_sha256("secret", "body", signature)


class TestLocaleCopyAgreesWithThePlatform:
    """`ml` and `parse_locale` here, and `text` and `normalize_locale` in the form
    platform, are two copies of one rule: the platform imports only itself and
    `app.constants`, and this module, which the logger imports at boot, cannot import
    the platform, whose package pulls in the data layer before the Mongo client
    exists. Guaranteed: both copies give the same answer, so they never drift apart."""

    @pytest.mark.parametrize(
        "locale",
        [
            "en-us",
            "en-US",
            "pt-br",
            "pt-BR",
            "pt",
            "en",
            "fr",
            "es-ES",
            "",
            "xx-yy",
            discord.Locale.brazil_portuguese,
            discord.Locale.american_english,
        ],
    )
    def test_parse_locale_maps_a_locale_the_way_the_platform_does(self, locale):
        from app.core.utils import parse_locale
        from app.forms.form.copy import normalize_locale

        assert parse_locale(locale) == normalize_locale(locale)

    @pytest.mark.parametrize(
        "key",
        [
            "texts.notices.closed",
            "texts.admin_logs.daily_backup",
            "texts.no-such-key",
        ],
    )
    @pytest.mark.parametrize("locale", ["en-us", "pt-br", "pt", "fr"])
    def test_ml_reads_a_key_the_way_the_platform_does(self, key, locale):
        from app.core.utils import ml
        from app.forms.form.copy import text

        def answer(read):
            try:
                return read(key, locale)
            except KeyError:
                return KeyError

        assert answer(ml) == answer(text)


class TestWhoConfiguresKeiko:
    """Whoever may set Keiko up in a server: an Administrator, a member with Manage
    Server (a moderator the owner trusts with the server's settings), or a member who
    holds one of the roles the server named its Tutores do Keiko."""

    @pytest.mark.parametrize(
        ("permissions", "configures"),
        [
            pytest.param(
                discord.Permissions(administrator=True), True, id="administrator"
            ),
            pytest.param(
                discord.Permissions(manage_guild=True), True, id="manage-server"
            ),
            pytest.param(discord.Permissions.all(), True, id="every-permission"),
            pytest.param(
                discord.Permissions(manage_messages=True), False, id="moderator"
            ),
            pytest.param(discord.Permissions.none(), False, id="member"),
        ],
    )
    def test_administrator_or_manage_server_configures_keiko(
        self, permissions, configures
    ):
        from app.core.utils import is_guild_admin

        member = MagicMock(guild_permissions=permissions)

        assert is_guild_admin(member) is configures

    @pytest.mark.parametrize(
        ("permissions", "roles", "configures"),
        [
            pytest.param(discord.Permissions.none(), [7], True, id="gerente"),
            pytest.param(
                discord.Permissions(manage_messages=True),
                [8],
                False,
                id="moderator-without-the-role",
            ),
            pytest.param(discord.Permissions.none(), [], False, id="member"),
        ],
    )
    def test_a_gerente_do_keiko_configures_keiko_and_no_other_role_does(
        self, permissions, roles, configures
    ):
        from types import SimpleNamespace

        from app.core.utils import is_guild_admin

        member = SimpleNamespace(
            guild_permissions=permissions,
            roles=[SimpleNamespace(id=role) for role in roles],
        )

        assert is_guild_admin(member, ["7"]) is configures

    def test_the_invite_link_counts_the_place_it_was_shown_in(self):
        from urllib.parse import parse_qs, urlparse

        from app.constants import Commands
        from app.core.utils import invite_url

        link = urlparse(invite_url("refusal-block_links"))

        assert link._replace(query="").geturl() == Commands.INVITE_URL
        assert parse_qs(link.query) == {"source": ["refusal-block_links"]}

    def test_a_user_outside_a_server_configures_nothing(self):
        from types import SimpleNamespace

        from app.core.utils import is_guild_admin

        assert is_guild_admin(SimpleNamespace(id=1)) is False


def _refused(status=403, code=50007):
    response = SimpleNamespace(status=status, reason="Forbidden")
    return discord.Forbidden(response, {"code": code, "message": "Cannot send"})


class TestDirectMessagesAndUploads:
    """A DM Keiko sends says whether it arrived, and a file someone uploaded is posted
    again only when the channel takes it."""

    async def test_a_dm_says_whether_it_reached_the_user(self):
        sent = []

        async def send(*, embed):
            sent.append(embed)

        async def refuse(*, embed):
            raise _refused()

        embed = discord.Embed(title="t")

        assert await send_dm(SimpleNamespace(send=send), embed) is True
        assert sent == [embed]
        assert await send_dm(SimpleNamespace(send=refuse), embed) is False
        assert await send_dm(None, embed) is False

    async def test_a_dm_carries_the_view_it_is_given(self):
        sent = []

        async def send(**kwargs):
            sent.append(kwargs)

        embed = discord.Embed(title="t")
        view = discord.ui.View()

        assert await send_dm(SimpleNamespace(send=send), embed, view=view) is True
        assert sent == [{"embed": embed, "view": view}]

    async def test_a_dm_of_a_card_carries_the_card_alone(self):
        sent = []

        async def send(**kwargs):
            sent.append(kwargs)

        card = discord.ui.LayoutView()

        assert await send_dm(SimpleNamespace(send=send), view=card) is True
        assert sent == [{"view": card}]

    async def test_an_upload_is_posted_again_only_within_the_channels_cap(self):
        async def read():
            return b"picture"

        async def unreadable():
            raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "")

        channel = SimpleNamespace(guild=SimpleNamespace(filesize_limit=10))
        upload = SimpleNamespace(filename="print.png", size=7, read=read)

        file = await postable_file(upload, channel)

        assert file is not None and file.filename == "print.png"
        assert file.fp.read() == b"picture"
        assert (
            await postable_file(
                SimpleNamespace(**{**vars(upload), "size": 11}), channel
            )
            is None
        )
        gone = SimpleNamespace(**{**vars(upload), "read": unreadable})
        assert await postable_file(gone, channel) is None
        assert await postable_file(None, channel) is None


class TestInsideAQuote:
    """A text written after `> ` in a copy stays inside the quote on every line, and
    reads back whole from the quote."""

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("Em qual servidor?", id="one-line"),
            pytest.param("Em qual servidor?\nE qual canal?", id="two-lines"),
            pytest.param("Primeiro\n\nDepois de uma linha vazia", id="a-blank-line"),
        ],
    )
    def test_every_line_stays_inside_the_quote_and_reads_back_whole(self, text):
        written = f"Minha equipe quer saber:\n\n> {inside_quote(text)}\n\nToque abaixo"

        quoted = [line for line in written.splitlines() if line.startswith("> ")]

        assert len(quoted) == len(text.splitlines())
        assert quoted_lines(written) == text
