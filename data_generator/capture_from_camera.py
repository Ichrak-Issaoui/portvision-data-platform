import io
import os
import random
import time
import uuid
from datetime import datetime, timezone

import boto3
import cv2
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


def capture_camera_frame(camera_source: str = "0", warmup_frames: int = 5) -> bytes:
    """Captures a single frame from a USB webcam index ('0', '1', ...) or RTSP/HTTP URL."""
    source = int(camera_source) if camera_source.isdigit() else camera_source
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera source: {camera_source}")

    try:
        # Allow auto-exposure / auto-white-balance to settle
        for _ in range(max(1, warmup_frames)):
            cap.read()
            time.sleep(0.05)

        ret, frame = cap.read()
        if not ret or frame is None:
            raise RuntimeError("Failed to read frame from camera")

        # Resize to keep upload/vision fast and consistent
        frame = cv2.resize(frame, (640, 480))
        success, encoded = cv2.imencode(".png", frame)
        if not success:
            raise RuntimeError("Failed to encode camera frame to PNG")
        return encoded.tobytes()
    finally:
        cap.release()


def run_camera_ingest(num_shots: int = 3, delay_sec: float = 2.0):
    camera_source = os.getenv("CAMERA_SOURCE", "0")
    raw_bucket = os.getenv("MINIO_BUCKET_RAW", "raw-shipments")
    ports = ["SGP-PSA", "TUN-RAD", "RTM-EUR", "SHA-CHN", "DXB-UAE"]

    s3 = get_s3_client()
    conn = get_db_connection()

    inserted = 0
    with conn.cursor() as cur:
        for i in range(num_shots):
            event_id = str(uuid.uuid4())
            container_id = f"CAM-{random.randint(100000, 999999)}"
            origin, destination = random.sample(ports, 2)
            # Flag as manual/camera inspection; vision_engine will score visual anomalies
            simulated_defect = False

            weight_kg = round(random.uniform(4500.0, 28000.0), 2)
            temperature_c = round(random.uniform(18.0, 32.0), 2)
            ingested_at = datetime.now(timezone.utc)
            date_prefix = ingested_at.strftime("%Y/%m/%d")
            image_key = f"{date_prefix}/{container_id}_{event_id[:8]}.png"

            image_bytes = capture_camera_frame(camera_source=camera_source)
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
                    simulated_defect,
                    raw_bucket,
                    image_key,
                    ingested_at,
                ),
            )
            inserted += 1
            print(f"[{i+1}/{num_shots}] Captured from {camera_source} -> {image_key}")

            if i < num_shots - 1:
                time.sleep(delay_sec)

    conn.commit()
    cur.close()
    conn.close()
    print(f"Done. {inserted} live camera frames ingested into MinIO & PostgreSQL.")


if __name__ == "__main__":
    run_camera_ingest(num_shots=3, delay_sec=2.0)