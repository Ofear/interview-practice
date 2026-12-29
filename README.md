# Robin, an interview partner on your own computer

Robin is an AI interviewer with a voice and a face. She asks questions about the job you want, listens to your spoken answers, asks follow-up questions and writes a private report. You can also call her just to talk, or to learn a topic before the interview.

![The Talk to Robin call](docs/talk-to-robin.png)

- **Interview:** questions from your job post, follow-ups from your own words, coding and system design exercises.
- **Talk to Robin:** free talk on any topic, and short lessons with checked notes.
- **A coach:** one thing to practise each day until your interview, and a memory of which details your answers often miss.
- **Work together:** you code or draw, and Robin asks about your last step.
- **Group interview:** two or three people with different styles.
- **A real conversation:** you can interrupt her. She learns your voice and ignores most of what other people in the room say.
- **Two looks:** a woman and a man, each with their own face and voice.
- **Private:** speech, language models and voice run on your computer. Only the search for interview reports, a job link you paste and the setup downloads use the internet.

Robin is a computer-made person. She is not a real recruiter, and she can be wrong.

## Run it

You need Linux x86-64 and [uv](https://docs.astral.sh/uv/). Run this in the project folder:

```sh
uv run --locked python -m robin.setup_models   # once: about 12 GB of voice, speech and language models
uv run --locked python -m robin
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765).

- Interviews need the models, because Robin writes the questions on your computer. Without them only the short lessons in **Talk to Robin** work, in writing.
- An NVIDIA card makes everything faster. On a processor alone, writing the first questions takes minutes.
- Robin's moving face needs a separate program. See [face/README.md](face/README.md). Without it, a lighter portrait moves with her voice.

## Guides

| Guide | What is in it |
|---|---|
| [Interviews](docs/interviews.md) | Rounds, the call, exercises, the report and saved practice |
| [The coach](docs/coach.md) | The daily plan, practice memory, speech and camera feedback, shared work, group interview |
| [Talk to Robin](docs/talk.md) | Free talk, lessons and what Robin remembers |
| [Questions and search](docs/questions.md) | Where questions come from and what the search reads |
| [Voice and models](docs/models.md) | How Robin hears and speaks, all models and their licenses |
| [Settings](docs/settings.md) | Every environment variable |
| [Your data](docs/privacy.md) | What is saved, where, and how to delete it |
| [Employer room](docs/employer-room.md) | A hiring rehearsal with sample data |
| [Robin's face](face/README.md) | The face program and how to rebuild the artwork |

## Project structure

```text
robin/                 the app (python -m robin)
  app.py               pages for jobs and rounds
  language_model.py    runs the local language model
  figures.py           the two looks
  models.py            where the model files are
  setup_models.py      downloads the models
  interview/           the interview room: questions, dialogue, rounds, saved practice
  coach/               the daily plan, practice memory and the next round
  technical/           coding and system design exercises, and the code runner
  jobs/                job links, job posts and the search for interview reports
  talk/                Talk to Robin: free talk, lessons, memory
  speech/              hearing and speaking: readers, Robin's voice, end of a turn
  employer/            the employer room (python -m robin.employer)
  templates/ static/   pages, browser code, styles and Robin's pictures
face/                  the separate face program, its tools and tests
tests/                 Python tests in the same folders as robin/, and tests/browser/
docs/                  the guides
```

## Tests

```sh
uv run --locked python -m unittest           # Python
node --test tests/browser/*.test.js          # browser code
```

The Python tests skip checks for models and voice clips that are not on your computer. The face program has its own tests and its own Python. See [face/README.md](face/README.md#tests).

## License

The application code is MIT licensed. See [LICENSE](LICENSE). The voice uses piper-tts, which is GPL-3.0-or-later. If you share the app together with piper-tts, the GPL terms apply to that bundle. The models have their own licenses, listed in [docs/models.md](docs/models.md). Linked articles belong to their publishers.
