"""Local interview routes for job questions, private coaching and speech."""
import http.client
import json
import re
from urllib.parse import unquote

from flask import Blueprint, Response, abort, current_app, jsonify, render_template, request, session

from interview_rounds import exercise_for, fresh_question
from answer_review import BY_SKILL, evidence, evidence_label
from job_excerpt import posting_excerpt
from job_words import JobWordReader, clean_words, terms_for
from live_words import LiveWords
from question_plan import plan_id
from practice_dialogue import confirmed_feedback, practice_turn
from answer_review import compare_answers
from setup_voice import model_dir
from speaking_avatar import interviewer_speech
from room_engine import LocalCoach, Speech, coach_turn

MAX_SECONDS = 90
PCM_LIMIT = MAX_SECONDS * 16000 * 2


def questions_for(job, pack):
    return pack["questions"]


def room_routes(open_job):
    bp = Blueprint("room", __name__)
    speech = Speech()
    reader = JobWordReader()
    reviewer = LocalCoach()
    speaker = LocalCoach("spoken.gguf") if (model_dir() / "spoken.gguf").is_file() else reviewer
    note_model = LocalCoach("spoken.gguf") if speaker is not reviewer else reviewer

    def live_model():
        return speaker if current_app.config["SPOKEN_MODEL"] else reviewer

    coach = LocalCoach("focus.gguf") if (model_dir() / "focus.gguf").is_file() else reviewer
    live_words = LiveWords(speech.new_decoder, PCM_LIMIT)

    @bp.before_request
    def enabled():
        if not current_app.config["ROOM_ENABLED"]:
            abort(404)

    @bp.get("/jobs/<job_id>/room")
    def page(job_id):
        job, pack = open_job(job_id)
        terms = terms_for(job)
        questions = questions_for(job, pack)
        if not questions:
            abort(404)
        return render_template("room.html", job=job, terms=terms, missing_audio=speech.missing_files(), stage=pack.get("stage"), final_brief=exercise_for(job) if pack.get("stage", {}).get("kind")=="work" else "", word_check=current_app.config["JOB_WORDS_ENABLED"] and reader.ready(), questions=questions, fresh_prompts=[fresh_question(q)["text"] for q in questions], reports=pack["reports"], plan_id=plan_id(pack))

    def active_terms(job_id):
        if not job_id:
            return ()
        job, _ = open_job(job_id)
        if not current_app.config["JOB_WORDS_ENABLED"] or not reader.ready():
            return ()
        raw = request.headers.get("X-Job-Words")
        if raw is None:
            return tuple(terms_for(job))
        try:
            if len(raw) > 2600:
                raise ValueError("Job words too long")
            return clean_words(json.loads(unquote(raw)))
        except ValueError:
            abort(400)

    @bp.post("/jobs/<job_id>/room/hear")
    @bp.post("/room/hear")
    def hear(job_id=None):
        if request.mimetype != "application/octet-stream":
            abort(415)
        pcm = request.get_data()
        if not pcm or len(pcm) % 2 or len(pcm) > PCM_LIMIT:
            abort(400)
        terms = active_terms(job_id)
        try:
            draft = speech.hear(pcm)
            if current_app.config["JOB_WORDS_ENABLED"]:
                draft = reader.read(pcm, draft, terms)
            return jsonify(text=draft)
        except Exception as exc:
            # Vosk raises a plain Exception if its local model is unavailable.
            current_app.logger.warning("Speech input unavailable (%s)", type(exc).__name__)
            return jsonify(error="Speech input is unavailable. You can type your answer."), 503

    @bp.post("/jobs/<job_id>/room/live-words")
    @bp.post("/room/live-words")
    def live(job_id=None):
        if not current_app.config["TIMED_ENABLED"]:
            abort(404)
        recording = request.headers.get("X-Recording", "")
        position = request.headers.get("X-Part", "")
        if not re.fullmatch(r"[a-f0-9-]{36}", recording) or not re.fullmatch(r"[0-9]{1,4}", position):
            abort(400)
        key = (session["token"], job_id, recording)
        mode = request.headers.get("X-Mode")
        if mode == "cancel":
            live_words.discard(key)
            return jsonify(text="")
        if request.mimetype != "application/octet-stream" or mode not in ("more", "end"):
            abort(400)
        pcm = request.get_data()
        if len(pcm) % 2 or (not pcm and mode != "end"):
            abort(400)
        terms = active_terms(job_id) if position == "0" else ()
        enabled = current_app.config["JOB_WORDS_ENABLED"] and (terms or reader.fluent)
        check = (lambda audio, draft: reader.read(audio, draft, terms)) if enabled else None
        try:
            return jsonify(text=live_words.read(key, int(position), pcm, mode == "end", check))
        except ValueError:
            abort(409)
        except Exception as exc:
            live_words.discard(key)
            current_app.logger.warning("Live words unavailable (%s)", type(exc).__name__)
            return jsonify(error="Live words unavailable"), 503

    @bp.post("/jobs/<job_id>/room/work-sample")
    def work_sample(job_id):
        job, pack = open_job(job_id)
        data = request.get_json()
        if not isinstance(data, dict) or data.get("plan") != plan_id(pack):
            abort(409)
        index, answer = data.get("index"), data.get("answer", "")
        if type(index) is not int or not 0 <= index < len(pack["questions"]) or not isinstance(answer, str) or len(answer)>4000:
            abort(400)
        if not current_app.config["WORK_SAMPLES"] or pack.get("stage", {}).get("kind") != "work":
            return jsonify(open=False)
        mode, show = "Round plan", index == len(pack["questions"])-1
        if not show:
            try:
                show = coach.work_sample(job["role"], pack["questions"][index]["text"], answer)
                mode = "Robin"
            except (ValueError, OSError, TypeError, KeyError, IndexError, http.client.HTTPException):
                show = index >= 1
        return jsonify(open=show, prompt=exercise_for(job) if show else "", origin=mode)

    @bp.post("/jobs/<job_id>/room/job-details")
    def job_details(job_id):
        job, _ = open_job(job_id)
        payload = request.get_json()
        question = payload.get("question") if isinstance(payload, dict) else None
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 2000:
            abort(400)
        return jsonify(excerpt=posting_excerpt(question, job["details"]))

    @bp.post("/room/warm")
    def warm():
        coach.warm()
        if current_app.config["DIALOGUE"] and live_model() is not coach:
            live_model().warm()
        if current_app.config["FAST_TURNS"]:
            speech.warm_input(reader if current_app.config["JOB_WORDS_ENABLED"] else None)
            options = request.get_json(silent=True)
            if isinstance(options, dict) and options.get("beforeCall") is True:
                if speech.input_warm_lock.acquire(timeout=15):
                    speech.input_warm_lock.release()
        return "", 204

    @bp.post("/room/speak")
    def speak():
        data = request.get_json()
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1200:
            abort(400)
        try:
            return interviewer_speech(speech, text)
        except Exception as exc:
            current_app.logger.warning("Speech output unavailable (%s)", type(exc).__name__)
            return jsonify(error="Sound is unavailable. The question is on screen."), 503

    @bp.post("/jobs/<job_id>/room/compare")
    def compare(job_id):
        _, pack = open_job(job_id)
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        if data.get("plan") is not None and data["plan"] != plan_id(pack):
            abort(409)
        index = data.get("index")
        if type(index) is not int or not 0 <= index < len(pack["questions"]):
            abort(400)
        answers = [data.get(name) for name in ("before", "after")]
        if any(not isinstance(x, str) or not 1 <= len(x.strip()) <= 4000 for x in answers):
            abort(400)
        variant = data.get("variant", "same")
        if variant not in ("same", "fresh"):
            abort(400)
        question = pack["questions"][index]
        if variant == "fresh":
            question = fresh_question(question)
        return jsonify(compare_answers(question, *answers, coach=reviewer))

    @bp.post("/jobs/<job_id>/room/dialogue")
    def dialogue(job_id):
        if not current_app.config["DIALOGUE"]:
            abort(404)
        job, pack = open_job(job_id)
        data = request.get_json()
        if not isinstance(data, dict) or data.get("plan") != plan_id(pack):
            abort(409)
        index = data.get("index")
        if type(index) is not int or not 0 <= index < len(pack["questions"]):
            abort(400)
        if data.get("review") is True:
            answers = data.get("answers")
            if not isinstance(answers, list) or not 1 <= len(answers) <= 3 or not all(
                    isinstance(a, str) and len(a) <= 4000 for a in answers):
                abort(400)
            return jsonify(note=confirmed_feedback(note_model, pack["questions"][index], answers))
        for field, size in (("answer", 4000), ("prompt", 1200), ("background", 2000)):
            value = data.get(field, "")
            if not isinstance(value, str) or len(value) > size or (field != "background" and not value.strip() and not (field == "answer" and data.get("preload") is True)):
                abort(400)
        if data.get("phase") not in ("hello", "main", "follow") or any(type(data.get(k, False)) is not bool for k in ("asking", "preload", "spoken")):
            abort(400)
        history = data.get("history", [])
        if not isinstance(history, list) or len(history) > 7 or not all(
                isinstance(row, dict) and all(isinstance(row.get(k), str) and len(row[k]) <= 380
                                              for k in ("robin", "you")) for row in history):
            abort(400)
        if "waitMs" in data and (type(data["waitMs"]) is not int or not 0 <= data["waitMs"] <= 3500):
            abort(400)
        try:
            model = live_model() if data.get("preload") or data.get("spoken") or "waitMs" in data else reviewer
            return jsonify(practice_turn(model, job, pack["questions"][index], data))
        except TimeoutError:
            return jsonify(error="Robin needs more time to answer."), 503

    @bp.post("/jobs/<job_id>/room/feedback")
    def feedback(job_id):
        job, pack = open_job(job_id)
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        if data.get("plan") is not None and data["plan"] != plan_id(pack):
            abort(409)
        index, answer, background = data.get("index"), data.get("answer"), data.get("background", "")
        questions = questions_for(job, pack)
        if type(index) is not int or not 0 <= index < len(questions):
            abort(400)
        if not isinstance(answer, str) or not 1 <= len(answer.strip()) <= 4000:
            abort(400)
        if not isinstance(background, str) or len(background) > 2000:
            abort(400)
        coach_wait_ms = data.get("coachWaitMs", 750)
        if type(coach_wait_ms) is not int or not 0 <= coach_wait_ms <= 750:
            abort(400)
        question = questions[index]
        turn = coach_turn(coach, job["role"], background, question["text"], answer.strip(),
                          fast=current_app.config["FAST_TURNS"], skill=question.get("skill"), coach_wait_ms=coach_wait_ms)
        keys = BY_SKILL.get(question.get("skill"), ("action", "check"))
        turn["strengths"] = [{"label": evidence_label(k, quote), "quote": quote} for k in keys if (quote := evidence(answer, k))]
        return jsonify(turn)

    return bp, coach
