import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("spider", "0002_alter_crawleddata_current_data_and_more"),
        ("web", "0015_syllabus_status_rejected"),
    ]

    operations = [
        migrations.CreateModel(
            name="SJTUCourseSource",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("external_id", models.PositiveIntegerField(unique=True)),
                ("data", models.JSONField()),
                (
                    "course",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, to="web.course"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SJTUReviewSource",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("external_id", models.PositiveIntegerField(unique=True)),
                ("data", models.JSONField()),
                (
                    "review",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE, to="web.review"
                    ),
                ),
            ],
        ),
    ]
