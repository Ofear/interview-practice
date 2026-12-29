# Talk to Robin

Open **Talk to Robin** on the home page, or **Talk to Robin first** on a job page. This is not an interview. Talk about any topic, by voice or in writing.

## Lessons

Say "Teach me RAG", or pick a topic under **Short lessons with checked notes**.

- The facts in a lesson come from [lessons.py](../robin/talk/lessons.py), and each lesson links to a source.
- The local model only says how close your answer was, and answers your extra questions from the same notes.
- For a topic without notes, Robin says that she has no checked notes.
- With a job, she suggests lessons that fit the post and reads out likely questions from your plan.

## The conversation

- When the job has a [plan](coach.md#your-plan), she starts with today's step. In other calls she can start with something you told her before.
- You can interrupt her, and she remembers only the part that she said.
- She starts with her first sentence while the local model writes the rest. If that takes more than a second, she first says something short, like "Mm-hm".
- In hands-free mode she starts a topic when you are quiet for 25 seconds, at most two times in a row.
- She notices the end of your turn also with a fan or typing in the room. If a TV hides the silence, press **Send** with an empty box.
- She says that she is an AI when you ask.
- When a line sounds like someone is in danger, she says to call a person you trust or a crisis line. The local model decides about unclear lines and can be wrong.

## What Robin remembers

Robin remembers a few of your own sentences and the lessons you finished. The local model picks which sentences to keep and never writes one itself. They stay in the same database as your jobs.

- Say "don't remember that" to leave out your last three turns.
- Say "forget everything I said" to keep nothing from this call.
- Read or delete the list under **What Robin remembers**.
- Clear **Robin remembers our talks** before the call to keep nothing.
- What you say in one turn is not saved when it has a word such as "died" or "wake up".

## The model

The talk uses `spoken-bolt-e2b.gguf` on the processor when that file is in the models folder, and the interview's spoken model without it. See [optional models](models.md#optional-models).
