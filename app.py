"""Chartline web API. Only bundled example outputs are served as files."""

import os
import threading
from pathlib import Path

import pymupdf as pdf
from fastapi import FastAPI, HTTPException, UploadFile, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from extract import extract

BASE = Path(__file__).resolve().parent
app = FastAPI(title="Chartline", version="1.0")
mutex = threading.Lock()
limit = 25 * 1024 * 1024


@app.middleware("http")
async def upload_limits(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or len(size) > 12:
            return JSONResponse(
                {"detail": "The request must include a valid content length."}, status_code=411
            )
        if int(size) > limit + 65536:
            return JSONResponse({"detail": "Upload a PDF of at most 25 MB."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.method == "POST":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/examples")
def examples():
    return [p.stem for p in sorted((BASE / "examples").glob("*.json"))]


@app.post("/api/extract")
def upload(file: UploadFile):
    if not mutex.acquire(blocking=False):
        raise HTTPException(429, "Another chart is processing. Please retry shortly.")
    try:
        data = file.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, "Upload a file of at most 25 MB.")
        if b"%PDF-" not in data[:1024]:
            raise HTTPException(400, "Choose an airport chart in PDF format.")
        return extract(data)
    except (pdf.FileDataError, RuntimeError, IndexError, ArithmeticError) as exc:
        raise HTTPException(
            422, "The chart could not be read. Check the PDF and its vector layers."
        ) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        mutex.release()


app.mount("/examples", StaticFiles(directory=BASE / "examples"), name="examples")
app.mount("/", StaticFiles(directory=BASE / "web", html=True), name="web")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8765")))
