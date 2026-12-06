"""The GUI's local web server (only reachable from this computer)."""

from __future__ import annotations

import base64
import tempfile
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from .. import config
from . import service
from .service import UserError

STATIC = Path(__file__).parent / "static"
FONTS = {"butler": "Butler_Regular.otf", "modernist": "Sk-Modernist-Regular.otf", "hafs": "Hafs.ttf"}


def create_app(settings: config.Settings) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024  # audio uploads up to 1 GB
    runner = service.JobRunner(settings)
    from ..clip_lengths import Scanner

    clip_scanner = Scanner(settings)
    app.config["runner"] = runner
    from .harvesting import HarvestManager

    harvester = HarvestManager(settings)
    app.config["harvester"] = harvester

    def body() -> dict:
        return request.get_json(silent=True) or {}

    @app.errorhandler(UserError)
    @app.errorhandler(config.ConfigError)
    @app.errorhandler(FileNotFoundError)
    @app.errorhandler(ValueError)
    def user_error(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(Exception)
    def unexpected(error):
        if getattr(error, "code", None):  # HTTP errors such as 404
            return jsonify(error=str(error)), error.code
        app.logger.exception(error)
        return jsonify(error=f"Unexpected error: {error}"), 500

    # -- pages and files ---------------------------------------------------

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/prefs.js")
    def prefs_script():
        import json

        script = f"window.QTG_PREFS = {json.dumps(service.load_prefs(settings), ensure_ascii=False)};"
        return app.response_class(script, mimetype="application/javascript",
                                  headers={"Cache-Control": "no-store"})

    @app.post("/api/prefs")
    def save_prefs():
        data = body()
        if not isinstance(data, dict):
            raise UserError("Preferences must be an object")
        service.save_prefs(settings, data)
        return jsonify(ok=True)

    @app.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(STATIC, name)

    @app.get("/fonts/<name>")
    def font(name):
        if name not in FONTS:
            abort(404)
        return send_from_directory(settings.root / "assets" / "fonts", FONTS[name])

    @app.get("/media/video")
    def video():
        path = service.output_path(settings, request.args.get("path", ""))
        if not path.is_file():
            abort(404)
        return send_file(path, mimetype="video/mp4", conditional=True)

    @app.get("/media/audio")
    def audio():
        recitation = service.get_recitation(settings, request.args.get("r", ""))
        path = recitation.audio_path
        kinds = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".flac": "audio/flac"}
        return send_file(path, mimetype=kinds.get(path.suffix.lower(), "application/octet-stream"),
                         conditional=True)

    # -- data --------------------------------------------------------------

    @app.get("/api/state")
    def state():
        return jsonify(
            accounts=[{"name": a.name, "language": a.language, "continuous": not a.video.cut_on_lines}
                      for a in settings.accounts.values()],
            default_account=settings.default_account,
            languages=list(settings.languages),
            upload_review=settings.upload.review,
        )

    @app.get("/api/clips/lengths")
    def clip_lengths():
        return jsonify(clip_scanner.status())

    @app.get("/api/settings")
    def get_settings():
        from .. import settings_editor

        return jsonify(settings_editor.current_values(settings, settings.file))

    @app.post("/api/settings")
    def save_settings():
        from .. import settings_editor

        changes = body().get("changes", {})
        done = settings_editor.save(changes, settings, settings.file)
        if done:  # use the new settings right away (the running app shares this object)
            settings.__dict__.update(config.load(settings.file).__dict__)
        return jsonify(changed=[{"key": k, "old": o, "new": n} for k, o, n in done],
                       sections=settings_editor.current_values(settings, settings.file))

    @app.post("/api/settings/make-defaults")
    def settings_make_defaults():
        from .. import settings_editor

        settings_editor.save_as_defaults(settings.file)
        return jsonify(sections=settings_editor.current_values(settings, settings.file))

    @app.post("/api/settings/export")
    def settings_export():
        from datetime import date

        from .. import settings_editor
        from .dialogs import save_file

        target = save_file("Export settings", f"qtg-settings {date.today().isoformat()}.yaml")
        if not target:
            return jsonify(path=None)
        return jsonify(path=str(settings_editor.export_to(Path(target), settings.file)))

    @app.post("/api/settings/import")
    def settings_import():
        from .. import settings_editor
        from .dialogs import open_file

        source = open_file("Import settings")
        if not source:
            return jsonify(path=None)
        changes, problems = settings_editor.import_changes(Path(source), settings, settings.file)
        return jsonify(path=source, changes=changes, problems=problems)

    @app.get("/api/clip-folders")
    def clip_folders():
        return jsonify(service.clip_folders(settings))

    @app.get("/api/clip-folder")
    def clip_folder():
        return jsonify(service.clip_folder_detail(settings, request.args.get("f", "")))

    @app.post("/api/clip-folder/disable")
    def clip_folder_disable():
        data = body()
        return jsonify(service.set_clips_disabled(settings, data.get("f", ""), list(data.get("names") or []),
                                                  bool(data.get("disabled"))))

    @app.post("/api/clip-folder/open")
    def clip_folder_open():
        import os

        os.startfile(service.clip_folder(settings, body().get("f", "")))  # noqa: S606
        return jsonify(ok=True)

    @app.get("/media/clip-thumb")
    def clip_thumb():
        path = service.clip_thumb(settings, request.args.get("f", ""), request.args.get("name", ""))
        response = send_file(path, mimetype="image/jpeg", conditional=True)
        response.cache_control.max_age = 86400
        return response

    @app.get("/media/clip")
    def clip_media():
        path = service.clip_file(settings, request.args.get("f", ""), request.args.get("name", ""))
        kinds = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
                 ".mkv": "video/x-matroska"}
        return send_file(path, mimetype=kinds.get(path.suffix.lower(), "video/mp4"), conditional=True)

    @app.post("/api/settings/preview")
    def settings_preview():
        data = body()
        image, info = service.text_preview(settings, data.get("changes") or {}, data.get("account"),
                                           data.get("pick", "longest"), int(data.get("index") or 0),
                                           str(data.get("query") or ""))
        try:
            encoded = base64.b64encode(image.read_bytes()).decode("ascii")
        finally:
            image.unlink(missing_ok=True)
        return jsonify(image=f"data:image/png;base64,{encoded}", **info)

    @app.post("/api/recitation/open")
    def recitation_open():
        data = body()
        return jsonify(path=service.open_recitation(settings, data.get("r", ""), data.get("what", "folder")))

    @app.get("/api/library")
    def library():
        account = settings.account(request.args.get("account")).name
        return jsonify(service.library(settings, account))

    @app.get("/api/recitation")
    def recitation():
        return jsonify(service.recitation_detail(settings, request.args.get("r", "")))

    @app.post("/api/recitation/lines")
    def save_lines():
        data = body()
        return jsonify(service.save_rows(settings, data["r"], data["languages"], data["rows"]))

    @app.get("/api/recitation/arabic")
    def arabic():
        return jsonify(service.arabic_proposals(settings, request.args.get("r", "")))

    @app.post("/api/recitation/arabic")
    def apply_arabic():
        return jsonify(service.apply_arabic(settings, body()["r"]))

    @app.get("/api/arabic/old")
    def old_arabic():
        return jsonify(service.old_arabic_overview(settings))

    @app.post("/api/arabic/update-all")
    def update_all_arabic():
        return jsonify(service.update_all_arabic(settings, body().get("ids", [])))

    @app.post("/api/recitation/translation")
    def translation():
        data = body()
        return jsonify(service.add_translation(settings, data["r"], data["language"]))

    @app.post("/api/recitation/number")
    def number():
        return jsonify(service.number_rows(settings, body()["r"]))

    @app.post("/api/recitation/init")
    def init():
        return jsonify(service.init_folder(settings, body()["r"]))

    @app.post("/api/recitation/videos")
    def save_videos():
        data = body()
        return jsonify(service.save_videos(settings, data["r"], data.get("top", {}), data["videos"]))

    @app.post("/api/recitation/new")
    def new():
        form = request.form
        upload = request.files.get("audio")
        audio_path = None
        if upload and upload.filename:
            suffix = Path(upload.filename).suffix.lower() or ".mp3"
            temp = Path(tempfile.mkdtemp()) / f"audio{suffix}"
            upload.save(temp)
            audio_path = temp
        return jsonify(service.new_recitation(settings, form.get("reciter", ""), form.get("chapter", ""),
                                              form.get("verses", ""), audio_path))

    @app.post("/api/check")
    def check():
        data = body()
        return jsonify(service.check_all(settings, data.get("r"), bool(data.get("text"))))

    # -- making and reviewing ------------------------------------------------

    @app.post("/api/make")
    def make():
        return jsonify(runner.submit(body()).to_json())

    @app.post("/api/make/pick-background")
    def make_pick_background():
        from .harvesting import pick_movie_file

        return jsonify(path=pick_movie_file("Choose a background video"))

    @app.get("/api/jobs")
    def jobs():
        return jsonify([runner.jobs[i].to_json() for i in reversed(runner.order[-20:])])

    @app.get("/api/jobs/<job_id>")
    def job(job_id):
        if job_id not in runner.jobs:
            abort(404)
        return jsonify(runner.jobs[job_id].to_json())

    @app.post("/api/jobs/<job_id>/cancel")
    def cancel_job(job_id):
        return jsonify(runner.cancel(job_id).to_json())

    @app.get("/api/videos")
    def videos():
        return jsonify(service.recent_videos(settings))

    @app.get("/api/videos/info")
    def video_info():
        return jsonify(service.made_video_info(settings, request.args.get("path", "")))

    @app.post("/api/videos/upload")
    def upload():
        data = body()
        return jsonify(service.upload_video(settings, data["path"], data.get("account")))

    @app.post("/api/videos/delete")
    def delete():
        service.delete_video(settings, body()["path"])
        return jsonify(ok=True)

    @app.post("/api/videos/show")
    def show():
        service.show_in_folder(settings, body()["path"])
        return jsonify(ok=True)

    # -- random history --------------------------------------------------------

    @app.get("/api/stats")
    def stats():
        account = settings.account(request.args.get("account")).name
        return jsonify(service.stats(settings, account))

    @app.post("/api/count")
    def count():
        data = body()
        account = settings.account(data.get("account")).name
        return jsonify(count=service.change_count(settings, account, data["key"], int(data["delta"])))

    @app.post("/api/never")
    def never():
        data = body()
        return jsonify(never=service.set_never(settings, data["key"], bool(data.get("never", True))))

    @app.post("/api/count/undo")
    def undo():
        return jsonify(undone=service.undo_count(settings))

    # -- background clips from a movie (harvest) ---------------------------------

    @app.get("/api/harvest/state")
    def harvest_state():
        return jsonify(harvester.state())

    @app.post("/api/harvest/pick")
    def harvest_pick():
        from .harvesting import pick_movie_file

        return jsonify(path=pick_movie_file())

    @app.post("/api/harvest/analyze")
    def harvest_analyze():
        data = body()
        return jsonify(harvester.analyze(data.get("movie", ""), bool(data.get("reanalyze"))))

    @app.post("/api/harvest/cancel")
    def harvest_cancel():
        return jsonify(job=harvester.cancel())

    @app.post("/api/harvest/candidates")
    def harvest_candidates():
        data = body()
        return jsonify(harvester.candidates(data.get("movie", ""), data.get("tuning") or {}))

    @app.get("/media/harvest/preview")
    def harvest_preview():
        args = request.args
        try:
            start, end = float(args.get("start", "")), float(args.get("end", ""))
        except ValueError:
            abort(400)
        try:
            height = int(args.get("height", "360"))
        except ValueError:
            abort(400)
        path = harvester.preview(args.get("movie", ""), start, end, height)
        return send_file(path, mimetype="video/mp4", conditional=True, max_age=86400)

    @app.post("/api/harvest/export")
    def harvest_export():
        data = body()
        return jsonify(harvester.export(data.get("movie", ""), data.get("folder", ""),
                                        data.get("name", ""), data.get("clips") or []))

    @app.post("/api/harvest/show-folder")
    def harvest_show_folder():
        harvester.show_folder(body().get("folder", ""))
        return jsonify(ok=True)

    return app
