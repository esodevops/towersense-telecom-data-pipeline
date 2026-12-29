"""Gold. Turn clean tables into reports."""
from importlib import import_module
import json
from pathlib import Path

from pyspark.sql import functions as F

from src import cloud

classify = import_module("ai-ml.complaints").classify
find_unusual_towers = import_module("ai-ml.towers").find_unusual_towers


def run(spark, day):
    print("Gold - building and checking reports for", day, flush=True)
    for name in ["towers", "subscribers", "network_sessions", "complaints"]:
        table = spark.read.parquet(f"data/silver/{name}/batch_id={day}")
        table.createOrReplaceTempView(name)

    build(spark, day)
    check(spark, day)
    show_results(spark, day)
    write_alerts(spark, day)


def save(table, name, day, source):
    table = table.withColumn("source_file", F.lit(source))
    table = table.withColumn("processed_at", F.current_timestamp())
    table.write.mode("overwrite").parquet(f"data/gold/{name}/batch_id={day}")


def build(spark, day):
    source = "network_sessions.csv,towers.csv"

    # One row per tower. AVG ignores missing signal readings.
    health = spark.sql("""
        SELECT tower_id, province, technology, COUNT(*) AS sessions,
               ROUND(100 * AVG(dropped_call_flag), 2) AS drop_pct,
               ROUND(AVG(signal_dbm), 1) AS avg_signal
        FROM network_sessions JOIN towers USING (tower_id)
        GROUP BY tower_id, province, technology
    """)
    save(health, "tower_health", day, source)

    usage = spark.sql("""
        SELECT province, COUNT(*) AS sessions, ROUND(SUM(data_mb), 2) AS data_mb,
               SUM(duration_seconds) AS duration_seconds
        FROM network_sessions JOIN towers USING (tower_id)
        GROUP BY province
    """)
    save(usage, "regional_usage", day, source)

    score = spark.sql("""
        SELECT DATE(session_start) AS network_date, COUNT(*) AS sessions,
               ROUND(100 * (1 - AVG(dropped_call_flag)), 2) AS score
        FROM network_sessions GROUP BY DATE(session_start)
    """)
    save(score, "daily_network_score", day, "network_sessions.csv")

    flagged = find_unusual_towers(health)
    save(flagged, "anomalies", day, source)

    # Collect only the small complaints table. Sessions stay in Spark.
    complaints = spark.table("complaints").orderBy("complaint_id").collect()
    labels = spark.createDataFrame(classify(complaints), [
        "complaint_id", "category", "sentiment", "urgency", "classifier"
    ])
    labels.createOrReplaceTempView("labels")

    # Number each customer's sessions from newest to oldest for this complaint.
    # Keep the first match, or a blank tower if there was no earlier session.
    triage = spark.sql("""
        WITH candidates AS (
            SELECT c.complaint_id, c.subscriber_id, c.created_at, s.tower_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY c.complaint_id
                       ORDER BY s.session_start DESC, s.session_id DESC
                   ) AS priority
            FROM complaints c LEFT JOIN network_sessions s
              ON c.subscriber_id = s.subscriber_id AND s.session_start <= c.created_at
        )
        SELECT complaint_id, subscriber_id, created_at, tower_id,
               category, sentiment, urgency, classifier
        FROM candidates JOIN labels USING (complaint_id)
        WHERE priority = 1
    """)
    save(triage, "triage", day, "complaints.csv,network_sessions.csv")


def show_results(spark, day):
    print("Which networks have the most dropped calls?")
    spark.sql("""
        SELECT province, technology, COUNT(*) AS sessions,
               ROUND(100 * AVG(dropped_call_flag), 2) AS dropped_call_pct,
               ROUND(AVG(signal_dbm), 1) AS avg_signal_dbm
        FROM network_sessions JOIN towers USING (tower_id)
        GROUP BY province, technology ORDER BY dropped_call_pct DESC
    """).show()

    print("Which towers have the most urgent complaints?")
    triage = spark.read.parquet(f"data/gold/triage/batch_id={day}")
    triage.createOrReplaceTempView("triage")
    spark.sql("""
        SELECT tower_id, site_name, COUNT(*) AS urgent_complaints
        FROM triage JOIN towers USING (tower_id)
        WHERE urgency = 'high'
        GROUP BY tower_id, site_name ORDER BY urgent_complaints DESC, tower_id
    """).show(10)


def check(spark, day):
    sessions = spark.table("network_sessions")
    complaints = spark.table("complaints")
    total = sessions.count()
    for name in ["tower_health", "regional_usage", "daily_network_score", "anomalies"]:
        report = spark.read.parquet(f"data/gold/{name}/batch_id={day}")
        if report.groupBy().sum("sessions").first()[0] != total:
            raise ValueError("Incorrect session total in " + name)

    labels = spark.read.parquet(f"data/gold/triage/batch_id={day}")
    if labels.count() != complaints.count() or labels.dropDuplicates(["complaint_id"]).count() != labels.count():
        raise ValueError("Expected one label per complaint")
    if labels.filter("category IS NULL OR urgency IS NULL OR sentiment IS NULL").count():
        raise ValueError("Incomplete labels")


def write_alerts(spark, day):
    towers = spark.read.parquet(f"data/gold/anomalies/batch_id={day}")
    alerts = []
    for row in towers.filter("anomaly").collect():
        alerts.append({"batch_id": day, "tower_id": row.tower_id, "drop_pct": row.drop_pct})

    folder = Path("data/alerts") / ("batch_id=" + day)
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "alerts.json"
    file.write_text(json.dumps(alerts, indent=2))
    print(len(alerts), "alerts saved in", file)
    cloud.publish(day, ["gold", "alerts"])
    cloud.send_alerts(alerts)


