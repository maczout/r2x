"""Questions between the define worker and whatever answers them (a test, r2's tools).

A define step runs where Response's dialog is open; the answers come from the program that
started the worker. The worker writes one JSON object per line on stdout and, after a question,
reads one JSON line of answer on stdin:

    {"ask": {...Question...}}          a question; the answer follows on stdin
    {"say": "text"}                    something to show: a message from Response, a note
    {"set": [[label, value, frame], ...]}   what the step set, read back from the dialog
    {"done": {...}}                    the step's outcome (saved file, title)

    stdin: {"answer": "text"}  or  {"answer": null}  (Enter: keep the value the dialog has)
           or {"back": true}  (back to the previous question)

End of input on stdin means the answers ran out: the worker stops without saving. Progress and
errors still go to stderr in the form of r2x.progress. Standard library only.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import IO

YES, NO = "y", "n"


class _Back:
    def __repr__(self):
        return "BACK"


BACK = _Back()            # the answer that means: back to the previous question


@dataclass
class Question:
    key: str                         # the field's key (dialogs.json), or a key of r2x's own
    text: str                        # the question, in the dialog's words
    kind: str                        # text number integer check choice shape radio bar yesno
    value: str = ""                  # what the dialog holds now (Enter keeps it)
    unit: str = ""
    choices: list[str] = field(default_factory=list)
    keep: bool = True                # whether Enter keeps the value (False: an answer is needed)
    frame: str = ""                  # the dialog's frame around the field, as the dialog shows it


# -- the wire -----------------------------------------------------------------------------------
def write(stream: IO[str], **message):
    stream.write(json.dumps(message, ensure_ascii=False) + "\n")
    stream.flush()


def question_message(q: Question) -> dict:
    return {"ask": asdict(q)}


def read_line(line: str) -> dict:
    data = json.loads(line)
    if not isinstance(data, dict) or len(data) != 1:
        raise ValueError(f"not a define message: {line[:80]!r}")
    return data
