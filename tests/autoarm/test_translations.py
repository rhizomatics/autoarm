"""Tests that all translation files match the structure of en.json."""

import json
from pathlib import Path
from typing import Any

import pytest

TRANSLATIONS_DIR = Path("custom_components/autoarm/translations")
EXPECTED_LOCALES = {"en", "de", "fr", "it", "ja", "es", "hi", "nl", "pl", "pt", "zh-Hans"}


def _key_paths(obj: object, prefix: str = "") -> set[str]:
    """Recursively collect all key paths in a nested dict."""
    if not isinstance(obj, dict):
        return {prefix}
    paths: set[str] = set()
    for key, value in obj.items():
        child = f"{prefix}.{key}" if prefix else key
        paths |= _key_paths(value, child)
    return paths


def _leaf_values(obj: object, prefix: str = "") -> dict[str, Any]:
    """Recursively collect {key path: leaf value} for a nested dict."""
    if not isinstance(obj, dict):
        return {prefix: obj}
    values: dict[str, Any] = {}
    for key, value in obj.items():
        child = f"{prefix}.{key}" if prefix else key
        values.update(_leaf_values(value, child))
    return values


# Key paths where identical text across locales is expected, either because the term is a
# brand name (never translated) or a genuine cognate in that specific language.
GLOBAL_UNTRANSLATED_PATHS = {"title", "common.logbook_name", "common.dashboard_title"}
LOCALE_COGNATE_PATHS: dict[str, set[str]] = {
    "de": {"common.dashboard_integration"},
    "fr": {
        "options.step.init.sections.notify_options.name",
        "config.step.advanced_setup.sections.notify_options.name",
        "common.changed_by_action",
        "common.changed_by_zombification",
        "selector.change_source.options.action",
        "selector.change_source.options.zombification",
    },
    "nl": {
        "common.logbook_alarm",
        "common.dashboard_help",
        "options.step.init.sections.button_options.data.button_reset",
        "config.step.advanced_setup.sections.button_options.data.button_reset",
    },
    "pl": {
        "common.logbook_alarm",
        "options.step.init.sections.button_options.data.button_reset",
        "config.step.advanced_setup.sections.button_options.data.button_reset",
    },
}


@pytest.fixture(scope="module")
def translations() -> dict[str, dict[str, Any]]:
    result = {}
    for path in TRANSLATIONS_DIR.glob("*.json"):
        result[path.stem] = json.loads(path.read_text())
    return result


def test_all_locales_present(translations: dict[str, dict[str, Any]]) -> None:
    """All expected locale files exist."""
    assert translations.keys() >= EXPECTED_LOCALES, f"Missing locales: {EXPECTED_LOCALES - translations.keys()}"


@pytest.mark.parametrize("locale", sorted(EXPECTED_LOCALES - {"en"}))
def test_translation_keys_match_english(locale: str, translations: dict[str, dict[str, Any]]) -> None:
    """Every translation has exactly the same keys as en.json."""
    assert locale in translations, f"Translation file {locale}.json not found"
    en_paths = _key_paths(translations["en"])
    locale_paths = _key_paths(translations[locale])

    missing = en_paths - locale_paths
    extra = locale_paths - en_paths

    assert not missing, f"{locale}.json is missing keys: {sorted(missing)}"
    assert not extra, f"{locale}.json has extra keys not in en.json: {sorted(extra)}"


@pytest.mark.parametrize("locale", sorted(EXPECTED_LOCALES - {"en"}))
def test_translations_differ_from_english(locale: str, translations: dict[str, dict[str, Any]]) -> None:
    """Non-English translations should actually be translated, not copied from English."""
    en_values = _leaf_values(translations["en"])
    locale_values = _leaf_values(translations[locale])
    allowed = GLOBAL_UNTRANSLATED_PATHS | LOCALE_COGNATE_PATHS.get(locale, set())

    untranslated = {
        path: value
        for path, value in locale_values.items()
        if path not in allowed and path in en_values and value == en_values[path]
    }

    assert not untranslated, f"{locale}.json has untranslated text copied from English: {untranslated}"
