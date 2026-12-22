from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase

from events.models import Event

SAMPLE = Path(__file__).parent / "sample.jsonl"


class ImportCommandTests(TestCase):
    def run_import(self):
        out = StringIO()
        call_command("import_events", str(SAMPLE), stdout=out)
        return out.getvalue()

    def test_imports_valid_lines_and_skips_bad_ones(self):
        output = self.run_import()
        # sample has 5 lines: 3 distinct events, 1 duplicate, 1 that is not JSON
        self.assertEqual(Event.objects.count(), 3)
        self.assertIn("added 3", output)
        self.assertIn("skipped 1", output)

    def test_running_twice_adds_nothing(self):
        self.run_import()
        self.assertIn("added 0", self.run_import())
        self.assertEqual(Event.objects.count(), 3)

    def test_missing_file_is_a_clean_error(self):
        with self.assertRaises(CommandError):
            call_command("import_events", "/nonexistent.jsonl")
