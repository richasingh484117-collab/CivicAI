import os
import json
import cv2
from google import genai
from PIL import Image

FRAMES_FOLDER = "frames"
os.makedirs(FRAMES_FOLDER, exist_ok=True)

client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))

# The first model that works is used; the rest are backups
MODELS = ["gemini-flash-latest", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash"]

PROMPT = """You are an assistant for a smart city complaint system.
Look at the image(s) and identify the civic problem.
Reply ONLY with valid JSON in this exact format:
{
  "category": "pothole" or "garbage" or "streetlight" or "drainage" or "unknown",
  "severity": "high" or "medium" or "low",
  "summary": "one short sentence describing what you see"
}"""


def extract_frames(video_path, num_frames=3):
    """Extract evenly spaced frames from a video and return their file paths."""
    cap = cv2.VideoCapture(video_path)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if total_frames <= 0:
        cap.release()
        return []

    positions = [
        int(total_frames * (i + 1) / (num_frames + 1)) for i in range(num_frames)
    ]

    base_name = os.path.splitext(os.path.basename(video_path))[0]
    saved_paths = []

    for index, pos in enumerate(positions):
        cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
        success, frame = cap.read()
        if not success:
            continue
        out_path = os.path.join(FRAMES_FOLDER, f"{base_name}_frame{index + 1}.jpg")
        cv2.imwrite(out_path, frame)
        saved_paths.append(out_path)

    cap.release()
    return saved_paths


def generate_with_fallback(contents):
    """Try each model once; move on quickly if it fails."""
    last_error = None
    for name in MODELS:
        try:
            return client.models.generate_content(model=name, contents=contents)
        except Exception as e:
            last_error = e
            print(f"Model {name} failed, trying next...")
    raise last_error


def analyze_media(media_path, media_type):
    """Analyse an image or video and return a dict with category, severity, summary."""
    try:
        if media_type == "video":
            image_paths = extract_frames(media_path)
        else:
            image_paths = [media_path]

        if not image_paths:
            return {"category": "unknown", "severity": "low", "summary": "Could not read media."}

        # Shrink images so the upload to Gemini is faster
        images = []
        for p in image_paths:
            img = Image.open(p).convert("RGB")
            img.thumbnail((768, 768))
            images.append(img)

        response = generate_with_fallback([PROMPT] + images)

        text = response.text.strip()
        text = text.replace("```json", "").replace("```", "").strip()
        return json.loads(text)
    except Exception as e:
        print("AI analysis error:", e)
        return {"category": "unknown", "severity": "low", "summary": "AI analysis failed."}


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("Usage: python ai_analysis.py <file_path> <image|video>")
    else:
        print(analyze_media(sys.argv[1], sys.argv[2]))