from pathlib import Path

import pytest

from scripts import run_job_once, run_sql


def test_job_args_after_double_dash_are_passed_through():
    args, job = run_job_once.parse_args(["silver", "--timeout-min", "5", "--", "--dry-run=true", "--target-schema=silver"])
    assert (args.layer, args.timeout_min, args.keep_folder) == ("silver", 5, False)
    assert job == ["--dry-run=true", "--target-schema=silver"]


def test_no_double_dash_means_no_job_args():
    _, job = run_job_once.parse_args(["bronze"])
    assert job == []


def test_unknown_layer_is_rejected():
    with pytest.raises(SystemExit):
        run_job_once.parse_args(["gold"])


@pytest.mark.parametrize("layer,entry", [("bronze", "run_bronze.py"), ("silver", "run_silver.py"),
                                         ("ingest", "jobs/run_ufcalendar.py")])
def test_layer_entry_points_exist_in_the_upload(layer, entry):
    names = [rel for rel, _ in run_job_once.python_files(run_job_once.LAYERS[layer])]
    assert entry in names
    assert not any("__pycache__" in n for n in names)
    assert all(isinstance(p, Path) and p.exists() for _, p in run_job_once.python_files(run_job_once.LAYERS[layer]))


def test_remote_folder_is_per_layer_and_temporary():
    assert run_job_once.remote_dir("silver") == "/Workspace/Shared/mma-silver-oneoff"


def test_ddl_results_without_rows_do_not_crash():
    class Result:
        data_array = None

    assert run_sql.rows_of(None) == []
    assert run_sql.rows_of(Result()) == []
    Result.data_array = [["a", "1"]]
    assert run_sql.rows_of(Result()) == [["a", "1"]]


def test_silver_upload_includes_the_curated_title_data():
    names = [rel for rel, _ in run_job_once.python_files(run_job_once.LAYERS["silver"])]
    assert "ufcal_silver/data/ufc_title_events.csv" in names and "ufcal_silver/data/ufc_title_bout_overrides.csv" in names


def test_ingest_upload_keeps_the_repo_layout_the_entry_point_expects():
    names = [rel for rel, _ in run_job_once.python_files(run_job_once.LAYERS["ingest"])]
    assert "ingestion/ufcalendar/runner.py" in names and "jobs/run_ufcalendar.py" in names
    assert not any(n.startswith(("app/", "tests/", "bronze/")) for n in names)
