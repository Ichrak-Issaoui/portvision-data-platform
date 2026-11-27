import os
import psycopg2
from dotenv import load_dotenv

from etl_pipeline.quality_checks import run_data_quality_checks

load_dotenv()


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "portvision_db"),
        user=os.getenv("POSTGRES_USER", "portvision_user"),
        password=os.getenv("POSTGRES_PASSWORD", "portvision_pass"),
    )


def ensure_fact_table(conn):
    sql = """
    CREATE TABLE IF NOT EXISTS fact_shipment_risk (
        event_id UUID PRIMARY KEY,
        container_id VARCHAR(32) NOT NULL,
        origin_port VARCHAR(32) NOT NULL,
        destination_port VARCHAR(32) NOT NULL,
        weight_kg NUMERIC(10, 2) NOT NULL,
        temperature_c NUMERIC(5, 2) NOT NULL,
        simulated_defect BOOLEAN NOT NULL,
        visual_anomaly_score NUMERIC(6, 4) NOT NULL,
        laplacian_variance NUMERIC(12, 4) NOT NULL,
        is_visual_anomaly BOOLEAN NOT NULL,
        combined_risk_score NUMERIC(6, 4) NOT NULL,
        risk_tier VARCHAR(16) NOT NULL,
        raw_image_uri TEXT NOT NULL,
        processed_image_uri TEXT NOT NULL,
        ingested_at TIMESTAMPTZ NOT NULL,
        processed_at TIMESTAMPTZ NOT NULL,
        loaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def run_etl():
    conn = get_db_connection()
    ensure_fact_table(conn)

    # 1. Run Data Quality checks first
    dq_report = run_data_quality_checks(conn)
    print(f"Data Quality Checks Passed: {dq_report}")

    # 2. Join logistics metadata + vision metrics and compute composite risk tier
    # Components:
    # - 0.65 * visual_anomaly_score
    # - 0.20 * normalized heavy weight component above 20,000 kg
    # - 0.15 * thermal stress indicator (outside [-20C, +35C])
    transform_sql = """
    WITH risk_calc AS (
        SELECT
            s.event_id,
            s.container_id,
            s.origin_port,
            s.destination_port,
            s.weight_kg,
            s.temperature_c,
            s.simulated_defect,
            v.visual_anomaly_score,
            v.laplacian_variance,
            v.is_visual_anomaly,
            ROUND(
                LEAST(
                    1.0,
                    (0.65 * v.visual_anomaly_score) +
                    (0.20 * LEAST(GREATEST((s.weight_kg - 20000.0) / 15000.0, 0.0), 1.0)) +
                    (0.15 * CASE WHEN s.temperature_c < -20.0 OR s.temperature_c > 35.0 THEN 1.0 ELSE 0.0 END)
                )::numeric,
                4
            ) AS combined_risk_score,
            's3://' || s.image_bucket || '/' || s.image_key AS raw_image_uri,
            's3://' || v.processed_bucket || '/' || v.processed_key AS processed_image_uri,
            s.ingested_at,
            v.processed_at
        FROM shipment_ingest_events s
        INNER JOIN vision_analysis_results v ON s.event_id = v.event_id
    )
    INSERT INTO fact_shipment_risk (
        event_id, container_id, origin_port, destination_port,
        weight_kg, temperature_c, simulated_defect,
        visual_anomaly_score, laplacian_variance, is_visual_anomaly,
        combined_risk_score, risk_tier,
        raw_image_uri, processed_image_uri, ingested_at, processed_at, loaded_at
    )
    SELECT
        event_id,
        container_id,
        origin_port,
        destination_port,
        weight_kg,
        temperature_c,
        simulated_defect,
        visual_anomaly_score,
        laplacian_variance,
        is_visual_anomaly,
        combined_risk_score,
        CASE
            WHEN combined_risk_score >= 0.60 THEN 'HIGH'
            WHEN combined_risk_score >= 0.35 THEN 'MEDIUM'
            ELSE 'LOW'
        END AS risk_tier,
        raw_image_uri,
        processed_image_uri,
        ingested_at,
        processed_at,
        NOW()
    FROM risk_calc
    ON CONFLICT (event_id) DO UPDATE SET
        weight_kg = EXCLUDED.weight_kg,
        temperature_c = EXCLUDED.temperature_c,
        simulated_defect = EXCLUDED.simulated_defect,
        visual_anomaly_score = EXCLUDED.visual_anomaly_score,
        laplacian_variance = EXCLUDED.laplacian_variance,
        is_visual_anomaly = EXCLUDED.is_visual_anomaly,
        combined_risk_score = EXCLUDED.combined_risk_score,
        risk_tier = EXCLUDED.risk_tier,
        processed_image_uri = EXCLUDED.processed_image_uri,
        processed_at = EXCLUDED.processed_at,
        loaded_at = NOW();
    """

    with conn.cursor() as cur:
        cur.execute(transform_sql)
        affected = cur.rowcount
        cur.execute("""
            SELECT risk_tier, COUNT(*)
            FROM fact_shipment_risk
            GROUP BY risk_tier
            ORDER BY risk_tier;
        """)
        summary = cur.fetchall()

    conn.commit()
    conn.close()

    print(f"ETL Complete. Rows upserted into fact_shipment_risk: {affected}")
    print(f"Risk Tier Distribution: {dict(summary)}")


if __name__ == "__main__":
    run_etl()