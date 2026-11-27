# PortVision Data Platform

An end-to-end **Smart Port Logistics & Computer Vision Data Platform** built with **Docker Compose**, **PostgreSQL**, **S3-compatible Object Storage (RustFS)**, **OpenCV / NumPy**, **FastAPI**, **Streamlit**, and **Pytest**.

## Architecture

- **Ingestion (`data_generator/`)**: Generates shipment metadata and container inspection images, uploads raw images to object storage, and records events in `shipment_ingest_events`.
- **Vision Engine (`vision_engine/`)**: Applies `Bilateral Filter` and `CLAHE`, computes `Laplacian Variance` and anomaly metrics, saves processed images, and writes to `vision_analysis_results`.
- **ETL & Data Quality (`etl_pipeline/`)**: Runs automated data quality checks, computes composite risk scores and tiers (`LOW`, `MEDIUM`, `HIGH`), and upserts into `fact_shipment_risk`.
- **Serving & UI (`api/`, `dashboard/`)**: FastAPI endpoints (`/health`, `/shipments/summary`, `/shipments`) and a Streamlit dashboard.

## Quick Start

```powershell
docker compose up -d
python -m pip install -r requirements.txt
python data_generator/generate_and_upload.py
python -m vision_engine.defect_scorer
python -m etl_pipeline.transform_and_load
python -m pytest -v
python -m uvicorn api.main:app --reload --port 8000
python -m streamlit run dashboard/app.py