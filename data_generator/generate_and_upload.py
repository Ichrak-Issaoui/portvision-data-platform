import io
import os
import random
import uuid
from datetime import datetime, timezone

import boto3
import cv2
import numpy as np
import psycopg2
from botocore.client import Config
from dotenv import load_dotenv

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


def ensure_table_exists(conn):
    create_sql = """
    CREATE TABLE IF NOT EXISTS shipment_ingest_events (
        event_id UUID PRIMARY KEY,
        container_id VARCHAR(32) NOT NULL,
        origin_port VARCHAR(32) NOT NULL,
        destination_port VARCHAR(32) NOT NULL,
        weight_kg NUMERIC(10, 2) NOT NULL,
        temperature_c NUMERIC(5, 2) NOT NULL,
        simulated_defect BOOLEAN NOT NULL,
        image_bucket VARCHAR(128) NOT NULL,
        image_key VARCHAR(256) NOT NULL,
        ingested_at TIMESTAMPTZ NOT NULL
    );
    """
    with conn.cursor() as cur:
        cur.execute(create_sql)
    conn.commit()


def generate_container_image(has_defect: bool) -> bytes:
    """Generates a synthetic container surface image (clean or with noise/scratch/anomaly)."""
    height, width = 256, 256
    # Base metallic/container tone with subtle gradient
    base = np.zeros((height, width, 3), dtype=np.uint8)
    base[:, :, 0] = np.linspace(110, 145, width, dtype=np.uint8)
    base[:, :, 1] = np.linspace(125, 160, width, dtype=np.uint8)
    base[:, :, 2] = np.linspace(135, 170, width, dtype=np.uint8)

    # Subtle structural lines
    cv2.rectangle(base, (20, 20), (width - 20, height - 20), (90, 100, 110), 2)
    cv2.line(base, (20, height // 2), (width - 20, height // 2), (100, 110, 120), 1)

    if has_defect:
        # Add Gaussian noise + a dark scratch/dent region to simulate surface anomaly
        noise = np.random.normal(0, 22, base.shape).astype(np.int16)
        base = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        pt1 = (random.randint(50, 130), random.randint(50, 130))
        pt2 = (pt1[0] + random.randint(35, 70), pt1[1] + random.randint(25, 65))
        cv2.rectangle(base, pt1, pt2, (25, 25, 180), 3)
        cv2.line(base, pt1, pt2, (15, 15, 15), 2)
    else:
        # Light natural sensor noise
        noise = np.random.normal(0, 5, base.shape).astype(np.int16)
        base = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    success, encoded = cv2.imencode(".png", base)
    if not success:
        raise RuntimeError("Failed to encode generated image to PNG")
    return encoded.tobytes()


def run_generator(num_records: int = 10):
    raw_bucket = os.getenv("MINIO_BUCKET_RAW", "raw-shipments")
    ports = ["SGP-PSA", "TUN-RAD", "RTM-EUR", "SHA-CHN", "DXB-UAE"]

    s3 = get_s3_client()
    conn = get_db_connection()
    ensure_table_exists(conn)

    inserted = 0
    with conn.cursor() as cur:
        for i in range(num_records):
            event_id = str(uuid.uuid4())
            container_id = f"CNT-{random.randint(100000, 999999)}"
            origin, destination = random.sample(ports, 2)
            has_defect = random.random() < 0.35

            weight_kg = round(random.uniform(4500.0, 28000.0), 2)
            temperature_c = round(
                random.uniform(28.0, 42.0) if has_defect else random.uniform(12.0, 26.0),
                2,
            )
            ingested_at = datetime.now(timezone.utc)
            date_prefix = ingested_at.strftime("%Y/%m/%d")
            image_key = f"{date_prefix}/{container_id}_{event_id[:8]}.png"

            image_bytes = generate_container_image(has_defect=has_defect)
            s3.put_object(
                Bucket=raw_bucket,
                Key=image_key,
                Body=io.BytesIO(image_bytes),
                ContentType="image/png",
            )

            cur.execute(
                """
                INSERT INTO shipment_ingest_events (
                    event_id, container_id, origin_port, destination_port,
                    weight_kg, temperature_c, simulated_defect,
                    image_bucket, image_key, ingested_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (event_id) DO NOTHING;
                """,
                (
                    event_id,
                    container_id,
                    origin,
                    destination,
                    weight_kg,
                    temperature_c,
                    has_defect,
                    raw_bucket,
                    image_key,
                    ingested_at,
                ),
            )
            inserted += 1
            print(f"[{i+1}/{num_records}] Uploaded {image_key} | defect={has_defect} | temp={temperature_c}°C")

    conn.commit()
    cur.close()
    conn.close()
    print(f"Done. {inserted} shipment records and images ingested into MinIO & PostgreSQL.")


if __name__ == "__main__":
    run_generator(num_records=10)