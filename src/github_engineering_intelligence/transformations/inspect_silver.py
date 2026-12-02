
from pathlib import Path

from pyspark.sql import functions as F

from github_engineering_intelligence.transformations.spark_session import (
    create_spark_session,
)


SILVER_PATH = Path("data/silver/events")


def main():
    spark = create_spark_session()

    try:
        df = spark.read.parquet(str(SILVER_PATH))

        print("\nSilver schema")
        print("-------------")

        df.printSchema()

        total_count = df.count()

        print("\nDataset summary")
        print("---------------")
        print(f"Total records: {total_count}")
        print(f"Total columns: {len(df.columns)}")

        print("\nPartition distribution")
        print("----------------------")

        (
            df.groupBy("event_date")
            .count()
            .orderBy("event_date")
            .show(truncate=False)
        )

        print("\nColumn nullability profile")
        print("--------------------------")

        null_counts = df.agg(
            *[
                F.count(
                    F.when(F.col(column).isNull(), 1)
                ).alias(column)
                for column in df.columns
            ]
        ).first().asDict()

        for field in df.schema.fields:
            null_count = null_counts[field.name]

            null_percentage = (
                null_count / total_count * 100
                if total_count
                else 0
            )

            print(
                f"{field.name:<25}"
                f"{field.dataType.simpleString():<15}"
                f"nulls={null_count:>8,} "
                f"({null_percentage:>6.2f}%)"
            )

        print("\nEvent type distribution")
        print("-----------------------")

        (
            df.groupBy("event_type")
            .count()
            .orderBy(F.desc("count"))
            .show(50, truncate=False)
        )

        print("\nEvent identity verification")
        print("---------------------------")

        unique_count = (
            df.select("event_id")
            .distinct()
            .count()
        )

        print(f"Total events: {total_count}")
        print(f"Unique events: {unique_count}")
        print(
            f"Duplicate events: "
            f"{total_count - unique_count}"
        )

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
