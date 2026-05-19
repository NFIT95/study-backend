"""Main entrypoint for REST API!"""

from fastapi import FastAPI

app = FastAPI(title="Study Backend API", version="0.1.0")


@app.get("/")
async def root():
    return {"message": "Welcome to the Study Backend API. The server is running!"}


@app.get("/health")
async def health_check():
    return {"status": "healthy", "database": "Not connected yet"}
