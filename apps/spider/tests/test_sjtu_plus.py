import copy
import json
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.spider.crawlers.sjtu_plus import (
    BASE_URL,
    SJTUClient,
    semester_to_term,
    validate_snapshot,
)
from apps.spider.models import SJTUCourseSource, SJTUReviewSource
from apps.web.models import Course, CourseOffering, Review, Vote


@pytest.fixture
def snapshot():
    records = []
    for source_id, teacher in [(10, "刘畅"), (20, "蔡皿")]:
        records.append(
            {
                "course": {
                    "id": source_id,
                    "code": "PE001C11",
                    "name": "排球",
                    "credit": 1,
                    "department": "体育系",
                    "categories": ["体育"],
                    "main_teacher": {"id": source_id, "name": teacher},
                    "offered_courses": [
                        {"semester": "2024-2025-1"},
                        {"semester": "2025-2026-1"},
                    ],
                    "last_semester": "2025-2026-1",
                },
                "reviews": [
                    {
                        "id": source_id + 100,
                        "course_id": source_id,
                        "semester": "2024-2025-1",
                        "content": "很好的老师",
                        "rating": 5,
                        "created_at": "2025-01-01T12:00:00+08:00",
                        "updated_at": "2025-02-01T12:00:00+08:00",
                    }
                ],
            }
        )
    return {
        "selection": {"categories": "体育"},
        "schema_version": 1,
        "source": BASE_URL,
        "include_reviews": True,
        "records": records,
    }


@pytest.mark.parametrize(
    "semester,term",
    [
        ("2025-2026-1", "25FA"),
        ("2025-2026-2", "26SP"),
        ("2025-2026-3", "26SU"),
    ],
)
def test_semesters(semester, term):
    assert semester_to_term(semester) == term


def test_invalid_semester():
    with pytest.raises(ValueError):
        semester_to_term("2025-2027-1")


def test_pagination_honors_server_page_size(monkeypatch):
    client = SJTUClient("test-key", delay=0)
    pages = iter(
        [
            {"page": 1, "total": 3, "items": [{"id": 1}, {"id": 2}]},
            {"page": 2, "total": 3, "items": [{"id": 3}]},
        ]
    )
    monkeypatch.setattr(client, "get", lambda *a, **kw: next(pages))
    assert [x["id"] for x in client.pages("course/")] == [1, 2, 3]


@pytest.mark.parametrize(
    "second",
    [
        {"page": 2, "total": 2, "items": []},
        {"page": 2, "total": 2, "items": [{"id": 1}]},
        {"page": 2, "total": 3, "items": [{"id": 2}]},
    ],
)
def test_rejects_partial_or_changed_pagination(monkeypatch, second):
    client = SJTUClient("test-key", delay=0)
    pages = iter([{"page": 1, "total": 2, "items": [{"id": 1}]}, second])
    monkeypatch.setattr(client, "get", lambda *a, **kw: next(pages))
    with pytest.raises(ValueError):
        client.pages("course/")


def test_only_fetches_sports_category(monkeypatch, snapshot):
    client = SJTUClient("test-key", delay=0)

    def pages(path, **params):
        assert path == "course/"
        assert params == {"categories": "体育"}
        return [snapshot["records"][0]["course"]]

    monkeypatch.setattr(client, "pages", pages)
    monkeypatch.setattr(client, "get", lambda path: snapshot["records"][0]["course"])
    exported = client.export({"categories": "体育"})
    assert len(exported["records"]) == 1
    assert exported["selection"] == {"categories": "体育"}


def test_rejects_reviews_attached_to_wrong_teacher_course(snapshot):
    snapshot["records"][0]["reviews"][0]["course_id"] = 20
    with pytest.raises(ValueError, match="association"):
        validate_snapshot(snapshot)


def test_rejects_fractional_credits(snapshot):
    snapshot["records"][0]["course"]["credit"] = 0.5
    with pytest.raises(ValueError, match="credits"):
        validate_snapshot(snapshot)


def run_import(tmp_path, snapshot, execute=False):
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    stdout = StringIO()
    call_command("import_sjtu_courses", path, execute=execute, stdout=stdout)
    return stdout.getvalue()


@pytest.mark.django_db
def test_preview_rolls_back_everything(tmp_path, snapshot):
    output = run_import(tmp_path, snapshot)
    assert "DRY-RUN" in output
    assert (
        Course.objects.count()
        == Review.objects.count()
        == CourseOffering.objects.count()
        == 0
    )
    assert SJTUCourseSource.objects.count() == SJTUReviewSource.objects.count() == 0
    assert not get_user_model().objects.filter(username="SJTUPlusImporter").exists()


@pytest.mark.django_db
def test_merges_by_code_but_preserves_teachers_history_and_review_identity(
    tmp_path, snapshot
):
    run_import(tmp_path, snapshot, True)
    assert Course.objects.count() == 1
    assert Course.objects.get().course_code == "PE001C11"
    assert CourseOffering.objects.count() == 4
    assert {o.section for o in CourseOffering.objects.all()} == {-10, -20}
    assert {o.term for o in CourseOffering.objects.all()} == {"24FA", "25FA"}
    assert {r.professor for r in Review.objects.all()} == {"刘畅", "蔡皿"}
    assert Review.objects.count() == 2
    assert Review.objects.first().created_at.year == 2025
    assert Vote.objects.count() == 0
    assert SJTUCourseSource.objects.count() == 2
    assert SJTUReviewSource.objects.count() == 2
    run_import(tmp_path, snapshot, True)
    assert Review.objects.count() == 2
    assert CourseOffering.objects.count() == 4
    changed = copy.deepcopy(snapshot)
    changed["records"][0]["reviews"][0]["content"] = "更新评论"
    output = run_import(tmp_path, changed, True)
    assert "'updated_reviews': 1" in output
    assert Review.objects.filter(comments="更新评论").count() == 1


@pytest.mark.django_db
def test_keeps_existing_local_metadata_and_sections(tmp_path, snapshot):
    course = Course.objects.create(
        course_code="PE001C11", course_title="本地标题", description="本地简介"
    )
    local = CourseOffering.objects.create(
        course=course, term="25FA", section=1, period="Monday"
    )
    run_import(tmp_path, snapshot, True)
    course.refresh_from_db()
    local.refresh_from_db()
    assert course.course_title == "本地标题"
    assert course.description == "本地简介"
    assert local.period == "Monday"


@pytest.mark.django_db
def test_source_code_change_aborts_entire_import(tmp_path, snapshot):
    run_import(tmp_path, snapshot, True)
    snapshot["records"][0]["course"]["code"] = "PE002C11"
    with pytest.raises(CommandError, match="changed code"):
        run_import(tmp_path, snapshot, True)
    assert not Course.objects.filter(course_code="PE002C11").exists()


def test_rejects_sports_department_without_sports_category(snapshot):
    snapshot["records"][0]["course"]["categories"] = ["研究生"]
    with pytest.raises(ValueError, match="outside export selection"):
        validate_snapshot(snapshot)


@pytest.mark.parametrize(
    "selection", [{}, {"course_ids": [0]}, {"course_ids": [1, 1]}, {"unknown": "value"}]
)
def test_requires_valid_explicit_selection(selection):
    client = SJTUClient("test-key", delay=0)
    with pytest.raises(ValueError):
        client.export(selection)


def test_exports_department_and_search_filters(monkeypatch, snapshot):
    course = snapshot["records"][0]["course"].copy()
    course.update(
        department="Mathematics",
        categories=["Science"],
        code="MATH1000J",
        name="Calculus",
    )
    selection = {"department": "Mathematics", "q": "Calculus"}
    client = SJTUClient("test-key", delay=0)

    def pages(path, **params):
        assert params == selection
        return [course]

    monkeypatch.setattr(client, "pages", pages)
    monkeypatch.setattr(client, "get", lambda path: course.copy())
    result = client.export(selection)
    assert result["records"][0]["course"]["code"] == "MATH1000J"
    assert result["selection"] == selection


def test_exports_explicit_ids_without_listing_all_courses(monkeypatch, snapshot):
    client = SJTUClient("test-key", delay=0)
    course = snapshot["records"][0]["course"].copy()
    course["same_code_courses"] = [{"categories": ["Unselected"]}]
    course["notification_level"] = 1
    calls = []

    def get(path):
        calls.append(path)
        return course.copy()

    monkeypatch.setattr(client, "get", get)
    result = client.export({"course_ids": [10]})
    assert calls == ["course/10"]
    assert "same_code_courses" not in result["records"][0]["course"]
    assert "notification_level" not in result["records"][0]["course"]


def test_rejects_non_object_snapshot():
    with pytest.raises(ValueError, match="JSON object"):
        validate_snapshot([])


def test_fetch_uses_settings_key_and_keeps_existing_output(
    tmp_path, monkeypatch, settings, snapshot
):
    settings.SJTU_PLUS = {"API_KEY": "test-key"}
    path = tmp_path / "export.json"
    seen = {}

    def export(self, selection, include_reviews=False, progress=None):
        seen.update(
            selection=selection,
            reviews=include_reviews,
            key=self.session.headers["Authorization"],
        )
        return snapshot

    monkeypatch.setattr(SJTUClient, "export", export)
    call_command(
        "fetch_sjtu_courses",
        category="体育",
        include_reviews=True,
        output=path,
        stdout=StringIO(),
    )
    assert seen == {
        "selection": {"categories": "体育"},
        "reviews": True,
        "key": "Bearer test-key",
    }
    assert "test-key" not in path.read_text()
    original = path.read_bytes()
    with pytest.raises(CommandError, match="already exists"):
        call_command("fetch_sjtu_courses", category="体育", output=path)
    assert path.read_bytes() == original


def test_course_id_and_search_intersection_uses_upstream_search(monkeypatch, snapshot):
    client = SJTUClient("test-key", delay=0)
    calls = []
    course = snapshot["records"][0]["course"].copy()

    def pages(path, **params):
        calls.append(params)
        return [course, snapshot["records"][1]["course"]]

    monkeypatch.setattr(client, "pages", pages)
    monkeypatch.setattr(client, "get", lambda path: course.copy())
    result = client.export({"course_ids": [10], "q": "Search"})
    assert calls == [{"q": "Search"}]
    assert len(result["records"]) == 1
    assert result["records"][0]["course"]["id"] == 10
