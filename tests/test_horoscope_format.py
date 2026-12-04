import json
import unittest

from notifications import (
    build_admin_horoscope_preview,
    _build_emergency_horoscope_payload,
    _build_horoscope_prompt,
    _build_language_payload,
    _horoscope_topics_for_date,
    _horoscope_response_schema,
    _HOROSCOPE_SIGNS,
    _parse_batch_horoscope,
    _parse_structured_horoscope,
    _ZODIAC_EMOJIS,
)


def model_lines(lang):
    return [
        f"{name} - Test forecast {index}."
        for index, name in enumerate(_HOROSCOPE_SIGNS[lang].values(), start=1)
    ]


def response_sections(header="LANG:{lang}"):
    return "\n".join(
        header.format(lang=lang) + "\n" + "\n".join(model_lines(lang))
        for lang in _HOROSCOPE_SIGNS
    )


class HoroscopeFormatTests(unittest.TestCase):
    def assert_complete(self, payload, lang):
        signs = _HOROSCOPE_SIGNS[lang]
        self.assertEqual(list(payload), [*signs, "all"])
        for key, name in signs.items():
            self.assertTrue(payload[key].startswith(f"{_ZODIAC_EMOJIS[key]} {name} — "))
        self.assertEqual(payload["all"].split("\n\n"), [payload[key] for key in signs])

    def test_generated_and_fallback_use_all_symbols_in_every_language(self):
        sections = [
            f"LANG:{lang}\n" + "\n".join(reversed(model_lines(lang)))
            for lang in _HOROSCOPE_SIGNS
        ]
        date = "2026-12-02"
        generated = _parse_batch_horoscope(f"DATE:{date}\n" + "\n".join(sections))[date]
        fallback = _build_emergency_horoscope_payload(date)
        for lang in _HOROSCOPE_SIGNS:
            with self.subTest(lang=lang):
                self.assert_complete(generated[lang], lang)
                self.assert_complete(fallback[lang], lang)

    def test_symbol_and_spelling_are_canonical_even_if_model_gets_them_wrong(self):
        lines = model_lines("uk")
        lines[1] = "♈️ Телец — Test forecast 2."
        lines[3] = "Рак - Test forecast 4."
        payload = _build_language_payload("\n".join(lines), "uk")
        self.assertEqual(payload["taurus"], "♉ Телець — Test forecast 2.")
        self.assertEqual(payload["cancer"], "♋ Рак — Test forecast 4.")

    def test_topics_are_distinct_and_rotate_across_month_boundary(self):
        first = _horoscope_topics_for_date("2026-11-30")
        following = _horoscope_topics_for_date("2026-12-01")
        self.assertEqual(list(first), list(_HOROSCOPE_SIGNS["en"].values()))
        self.assertEqual(len(set(first.values())), 12)
        self.assertTrue(all(first[sign] != following[sign] for sign in first))

    def test_prompt_assigns_each_sign_its_own_topic(self):
        date = "2026-12-03"
        prompt = _build_horoscope_prompt([date])
        self.assertNotIn("THEME:", prompt)
        topics = _horoscope_topics_for_date(date)
        for key, sign in _HOROSCOPE_SIGNS["en"].items():
            self.assertEqual(prompt.count(f"{key} ({sign}): {topics[sign]}\n"), 1)

    def test_structured_response_uses_stable_sign_ids_in_all_languages(self):
        date = "2026-12-04"
        forecasts = {
            lang: {key: f"Forecast {i}." for i, key in enumerate(signs)}
            for lang, signs in _HOROSCOPE_SIGNS.items()
        }
        schema = _horoscope_response_schema([date])
        self.assertEqual(schema["required"], [date])
        payload = _parse_structured_horoscope(json.dumps({date: forecasts}), [date])[date]
        for lang in _HOROSCOPE_SIGNS:
            self.assert_complete(payload[lang], lang)
        self.assertEqual(payload["ru"]["cancer"], "♋ Рак — Forecast 3.")
        with self.assertRaisesRegex(ValueError, "Unexpected dates"):
            _parse_structured_horoscope(json.dumps({date: forecasts}), ["2026-12-05"])
        forecasts["ru"]["Рак"] = forecasts["ru"].pop("cancer")
        with self.assertRaisesRegex(ValueError, "Missing horoscope signs for ru: cancer"):
            _parse_structured_horoscope(json.dumps({date: forecasts}), [date])

    def test_model_headers_accept_spacing_case_and_markdown(self):
        date = "2026-12-04"
        text = f"## Date {date}:\n" + response_sections("**Lang: {lang}**")
        payload = _parse_batch_horoscope(text.replace("\n", "\r\n"))[date]
        for lang in _HOROSCOPE_SIGNS:
            self.assert_complete(payload[lang], lang)

    def test_omitted_date_is_only_inferred_for_one_requested_day(self):
        date = "2026-12-04"
        text = response_sections()
        self.assertIn(date, _parse_batch_horoscope(text, requested_dates=[date]))
        self.assertEqual(_parse_batch_horoscope(text, requested_dates=[date, "2026-12-05"]), {})
        self.assertEqual(_parse_batch_horoscope("Wrong date heading\n" + text, requested_dates=[date]), {})

    def test_incomplete_response_keeps_specific_parse_error(self):
        with self.assertRaisesRegex(ValueError, "Missing horoscope block for en"):
            _parse_batch_horoscope("DATE:2026-12-04\nLANG:uk\n" + "\n".join(model_lines("uk")))

    def test_reserve_preview_is_labeled(self):
        date = "2026-12-04"
        self.assertIn("резервний варіант", build_admin_horoscope_preview(date, _build_emergency_horoscope_payload(date)))
        generated = _parse_batch_horoscope(response_sections(), requested_dates=[date])[date]
        self.assertNotIn("резервний варіант", build_admin_horoscope_preview(date, generated))

    def test_ukrainian_mixed_address_is_corrected_without_changing_other_words(self):
        lines = model_lines("uk")
        lines[8] = "Стрілець - Ти можете перепитати, якщо щось прозвучало неясно."
        payload = _build_language_payload("\n".join(lines), "uk")
        self.assertEqual(
            payload["sagittarius"],
            "♐ Стрілець — Ти можеш перепитати, якщо щось прозвучало неясно.",
        )

    def test_missing_sign_is_not_replaced_with_the_full_horoscope(self):
        lines = model_lines("en")
        del lines[3]
        with self.assertRaisesRegex(ValueError, "Missing horoscope signs.*cancer"):
            _build_language_payload("\n".join(lines), "en")

    def test_duplicate_sign_is_rejected(self):
        lines = model_lines("en")
        lines[3] = "Aries - Another forecast."
        with self.assertRaisesRegex(ValueError, "Duplicate horoscope sign aries"):
            _build_language_payload("\n".join(lines), "en")

    def test_repeated_forecast_is_rejected_even_with_different_punctuation(self):
        lines = model_lines("en")
        lines[3] = "Cancer - TEST FORECAST 1!"
        with self.assertRaisesRegex(ValueError, "repeated forecast"):
            _build_language_payload("\n".join(lines), "en")
