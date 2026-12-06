"""The base event set of DPC lab 5 into the topic of the main stream run, once (O5.2).

`docker compose up` runs it (service events-feed) after `datasets`, which writes the event sets, and
`broker-init`, which creates the topic:

    EVENTS_FILE (/data/events/normal.jsonl) -> EVENTS_TOPIC (barrier-events), key garage_id, in file order

The service `stream` reads the topic from the earliest offset (run main), so the panel GET /v1/panel has the
finalized windows of the base set without a manual step, and GET /v1/panel/batch computes the same file. The
last line of the file is the service event tick, 10 minutes after the last real event: it moves the
watermark past the end of the last window, so every window of the set is finalized.

Sent once: when the topic already holds messages (a second `docker compose up`, a restart of the stand), nothing
is sent again. The order of the file is kept: the topic has one partition and the lines go to Kafka from one
task (one input file, coalesce(1)). Local mode: the job does not take the cores of the Spark cluster.

    docker compose run --rm events-feed      # again by hand: sends only into an empty topic
"""

import os

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

TOPIC = os.environ.get("EVENTS_TOPIC", "barrier-events")
EVENTS_FILE = os.environ.get("EVENTS_FILE", "/data/events/normal.jsonl")
KAFKA = {"kafka.bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092")}


def events(spark: SparkSession, path: str) -> DataFrame:
    """(key, value) of every non-empty line in file order: key = garage_id of the event, value = the line."""
    lines = spark.read.text(path).where(F.length(F.trim("value")) > 0).coalesce(1)
    return lines.select(F.get_json_object("value", "$.garage_id").alias("key"), F.trim("value").alias("value"))


def messages_in_topic(spark: SparkSession) -> int:
    return (
        spark.read.format("kafka")
        .options(**KAFKA)
        .option("subscribe", TOPIC)
        .option("startingOffsets", "earliest")
        .option("endingOffsets", "latest")
        .load()
        .count()
    )


def main() -> None:
    spark = SparkSession.builder.appName(f"feed-{TOPIC}").getOrCreate()
    try:
        present = messages_in_topic(spark)
        if present:
            print(f"feed: {TOPIC} already has {present} messages, nothing sent", flush=True)
            return
        rows = events(spark, EVENTS_FILE)
        count = rows.count()
        rows.write.format("kafka").options(**KAFKA).option("topic", TOPIC).save()
        print(f"feed: {count} events of {EVENTS_FILE} sent to {TOPIC}", flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
