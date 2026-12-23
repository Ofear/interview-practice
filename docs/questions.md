# Questions and search

## Where questions come from

- **Reported question:** a first-person article explicitly attributes the quoted words to the interviewer. It links to that account. It is one writer's report.
- **AI practice from a report:** the local model received a recent interview note for this question and wrote its own case. Its link, place when known, and publication date stay with the question.
- **AI practice from the job:** the local model wrote a question using the role and the pasted post. Practice situations are fictional. A "From the post" label shows words checked against the saved job text.

Robin writes each round separately and sees the earlier questions. The local model also writes answer tips, retry questions and a work sample. New questions need the local Olmo model from the setup. If generation fails, saved questions stay in place.

## Update questions

**Update questions** runs a new search and rebuilds the first three rounds.

- With saved answers, this creates a new job and keeps the old one. Otherwise, the first three room links stay the same.
- Extra rounds stay as saved.
- Add a named round to generate new questions, or pick exact questions to reuse.
- Opening the job never rewrites your questions.

## What the search reads

With search on, adding a job, updating a plan or asking for a new custom round checks for reports published in the last year.

- DDGS searches the web by public company and job title.
- The app also checks the public DEV interview-experience feed, and the FDE Hub feed for FDE roles.
- It reads individual articles on the publishers listed in [research.py](../robin/jobs/research.py).
- A readable, dated interview with a hiring lead can support a practice question that the app writes. A journalist's question stays out of the list.
- Search snippets, job ads and links without readable source content cannot establish a question.

Search coverage is partial. You can add your own dated, hand-checked sources to [reviewed.json](../robin/jobs/reviewed.json). The app labels them separately from new online finds. The public copy ships with an empty list.

## Dates

The cutoff is one calendar year before the search date. The page must have a publication date. A clearly stated old interview month also rules out a report. An unknown interview date stays unknown. The stored pack is a snapshot for that job.
