import argparse
import os
import subprocess
import sys
import time
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()


def run_step(command: list[str], step_name: str) -> bool:
    start = time.time()
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Starting: {step_name}")
    try:
        subprocess.run(command, check=True)
        elapsed = time.time() - start
        print(f"[{datetime.now().strftime('%H:%M:%S')}] Finished: {step_name} ({elapsed:.2f}s)")
        return True
    except subprocess.CalledProcessError as exc:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] ERROR in {step_name}: exit code {exc.returncode}")
        return False


def _resolve_camera_shots(cli_shots: int | None) -> int:
    if cli_shots is not None and cli_shots > 0:
        return cli_shots
    env_val = os.getenv("CAMERA_SHOTS_PER_CYCLE", "1").strip()
    try:
        parsed = int(env_val)
        return parsed if parsed > 0 else 1
    except ValueError:
        return 1


def run_cycle(
    cycle_num: int,
    py: str,
    with_generator: bool,
    with_camera: bool,
    camera_shots: int,
) -> bool:
    print(f"\n=== Cycle #{cycle_num} ===")

    if with_generator:
        run_step([py, "data_generator/generate_and_upload.py"], "Shipment Generator & S3 Upload")

    if with_camera:
        camera_cmd = [
            py,
            "-c",
            (
                "import sys; sys.path.insert(0, 'data_generator'); "
                "from capture_from_camera import run_camera_ingest; "
                f"run_camera_ingest(num_shots={camera_shots}, delay_sec=1.0)"
            ),
        ]
        run_step(camera_cmd, f"Live Camera Capture ({camera_shots} shot(s))")

    vision_ok = run_step([py, "-m", "vision_engine.defect_scorer"], "Vision Defect Scorer")
    if vision_ok:
        return run_step([py, "-m", "etl_pipeline.transform_and_load"], "ETL Quality Checks & Risk Scoring")

    print(f"[{datetime.now().strftime('%H:%M:%S')}] Skipping ETL because Vision step failed.")
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated scheduler loop for PortVision pipeline")
    parser.add_argument("--interval", type=int, default=30, help="Seconds to wait between cycles (default: 30)")
    parser.add_argument(
        "--with-generator",
        action="store_true",
        help="Also run data_generator/generate_and_upload.py in each cycle to simulate incoming shipments",
    )
    parser.add_argument(
        "--with-camera",
        action="store_true",
        help="Capture live frames from camera (data_generator/capture_from_camera.py) in each cycle",
    )
    parser.add_argument(
        "--camera-shots",
        type=int,
        default=None,
        help="Number of camera frames to capture per cycle (overrides CAMERA_SHOTS_PER_CYCLE)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single pipeline cycle and exit",
    )
    args = parser.parse_args()

    py = sys.executable
    camera_shots = _resolve_camera_shots(args.camera_shots)

    if args.once:
        print("PortVision single-cycle run started.")
        run_cycle(1, py, args.with_generator, args.with_camera, camera_shots)
        print("Single-cycle run finished.")
        return

    cycle = 0
    print(
        f"PortVision automated loop started (interval={args.interval}s, "
        f"with_generator={args.with_generator}, with_camera={args.with_camera}, camera_shots={camera_shots}). "
        "Press Ctrl+C to stop."
    )
    try:
        while True:
            cycle += 1
            run_cycle(cycle, py, args.with_generator, args.with_camera, camera_shots)
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Sleeping for {args.interval}s...")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nAutomated pipeline loop stopped cleanly by user.")


if __name__ == "__main__":
    main()