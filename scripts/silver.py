"""Clean the four bronze files and check the saved silver tables."""
import json
from pathlib import Path

from pyspark.sql import functions as F
from scripts import cloud


def run(spark, day, size):
    print("Silver - cleaning and checking", day, flush=True)
    folder = Path("data/bronze") / ("batch_id=" + day)
    clean(spark, folder, day)
    check(spark, day, size)
    cloud.publish(day, ["silver", "rejects"])


def load_csv(spark, folder, name, key):
    # Turn "Tower ID" into "tower_id" and remove extra spaces.
    file = folder / (name + ".csv")
    raw = spark.read.csv(str(file), header=True)
    table = raw
    for heading in raw.columns:
        column = heading.lower().replace(" ", "_")
        table = table.withColumnRenamed(heading, column)
        table = table.withColumn(column, F.trim(column))

    table = table.dropDuplicates([key])
    table.createOrReplaceTempView("raw")
    return raw.count()


def save_clean(table, name, day, raw_count):
    # A row with a reason goes into rejects. All other rows go into silver.
    table = table.withColumn("source_file", F.lit(name + ".csv"))
    table = table.withColumn("processed_at", F.current_timestamp())
    table = table.cache()
    good = table.filter("reason IS NULL").drop("reason")
    bad = table.filter("reason IS NOT NULL")

    good.write.mode("overwrite").parquet(f"data/silver/{name}/batch_id={day}")
    bad.write.mode("overwrite").parquet(f"data/rejects/{name}/batch_id={day}")
    good.createOrReplaceTempView(name)

    reasons = {}
    for row in bad.groupBy("reason").count().collect():
        reasons[row.reason] = row["count"]
    unique_count = table.count()
    table.unpersist()
    return (name, raw_count, unique_count, sum(reasons.values()), json.dumps(reasons))


def clean(spark, folder, day):
    quality = []

    # Towers
    count = load_csv(spark, folder, "towers", "tower_id")
    towers = spark.sql("""
        SELECT tower_id, INITCAP(site_name) AS site_name,
               REPLACE(INITCAP(province), 'Kwazulu-natal', 'KwaZulu-Natal') AS province,
               city, technology, TO_DATE(install_date) AS install_date,
               LOWER(status) AS status,
               CASE
                   WHEN tower_id IS NULL OR tower_id = '' THEN 'missing_key'
                   WHEN TO_DATE(install_date) IS NULL THEN 'invalid_date'
               END AS reason
        FROM raw
    """)
    quality.append(save_clean(towers, "towers", day, count))

    # Subscribers. Both 071... and +27 71... become +2771...
    count = load_csv(spark, folder, "subscribers", "subscriber_id")
    subscribers = spark.sql("""
        SELECT subscriber_id, INITCAP(full_name) AS full_name,
               REGEXP_REPLACE(REGEXP_REPLACE(msisdn, '[^0-9]', ''), '^(0|27)', '+27') AS msisdn,
               plan_type, REPLACE(INITCAP(province), 'Kwazulu-natal', 'KwaZulu-Natal') AS province,
               TO_DATE(activation_date) AS activation_date, LOWER(status) AS status
        FROM raw
    """)
    subscribers.createOrReplaceTempView("people")
    subscribers = spark.sql("""
        SELECT *, CASE
            WHEN subscriber_id IS NULL OR subscriber_id = '' THEN 'missing_key'
            WHEN activation_date IS NULL THEN 'invalid_date'
            WHEN msisdn IS NULL OR NOT msisdn RLIKE '^[+]27[0-9]{9}$' THEN 'invalid_phone'
        END AS reason
        FROM people
    """)
    quality.append(save_clean(subscribers, "subscribers", day, count))

    # Sessions. A left join keeps unknown IDs so we can explain each rejection.
    count = load_csv(spark, folder, "network_sessions", "session_id")
    sessions = spark.sql("""
        SELECT r.session_id, r.subscriber_id, r.tower_id,
               TO_TIMESTAMP(session_start) AS session_start,
               INT(duration_seconds) AS duration_seconds, DOUBLE(data_mb) AS data_mb,
               INT(dropped_call_flag) AS dropped_call_flag, INT(signal_dbm) AS signal_dbm,
               INT(signal_dbm) IS NULL AS missing_signal, session_type,
               CASE
                   WHEN session_id IS NULL OR session_id = '' THEN 'missing_key'
                   WHEN TO_TIMESTAMP(session_start) IS NULL THEN 'invalid_date'
                   WHEN s.subscriber_id IS NULL THEN 'unknown_subscriber'
                   WHEN t.tower_id IS NULL THEN 'unknown_tower'
                   WHEN INT(duration_seconds) IS NULL OR INT(duration_seconds) <= 0
                       THEN 'invalid_duration'
               END AS reason
        FROM raw r
        LEFT JOIN subscribers s ON r.subscriber_id = s.subscriber_id
        LEFT JOIN towers t ON r.tower_id = t.tower_id
    """)
    quality.append(save_clean(sessions, "network_sessions", day, count))

    # Complaints
    count = load_csv(spark, folder, "complaints", "complaint_id")
    complaints = spark.sql("""
        SELECT complaint_id, r.subscriber_id, TO_TIMESTAMP(created_at) AS created_at,
               channel, complaint_text,
               CASE
                   WHEN complaint_id IS NULL OR complaint_id = '' THEN 'missing_key'
                   WHEN TO_TIMESTAMP(created_at) IS NULL THEN 'invalid_date'
                   WHEN s.subscriber_id IS NULL THEN 'unknown_subscriber'
                   WHEN complaint_text IS NULL OR complaint_text = '' THEN 'empty_text'
               END AS reason
        FROM raw r
        LEFT JOIN subscribers s ON r.subscriber_id = s.subscriber_id
    """)
    quality.append(save_clean(complaints, "complaints", day, count))

    summary = spark.createDataFrame(quality, ["dataset", "raw", "unique_rows", "rejected", "reasons"])
    summary = summary.withColumn("source_file", F.lit("bronze/*.csv"))
    summary = summary.withColumn("processed_at", F.current_timestamp())
    summary.write.mode("overwrite").parquet(f"data/silver/quality/batch_id={day}")


def check(spark, day, size):
    expected = {"towers": 150, "subscribers": 5000, "network_sessions": size, "complaints": 2000}
    keys = {"towers": "tower_id", "subscribers": "subscriber_id",
            "network_sessions": "session_id", "complaints": "complaint_id"}
    summary = spark.read.parquet(f"data/silver/quality/batch_id={day}")
    summary.select("dataset", "raw", "unique_rows", "rejected", "reasons").show(truncate=False)
    if summary.select("dataset").distinct().count() != 4:
        raise ValueError("Missing quality report")

    for row in summary.collect():
        name = row.dataset
        target = expected[name]
        # The generator repeats every 100th row.
        if row.raw != target + target // 100 or row.unique_rows != target:
            raise ValueError("Unexpected input size for " + name)
        table = spark.read.parquet(f"data/silver/{name}/batch_id={day}")
        table.createOrReplaceTempView(name)
        kept = table.count()
        rejected = spark.read.parquet(f"data/rejects/{name}/batch_id={day}").count()
        if kept + rejected != target or rejected != row.rejected:
            raise ValueError("Missing rows in " + name)
        if kept == 0 or table.select(keys[name]).distinct().count() != kept:
            raise ValueError("Empty table or duplicate IDs in " + name)
        if table.filter("processed_at IS NULL OR source_file IS NULL").count():
            raise ValueError("Missing audit details in " + name)

    invalid = spark.sql("""
        SELECT session_id FROM network_sessions
        WHERE duration_seconds <= 0 OR duration_seconds IS NULL OR session_start IS NULL
           OR missing_signal != (signal_dbm IS NULL)
           OR dropped_call_flag NOT IN (0, 1) OR dropped_call_flag IS NULL
    """)
    if invalid.count() > 0:
        raise ValueError("Invalid sessions")

    # A left anti join returns only the rows without a match.
    sessions = spark.table("network_sessions")
    complaints = spark.table("complaints")
    subscribers = spark.table("subscribers")
    if sessions.join(spark.table("towers"), "tower_id", "left_anti").count():
        raise ValueError("Unknown tower")
    if sessions.join(subscribers, "subscriber_id", "left_anti").count():
        raise ValueError("Unknown subscriber in sessions")
    if complaints.join(subscribers, "subscriber_id", "left_anti").count():
        raise ValueError("Unknown subscriber in complaints")
