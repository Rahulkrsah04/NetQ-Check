# NetQ Check — Python + OpenCV Preprocessing Backend

Isolated Flask service providing controlled OpenCV label image preprocessing for NetQ Check's Tesseract.js OCR pipeline.

## Setup

```bash
cd python-backend
pip install -r requirements.txt
python app.py
```

Default URL: `http://127.0.0.1:5001` (override with `PORT` env var).

## Endpoints

- `GET /health` — Returns service availability, Python, Flask, OpenCV, and NumPy versions.
- `POST /preprocess` — Accepts `multipart/form-data` with field `image` and returns a PNG image (`image/png`) with `X-Preprocess-*` and `X-OpenCV-Version` metadata headers.
