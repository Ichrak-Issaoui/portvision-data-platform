import psycopg2


def run_data_quality_checks(conn) -> dict:
    """
    Runs automated Data Quality (DQ) checks on raw ingestion and vision analysis tables.
    Raises ValueError if critical integrity rules fail.
    """
    checks = {}

    with conn.cursor() as cur:
        # Check 1: Non-empty ingestion table
        cur.execute("SELECT COUNT(*) FROM shipment_ingest_events;")
        ingest_count = cur.fetchone()[0]
        checks["ingest_row_count"] = ingest_count
        if ingest_count == 0:
            raise ValueError("DQ Failure: shipment_ingest_events is empty.")

        # Check 2: No null or non-positive cargo weights
        cur.execute("""
            SELECT COUNT(*) FROM shipment_ingest_events
            WHERE weight_kg IS NULL OR weight_kg <= 0;
        """)
        invalid_weights = cur.fetchone()[0]
        checks["invalid_weight_rows"] = invalid_weights
        if invalid_weights > 0:
            raise ValueError(f"DQ Failure: Found {invalid_weights} rows with invalid weight_kg.")

        # Check 3: Realistic temperature range (-60C to +70C)
        cur.execute("""
            SELECT COUNT(*) FROM shipment_ingest_events
            WHERE temperature_c IS NULL OR temperature_c < -60 OR temperature_c > 70;
        """)
        invalid_temps = cur.fetchone()[0]
        checks["invalid_temperature_rows"] = invalid_temps
        if invalid_temps > 0:
            raise ValueError(f"DQ Failure: Found {invalid_temps} rows with out-of-range temperature_c.")

        # Check 4: Anomaly scores must strictly fall within [0.0, 1.0]
        cur.execute("""
            SELECT COUNT(*) FROM vision_analysis_results
            WHERE visual_anomaly_score < 0.0 OR visual_anomaly_score > 1.0;
        """)
        out_of_bounds_scores = cur.fetchone()[0]
        checks["out_of_bounds_scores"] = out_of_bounds_scores
        if out_of_bounds_scores > 0:
            raise ValueError(f"DQ Failure: Found {out_of_bounds_scores} scores outside [0, 1].")

        # Check 5: Referential completeness (how many ingested events have vision results)
        cur.execute("""
            SELECT COUNT(*)
            FROM shipment_ingest_events s
            LEFT JOIN vision_analysis_results v ON s.event_id = v.event_id
            WHERE v.event_id IS NULL;
        """)
        unprocessed_events = cur.fetchone()[0]
        checks["unprocessed_events"] = unprocessed_events

    return checks