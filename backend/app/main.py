from fastapi import FastAPI

app = FastAPI(
    title="Tour Planner",
    version="1.0.0"
)


@app.get("/")
def root():
    return {
        "message": "Tour Planner API is running"
    }