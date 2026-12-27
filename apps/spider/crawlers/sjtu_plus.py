import re
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://course.sjtu.plus"
SCHEMA_VERSION = 1


def semester_to_term(value):
    match = re.fullmatch(r"(20\d{2})-(20\d{2})-([123])", value or "")
    if not match or int(match[2]) != int(match[1]) + 1:
        raise ValueError(f"Invalid SJTU semester: {value!r}")
    year = int(match[1]) + (match[3] != "1")
    return f"{year % 100:02d}{ {'1': 'FA', '2': 'SP', '3': 'SU'}[match[3]] }"


class SJTUClient:
    def __init__(self, api_key, delay=0.15):
        if not api_key or delay < 0:
            raise ValueError("An API key and non-negative request delay are required")
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {api_key}"})
        retries = Retry(
            total=4,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
            respect_retry_after_header=True,
        )
        self.session.mount(BASE_URL, HTTPAdapter(max_retries=retries))

    def get(self, path, **params):
        time.sleep(self.delay)
        response = self.session.get(
            f"{BASE_URL}/api/{path}",
            params=params,
            timeout=(10, 40),
            allow_redirects=False,
        )
        if response.status_code != 200:
            raise ValueError(f"SJTU API {path}: HTTP {response.status_code}")
        return response.json()

    def pages(self, path, **params):
        rows, seen, total, page = [], set(), None, 1
        while True:
            data = self.get(path, page=page, page_size=100, **params)
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise ValueError(f"Invalid paginated response: {path}")
            if total is None:
                total = data["total"]
            if data.get("total") != total or data.get("page") != page:
                raise ValueError(
                    f"Pagination changed during crawl: {path}; retry export"
                )
            items = data["items"]
            for item in items:
                if item["id"] in seen:
                    raise ValueError(
                        f"Repeated ID during pagination: {path}; retry export"
                    )
                seen.add(item["id"])
            rows.extend(items)
            if len(rows) == total:
                return rows
            if not items or len(rows) > total:
                raise ValueError(f"Incomplete pagination: {path}")
            page += 1

    def export(self, selection, include_reviews=False, progress=lambda message: None):
        validate_selection(selection)
        params = {k: v for k, v in selection.items() if k != "course_ids"}
        direct_ids = selection.get("course_ids") and not selection.get("q")
        if direct_ids:
            rows = [
                self.get(f"course/{source_id}") for source_id in selection["course_ids"]
            ]
            rows = [row for row in rows if matches_selection(row, selection)]
        else:
            rows = self.pages("course/", **params)
            rows = [row for row in rows if matches_selection(row, selection)]
        by_id = {row["id"]: row for row in rows}
        if not by_id:
            raise ValueError("No matching courses returned; refusing empty export")
        records = []
        for index, source_id in enumerate(sorted(by_id), 1):
            detail = (
                by_id[source_id].copy()
                if direct_ids
                else self.get(f"course/{source_id}")
            )
            if (
                detail.get("id") != source_id
                or detail.get("code") != by_id[source_id]["code"]
            ):
                raise ValueError(f"Course identity changed: {source_id}")
            for field in (
                "same_code_courses",
                "same_teacher_courses",
                "notification_level",
            ):
                detail.pop(field, None)
            record = {"course": detail}
            if include_reviews:
                record["reviews"] = self.pages(f"course/{source_id}/review")
            records.append(record)
            if index % 25 == 0 or index == len(by_id):
                progress(f"Fetched {index}/{len(by_id)} teacher/course records")
        snapshot = {
            "schema_version": SCHEMA_VERSION,
            "source": BASE_URL,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "include_reviews": include_reviews,
            "selection": selection,
            "records": records,
        }
        validate_snapshot(snapshot)
        return snapshot


def validate_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Export must be a JSON object")
    if (
        snapshot.get("schema_version") != SCHEMA_VERSION
        or snapshot.get("source") != BASE_URL
    ):
        raise ValueError("Unsupported SJTU export format/source")
    validate_selection(snapshot.get("selection", {}))
    records = snapshot.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError("Export must contain courses")
    course_ids, review_ids = set(), set()
    for record in records:
        course = record["course"]
        source_id = course["id"]
        if type(source_id) is not int or source_id <= 0 or source_id in course_ids:
            raise ValueError("Invalid/duplicate source course ID")
        course_ids.add(source_id)
        code = course["code"]
        if not re.fullmatch(r"[A-Z]{2,5}\d+[A-Z0-9-]*", code) or len(code) > 10:
            raise ValueError(f"Course code incompatible with Course model: {code!r}")
        if not matches_selection(course, snapshot.get("selection", {})):
            raise ValueError(f"Course outside export selection: {code}")
        if not course.get("name") or len(course["name"]) > 100:
            raise ValueError(f"Invalid course title: {code}")
        try:
            credit = Decimal(str(course["credit"]))
        except InvalidOperation as exc:
            raise ValueError(f"Invalid credits: {code}") from exc
        if not credit.is_finite() or credit < 0 or credit != credit.to_integral_value():
            raise ValueError(f"Fractional/invalid credits cannot be imported: {code}")
        teacher = course.get("main_teacher") or {}
        if not teacher.get("name") or len(teacher["name"]) > 255:
            raise ValueError(f"Missing/invalid teacher: {source_id}")
        for offering in course.get("offered_courses") or []:
            semester_to_term(offering["semester"])
        if course.get("last_semester"):
            semester_to_term(course["last_semester"])
        if snapshot.get("include_reviews") and "reviews" not in record:
            raise ValueError(f"Missing reviews for {source_id}")
        if not snapshot.get("include_reviews") and record.get("reviews"):
            raise ValueError("Reviews present in a courses-only export")
        for review in record.get("reviews", []):
            if (
                type(review["id"]) is not int
                or review["id"] <= 0
                or review["id"] in review_ids
                or review["course_id"] != source_id
            ):
                raise ValueError("Invalid/duplicate review ID or course association")
            review_ids.add(review["id"])
            if review.get("semester"):
                semester_to_term(review["semester"])
            if not isinstance(review.get("content"), str):
                raise ValueError("Missing review content")
            for field in ("created_at", "updated_at"):
                parsed = datetime.fromisoformat(review[field])
                if parsed.tzinfo is None:
                    raise ValueError("Review timestamps must include a timezone")
    return {
        "source_courses": len(course_ids),
        "courses": len({r["course"]["code"] for r in records}),
        "reviews": len(review_ids),
    }


def validate_selection(selection):
    if not isinstance(selection, dict) or not selection:
        raise ValueError("Specify a category, department, query, or course ID")
    if set(selection) - {"categories", "department", "q", "course_ids"}:
        raise ValueError("Unsupported course selection")
    for field in ("categories", "department", "q"):
        if field in selection and (
            not isinstance(selection[field], str) or not selection[field].strip()
        ):
            raise ValueError(f"Invalid selection: {field}")
    if "course_ids" in selection:
        ids = selection["course_ids"]
        if (
            not isinstance(ids, list)
            or not ids
            or any(type(i) is not int or i <= 0 for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Course IDs must be distinct positive integers")


def matches_selection(course, selection):
    if selection.get("categories") and selection["categories"] not in (
        course.get("categories") or []
    ):
        return False
    if (
        selection.get("department")
        and course.get("department") != selection["department"]
    ):
        return False
    if selection.get("course_ids") and course["id"] not in selection["course_ids"]:
        return False
    return True
