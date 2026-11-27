import cv2
import numpy as np


def decode_image_bytes(image_bytes: bytes) -> np.ndarray:
    """Decodes raw PNG/JPG bytes into a BGR OpenCV image array."""
    np_arr = np.frombuffer(image_bytes, np.uint8)
    image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Unable to decode image bytes into a valid image array.")
    return image


def encode_image_png(image: np.ndarray) -> bytes:
    """Encodes an OpenCV image array back into PNG bytes."""
    success, encoded = cv2.imencode(".png", image)
    if not success:
        raise RuntimeError("Failed to encode processed image to PNG.")
    return encoded.tobytes()


def preprocess_container_image(image: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Applies mathematical & image processing steps:
    1. Convert to grayscale for intensity/gradient analysis.
    2. Bilateral filtering to suppress sensor noise while preserving sharp edges/scratches.
    3. CLAHE to normalize local contrast under uneven lighting.

    Returns:
        (enhanced_bgr_image, enhanced_gray_image)
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Edge-preserving noise reduction
    denoised_gray = cv2.bilateralFilter(gray, d=7, sigmaColor=45, sigmaSpace=45)

    # Contrast Limited Adaptive Histogram Equalization
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    enhanced_gray = clahe.apply(denoised_gray)

    # Also produce an enhanced BGR preview for visual inspection in MinIO / Dashboard
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    l_channel, a_channel, b_channel = cv2.split(lab)
    l_denoised = cv2.bilateralFilter(l_channel, d=7, sigmaColor=45, sigmaSpace=45)
    l_enhanced = clahe.apply(l_denoised)
    merged_lab = cv2.merge((l_enhanced, a_channel, b_channel))
    enhanced_bgr = cv2.cvtColor(merged_lab, cv2.COLOR_LAB2BGR)

    return enhanced_bgr, enhanced_gray