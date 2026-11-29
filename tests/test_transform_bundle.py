"""Static checks on the scheduled bronze -> silver job and its hook in the root bundle (no Databricks)."""

from fnmatch import fnmatch
from pathlib import Path

import pytest

from transform import check_silver

yaml = pytest.importorskip("yaml")

REPO = Path(__file__).resolve().parent.parent
BUNDLE = REPO / "transform"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


@pytest.fixture(scope="module")
def job() -> dict:
    return _load(BUNDLE / "databricks.yml")["resources"]["jobs"]["bronze_silver"]


def test_tasks_run_in_order_bronze_silver_check(job):
    tasks = {t["task_key"]: t for t in job["tasks"]}
    assert list(tasks) == ["bronze", "silver", "check"]
    assert tasks["silver"]["depends_on"] == [{"task_key": "bronze"}]
    assert tasks["check"]["depends_on"] == [{"task_key": "silver"}]
    assert "max_retries" not in tasks["silver"]


def test_task_files_exist(job):
    for t in job["tasks"]:
        assert (BUNDLE / t["spark_python_task"]["python_file"]).resolve().is_file()


def test_defaults_point_at_the_real_schemas_and_full_dataset(job):
    params = {p["name"]: p["default"] for p in job["parameters"]}
    assert params["bronze_schema"] == "bronze" and params["silver_schema"] == "silver"
    assert params["max_events"] == "0" and params["dry_run"] == "false" and params["full_refresh"] == "false"
    assert "_dev" not in (BUNDLE / "databricks.yml").read_text().split("resources:")[1]


def test_every_task_parameter_is_defined(job):
    names = {p["name"] for p in job["parameters"]}
    for t in job["tasks"]:
        for arg in t["spark_python_task"]["parameters"]:
            if "{{job.parameters." in arg:
                assert arg.split("{{job.parameters.")[1].split("}}")[0] in names


def test_failure_is_emailed_and_no_own_schedule(job):
    assert job["email_notifications"]["on_failure"]
    assert "schedule" not in job and "trigger" not in job


def test_curated_title_files_are_synced():
    sync = _load(BUNDLE / "databricks.yml")["sync"]
    assert {"../bronze", "../silver"} <= set(sync["paths"])
    for f in ("ufc_title_events.csv", "ufc_title_bout_overrides.csv"):
        path = f"../silver/ufcal_silver/data/{f}"
        assert (BUNDLE / path).is_file()
        assert any(fnmatch(path, pattern) for pattern in sync["include"])


def test_incremental_job_starts_the_transform_job_after_ingest():
    root = _load(REPO / "databricks.yml")
    tasks = {t["task_key"]: t for t in root["resources"]["jobs"]["ufcalendar_incremental"]["tasks"]}
    assert tasks["refresh"]["depends_on"] == [{"task_key": "ingest"}]
    assert tasks["refresh"]["run_job_task"]["job_id"] == "${var.bronze_silver_job_id}"
    lookup = root["variables"]["bronze_silver_job_id"]["lookup"]["job"]
    assert lookup == _load(BUNDLE / "databricks.yml")["resources"]["jobs"]["bronze_silver"]["name"]
    for other in ("ufcalendar_backfill", "landing_snapshot"):
        assert all("run_job_task" not in t for t in root["resources"]["jobs"][other]["tasks"])


def test_check_passes_at_or_below_the_limit():
    ok, msg = check_silver.evaluate([], 0)
    assert ok and "0 unrecorded" in msg
    assert check_silver.evaluate([{"division_slug": "lightweight"}], 1)[0]


def test_check_fails_and_lists_the_reigns_above_the_limit():
    ok, msg = check_silver.evaluate([{"division_slug": "lightweight", "end_reason": "unrecorded"}], 0)
    assert not ok and "FAIL" in msg and "lightweight" in msg and "ufc_title_events.csv" in msg


def test_check_args_default_to_silver_and_zero():
    a = check_silver.parse_args([])
    assert (a.catalog, a.schema, a.max_unrecorded) == ("mma", "silver", 0)
