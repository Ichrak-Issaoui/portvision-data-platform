import cv2
import numpy as np

from vision_engine.defect_scorer import compute_image_metrics
from vision_engine.image_filters import preprocess_container_image


def test_preprocess_and_metrics_on_synthetic_image():
    img = np.full((128, 128, 3), 120, dtype=np.uint8)
    cv2.line(img, (20, 20), (108, 108), (240, 240, 240), thickness=3)

    enhanced_bgr, enhanced_gray = preprocess_container_image(img)
    metrics = compute_image_metrics(enhanced_gray)

    assert enhanced_bgr.shape == img.shape
    assert enhanced_gray.shape == (128, 128)
    assert 0.0 <= metrics["visual_anomaly_score"] <= 1.0
    assert isinstance(metrics["is_visual_anomaly"], bool)
    assert metrics["laplacian_variance"] >= 0.0