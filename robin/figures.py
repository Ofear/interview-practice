"""Robin's two looks, a woman and a man. A look is a face, a voice and the right words ("she" or "he")."""
import os
import re
from pathlib import Path

from flask import abort, redirect, request, url_for

from robin.speech.voice import kokoro_voice_name, uses_kokoro

DEFAULT = "woman"
PICTURES = ("robin.webp", "robin.webm", "still.webp", "speech.webp", "speech.webm")
FIGURES = {
    "woman": {"name": "woman", "label": "Woman", "folder": "robin", "he": "she", "him": "her", "his": "her"},
    "man": {"name": "man", "label": "Man", "folder": "robin/man", "he": "he", "him": "him", "his": "his",
            "voice": "am_michael"},
}


def voice_of(name):
    return FIGURES[name].get("voice") or kokoro_voice_name()


def is_ready(name, static_folder):
    """The woman is always there. The man needs his pictures and his own voice."""
    if name == DEFAULT:
        return True
    if os.getenv("INTERVIEW_MAN", "1") == "0":
        return False
    folder = Path(static_folder) / FIGURES[name]["folder"]
    # Kokoro always loads the woman's voice first.
    return all((folder / picture).is_file() for picture in PICTURES) and uses_kokoro() and uses_kokoro(voice_of(name))


def figure_routes(app, db):
    def ready():
        return [figure for name, figure in FIGURES.items() if is_ready(name, app.static_folder)]

    def robin(name=None):
        """The look with this name, or else the look that the user chose."""
        row = db().execute("SELECT value FROM local_settings WHERE name='figure'").fetchone()
        looks = {figure["name"]: figure for figure in ready()}
        return looks.get(name) or looks.get(row["value"] if row else DEFAULT) or FIGURES[DEFAULT]

    # The call page is an imported macro. It sees only globals.
    app.jinja_env.globals.update(robin=robin, figures=ready)

    @app.post("/figure")
    def choose_figure():
        name = request.form.get("figure")
        if name not in [figure["name"] for figure in ready()]:
            abort(400)
        with db():
            db().execute("INSERT OR REPLACE INTO local_settings VALUES ('figure', ?)", (name,))
        page = request.form.get("page", "")
        is_talk_page = re.fullmatch(r"/talk(\?(job=[0-9a-f-]*)?)?", page)
        return redirect(page if is_talk_page else url_for("home"), 303)

    return robin
