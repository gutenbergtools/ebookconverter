"""Local regression tests for the readability metadata labels."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ebookconverter.writers import ReadabilityWriter


class TestReadabilityWriter(unittest.TestCase):
    def _build(self, language, score, attributes=None, categories=None):
        text = "A synthetic sentence. Another short sentence."
        parser = Mock()
        parser.unicode_content.return_value = text
        session = Mock()
        book = SimpleNamespace(
            categories=categories or [],
            attributes=list(attributes or []),
        )
        dc = SimpleNamespace(
            project_gutenberg_id=999999999,
            book=book,
            languages=[SimpleNamespace(id=language)] if language else [],
            get_my_session=Mock(return_value=session),
        )
        job = SimpleNamespace(dc=dc, url="file:///synthetic-readability.txt")
        parsers = ReadabilityWriter.TxtWriter.ParserFactory.ParserFactory.parsers
        with patch.dict(parsers, {job.url: parser}), patch.object(
            ReadabilityWriter.textstat, "set_lang"
        ) as set_lang, patch.object(
            ReadabilityWriter.textstat, "flesch_reading_ease", return_value=score
        ) as calculate:
            ReadabilityWriter.Writer().build(job)
            if (
                not book.categories
                and (language or "en") in ReadabilityWriter.SUPPORTED_LANGS
            ):
                set_lang.assert_called_once_with(language or "en")
                calculate.assert_called_once_with(text)
            else:
                set_lang.assert_not_called()
                calculate.assert_not_called()
        return dc, session

    def test_non_english_scores_have_no_english_labels(self):
        examples = {
            "de": 93.34,
            "es": 81.23,
            "fr": 120.25,
            "it": -3.2,
            "nl": 60.0,
            "ru": 42.1,
            "hu": 10.0,
        }
        for language, score in examples.items():
            with self.subTest(language=language):
                dc, session = self._build(language, score)
                self.assertEqual(len(dc.book.attributes), 1)
                attribute = dc.book.attributes[0]
                self.assertEqual(
                    attribute.fk_attriblist, ReadabilityWriter.READABILITY_ATTR
                )
                self.assertEqual(attribute.text, "Reading ease score: %.1f" % score)
                session.commit.assert_called_once_with()

    def test_english_scores_keep_existing_grade_and_description(self):
        examples = [
            (100.4, "5th grade", "Very easy to read."),
            (85.0, "6th grade", "Easy to read."),
            (75.0, "7th grade", "Fairly easy to read."),
            (65.0, "8th & 9th grade", "Neither easy nor difficult to read."),
            (55.0, "10th to 12th grade", "Somewhat difficult to read."),
            (40.0, "College-level", "Difficult to read."),
            (20.0, "College graduate level", "Very difficult to read."),
            (-5.0, "Professional level", "Extremely difficult to read."),
        ]
        for score, grade, description in examples:
            with self.subTest(score=score):
                dc, session = self._build("en", score)
                self.assertEqual(
                    dc.book.attributes[0].text,
                    "Reading ease score: %.1f (%s). %s"
                    % (score, grade, description),
                )
                session.commit.assert_called_once_with()

    def test_missing_language_still_defaults_to_english(self):
        dc, _ = self._build(None, 93.34)
        self.assertEqual(
            dc.book.attributes[0].text,
            "Reading ease score: 93.3 (5th grade). Very easy to read.",
        )

    def test_rebuild_updates_existing_attribute_without_duplicate(self):
        existing = SimpleNamespace(
            fk_attriblist=ReadabilityWriter.READABILITY_ATTR,
            text="Reading ease score: 93.3 (5th grade). Very easy to read.",
        )
        other = SimpleNamespace(fk_attriblist=1, text="Other metadata")
        dc, session = self._build("de", 93.34, attributes=[other, existing])
        self.assertEqual(dc.book.attributes, [other, existing])
        self.assertEqual(other.text, "Other metadata")
        self.assertEqual(existing.text, "Reading ease score: 93.3")
        session.commit.assert_called_once_with()

    def test_unsupported_language_still_removes_existing_score(self):
        existing = SimpleNamespace(
            fk_attriblist=ReadabilityWriter.READABILITY_ATTR, text="Old score"
        )
        dc, session = self._build("fi", 93.34, attributes=[existing])
        session.delete.assert_called_once_with(existing)
        session.commit.assert_called_once_with()

    def test_non_text_item_still_skips_scoring(self):
        dc, session = self._build("en", 93.34, categories=["Audio"])
        self.assertEqual(dc.book.attributes, [])
        dc.get_my_session.assert_not_called()
        session.commit.assert_not_called()
