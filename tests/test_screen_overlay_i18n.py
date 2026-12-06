"""Tests for operating-system language detection and overlay translations."""

import locale
import string

import pytest

from computer_control_mcp.core import _overlay_action_hint
import computer_control_mcp.screen_overlay as overlay


SUPPORTED_LANGUAGES = {"en", "zh", "ja", "ru", "ko", "es", "fr", "de"}


def test_translation_catalogs_are_complete():
    assert set(overlay._SUPPORTED_LANGUAGES) == SUPPORTED_LANGUAGES
    assert set(overlay._TRANSLATIONS) == SUPPORTED_LANGUAGES

    english_keys = set(overlay._TRANSLATIONS["en"])
    for language, messages in overlay._TRANSLATIONS.items():
        assert set(messages) == english_keys, language
        for key, template in messages.items():
            english_fields = {
                field
                for _, field, _, _ in string.Formatter().parse(
                    overlay._TRANSLATIONS["en"][key]
                )
                if field
            }
            localized_fields = {
                field
                for _, field, _, _ in string.Formatter().parse(template)
                if field
            }
            assert localized_fields == english_fields, (language, key)


@pytest.mark.parametrize(
    ("locale_name", "expected"),
    [
        ("Chinese (Simplified)_China", "zh"),
        ("zh_CN", "zh"),
        ("English_United States", "en"),
        ("en_US", "en"),
        ("Japanese_Japan", "ja"),
        ("ja_JP", "ja"),
        ("Russian_Russia", "ru"),
        ("ru_RU", "ru"),
        ("Korean_Korea", "ko"),
        ("ko_KR", "ko"),
        ("Spanish_Spain", "es"),
        ("es_ES", "es"),
        ("French_France", "fr"),
        ("fr_FR", "fr"),
        ("German_Germany", "de"),
        ("de_DE", "de"),
    ],
)
def test_locale_name_mapping(locale_name, expected):
    assert overlay._locale_language(locale_name) == expected


def test_unknown_or_missing_locale_falls_back_to_english(monkeypatch):
    monkeypatch.setattr(locale, "getlocale", lambda category=None: ("th_TH", "UTF-8"))
    monkeypatch.setattr(locale, "getdefaultlocale", lambda: ("th_TH", "UTF-8"))
    monkeypatch.setattr(overlay, "_ui_language", None)

    assert overlay.get_ui_language() == "en"


def test_default_locale_is_used_when_getlocale_is_empty(monkeypatch):
    monkeypatch.setattr(locale, "getlocale", lambda category=None: (None, None))
    monkeypatch.setattr(locale, "getdefaultlocale", lambda: ("ru_RU", "UTF-8"))
    monkeypatch.setattr(overlay, "_ui_language", None)

    assert overlay.get_ui_language() == "ru"


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("zh", "点击屏幕"),
        ("en", "Click screen"),
        ("ja", "画面をクリック"),
        ("ru", "Нажать на экран"),
    ],
)
def test_core_action_hints_follow_detected_language(
    monkeypatch, language, expected
):
    monkeypatch.setattr(overlay, "_ui_language", language)
    assert _overlay_action_hint("click", {"x": 10, "y": 20}).startswith(expected)
