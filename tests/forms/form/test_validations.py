"""A validator and a transform read the keys and services their YAML declares."""

import math

import pytest

from app.constants import DBConfigs, DiscordLimits, ViewConstants
from app.core.utils import ml
from app.forms.form.responses.styles import format_value
from app.forms.form.responses.transforms import normalizer, transform
from app.forms.form.responses.validations import (
    Upload,
    ValidationContext,
    uploaded,
    validator,
)

pytestmark = pytest.mark.unit

YOUTUBE = {
    "item": "youtuber",
    "service": "youtube",
    "id": "channel_id",
    "error": "youtuber",
}


def _registered(value, items=(), external=None, params=YOUTUBE):
    check = validator("registered_and_found")
    context = ValidationContext(items=items, external=external or {}, params=params)
    return check.check(value, context)


def test_a_registered_name_is_refused_under_the_declared_prefix():
    saved = [{"youtuber": {"value": "PewDiePie"}}]

    assert _registered("pewdiepie", items=saved) == "youtuber_already_registered"


def test_a_name_the_declared_service_cannot_find_is_refused():
    assert _registered("ghost", external={"youtube": {}}) == "youtuber_not_found"
    assert _registered("ghost", external={"twitch": {"channel_id": "1"}}) == (
        "youtuber_not_found"
    )


def test_a_prefix_that_names_a_command_block_is_refused_in_snake_case():
    params = {**YOUTUBE, "error": "notifications_youtube_video.ui.errors.youtuber"}
    saved = [{"youtuber": {"value": "PewDiePie"}}]

    assert _registered("pewdiepie", items=saved, params=params) == (
        "notifications_youtube_video.ui.errors.youtuber_already_registered"
    )
    assert _registered("ghost", external={"youtube": {}}, params=params) == (
        "notifications_youtube_video.ui.errors.youtuber_not_found"
    )


def test_a_new_name_the_service_found_passes():
    assert _registered("shroud", external={"youtube": {"channel_id": "UC1"}}) is None


def test_the_needs_name_the_declared_service():
    check = validator("registered_and_found")

    assert check.needed(YOUTUBE) == ("external:youtube", "items")


def test_the_date_reads_its_month_from_the_declared_key():
    check = validator("date")
    context = ValidationContext(
        answers={"birth_month": "02"}, params={"month": "birth_month"}
    )

    assert check.check("31", context) == "invalid_date"
    assert check.check("28", context) is None


def test_the_date_is_read_from_the_day_and_month_and_seeds_them_back():
    rule = transform("mm_dd_date_parts")

    assert rule.read({"day": "5", "month": "maio"}) == "05-05"
    assert rule.split("12-01") == {"month": "12", "day": "1"}


def _picture(size=1024 * 1024, width=800, height=400, content_type="image/png"):
    upload = Upload(size, width, height, content_type)
    check = validator("image")
    return check.check("https://cdn/x.png", ValidationContext(upload=upload))


def test_a_picture_the_banner_can_draw_is_accepted():
    assert _picture() is None
    assert _picture(content_type="image/jpeg", width=4096, height=4096) is None
    assert validator("image").needs == ("upload",)


@pytest.mark.parametrize(
    "upload",
    [
        {"size": 11 * 1024 * 1024},
        {"width": 5000, "height": 5000},
        {"content_type": "text/html"},
        {"content_type": None},
        {"width": None, "height": None},
    ],
    ids=["too-heavy", "too-many-pixels", "not-a-picture", "no-type", "not-measured"],
)
def test_a_file_the_banner_would_refuse_is_refused(upload):
    assert _picture(**upload) == "image_not_accepted"


def test_an_upload_nobody_measured_is_refused():
    check = validator("image")
    assert check.check(None, ValidationContext()) == "image_not_accepted"
    assert uploaded(None) is None
    assert uploaded({"size": "12", "width": 3, "height": None}) == Upload(
        12, 3, None, None
    )


@pytest.mark.parametrize("locale", ["en-us", "pt-br"])
def test_the_refusal_names_the_limits_the_banner_reads(locale):
    message = ml("errors.image_not_accepted.message", locale)
    side = math.isqrt(DBConfigs.IMAGE_MAX_PIXELS)

    assert f"{DBConfigs.IMAGE_MAX_BYTES // (1024 * 1024)} MB" in message
    assert f"{side} x {side}" in message and side * side == DBConfigs.IMAGE_MAX_PIXELS
    for name in DBConfigs.IMAGE_FORMATS:
        assert ("JPG" if name == "JPEG" else name) in message


WORDS = ValidationContext(params={"error": "x.ui.errors.words"})


def _words(typed):
    return normalizer("word_list").apply(typed)


@pytest.mark.parametrize(
    "typed",
    [
        ",, \n ,",
        "a" * (DiscordLimits.AUTOMOD_WORD_LENGTH + 1),
        ",".join(f"w{index}" for index in range(DiscordLimits.AUTOMOD_KEYWORDS + 1)),
    ],
    ids=["no-word", "a-word-too-long", "too-many-words"],
)
def test_a_list_of_words_automod_would_refuse_is_refused(typed):
    check = validator("word_list")

    assert check.check(_words(typed), WORDS) == "x.ui.errors.words_refused"


def test_a_typed_wildcard_is_refused_for_the_match_to_say_it():
    check = validator("word_list")

    assert check.check(_words("spoiler, nitro*"), WORDS) == "x.ui.errors.words_wildcard"


def test_a_list_within_automods_limits_passes():
    longest = "a" * DiscordLimits.AUTOMOD_WORD_LENGTH
    most = ",".join(f"w{index}" for index in range(DiscordLimits.AUTOMOD_KEYWORDS))
    check = validator("word_list")

    assert check.check(_words(f"spoiler, {longest}"), WORDS) is None
    assert check.check(_words(most), WORDS) is None


def test_a_long_list_of_words_reads_its_first_words_and_how_many_more():
    words = "\n".join(f"w{index}" for index in range(ViewConstants.WORDS_SHOWN + 3))

    read = format_value(words, "words", "pt-br")

    assert read.startswith("`w0`, `w1`")
    assert f"`w{ViewConstants.WORDS_SHOWN - 1}` " in read
    assert read.endswith(ml("texts.and_more", "pt-br").replace("$count", "3"))
    assert format_value("", "words", "pt-br") == ml("texts.empty_value", "pt-br")
