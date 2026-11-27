import os
from typing import Optional

import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query

load_dotenv()

app = FastAPI(
    title="PortVision Data Platform API",
    description="REST API for smart port shipment risk scores, vision metrics, and ETL health.",
    version="1.0.0",
)


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "portvision_db"),
        user=os.getenv("POSTGRES_USER", "portvision_user"),
        password=os.getenv("POSTGRES_PASSWORD", "portvision_pass"),
    )

from fastapi.responses import RedirectResponse

@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")

@app.get("/health")
def health_check():
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
        conn.close()
        return {"status": "ok", "database": "reachable"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}")


@app.get("/shipments/summary")
def get_shipments_summary():
    conn = get_db_connection()
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT
                COUNT(*) AS total_shipments,
                COALESCE(AVG(combined_risk_score), 0)::numeric(6,4) AS avg_risk_score,
                COUNT(*) FILTER (WHERE is_visual_anomaly) AS visual_anomalies_count,
                COUNT(*) FILTER (WHERE risk_tier = 'HIGH') AS high_risk_count,
                COUNT(*) FILTER (WHERE risk_tier = 'MEDIUM') AS medium_risk_count,
                COUNT(*) FILTER (WHERE risk_tier = 'LOW') AS low_risk_count
            FROM fact_shipment_risk;
        """)
        summary = cur.fetchone()
    conn.close()
    return dict(summary)


@app.get("/shipments")
def list_shipments(
    risk_tier: Optional[str] = Query(default=None, pattern="^(LOW|MEDIUM|HIGH)$"),
    limit: int = Query(default=20, ge=1, le=200),
):
    conn = get_db_connection()
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        if risk_tier:
            cur.execute(
                """
                SELECT *
                FROM fact_shipment_risk
                WHERE risk_tier = %s
                ORDER BY combined_risk_score DESC, ingested_at DESC
                LIMIT %s;
                """,
                (risk_tier, limit),
            )
        else:
            cur.execute(
                """
                SELECT *
                FROM fact_shipment_risk
                ORDER BY combined_risk_score DESC, ingested_at DESC
                LIMIT %s;
                """,
                (limit,),
            )
        rows = cur.fetchall()
    conn.close()
    return {"count": len(rows), "items": [dict(r) for r in rows]}