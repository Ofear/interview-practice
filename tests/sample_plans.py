"""Small model replies for offline tests. Only the model boundary is replaced."""
from unittest.mock import patch

from robin.interview.question_plan import SLOTS


def sample_round(coach, data):
    topic = (data["job_post"] or data["role"])[:52]
    title = data["round_title"]
    if data["kind"] == "screen":
        lines = [
            ("discovery", f"How did you first learn what the client needed for {topic}?"),
            ("ownership", f"Which part did you own when asked to {topic}?"),
            ("result", f"What improved for the users of your project on {topic}?"),
        ]
    elif data["kind"] == "work":
        lines = [
            ("choice", f"Which design would you use for this new task, {topic}?"),
            ("result", f"How would you measure errors during a pilot for {topic}?"),
            ("recovery", "An API to create a ticket times out. How do you check before you retry?"
             if "API" in topic else f"What test would isolate a failed release for {topic}?"),
        ]
    else:
        lines = [
            ("ownership", f"Who has the final say when people disagree over {topic}?"),
            ("result", f"Which metric would you present to the project lead for {topic}?"),
            ("choice", f"Where could a partner help reduce the scope of {topic}?"),
        ]
    if title:
        lines = [("result", f"In {title}, which number would you track for {topic}?"),
                 ("choice", f"For {title}, can you compare the risks of two ways to run the project?"),
                 ("ownership", f"When preparing {title}, what would you take on alone?")]
    retries = {"first": "Which user in another group might see a different problem?",
               "second": "How could you check your change with half the time?",
               "third": "After the pilot fails, which step would you take next?"}
    result = {}
    for slot, (skill, text) in zip(SLOTS, lines):
        if slot in data["evidence"] and data["kind"] == "work":
            text = {"first": "How would you code a Python check for two equal payment IDs?",
                    "second": "What test data would expose a race in the ledger?",
                    "third": "Which exception could cause an invalid charge?"}[slot]
        result[slot] = dict(question=text, skill=skill, guide="Explain the decision and the check you made.",
                            focus=topic, fresh=retries[slot])
    if data["kind"] != "screen":
        for slot, case in zip(SLOTS, ("Two teams have different goals", "There are five errors per day", "Sales asks to launch today")):
            result[slot]["case"] = case
    if data["kind"] == "work":
        result["exercise"] = "List two checks before a release for " + topic
    return result


def use_sample_model(case):
    editor = patch("robin.interview.question_plan.complete", return_value={})
    editor.start()
    case.addCleanup(editor.stop)
    mock = patch("robin.interview.question_plan.model_round", side_effect=sample_round)
    case.addCleanup(mock.stop)
    return mock.start()
