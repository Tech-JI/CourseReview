import json
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.spider.crawlers.sjtu_plus import SJTUClient, validate_snapshot


class Command(BaseCommand):
    help = "Export selected SJTU Plus courses and optional reviews without a database."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--category")
        parser.add_argument("--department")
        parser.add_argument("--query")
        parser.add_argument("--course-id", type=int, action="append", dest="course_ids")
        parser.add_argument("--include-reviews", action="store_true")
        parser.add_argument("--delay", type=float, default=0.15)

    def handle(self, *args, **options):
        path = options["output"]
        if path.exists():
            raise CommandError(f"Output already exists: {path}; choose a new filename")
        key = settings.SJTU_PLUS["API_KEY"]
        if not key:
            raise CommandError(
                "Configure SJTU_PLUS__API_KEY in your environment or private .env"
            )
        try:
            client = SJTUClient(key, delay=options["delay"])
            try:
                selection = {
                    key: options[option]
                    for key, option in [
                        ("categories", "category"),
                        ("department", "department"),
                        ("q", "query"),
                        ("course_ids", "course_ids"),
                    ]
                    if options[option] is not None
                }
                snapshot = client.export(
                    selection, options["include_reviews"], self.stdout.write
                )
            finally:
                client.session.close()
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as output:
                json.dump(snapshot, output, ensure_ascii=False, indent=2)
                output.write("\n")
        except requests.RequestException as exc:
            raise CommandError(
                "SJTU API request failed; no complete export was saved"
            ) from exc
        except (OSError, ValueError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Saved {path}: {validate_snapshot(snapshot)}")
