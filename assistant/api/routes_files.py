"""Shared file browsing, upload, download, and expiring handoff routes."""
import asyncio
from pathlib import Path

from fastapi import BackgroundTasks, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from assistant import files as shared_files

# A handoff response is a download, not a page: it must never be sniffed into
# one, framed, or asked to load anything. The token in the URL is the whole
# credential, so nothing about it leaks through a referrer either.
HANDOFF_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

class MoveFileRequest(BaseModel):
    source: str = Field(..., description="What to move, as it was listed.")
    destination: str = Field(..., description="Where it should end up.")


class NewFolderRequest(BaseModel):
    path: str = Field(..., min_length=1, description="Folder to create.")


def register_file_routes(app, plane, get_setting_fn):
    """Mount shared-folder browsing, transfer, and handoff endpoints."""
    def _files_or_404(action, *args, **kwargs):
        try:
            return action(*args, **kwargs)
        except shared_files.FileAccessError as error:
            raise HTTPException(status_code=404, detail=str(error))

    def _writing_allowed():
        if not get_setting_fn("files_allow_write", True):
            raise HTTPException(
                status_code=403,
                detail="Changing files from a phone is switched off. "
                       "Set files_allow_write in config.json.")

    @app.get("/api/files/shares", tags=["files"])
    def list_shares():
        """The folders that are reachable at all."""
        return shared_files.describe_shares()

    @app.get("/api/files", tags=["files"])
    def list_files(path: str = ""):
        """What is in a folder, folders first."""
        return _files_or_404(shared_files.list_dir, path)

    @app.get("/api/files/search", tags=["files"])
    async def search_files(query: str, path: str = "", limit: int = 100):
        """Find a file by name, without knowing where you left it."""
        try:
            return await asyncio.to_thread(shared_files.search, query,
                                           path, limit)
        except shared_files.FileAccessError as error:
            raise HTTPException(status_code=404, detail=str(error))

    @app.get("/api/files/download", tags=["files"])
    def download_file(path: str, request: Request):
        """Send a file to the phone. Streamed, so size is not a problem."""
        target, media_type = _files_or_404(shared_files.open_for_download, path)

        device = getattr(request.state, "device", None)
        plane.record(f"Sent {target.name} to {device.name if device else 'this computer'}.",
                     metadata={"path": str(target)})
        return FileResponse(target, media_type=media_type, filename=target.name)

    @app.get("/handoff/{token}", tags=["files"])
    def handoff_file(token: str, background: BackgroundTasks):
        """One link for one download, created by the desktop app.

        The token is the secret: it is long, random and time-limited, and it
        burns as it is served - spending the download is what makes this a
        handoff rather than a file host. Only files registered in the handoff
        folder can be served, and nothing outside that folder is reachable
        through here. The copied file is cleared away once the response has
        been sent.
        """
        from assistant import file_handoff

        taken = file_handoff.take(token)
        if taken is None:
            raise HTTPException(
                status_code=404,
                detail="This link has expired, was already used, or does not "
                       "exist.")
        # Clear the stored copy away after the body is out, not before: the
        # response streams from that file.
        background.add_task(file_handoff.after_send, token)
        # Name the download for the person, not for the token.
        return FileResponse(taken["path"], filename=taken["name"],
                            headers=HANDOFF_HEADERS)

    @app.post("/api/files/upload", status_code=201, tags=["files"])
    async def upload_file(request: Request, file: UploadFile = File(...),
                          folder: str = Form(""), overwrite: bool = Form(False)):
        """Take a file from the phone and put it in a shared folder."""
        _writing_allowed()
        from assistant import guard
        if guard.dry_run_active():
            device = getattr(request.state, "device", None)
            plane.record(
                f"Rehearsed receiving {file.filename} from "
                f"{device.name if device else 'this computer'}.",
                result="dry_run",
            )
            return {
                "ok": True,
                "dry_run": True,
                "name": file.filename,
                "folder": folder,
                "overwrite": overwrite,
                "summary": "DRY RUN: upload bytes were not written.",
            }
        saved = _files_or_404(shared_files.save_upload, folder, file.filename,
                              file.file, overwrite)

        device = getattr(request.state, "device", None)
        plane.record(f"Received {saved['name']} from "
                     f"{device.name if device else 'this computer'}.",
                     metadata={"path": saved["path"]})
        return saved

    @app.post("/api/files/folder", status_code=201, tags=["files"])
    def create_folder(request_body: NewFolderRequest):
        _writing_allowed()
        from assistant import guard
        if guard.dry_run_active():
            return {
                "ok": True,
                "dry_run": True,
                "path": request_body.path,
                "summary": "DRY RUN: folder was not created.",
            }
        return _files_or_404(shared_files.make_folder, request_body.path)

    @app.post("/api/files/move", tags=["files"])
    def move_file(request_body: MoveFileRequest):
        _writing_allowed()
        from assistant import guard
        if guard.dry_run_active():
            return {
                "ok": True,
                "dry_run": True,
                "source": request_body.source,
                "destination": request_body.destination,
                "summary": "DRY RUN: file was not moved.",
            }
        return _files_or_404(shared_files.move, request_body.source,
                             request_body.destination)

    @app.delete("/api/files", tags=["files"])
    def delete_file(path: str, request: Request):
        """Delete a file, or an empty folder. Off unless you turn it on."""
        if not get_setting_fn("files_allow_delete", False):
            raise HTTPException(
                status_code=403,
                detail="Deleting from a phone is switched off. "
                       "Set files_allow_delete in config.json.")

        from assistant import guard
        if guard.dry_run_active():
            device = getattr(request.state, "device", None)
            plane.record(
                f"Rehearsed deleting {Path(path).name} at the request of "
                f"{device.name if device else 'this computer'}.",
                result="dry_run",
            )
            return {
                "ok": True,
                "dry_run": True,
                "path": path,
                "summary": "DRY RUN: file was not deleted.",
            }

        result = _files_or_404(shared_files.delete, path)
        device = getattr(request.state, "device", None)
        plane.record(f"Deleted {Path(result['path']).name} at the request of "
                     f"{device.name if device else 'this computer'}.",
                     metadata=result)
        return result

