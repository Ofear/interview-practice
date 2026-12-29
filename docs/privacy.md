# Your data

Everything runs on this computer. The service binds to the loopback address, so other computers cannot open it. It uses no hosted speech or chat service.

## What goes to the internet

- **The search for interview reports.** The form names the two public fields it uses. Job notes and answers never enter the search request. Clear the search box to stay offline, or set `INTERVIEW_WEB_SEARCH=0`.
- **A job link you paste.**
- **The setup downloads.**
- **Source links you open.**

A saved job and its source notes open without internet after setup.

## What is saved

Jobs, settings and Robin's memory live in `$XDG_DATA_HOME/avatar-interview/jobs.sqlite3`. The default is `~/.local/share/avatar-interview/jobs.sqlite3`. The app stores source metadata, short notes and at most one short attributed question per report.

| Data | Saved when | Delete it with |
|---|---|---|
| Jobs and questions | You add a job | **Manage saved job → Delete this job**. This also deletes its saved room |
| Practice answers | You choose to save practice | The delete button in the room, or seven days after the last save |
| Sentences and lessons from talks | **Robin remembers our talks** is on | **What Robin remembers** |
| The day, speed and details of each practice, without your words | **Robin remembers how I practise** is on | **Forget my practice history** on a job page |
| The interview day and the questions they asked you | You enter them, or you tell Robin in a talk | **Manage saved job → Delete this job** |
| The numbers that describe your voice | You press **Remember my voice** | **Forget my voice** |

Camera pictures are never saved. The camera check is off until you tick it, and a program on this computer reads the pictures.

Audio is not saved. A private replay clip stays in the tab, and **Save audio file** creates a separate download. The app removes expired practice at startup and when you open it. Each save has a revision, so two tabs cannot overwrite each other.

The [employer room](employer-room.md) has its own service, access keys, browser cookie and database.
