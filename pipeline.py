"""Run all three tasks or choose one with --step."""
import argparse
import os
import sys
from datetime import date

from pyspark.sql import SparkSession

from scripts import bronze, silver, gold


def main():
    parser = argparse.ArgumentParser(description="Run one day of TowerSense")
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--rows", type=int, default=os.getenv("SESSION_COUNT", "1000000"),
                        help="Session IDs before duplicates (default: %(default)s)")
    parser.add_argument("--step", default="all", choices=["all", "bronze", "silver", "gold"])
    options = parser.parse_args()
    day = str(options.date)

    if options.step in ["all", "bronze"]:
        bronze.run(day, options.rows)
        if options.step == "bronze":
            return

    spark = start_spark()
    try:
        if options.step in ["all", "silver"]:
            silver.run(spark, day, options.rows)

        if options.step in ["all", "gold"]:
            gold.run(spark, day)
    finally:
        spark.stop()


def start_spark():
    os.environ["PYSPARK_PYTHON"] = sys.executable
    master = os.getenv("MASTER_URL", "local[2]")
    spark = (SparkSession.builder.appName("TowerSense")
             .master(master)
             .config("spark.sql.shuffle.partitions", "4")
             .config("spark.sql.session.timeZone", "UTC")
             .config("spark.sql.ansi.enabled", "false")
             .getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    return spark


if __name__ == "__main__":
    main()
