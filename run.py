"""AushadhiSetu launcher for VS Code and external device access."""
import uvicorn


if __name__ == "__main__":
    print("\n  AushadhiSetu listening on 0.0.0.0:8000\n")
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=False)
