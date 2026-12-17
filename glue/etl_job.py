"""Glue ETL job: valida con Glue Data Quality, hace scoring con el modelo, escribe en Iceberg y deja un resumen.

Argumentos (--NOMBRE valor):
  BUCKET, DATASET, DATABASE, MODEL_PACKAGE_GROUP   fijos, los pone Terraform
  INPUT_KEY     llave del CSV en el bucket, p. ej. raw/scenarios/S4_2026-12-14.csv
  BATCH_DATE    2026-12-14
  SCENARIO      S0..S5, o BASELINE en el backfill
  MODE          backfill | scenario   (en backfill no se usa el modelo y la Lambda no genera incidente)
Salidas: results/<JOB_RUN_ID>.json siempre; tabla Iceberg si pasan las rules; quarantine/ si alguna falla.
"""
import io
import json
import sys
import tarfile
from datetime import datetime, timezone

import boto3
import joblib
import pandas as pd
from awsglue.context import GlueContext
from awsglue.dynamicframe import DynamicFrame
from awsglue.job import Job
from awsglue.transforms import SelectFromCollection
from awsglue.utils import getResolvedOptions
from awsgluedq.transforms import EvaluateDataQuality
from pyspark import SparkConf
from pyspark.context import SparkContext
from pyspark.sql import functions as Fn

import dq
import features

def job_run_id(argv):
    """--JOB_RUN_ID lo reserva Glue: no se puede pedir en getResolvedOptions, se lee de sys.argv."""
    for i, a in enumerate(argv):
        if a == "--JOB_RUN_ID" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--JOB_RUN_ID="):
            return a.split("=", 1)[1]
    raise SystemExit("Glue no pasó --JOB_RUN_ID")


ARGS = getResolvedOptions(sys.argv, ["JOB_NAME", "BUCKET", "DATASET", "DATABASE",
                                     "MODEL_PACKAGE_GROUP", "INPUT_KEY", "BATCH_DATE", "SCENARIO", "MODE"])
BUCKET, DATASET, DATABASE = ARGS["BUCKET"], ARGS["DATASET"], ARGS["DATABASE"]
RUN_ID, MODE = job_run_id(sys.argv), ARGS["MODE"]
CID = dq.correlation_id(DATASET, ARGS["BATCH_DATE"], ARGS["SCENARIO"], RUN_ID)
TABLE = f"glue_catalog.{DATABASE}.{DATASET}"


def log(msg, **fields):
    """Logs estructurados en JSON con correlation_id; van a CloudWatch (y de ahí a Elasticsearch)."""
    print(json.dumps({"msg": msg, "component": "glue-etl", "correlation_id": CID,
                      "job_run_id": RUN_ID, **fields}, default=str), flush=True)


conf = (SparkConf()
        .set("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
        .set("spark.sql.catalog.glue_catalog", "org.apache.iceberg.spark.SparkCatalog")
        .set("spark.sql.catalog.glue_catalog.warehouse", f"s3://{BUCKET}/lakehouse/")
        .set("spark.sql.catalog.glue_catalog.catalog-impl", "org.apache.iceberg.aws.glue.GlueCatalog")
        .set("spark.sql.catalog.glue_catalog.io-impl", "org.apache.iceberg.aws.s3.S3FileIO"))
sc = SparkContext.getOrCreate(conf=conf)
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(ARGS["JOB_NAME"], ARGS)
s3 = boto3.client("s3")


def read_batch():
    df = spark.read.option("header", True).csv(f"s3://{BUCKET}/{ARGS['INPUT_KEY']}")
    df = df.toDF(*[c.replace(".", "_") for c in df.columns])
    booking = Fn.col("event_type").startswith("booking.")
    has_flight = Fn.col("flight_id").isNotNull() & (Fn.trim(Fn.col("flight_id")) != "")
    # Check-in: ¿la reserva (código + vuelo) tiene un checkin.completed en el batch? Se marca en los pases.
    completed = (df.filter(Fn.col("event_type") == "checkin.completed")
                   .select("confirmation_code", "flight_id").distinct().withColumn("_done", Fn.lit(1.0)))
    df = df.join(completed, ["confirmation_code", "flight_id"], "left")
    started_at = Fn.to_timestamp("timestamp", "M/d/yyyy, h:mm:ss a")
    departs_at = Fn.to_timestamp(Fn.concat_ws(" ", "departure_date", "departure_time"), "yyyy-MM-dd HH:mm")
    hours_before = (departs_at.cast("long") - started_at.cast("long")) / 3600
    return (df.withColumn("total_price_num", Fn.col("total_price").cast("double"))
              .withColumn("booking_flight_id_complete",
                          Fn.when(booking, Fn.when(has_flight, 1.0).otherwise(0.0)))
              .withColumn("checkin_bp_has_checkin",
                          Fn.when(Fn.col("event_type") == "checkin.boarding_pass_issued",
                                  Fn.coalesce(Fn.col("_done"), Fn.lit(0.0))))
              .withColumn("checkin_in_window",
                          Fn.when(Fn.col("event_type") == "checkin.started",
                                  Fn.when(hours_before.between(1, 24), 1.0).otherwise(0.0)))
              .drop("_done")
              .withColumn("batch_date", Fn.lit(ARGS["BATCH_DATE"]))
              .withColumn("scenario", Fn.lit(ARGS["SCENARIO"]))
              .withColumn("job_run_id", Fn.lit(RUN_ID))
              .withColumn("correlation_id", Fn.lit(CID)))


def run_dq(df):
    frame = DynamicFrame.fromDF(df, glue, "batch")
    results = EvaluateDataQuality().process_rows(
        frame=frame, ruleset=dq.ruleset(),
        publishing_options={"dataQualityEvaluationContext": dq.DQ_CONTEXT,
                            "enableDataQualityCloudWatchMetrics": True,
                            "enableDataQualityResultsPublishing": True},
        additional_options=dq.DQ_OPTIONS)
    outcomes = SelectFromCollection.apply(dfc=results, key="ruleOutcomes").toDF()
    return dq.parse_outcomes([r.asDict(recursive=True) for r in outcomes.collect()])


def latest_model():
    """Última versión Approved del Model Registry: (bundle, versión) o (None, None)."""
    sm = boto3.client("sagemaker")
    pkgs = sm.list_model_packages(ModelPackageGroupName=ARGS["MODEL_PACKAGE_GROUP"],
                                  ModelApprovalStatus="Approved", SortBy="CreationTime",
                                  SortOrder="Descending", MaxResults=1)["ModelPackageSummaryList"]
    if not pkgs:
        return None, None
    pkg = sm.describe_model_package(ModelPackageName=pkgs[0]["ModelPackageArn"])
    url = pkg["InferenceSpecification"]["Containers"][0]["ModelDataUrl"]
    bucket, key = url.removeprefix("s3://").split("/", 1)
    raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        bundle = joblib.load(tar.extractfile("model.joblib"))
    return bundle, pkg["ModelPackageVersion"]


def write_lakehouse(df):
    spark.sql(f"CREATE DATABASE IF NOT EXISTS glue_catalog.{DATABASE}")
    exists = spark.sql(f"SHOW TABLES IN glue_catalog.{DATABASE}").filter(Fn.col("tableName") == DATASET).count()
    if exists:
        df.writeTo(TABLE).append()
    else:
        df.writeTo(TABLE).using("iceberg").partitionedBy(Fn.col("batch_date")).create()


def main():
    log("inicio", input_key=ARGS["INPUT_KEY"], scenario=ARGS["SCENARIO"], mode=MODE)
    df = read_batch().cache()
    row_count = df.count()

    rules = run_dq(df)
    failed = [r["rule"] for r in rules if r["outcome"] == "Failed"]
    log("data quality", row_count=row_count, failed=failed)

    finding, version = None, None
    if MODE != "backfill":
        bundle, version = latest_model()
        if bundle is None:
            log("sin modelo Approved; se omite el scoring")
        else:
            pdf = df.select(*features.COLUMNS).toPandas()
            finding = features.model_finding(features.normalize(pdf), bundle, model_version=version)
            log("scoring", model_version=version, sklearn=bundle["sklearn_version"],
                anomalous_windows=finding["anomalous_windows"] if finding else [])

    quarantined = dq.static_rule_failed(rules)
    if quarantined:
        name = ARGS["INPUT_KEY"].rsplit("/", 1)[-1]
        s3.copy_object(Bucket=BUCKET, CopySource={"Bucket": BUCKET, "Key": ARGS["INPUT_KEY"]},
                       Key=f"quarantine/{ARGS['BATCH_DATE']}/{RUN_ID}/{name}")
        log("batch en cuarentena", failed=failed)
    else:
        write_lakehouse(df)
        log("escrito en Iceberg", table=TABLE)

    summary = dq.build_summary(dataset=DATASET, batch_date=ARGS["BATCH_DATE"], scenario=ARGS["SCENARIO"],
                               mode=MODE, job_run_id=RUN_ID, input_key=ARGS["INPUT_KEY"], row_count=row_count,
                               rules=rules, model_finding=finding, model_version=version,
                               quarantined=quarantined)
    summary["finished_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    s3.put_object(Bucket=BUCKET, Key=f"results/{RUN_ID}.json", Body=json.dumps(summary, indent=2).encode(),
                  ContentType="application/json")
    log("resumen escrito", key=f"results/{RUN_ID}.json")
    job.commit()


main()
