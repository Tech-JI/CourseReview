import json
import os
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.spider.crawlers.sjtu_plus import BASE_URL, semester_to_term, validate_snapshot
from apps.spider.models import SJTUCourseSource, SJTUReviewSource
from apps.web.models import Course, CourseOffering, Instructor, Review

IMPORT_USERNAME = "SJTUPlusImporter"


class Command(BaseCommand):
    help = "Import an SJTU Plus JSON export; previews without writing unless --execute."

    def add_arguments(self, parser):
        parser.add_argument("snapshot", type=Path)
        parser.add_argument("--execute", action="store_true")

    def handle(self, *args, **options):
        try:
            snapshot = json.loads(options["snapshot"].read_text(encoding="utf-8"))
            stats = validate_snapshot(snapshot)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise CommandError(f"Invalid snapshot: {exc}") from exc
        self.stdout.write(f"Validated snapshot: {stats}")
        if not os.environ.get("DATABASE__URL") or connection.vendor != "postgresql":
            raise CommandError(
                "Configure DATABASE__URL pointing to PostgreSQL before importing"
            )
        with transaction.atomic():
            result = self.import_snapshot(snapshot)
            if not options["execute"]:
                transaction.set_rollback(True)
        self.stdout.write(str(result))
        self.stdout.write(
            "Import committed."
            if options["execute"]
            else "DRY-RUN: all writes rolled back."
        )

    def import_snapshot(self, snapshot):
        records = sorted(
            snapshot["records"],
            key=lambda r: (r["course"].get("last_semester") or "", -r["course"]["id"]),
            reverse=True,
        )
        counts = dict(
            new_courses=0,
            existing_courses=0,
            new_offerings=0,
            new_reviews=0,
            updated_reviews=0,
        )
        by_code = {}
        user = None
        if snapshot.get("include_reviews"):
            user, _ = get_user_model().objects.get_or_create(
                username=IMPORT_USERNAME,
                defaults={"is_active": False},
            )
            if user.is_active or user.has_usable_password():
                if user.is_active:
                    raise CommandError(
                        f"Import account {IMPORT_USERNAME} must be inactive"
                    )
                user.set_unusable_password()
                user.save(update_fields=["password"])
        for record in records:
            raw = record["course"]
            source_id, code = raw["id"], raw["code"]
            department, number = re.match(r"([A-Z]+)(\d+)", code).groups()
            course = by_code.get(code)
            if course is None:
                course, created = Course.objects.get_or_create(
                    course_code=code,
                    defaults={
                        "course_title": raw["name"],
                        "department": department,
                        "number": int(number),
                        "course_credits": int(Decimal(str(raw["credit"]))),
                        "url": f"{BASE_URL}/course/{source_id}",
                    },
                )
                counts["new_courses" if created else "existing_courses"] += 1
                by_code[code] = course
            source, created = SJTUCourseSource.objects.get_or_create(
                external_id=source_id,
                defaults={"course": course, "data": raw},
            )
            if not created:
                if source.course_id != course.pk:
                    raise CommandError(
                        f"Source course {source_id} changed code; manual reconciliation required"
                    )
                source.data = raw
                source.save(update_fields=["data"])
            instructor, _ = Instructor.objects.get_or_create(
                name=raw["main_teacher"]["name"]
            )
            semesters = {o["semester"] for o in raw.get("offered_courses") or []}
            if raw.get("last_semester"):
                semesters.add(raw["last_semester"])
            for semester in sorted(semesters):
                offering, created = CourseOffering.objects.get_or_create(
                    course=course,
                    term=semester_to_term(semester),
                    section=-source_id,
                    defaults={"period": ""},
                )
                offering.instructors.add(instructor)
                counts["new_offerings"] += created
            for raw_review in record.get("reviews", []):
                values = {
                    "course": course,
                    "user": user,
                    "professor": instructor.name,
                    "term": semester_to_term(raw_review["semester"])
                    if raw_review.get("semester")
                    else "",
                    "comments": raw_review["content"],
                }
                link = (
                    SJTUReviewSource.objects.select_related("review")
                    .filter(
                        external_id=raw_review["id"],
                    )
                    .first()
                )
                if link is None:
                    review = Review.objects.create(**values)
                    SJTUReviewSource.objects.create(
                        external_id=raw_review["id"],
                        review=review,
                        data=raw_review,
                    )
                    counts["new_reviews"] += 1
                else:
                    review = link.review
                    if review.course_id != course.pk or review.user_id != user.pk:
                        raise CommandError(
                            f"Review mapping conflict: {raw_review['id']}"
                        )
                    if link.data != raw_review:
                        Review.objects.filter(pk=review.pk).update(**values)
                        link.data = raw_review
                        link.save(update_fields=["data"])
                        counts["updated_reviews"] += 1
                Review.objects.filter(pk=review.pk).update(
                    created_at=datetime.fromisoformat(raw_review["created_at"]),
                    updated_at=datetime.fromisoformat(raw_review["updated_at"]),
                )
        return counts
