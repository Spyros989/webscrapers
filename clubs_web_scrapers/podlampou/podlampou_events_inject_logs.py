
import time
import traceback
import os

import pandas as pd

from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL


# =========================================================
# ENVIRONMENT
# =========================================================

env_path = Path(
    "/home/deploy/webscrapers/bands_fb_scrapers/"
    "ma_bands_fb_scrapers/.env"
)

load_dotenv()
load_dotenv(dotenv_path=env_path)


# =========================================================
# PIPELINE CONFIG
# =========================================================

PIPELINE_NAME = "PodLampou"

csv_path = (
    "/home/deploy/data/scrapers/cz_clubs_web_events/"
    "podlampou/podlampou_events.csv"
)


# =========================================================
# POSTGRES CONFIG
# =========================================================

DB_USER = os.getenv("DB_USER")
DB_PASS = os.getenv("DB_PASS")
DB_HOST = os.getenv("DB_HOST")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME")

required_vars = {
    "DB_USER": DB_USER,
    "DB_PASS": DB_PASS,
    "DB_HOST": DB_HOST,
    "DB_NAME": DB_NAME
}

missing_vars = [k for k, v in required_vars.items() if not v]

if missing_vars:
    raise ValueError(f"Missing database environment variables: {missing_vars}")


# URL.create safely handles special characters in passwords
db_url = URL.create(
    "postgresql+psycopg2",
    username=DB_USER,
    password=DB_PASS,
    host=DB_HOST,
    port=int(DB_PORT),
    database=DB_NAME
)

engine = create_engine(db_url)


# =========================================================
# LOGGING FUNCTIONS
# =========================================================

def start_pipeline_log():
    with engine.begin() as conn:
        result = conn.execute(text("""
            INSERT INTO scraping_pipeline_logs (
                pipeline_name,
                status,
                started_at
            )
            VALUES (
                :pipeline_name,
                'RUNNING',
                NOW()
            )
            RETURNING id;
        """), {
            "pipeline_name": PIPELINE_NAME
        })

        return result.scalar_one()


def finish_pipeline_log(
    log_id,
    status,
    duration,
    events_inserted=0,
    contents_inserted=0,
    error_message=None
):
    total_inserted = events_inserted + contents_inserted

    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE scraping_pipeline_logs
            SET
                status = :status,
                completed_at = NOW(),
                duration_seconds = :duration,
                records_inserted = :total_inserted,
                records_events_inserted = :events_inserted,
                records_contents_inserted = :contents_inserted,
                error_message = :error_message
            WHERE id = :log_id;
        """), {
            "status": status,
            "duration": duration,
            "total_inserted": total_inserted,
            "events_inserted": events_inserted,
            "contents_inserted": contents_inserted,
            "error_message": error_message,
            "log_id": log_id
        })


# =========================================================
# MAIN PIPELINE
# =========================================================

def main():

    start_time = time.perf_counter()

    log_id = start_pipeline_log()

    events_inserted = 0
    contents_inserted = 0

    try:

        # -------------------------------------------------
        # READ CSV
        # -------------------------------------------------

        timestamp = pd.Timestamp.now(tz="UTC")

        df_events = pd.read_csv(
            csv_path,
            encoding="utf-8-sig"
        )

        df_contents = df_events.copy()

        df_events["insert_date"] = timestamp
        df_contents["insert_date"] = timestamp


        # -------------------------------------------------
        # DATABASE TRANSACTION
        # -------------------------------------------------

        with engine.begin() as conn:

            # Get existing URLs
            query = text("""
                SELECT event_url
                FROM dim_venues_fb_events_contents
                WHERE venue_id = 65;
            """)

            df_urls = pd.read_sql(query, conn)

            db_urls = set(
                df_urls["event_url"]
                .dropna()
                .astype(str)
                .str.strip()
            )

            # Normalize URLs
            event_urls = (
                df_events["event_url"]
                .astype("string")
                .str.strip()
            )

            contents_urls = (
                df_contents["event_url"]
                .astype("string")
                .str.strip()
            )

            # Keep only new events
            events_mask = ~event_urls.isin(db_urls)
            contents_mask = ~contents_urls.isin(db_urls)


            # -------------------------------------------------
            # FILTER EVENTS
            # -------------------------------------------------

            events_column_order = [
                "venue_id",
                "event_name",
                "event_url",
                "snapshot_date",
                "insert_date"
            ]

            df_events_filtered = (
                df_events.loc[events_mask, events_column_order]
                .drop_duplicates()
                .copy()
            )


            # -------------------------------------------------
            # FILTER CONTENTS
            # -------------------------------------------------

            contents_column_order = [
                "venue_id",
                "event_url",
                "date",
                "title",
                "location",
                "status",
                "event_date",
                "event_time",
                "insert_date",
                "entrance_fee",
                "web_link",
                "duration"
            ]

            df_contents_filtered = (
                df_contents.loc[contents_mask, contents_column_order]
                .drop_duplicates()
                .copy()
            )


            # -------------------------------------------------
            # INSERT EVENTS
            # -------------------------------------------------

            contents_inserted = len(df_contents_filtered)
            events_inserted = len(df_events_filtered)

            if not df_contents_filtered.empty:
                df_contents_filtered.to_sql(
                    "dim_venues_fb_events_contents",
                    conn,
                    if_exists="append",
                    index=False
                )

            if not df_events_filtered.empty:

                df_events_filtered.to_sql(
                    "dim_venues_fb_events",
                    conn,
                    if_exists="append",
                    index=False
                )

                df_events_filtered.to_sql(
                    "venues_fb_events_raw",
                    conn,
                    if_exists="append",
                    index=False
                )


            # -------------------------------------------------
            # REFRESH
            # -------------------------------------------------

            conn.execute(text("""
                CALL refresh_dim_venues_fb_events();
            """))


        # -------------------------------------------------
        # SUCCESS LOG
        # -------------------------------------------------

        duration = round(
            time.perf_counter() - start_time,
            2
        )

        finish_pipeline_log(
            log_id=log_id,
            status="SUCCESS",
            duration=duration,
            events_inserted=events_inserted,
            contents_inserted=contents_inserted
        )

        print(f"Inserted {events_inserted} rows in dim_venues_fb_events")
        print(f"Inserted {contents_inserted} rows in dim_venues_fb_events_contents")
        print(f"Pipeline completed successfully in {duration} seconds")
        print("Import and refresh complete")


    except Exception:

        error_message = traceback.format_exc()

        duration = round(
            time.perf_counter() - start_time,
            2
        )

        try:
            finish_pipeline_log(
                log_id=log_id,
                status="FAILED",
                duration=duration,
                events_inserted=0,
                contents_inserted=0,
                error_message=error_message
            )

        except Exception:
            print("WARNING: Could not update pipeline failure log:")
            traceback.print_exc()

        print("POD LAMPOU PIPELINE FAILED")
        print(error_message)

        # Important: propagate the failure to run_pipeline.py
        raise


    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
