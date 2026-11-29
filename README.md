# PortVision Data Platform

[![CI - Vision & Data Quality Tests](https://github.com/Ichrak-Issaoui/portvision-data-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/Ichrak-Issaoui/portvision-data-platform/actions/workflows/ci.yml)

End-to-end shipment risk and container defect monitoring platform combining live camera capture (`CAM-*`), object storage in **MinIO**, computer vision anomaly scoring (`vision_engine`), quality-checked **ETL** into **PostgreSQL** (`fact_shipment_risk`), and an interactive **Streamlit** dashboard.

## A. System Architecture

```mermaid
flowchart LR
    A["Live Camera / Event Generator<br/>run_pipeline_loop.py --with-camera"] -->|Raw Frames| B[("MinIO Object Storage<br/>raw-shipments")]
    A -->|Ingest Metadata| C[("PostgreSQL<br/>shipment_ingest_events")]
    B --> D["Vision Defect Engine<br/>image_filters.py & defect_scorer.py"]
    D -->|Processed Frames| E[("MinIO Object Storage<br/>processed-shipments")]
    D -->|Anomaly Metrics| F[("PostgreSQL<br/>vision_analysis_results")]
    C --> G["ETL & Data Quality Pipeline"]
    F --> G
    G -->|"Risk Scoring: LOW / MEDIUM / HIGH"| H[("PostgreSQL<br/>fact_shipment_risk")]
    H --> I["Streamlit Live Dashboard<br/>dashboard/app.py"]
    E -.->|boto3 Image Preview| I
```

## B. Architecture & Data Flow

1. **Ingest & Live Camera Capture (`data_generator` / `run_pipeline_loop.py`)**
   - Ingests shipment events or captures live camera frames tagged with `CAM-` container IDs.
   - Uploads raw images to MinIO (`raw-shipments`) and inserts event metadata into `shipment_ingest_events`.
2. **Vision Defect Scoring (`vision_engine`)**
   - Applies image filtering (`image_filters.py`) and computes defect metrics such as `visual_anomaly_score` and `laplacian_variance` (`defect_scorer.py`).
   - Writes processed outputs to `processed-shipments` in MinIO and stores analysis results in `vision_analysis_results`.
3. **ETL & Risk Scoring (`etl_pipeline` / PostgreSQL)**
   - Runs data quality checks and upserts consolidated risk records (`LOW`, `MEDIUM`, `HIGH`) into `fact_shipment_risk`.
4. **Real-Time Inspection Dashboard (`dashboard/app.py`)**
   - Displays KPIs, risk tier distribution, `CAM-%` filtering, **Latest Live Camera Captures**, **Live Auto-Refresh**, and MinIO image preview via `boto3`.

## C. Project Structure

- `dashboard/app.py` — Streamlit risk monitor with MinIO image preview, live camera strip, and auto-refresh.
- `data_generator/` — Synthetic shipment generator and live camera capture (`capture_from_camera.py`).
- `vision_engine/` — Image filters (`image_filters.py`) and visual anomaly/defect scoring (`defect_scorer.py`).
- `etl_pipeline/` — Data quality validation and risk scoring ETL into PostgreSQL.
- `tests/test_vision_and_dq.py` — Unit and data-quality tests.
- `run_pipeline_loop.py` — Orchestrates ingest, vision scoring, and ETL loops (supports `--with-camera`).

## D. Setup & Running

### 1. Environment & Services
Configure `.env` with PostgreSQL and MinIO credentials/endpoints, then start infrastructure services:

```powershell
docker compose up -d
```

### 2. Run Pipeline with Live Camera

```powershell
python run_pipeline_loop.py --with-camera --camera-shots 1 --once
```

### 3. Launch Streamlit Dashboard

```powershell
streamlit run dashboard/app.py
```

### 4. Run Tests

```powershell
pytest -v
```

### Cleaning Up Camera Records
To remove a specific camera capture (for example `CAM-232618`) while preserving foreign-key integrity across tables:

```sql
BEGIN;
DELETE FROM vision_analysis_results
WHERE event_id IN (
    SELECT event_id FROM fact_shipment_risk WHERE container_id = 'CAM-232618'
);
DELETE FROM fact_shipment_risk WHERE container_id = 'CAM-232618';
DELETE FROM shipment_ingest_events WHERE container_id = 'CAM-232618';
COMMIT;
```