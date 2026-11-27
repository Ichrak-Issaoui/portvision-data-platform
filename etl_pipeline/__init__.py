import os

import pandas as pd
import psycopg2
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(
    page_title="PortVision Data Platform",
    page_icon="🚢",
    layout="wide",
)


@st.cache_data(ttl=15)
def load_fact_data() -> pd.DataFrame:
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "portvision_db"),
        user=os.getenv("POSTGRES_USER", "portvision_user"),
        password=os.getenv("POSTGRES_PASSWORD", "portvision_pass"),
    )
    query = """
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
            risk_tier,
            raw_image_uri,
            processed_image_uri,
            ingested_at
        FROM fact_shipment_risk
        ORDER BY combined_risk_score DESC, ingested_at DESC;
    """
    df = pd.read_sql(query, conn)
    conn.close()
    return df


st.title("🚢 PortVision — Smart Port Logistics & Vision Risk Platform")
st.caption("End-to-end data ingestion, OpenCV/NumPy image inspection, data quality checks, and risk scoring.")

try:
    df = load_fact_data()
except Exception as exc:
    st.error(f"Could not load data from PostgreSQL: {exc}")
    st.stop()

if df.empty:
    st.warning("No records found in `fact_shipment_risk`. Run the generator, vision engine, and ETL pipeline first.")
    st.stop()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Total Shipments", len(df))
c2.metric("Avg Risk Score", f"{df['combined_risk_score'].mean():.4f}")
c3.metric("Visual Anomalies", int(df["is_visual_anomaly"].sum()))
c4.metric("Medium / High Risk", int(df["risk_tier"].isin(["MEDIUM", "HIGH"]).sum()))

st.divider()

tiers = ["ALL"] + sorted(df["risk_tier"].unique().tolist())
selected_tier = st.selectbox("Filter by Risk Tier", tiers)

filtered_df = df if selected_tier == "ALL" else df[df["risk_tier"] == selected_tier]

col_left, col_right = st.columns(2)
with col_left:
    st.subheader("Risk Tier Distribution")
    st.bar_chart(df["risk_tier"].value_counts())

with col_right:
    st.subheader("Combined Risk Score by Container")
    chart_df = filtered_df.set_index("container_id")[["combined_risk_score", "visual_anomaly_score"]]
    st.bar_chart(chart_df)

st.subheader("Shipment Risk Fact Table")
st.dataframe(filtered_df, use_container_width=True)