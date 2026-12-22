import json

from django.core.management.base import BaseCommand, CommandError

from events.models import Event

BATCH = 2000


class Command(BaseCommand):
    help = "Import events from a sensor's events.jsonl file. Safe to run repeatedly: duplicates are skipped."

    def add_arguments(self, parser):
        parser.add_argument("path", help="Path to a JSON Lines file written by the sensor")

    def handle(self, path, **options):
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError as exc:
            raise CommandError(str(exc)) from exc

        before = Event.objects.count()
        batch, bad = [], 0
        with fh:
            for line in fh:  # streams the file: a multi-GB log never sits in memory
                if not line.strip():
                    continue
                try:
                    batch.append(Event.from_dict(json.loads(line)))
                except (ValueError, RecursionError):
                    bad += 1
                    continue
                if len(batch) >= BATCH:
                    Event.objects.bulk_create(batch, ignore_conflicts=True)
                    batch.clear()
        if batch:
            Event.objects.bulk_create(batch, ignore_conflicts=True)

        added = Event.objects.count() - before
        self.stdout.write(self.style.SUCCESS(f"added {added} new events, skipped {bad} unusable lines"))
