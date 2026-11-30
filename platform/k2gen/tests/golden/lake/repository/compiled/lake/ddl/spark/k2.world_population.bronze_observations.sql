SET spark.sql.ansi.enabled=true;
SET spark.sql.ansi.doubleQuotedIdentifiers=true;
CREATE TABLE "lake"."world_population"."bronze_observations" (
    "indicator_id" STRING NOT NULL,
    "economy_id" STRING NOT NULL,
    "economy_iso3" STRING,
    "economy_name" STRING NOT NULL,
    "year" INT NOT NULL,
    "value" STRING,
    "obs_status" STRING,
    "last_updated" DATE NOT NULL,
    "page" INT NOT NULL,
    "per_page" INT NOT NULL,
    "publisher_total" INT NOT NULL,
    "fetched_at" TIMESTAMP_LTZ NOT NULL,
    "source_file_sha256" STRING NOT NULL
)
USING iceberg
TBLPROPERTIES ('format-version' = '2', 'write.format.default' = 'parquet', 'write.parquet.compression-codec' = 'zstd', 'write.distribution-mode' = 'hash', 'write.delete.mode' = 'copy-on-write', 'write.update.mode' = 'copy-on-write', 'write.merge.mode' = 'copy-on-write');
