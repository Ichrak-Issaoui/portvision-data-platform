import io
import os
from urllib.parse import urlparse

import boto3
import pandas as pd
import psycopg2
import streamlit as st
from botocore.client import Config
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(page_title="PortVision Risk Dashboard", layout="wide")
st.title("PortVision — Container Defect & Shipment Risk Monitor")


def get_connection():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "portvision_db"),
        user=os.getenv("POSTGRES_USER", "portvision_user"),
        password=os.getenv("POSTGRES_PASSWORD", "portvision_pass"),
    )


def get_minio_client():
    endpoint = os.getenv("MINIO_ENDPOINT", "localhost:9000").strip()
    if not endpoint.startswith(("http://", "https://")):
        endpoint = f"http://{endpoint}"
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=os.getenv("MINIO_ROOT_USER", "minio_admin"),
        aws_secret_access_key=os.getenv("MINIO_ROOT_PASSWORD", "minio_secret_password"),
        config=Config(signature_version="s3v4"),
        region_name="us-east-1",
    )


@st.cache_data(ttl=5, show_spinner=False)
def load_data():
    with get_connection() as conn:
        return pd.read_sql(
            "SELECT * FROM fact_shipment_risk ORDER BY loaded_at DESC NULLS LAST, ingested_at DESC NULLS LAST LIMIT 1000;",
            conn,
        )


@st.cache_data(ttl=60, show_spinner=False)
def fetch_minio_image_bytes(image_uri: str) -> bytes | None:
    if not image_uri or not isinstance(image_uri, str):
        return None
    if image_uri.startswith("s3://"):
        parsed = urlparse(image_uri)
        bucket = parsed.netloc
        key = parsed.path.lstrip("/")
    else:
        bucket = os.getenv("MINIO_BUCKET_PROCESSED", "processed-shipments")
        key = image_uri.lstrip("/")
    if not bucket or not key:
        return None
    client = get_minio_client()
    obj = client.get_object(Bucket=bucket, Key=key)
    return obj["Body"].read()


# Top controls
c1, c2, _ = st.columns([1, 1.5, 4])
with c1:
    if st.button("Refresh Data"):
        st.cache_data.clear()
with c2:
    auto_refresh = st.toggle("Live Auto-Refresh (5s)", value=False)


def render_dashboard():
    try:
        df = load_data()
    except Exception as exc:
        st.error(f"Database connection error: {exc}")
        return

    if df.empty:
        st.warning("No records found in fact_shipment_risk yet.")
        return

    risk_col = next((c for c in df.columns if "tier" in c or "risk_level" in c or "status" in c), None)
    score_col = next((c for c in df.columns if "visual_anomaly" in c or "risk_score" in c or "score" in c), None)

    # KPIs
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Shipments (Window)", len(df))
    cam_count = (
        df["container_id"].astype(str).str.upper().str.startswith("CAM-").sum()
        if "container_id" in df.columns
        else 0
    )
    k2.metric("Live Camera Captures", int(cam_count))
    if risk_col:
        medium_high = df[df[risk_col].astype(str).str.upper().isin(["MEDIUM", "HIGH"])]
        k3.metric("Medium / High Risk", len(medium_high))
    if score_col:
        k4.metric("Avg Anomaly Score", f"{pd.to_numeric(df[score_col], errors='coerce').mean():.3f}")

    # Live Camera Strip (latest 4 CAM-% captures)
    if "container_id" in df.columns and "processed_image_uri" in df.columns:
        cam_df = df[df["container_id"].astype(str).str.upper().str.startswith("CAM-")].head(4)
        if not cam_df.empty:
            st.subheader("Latest Live Camera Captures")
            cols = st.columns(len(cam_df))
            for col, (_, row) in zip(cols, cam_df.iterrows()):
                with col:
                    try:
                        img_bytes = fetch_minio_image_bytes(row["processed_image_uri"])
                        if img_bytes:
                            st.image(io.BytesIO(img_bytes), width="stretch")
                    except Exception:
                        st.caption("Image unavailable")
                    tier = row.get(risk_col, "N/A") if risk_col else "N/A"
                    score = row.get(score_col, "N/A") if score_col else "N/A"
                    st.markdown(f"**{row['container_id']}** — `{tier}`")
                    st.caption(f"Score: {score}")

    # Filters
    filtered_df = df.copy()
    if risk_col:
        tiers = ["ALL"] + sorted(df[risk_col].dropna().astype(str).unique().tolist())
        selected_tier = st.sidebar.selectbox("Filter by Risk Tier", tiers, key="tier_filter")
        if selected_tier != "ALL":
            filtered_df = filtered_df[filtered_df[risk_col].astype(str) == selected_tier]

    st.subheader("Shipment Risk Records (fact_shipment_risk)")
    f_col1, f_col2 = st.columns([3, 1])
    with f_col1:
        container_query = st.text_input(
            "Search by Container ID (e.g. CAM-287125 or CAM)",
            placeholder="Type container_id...",
            key="container_search",
        ).strip()
    with f_col2:
        st.write("")
        st.write("")
        only_camera = st.checkbox("Camera only (CAM-%)", value=False, key="cam_only")

    if "container_id" in filtered_df.columns:
        if only_camera:
            filtered_df = filtered_df[
                filtered_df["container_id"].astype(str).str.upper().str.startswith("CAM-")
            ]
        if container_query:
            filtered_df = filtered_df[
                filtered_df["container_id"].astype(str).str.contains(container_query, case=False, na=False)
            ]

    if risk_col and not filtered_df.empty:
        st.subheader("Risk Tier Distribution")
        st.bar_chart(filtered_df[risk_col].value_counts(), width="stretch")

    preferred_cols = [
        c
        for c in [
            "container_id",
            "risk_tier",
            "visual_anomaly_score",
            "laplacian_variance",
            "origin_port",
            "destination_port",
            "weight_kg",
            "temperature_c",
            "loaded_at",
            "processed_image_uri",
        ]
        if c in filtered_df.columns
    ]
    other_cols = [c for c in filtered_df.columns if c not in preferred_cols]
    display_df = filtered_df[preferred_cols + other_cols]

    st.caption(f"Showing {len(display_df)} of {len(df)} records")
    st.dataframe(display_df, width="stretch")

    # Detailed Inspector
    if not display_df.empty and "processed_image_uri" in display_df.columns:
        st.subheader("Inspect Selected Shipment Image")
        options = [
            f"{row.get('container_id', 'N/A')} | {row.get('risk_tier', 'N/A')} | {str(row.get('event_id', ''))[:8]} (idx {idx})"
            for idx, row in display_df.iterrows()
        ]
        selected_label = st.selectbox("Select record to inspect", options, key="inspect_select")
        chosen_idx = int(selected_label.rsplit("(idx ", 1)[1][:-1])
        chosen_row = display_df.loc[chosen_idx]

        img_col, meta_col = st.columns([2, 1])
        with img_col:
            try:
                img_bytes = fetch_minio_image_bytes(chosen_row["processed_image_uri"])
                if img_bytes:
                    st.image(
                        io.BytesIO(img_bytes),
                        caption=str(chosen_row["processed_image_uri"]),
                        width="stretch",
                    )
                else:
                    st.info("No image URI available for this record.")
            except Exception as exc:
                st.warning(f"Could not load image from MinIO: {exc}")

        with meta_col:
            st.write("**Container ID:**", chosen_row.get("container_id", "N/A"))
            st.write("**Risk Tier:**", chosen_row.get("risk_tier", "N/A"))
            if "visual_anomaly_score" in chosen_row:
                st.write("**Visual Anomaly Score:**", chosen_row.get("visual_anomaly_score"))
            if "laplacian_variance" in chosen_row:
                st.write("**Laplacian Variance:**", chosen_row.get("laplacian_variance"))
            st.write("**Image URI:**", chosen_row.get("processed_image_uri", "N/A"))


if auto_refresh and hasattr(st, "fragment"):
    @st.fragment(run_every=5)
    def live_fragment():
        render_dashboard()

    live_fragment()
else:
    render_dashboard()
    