import io
import os
from datetime import datetime, timezone

import boto3
import numpy as np
import cv2
import psycopg2
from botocore.client import Config
from dotenv import load_dotenv

from vision_engine.image_filters import (
    decode_image_bytes,
    encode_image_png,
    preprocess_container_image,
)

load_dotenv()


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "portvision_db"),
        user=os.getenv("POSTGRES_USER", "portvision_user"),
        password=os.getenv("POSTGRES_PASSWORD", "portvision_pass"),
    )


def get_s3_client():
    endpoint = os.getenv("MINIO_ENDPOINT", "localhost:9000")
    if not endpoint.startswith("http"):
        endpoint = f"http://{endpoint}"

    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=os.getenv("MINIO_ROOT_USER", "minio_admin"),
        aws_secret_access_key=os.getenv("MINIO_ROOT_PASSWORD", "minio_secret_password"),
        config=Config(signature_version="s3v4"),
        region_name="us-east-1",
    )


def ensure_vision_table(conn):
    sql = """
    CREATE TABLE IF NOT EXISTS vision_analysis_results (
        event_id UUID PRIMARY KEY REFERENCES shipment_ingest_events(event_id),
        processed_bucket VARCHAR(128) NOT NULL,
        processed_key VARCHAR(256) NOT NULL,
        intensity_mean NUMERIC(8, 4) NOT NULL,
        intensity_std NUMERIC(8, 4) NOT NULL,
        laplacian_variance NUMERIC(12, 4) NOT NULL,
        visual_anomaly_score NUMERIC(6, 4) NOT NULL,
        is_visual_anomaly BOOLEAN NOT NULL,
        processed_at TIMESTAMPTZ NOT NULL
    );
    """
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def compute_image_metrics(enhanced_gray: np.ndarray) -> dict:
    """
    Computes statistical & differential operators on grayscale intensity matrix I(x, y):
    - Mean intensity: first-order moment
    - Standard deviation: global contrast / spread
    - Laplacian variance: second-order spatial derivative energy (captures sharp defects/edges)
    """
    gray_float = enhanced_gray.astype(np.float64)
    mean_val = float(np.mean(gray_float))
    std_val = float(np.std(gray_float))

    laplacian = cv2.Laplacian(enhanced_gray, cv2.CV_64F)
    lap_var = float(np.var(laplacian))

    # Normalized heuristic anomaly score in [0.0, 1.0]
    # Higher edge energy (lap_var) + high intensity spread (std_val) indicates surface defects/noise
    edge_component = min(lap_var / 1500.0, 1.0)
    spread_component = min(max((std_val - 15.0) / 35.0, 0.0), 1.0)
    anomaly_score = round(0.65 * edge_component + 0.35 * spread_component, 4)
    is_anomaly = bool(anomaly_score >= 0.45)

    return {
        "intensity_mean": round(mean_val, 4),
        "intensity_std": round(std_val, 4),
        "laplacian_variance": round(lap_var, 4),
        "visual_anomaly_score": anomaly_score,
        "is_visual_anomaly": is_anomaly,
    }


def run_vision_engine(limit: int = 50):
    raw_bucket = os.getenv("MINIO_BUCKET_RAW", "raw-shipments")
    processed_bucket = os.getenv("MINIO_BUCKET_PROCESSED", "processed-shipments")

    s3 = get_s3_client()
    conn = get_db_connection()
    ensure_vision_table(conn)

    # Fetch unprocessed events from shipment_ingest_events
    select_sql = """
    SELECT s.event_id, s.image_bucket, s.image_key
    FROM shipment_ingest_events s
    LEFT JOIN vision_analysis_results v ON s.event_id = v.event_id
    WHERE v.event_id IS NULL
    ORDER BY s.ingested_at ASC
    LIMIT %s;
    """

    with conn.cursor() as cur:
        cur.execute(select_sql, (limit,))
        rows = cur.fetchall()

    if not rows:
        print("No new shipment images to process.")
        conn.close()
        return

    processed_count = 0
    with conn.cursor() as cur:
        for event_id, bucket, key in rows:
            obj = s3.get_object(Bucket=bucket or raw_bucket, Key=key)
            raw_bytes = obj["Body"].read()

            raw_img = decode_image_bytes(raw_bytes)
            enhanced_bgr, enhanced_gray = preprocess_container_image(raw_img)
            metrics = compute_image_metrics(enhanced_gray)

            processed_key = f"processed/{key}"
            processed_bytes = encode_image_png(enhanced_bgr)

            s3.put_object(
                Bucket=processed_bucket,
                Key=processed_key,
                Body=io.BytesIO(processed_bytes),
                ContentType="image/png",
            )

            now_utc = datetime.now(timezone.utc)
            cur.execute(
                """
                INSERT INTO vision_analysis_results (
                    event_id, processed_bucket, processed_key,
                    intensity_mean, intensity_std, laplacian_variance,
                    visual_anomaly_score, is_visual_anomaly, processed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (event_id) DO NOTHING;
                """,
                (
                    str(event_id),
                    processed_bucket,
                    processed_key,
                    metrics["intensity_mean"],
                    metrics["intensity_std"],
                    metrics["laplacian_variance"],
                    metrics["visual_anomaly_score"],
                    metrics["is_visual_anomaly"],
                    now_utc,
                ),
            )
            processed_count += 1
            print(
                f"[{processed_count}/{len(rows)}] event={str(event_id)[:8]} "
                f"| score={metrics['visual_anomaly_score']} "
                f"| anomaly={metrics['is_visual_anomaly']}"
            )

    conn.commit()
    cur.close()
    conn.close()
    print(f"Vision processing complete. {processed_count} images processed.")


if __name__ == "__main__":
    run_vision_engine(limit=50)