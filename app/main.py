import os
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.kml_service import (
    ProjectState,
    apply_updates,
    build_project_payload,
    parse_kml_state,
    save_project_to_kml,
    unique_project_filename,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data", "projects")
WEB_DIR = os.path.join(BASE_DIR, "web")
os.makedirs(DATA_DIR, exist_ok=True)

app = FastAPI(title="KML Zone Editor")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PROJECTS: dict[str, dict[str, Any]] = {}


class UpdateRequest(BaseModel):
    project_id: str
    active_point_id: str | None = None
    azimuth: int | None = Field(default=None, ge=0, le=359)
    forward: int | None = Field(default=None, ge=1)
    backward: int | None = Field(default=None, ge=1)
    side: int | None = Field(default=None, ge=1)
    color: str | None = None


class SaveRequest(BaseModel):
    project_id: str
    filename: str | None = None


@app.post("/api/project/load")
async def load_project(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".kml"):
        raise HTTPException(status_code=400, detail="Only .kml files are supported")

    stored_name = unique_project_filename(file.filename)
    stored_path = os.path.join(DATA_DIR, stored_name)
    content = await file.read()
    with open(stored_path, "wb") as output:
        output.write(content)

    project = parse_kml_state(stored_path)
    project_id = stored_name
    PROJECTS[project_id] = {"source_path": stored_path, "project": project}

    payload = build_project_payload(project)
    payload.update({"project_id": project_id, "filename": file.filename})
    return payload


@app.post("/api/project/update")
def update_project(req: UpdateRequest):
    session = PROJECTS.get(req.project_id)
    if not session:
        raise HTTPException(status_code=404, detail="Project is not loaded")

    project: ProjectState = session["project"]
    updates: dict[str, Any] = {}
    if req.active_point_id and req.azimuth is not None:
        updates["azimuths"] = {req.active_point_id: req.azimuth}
    if req.forward is not None:
        updates["forward"] = req.forward
    if req.backward is not None:
        updates["backward"] = req.backward
    if req.side is not None:
        updates["side"] = req.side
    if req.color is not None:
        updates["color"] = req.color

    session["project"] = apply_updates(project, updates)
    payload = build_project_payload(session["project"])
    payload.update({"project_id": req.project_id})
    return payload


@app.post("/api/project/save")
def save_project(req: SaveRequest):
    session = PROJECTS.get(req.project_id)
    if not session:
        raise HTTPException(status_code=404, detail="Project is not loaded")
    source_path = session["source_path"]
    project: ProjectState = session["project"]

    requested_name = req.filename.strip() if req.filename else os.path.basename(source_path)
    if not requested_name.lower().endswith(".kml"):
        requested_name += ".kml"
    output_path = os.path.join(DATA_DIR, requested_name)
    save_project_to_kml(source_path, output_path, project)

    session["source_path"] = output_path
    return {"project_id": req.project_id, "saved_path": output_path, "filename": requested_name}


@app.get("/api/project/download/{project_id}")
def download_project(project_id: str):
    session = PROJECTS.get(project_id)
    if not session:
        raise HTTPException(status_code=404, detail="Project is not loaded")
    path = session["source_path"]
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Saved file is missing")
    return FileResponse(path, filename=os.path.basename(path), media_type="application/vnd.google-earth.kml+xml")


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
