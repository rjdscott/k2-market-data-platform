SET spark.sql.ansi.enabled=true;
SET spark.sql.ansi.doubleQuotedIdentifiers=true;
CREATE TABLE "lake"."lineage_events"."bronze_run_event" (
    "kafka_partition" INT NOT NULL,
    "kafka_offset" BIGINT NOT NULL,
    "kafka_timestamp" TIMESTAMP_LTZ NOT NULL,
    "payload" STRING,
    "batch_id" STRING NOT NULL,
    "landed_at" TIMESTAMP_LTZ NOT NULL,
    "run_id" STRING NOT NULL,
    "release_id" STRING NOT NULL
)
USING iceberg
TBLPROPERTIES ('format-version' = '2', 'write.format.default' = 'parquet', 'write.parquet.compression-codec' = 'zstd', 'write.distribution-mode' = 'hash', 'write.delete.mode' = 'copy-on-write', 'write.update.mode' = 'copy-on-write', 'write.merge.mode' = 'copy-on-write');
