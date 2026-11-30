"""Run the ingestion, bronze or silver once on Databricks serverless, without the Databricks CLI.

    python scripts/run_job_once.py bronze -- --schema=bronze_dev --max-events=10 --dry-run=true
    python scripts/run_job_once.py silver -- --source-schema=bronze --target-schema=silver --dry-run=true
    python scripts/run_job_once.py ingest -- --org=ufc --boards --budget=10 --output-dir=... --secret-scope=mma --dry-run

Everything after `--` is passed to the job's own CLI (see `bronze/ufcal_bronze/cli.py` and
`silver/ufcal_silver/cli.py`; defaults are the full-dataset schemas `bronze` and `silver`, so ALWAYS
start with `--dry-run=true`). The script uploads the layer's code to a temporary folder in
/Workspace/Shared, submits a one-off serverless run (no persistent job is created), prints the run's
log and report, and deletes the folder again. It reads DATABRICKS_HOST and DATABRICKS_TOKEN (or a CLI
profile via DATABRICKS_CONFIG_PROFILE), never prints them, and writes no credentials anywhere.

Cost: a dry run is about 20 to 45 seconds of serverless compute; a full silver refresh about 2 minutes;
a full bronze load about 13 minutes. Do not run it while the UFCalendar backfill is running unless you
accept the shared fair-usage budget (see CLAUDE.md).
"""

from __future__ import annotations

import argparse
import datetime
import io
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REMOTE_ROOT = "/Workspace/Shared"


@dataclass(frozen=True)
class Layer:
    folder: str  # directory in the repo that is the upload root ("" for the repo root)
    entry: str  # python file, relative to the upload root
    include: tuple[str, ...] = ()  # with folder "": only these top-level directories are uploaded
    dependencies: tuple[str, ...] = ()  # pip requirements for the serverless environment


LAYERS = {
    "bronze": Layer("bronze", "run_bronze.py"),
    "silver": Layer("silver", "run_silver.py"),
    # Same entry point and dependencies as the ingest task in databricks.yml. It calls the UFCalendar API and
    # writes the manifest, so it takes the same run lock as the scheduled job.
    "ingest": Layer("", "jobs/run_ufcalendar.py", include=("jobs", "ingestion"),
                    dependencies=("requests>=2.32", "python-dotenv>=1.0")),
}


def parse_args(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    """Split our own options from the job parameters that follow `--`."""
    if "--" in argv:
        i = argv.index("--")
        own, job = argv[:i], argv[i + 1:]
    else:
        own, job = argv, []
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("layer", choices=sorted(LAYERS))
    p.add_argument("--timeout-min", type=int, default=110, help="stop the run after this many minutes")
    p.add_argument("--keep-folder", action="store_true", help="do not delete the uploaded code afterwards")
    return p.parse_args(own), job


def remote_dir(layer: str) -> str:
    return f"{REMOTE_ROOT}/mma-{layer}-oneoff"


def python_files(layer: Layer, repo: Path = REPO) -> list[tuple[str, Path]]:
    """(path relative to the layer folder, local file) for every file the job needs: code and curated data (.csv)."""
    root = repo / layer.folder
    roots = [root / d for d in layer.include] if layer.include else [root]
    return [(p.relative_to(root).as_posix(), p) for r in roots for p in sorted(r.rglob("*"))
            if p.is_file() and p.suffix in (".py", ".csv") and "__pycache__" not in p.parts]


def main(argv: list[str]) -> int:
    args, job_params = parse_args(argv)
    layer = LAYERS[args.layer]
    folder = remote_dir(args.layer)

    from databricks.sdk import WorkspaceClient
    from databricks.sdk.errors.sdk import OperationFailed
    from databricks.sdk.service import compute, jobs
    from databricks.sdk.service.workspace import ImportFormat

    w = WorkspaceClient()
    files = python_files(layer)
    for rel, local in files:
        w.workspace.mkdirs(str(Path(folder, rel).parent))
        w.workspace.upload(f"{folder}/{rel}", io.BytesIO(local.read_bytes()), format=ImportFormat.RAW, overwrite=True)
    print(f"uploaded {len(files)} files to {folder}")

    try:
        waiter = w.jobs.submit(
            run_name=f"mma-{args.layer}-oneoff",
            tasks=[jobs.SubmitTask(
                task_key="run", environment_key="env",
                spark_python_task=jobs.SparkPythonTask(python_file=f"{folder}/{layer.entry}", parameters=job_params))],
            environments=[jobs.JobEnvironment(environment_key="env", spec=compute.Environment(
                environment_version="4", dependencies=list(layer.dependencies) or None))],
            timeout_seconds=args.timeout_min * 60,
        )
        try:
            run = waiter.result(timeout=datetime.timedelta(minutes=args.timeout_min + 5))
        except OperationFailed:
            run = w.jobs.get_run(waiter.run_id)
        out = w.jobs.get_run_output(run.tasks[0].run_id)
        seconds = ((run.end_time or 0) - run.start_time) / 1000
        print(f"state: {run.state.result_state} | seconds: {seconds:.0f}")
        if out.error:
            print("error:", out.error[:1500])
        print((out.logs or "")[-8000:])
        return 0 if run.state.result_state and run.state.result_state.value == "SUCCESS" else 1
    finally:
        if not args.keep_folder:
            w.workspace.delete(folder, recursive=True)
            print(f"deleted {folder}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
