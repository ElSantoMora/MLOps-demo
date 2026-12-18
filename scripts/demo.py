#!/usr/bin/env python3
"""Demo orchestration with boto3. Used by the .sh files in this folder; it can also be called directly.

  python scripts/demo.py upload-data        generates the CSV files if missing and uploads them to raw/
  python scripts/demo.py backfill [--local-train | --training-job NAME]
                                            14 Glue job runs (DQ history) + training + registration
  python scripts/demo.py train [--local | --job NAME]
                                            train and register only (SageMaker, local, or an existing job)
  python scripts/demo.py scenario S4 [--date 2026-12-15]
                                            runs a scenario and shows the incident
  python scripts/demo.py dq-feedback RUN_ID excludes a run from the Data Quality history
  python scripts/demo.py purge-models       deletes the model packages (before terraform destroy)

Profile: AWS_PROFILE (default "sandbox"). Resource names come from `terraform output` in infra/.
Console messages are in Spanish.
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data_generator" / "data"
METRICS = ["train_windows", "train_flag_rate", "threshold_quantile", "threshold", "checkin_threshold", "train_days"]
# SageMaker scikit-learn 1.4-2 container per region (the sandbox only allows these two).
SKLEARN_IMAGE = {
    "us-east-1": "683313688378.dkr.ecr.us-east-1.amazonaws.com/sagemaker-scikit-learn:1.4-2-cpu-py3",
    "us-west-2": "246618743249.dkr.ecr.us-west-2.amazonaws.com/sagemaker-scikit-learn:1.4-2-cpu-py3",
}


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def say(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


class Demo:
    def __init__(self):
        tf = os.environ.get("TERRAFORM") or shutil.which("terraform") or "terraform"
        raw = subprocess.run([tf, f"-chdir={ROOT / 'infra'}", "output", "-json"], check=True,
                             capture_output=True, text=True).stdout
        self.out = {k: v["value"] for k, v in json.loads(raw).items()}
        if not self.out:
            sys.exit("terraform output está vacío: corre primero scripts/deploy.sh")
        self.session = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "sandbox"),
                                     region_name=self.out["region"])
        self.s3 = self.session.client("s3")
        self.glue = self.session.client("glue")
        self.sm = self.session.client("sagemaker")
        self.bucket = self.out["bucket"]

    # ---------- data ----------
    def upload_data(self):
        if not (DATA / "baseline").exists():
            say("generando datos con data_generator/generate.py")
            subprocess.run([sys.executable, "generate.py"], cwd=DATA.parent, check=True)
        for folder in ("baseline", "scenarios"):
            for p in sorted((DATA / folder).glob("*.csv")):
                self.s3.upload_file(str(p), self.bucket, f"raw/{folder}/{p.name}")
        say(f"datos en s3://{self.bucket}/raw/")

    # ---------- Glue ----------
    def run_glue(self, key, batch_date, scenario, mode):
        job = self.out["glue_job_name"]
        args = {"--INPUT_KEY": key, "--BATCH_DATE": batch_date, "--SCENARIO": scenario, "--MODE": mode}
        for attempt in range(20):  # Glue takes a few seconds to release the previous run (max_concurrent_runs = 1)
            try:
                run_id = self.glue.start_job_run(JobName=job, Arguments=args)["JobRunId"]
                break
            except self.glue.exceptions.ConcurrentRunsExceededException:
                time.sleep(15)
        else:
            sys.exit("Glue sigue reportando otro run activo después de 5 minutos")
        t0 = time.time()
        say(f"Glue {scenario} {batch_date} ({mode}) -> {run_id}")
        while True:
            run = self.glue.get_job_run(JobName=job, RunId=run_id)["JobRun"]
            state = run["JobRunState"]
            if state in ("SUCCEEDED", "FAILED", "STOPPED", "TIMEOUT", "ERROR"):
                break
            time.sleep(15)
        say(f"  {state} en {time.time() - t0:.0f} s")
        if state != "SUCCEEDED":
            sys.exit(f"el Glue job terminó en {state}: {run.get('ErrorMessage', '')}")
        return run_id

    def succeeded_inputs(self, mode):
        """INPUT_KEY of the SUCCEEDED runs in that mode, so backfill days are not repeated."""
        done = set()
        for page in self.glue.get_paginator("get_job_runs").paginate(JobName=self.out["glue_job_name"]):
            for r in page["JobRuns"]:
                a = r.get("Arguments", {})
                if r["JobRunState"] == "SUCCEEDED" and a.get("--MODE") == mode:
                    done.add(a.get("--INPUT_KEY"))
        return done

    def summary(self, run_id):
        return json.loads(self.s3.get_object(Bucket=self.bucket, Key=f"results/{run_id}.json")["Body"].read())

    # ---------- model ----------
    def start_training(self):
        name = f"{self.out['prefix']}-train-{stamp()}"[:63]
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for f in ("train.py", "features.py"):
                tar.add(ROOT / "ml" / f, arcname=f)
        code_key = f"code/{name}/sourcedir.tar.gz"
        self.s3.put_object(Bucket=self.bucket, Key=code_key, Body=buf.getvalue())
        image = os.environ.get("SKLEARN_IMAGE") or SKLEARN_IMAGE[self.out["region"]]
        self.sm.create_training_job(
            TrainingJobName=name,
            RoleArn=self.out["sagemaker_role_arn"],
            AlgorithmSpecification={"TrainingImage": image, "TrainingInputMode": "File",
                                    "MetricDefinitions": [{"Name": m, "Regex": f"metric {m}=([-0-9.eE]+)"}
                                                          for m in METRICS]},
            HyperParameters={"sagemaker_program": json.dumps("train.py"),
                             "sagemaker_submit_directory": json.dumps(f"s3://{self.bucket}/{code_key}"),
                             "sagemaker_region": json.dumps(self.out["region"])},
            InputDataConfig=[{"ChannelName": "train", "ContentType": "text/csv", "DataSource": {
                "S3DataSource": {"S3DataType": "S3Prefix", "S3Uri": f"s3://{self.bucket}/raw/baseline/",
                                 "S3DataDistributionType": "FullyReplicated"}}}],
            OutputDataConfig={"S3OutputPath": f"s3://{self.bucket}/models/"},
            ResourceConfig={"InstanceType": "ml.m5.large", "InstanceCount": 1, "VolumeSizeInGB": 10},
            StoppingCondition={"MaxRuntimeInSeconds": 1800},
            Tags=[{"Key": "project", "Value": self.out["prefix"]}])
        say(f"training job {name} iniciado ({image.rsplit('/', 1)[-1]})")
        return name

    def finish_training(self, name):
        self.sm.get_waiter("training_job_completed_or_stopped").wait(
            TrainingJobName=name, WaiterConfig={"Delay": 30, "MaxAttempts": 60})
        job = self.sm.describe_training_job(TrainingJobName=name)
        if job["TrainingJobStatus"] != "Completed":
            sys.exit(f"training job {job['TrainingJobStatus']}: {job.get('FailureReason', '')}")
        metrics = {m["MetricName"]: m["Value"] for m in job.get("FinalMetricDataList", [])}
        say(f"training job completo: {metrics}")
        return self.register(job["ModelArtifacts"]["S3ModelArtifacts"], metrics, source=name)

    def train_local(self):
        """Plan B: trains locally with the same code and registers the artifact with the same image."""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(ROOT / "ml" / "train.py"), "--train", str(DATA / "baseline"),
                            "--model-dir", tmp], check=True)
            metrics = json.loads(Path(tmp, "metrics.json").read_text())
            key = f"models/local-{stamp()}/output/model.tar.gz"
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                tar.add(Path(tmp, "model.joblib"), arcname="model.joblib")
            self.s3.put_object(Bucket=self.bucket, Key=key, Body=buf.getvalue())
        say(f"modelo local en s3://{self.bucket}/{key} (scikit-learn {metrics.pop('sklearn_version')})")
        return self.register(f"s3://{self.bucket}/{key}", metrics, source="local")

    def register(self, model_url, metrics, source):
        group = self.out["model_package_group"]
        metrics_key = f"models/metrics/{stamp()}.json"
        self.s3.put_object(Bucket=self.bucket, Key=metrics_key, Body=json.dumps(metrics, indent=2).encode())
        image = os.environ.get("SKLEARN_IMAGE") or SKLEARN_IMAGE[self.out["region"]]
        arn = self.sm.create_model_package(
            ModelPackageGroupName=group,
            ModelPackageDescription=f"Isolation Forest, ventanas de 1 hora ({source})",
            InferenceSpecification={"Containers": [{"Image": image, "ModelDataUrl": model_url}],
                                    "SupportedContentTypes": ["text/csv"],
                                    "SupportedResponseMIMETypes": ["text/csv"]},
            ModelMetrics={"ModelQuality": {"Statistics": {
                "ContentType": "application/json", "S3Uri": f"s3://{self.bucket}/{metrics_key}"}}},
            CustomerMetadataProperties={k: str(v) for k, v in {**metrics, "source": source}.items()},
            ModelApprovalStatus="Approved")["ModelPackageArn"]
        say(f"modelo registrado y Approved: {arn}")
        return arn

    def purge_models(self):
        group = self.out["model_package_group"]
        paginator = self.sm.get_paginator("list_model_packages")
        arns = [p["ModelPackageArn"] for page in paginator.paginate(ModelPackageGroupName=group)
                for p in page["ModelPackageSummaryList"]]
        for arn in arns:
            self.sm.delete_model_package(ModelPackageName=arn)
        say(f"{len(arns)} model packages borrados de {group}")

    # ---------- flows ----------
    def backfill(self, local_train=False, training_job=None):
        self.upload_data()
        # Training runs in parallel; training_job reuses one already launched (the sandbox allows only 3).
        training = training_job or (None if local_train else self.start_training())
        days = sorted((DATA / "baseline").glob("*.csv"))
        done = self.succeeded_inputs("backfill")
        for i, p in enumerate(days, 1):
            date = re.search(r"\d{4}-\d{2}-\d{2}", p.name).group()
            if f"raw/baseline/{p.name}" in done:  # each day counts only once in the DQ history
                say(f"backfill {i}/{len(days)}: {date} ya está, se salta")
                continue
            say(f"backfill {i}/{len(days)}")
            self.run_glue(f"raw/baseline/{p.name}", date, "BASELINE", "backfill")
        self.finish_training(training) if training else self.train_local()
        say("backfill listo: historia de Data Quality y modelo Approved")

    def dq_feedback(self, run_id):
        """Excludes all of a run's measurements from the Anomaly Detection history (EXCLUDE feedback).

        Without this, an anomaly that already ran is kept as a normal value and the same scenario stops being detected.
        """
        results = self.glue.list_data_quality_results(
            Filter={"JobName": self.out["glue_job_name"], "JobRunId": run_id})["Results"]
        if not results:
            say(f"sin resultados de Data Quality para {run_id}")
            return
        for r in results:
            profile = self.glue.get_data_quality_result(ResultId=r["ResultId"])["ProfileId"]
            self.glue.put_data_quality_profile_annotation(ProfileId=profile, InclusionAnnotation="EXCLUDE")
            say(f"feedback a Data Quality: run {run_id} excluido de la historia (perfil {profile})")

    def scenario(self, sid, date="2026-12-14"):
        path = DATA / "scenarios" / f"{sid}_{date}.csv"
        if not path.exists():
            sys.exit(f"no existe {path.name}; genera los datos (generate.py) y corre upload-data")
        run_id = self.run_glue(f"raw/scenarios/{path.name}", date, sid, "scenario")
        summary = self.summary(run_id)
        if any(r["kind"] == "anomaly" and r["outcome"] == "Failed" for r in summary["rules"]):
            self.dq_feedback(run_id)  # so the scenario can be repeated in another session
        cid = summary["correlation_id"]
        say(f"correlation_id {cid}; reglas fallidas: "
            f"{[r['rule'] for r in summary['rules'] if r['outcome'] == 'Failed'] or 'ninguna'}; "
            f"modelo: {summary['model']['anomalous_windows'] if summary['model'] else 'sin hallazgo'}")
        key = f"incidents/{cid}.json"
        # The Lambda runs when it receives the EventBridge event; in S4 it took ~65 s after SUCCEEDED.
        for _ in range(36):  # up to 3 minutes
            try:
                body = self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
                say(f"incidente en s3://{self.bucket}/{key}")
                print(json.dumps(json.loads(body), indent=2, ensure_ascii=False))
                return
            except self.s3.exceptions.NoSuchKey:
                time.sleep(5)
        say("sin incidente después de 3 minutos (esperado en S0); revisa los logs de la Lambda si esperabas uno")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("upload-data")
    bf = sub.add_parser("backfill")
    bf.add_argument("--local-train", action="store_true")
    bf.add_argument("--training-job", help="reuse a training job already launched instead of creating another")
    tr = sub.add_parser("train")
    tr.add_argument("--local", action="store_true")
    tr.add_argument("--job", help="register an existing training job without launching another")
    sc = sub.add_parser("scenario")
    sc.add_argument("id", choices=[f"S{i}" for i in range(10)])
    sc.add_argument("--date", default="2026-12-14", help="scenario set (file date)")
    sub.add_parser("dq-feedback").add_argument("run_id")
    sub.add_parser("purge-models")
    a = ap.parse_args()
    d = Demo()
    if a.cmd == "upload-data":
        d.upload_data()
    elif a.cmd == "backfill":
        d.backfill(a.local_train, a.training_job)
    elif a.cmd == "train":
        if a.local:
            d.train_local()
        else:
            d.finish_training(a.job or d.start_training())
    elif a.cmd == "scenario":
        d.scenario(a.id, a.date)
    elif a.cmd == "dq-feedback":
        d.dq_feedback(a.run_id)
    elif a.cmd == "purge-models":
        d.purge_models()


if __name__ == "__main__":
    main()
