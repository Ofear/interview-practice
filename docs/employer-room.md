# Employer room

A hiring rehearsal on one computer. Use made-up data only.

```sh
uv run --locked python -m robin.employer
```

Open [the employer room](http://127.0.0.2:8766/). `EMPLOYER_PORT` sets another port. To create a named reviewer:

```sh
uv run --locked python -m robin.employer --reviewer "Demo company" "Demo reviewer"
```

Store the printed sign-in code privately.

## The reviewer

- Sets the job title, skills, fixed questions and answer guides, then creates an invite per applicant.
- Gives each round a name and a planned time of 30, 45 or 60 minutes.
- Can approve a follow-up and a work sample at a chosen question. Every applicant in the same round sees the same brief.
- Supports each skill finding with exact words and writes the next step.
- Writes their own decision. Only their account can read the decision note.
- Can create a new invite for another saved round for that role after a decision to continue, and can open the linked reports of that interview process.

## The applicant

- Opens the link, reads the sharing notice and can accept or decline. Each visit needs fresh consent. Accepting closes the shared invite.
- Gets a private return code in their own room. With it they can save a draft, pause and return.
- With hands-free on, spoken turns go to Robin automatically. The words remain a private draft until they choose **Send confirmed answers**.
- Can mute, type, go back, skip, view feedback and send corrections. Changing a confirmed answer clears the old review.
- The room remembers the hands-free and longer-pause choices. The microphone stays off when they open it again.

Only submitted answers, including confirmed solutions, enter the reports. The timer is a guide.

## Data

- Invites expire seven days from issue. Using an expired or removed invite again fails.
- Either role can remove the interview.
- The service clears expired interviews and their access history on restart and once a minute while running.
- The data is in a separate file, `avatar-employer/hiring.sqlite3`.

This is a same-computer rehearsal. A public hiring service would also need operating-system accounts, protection between computers, and a way to handle access requests.
