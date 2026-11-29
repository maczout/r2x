"""The define worker's catalogue and its messages, without Wine."""
import io
import re
from pathlib import Path

import pytest

from r2x import ask, catalogue
from r2x.ask import Question
from r2x.catalogue import CatalogueError, parse_step

HERE = Path(__file__).parent
DIALOGS_TXT = HERE.parent / "docs" / "r2k-dialogs.txt"

# Each catalogue dialog's RT_DIALOG templates in r2k.exe (docs/r2k-dialogs.txt).
TEMPLATES = {"quick": [300, 302, 303, 304], "general": [120], "materials": [14],
             "section": [310], "long": [13], "trans": [13], "tendons": [13], "loads": [5],
             "units": [320], "factors": [320]}


def template_ids() -> dict[int, set[int]]:
    out, current = {}, None
    for line in DIALOGS_TXT.read_text(encoding="utf-8").splitlines():
        m = re.match(r"=== DIALOG (\d+) ", line)
        if m:
            current = out.setdefault(int(m.group(1)), set())
        elif current is not None and line.strip() and not line.startswith("#"):
            current.add(int(line.split()[0]))
    return out


# -- the catalogue ------------------------------------------------------------------------------
def test_every_control_is_in_the_dialogs_template():
    ids = template_ids()
    for d in catalogue.DIALOGS:
        pages = TEMPLATES[d.noun]
        for k, page in enumerate(d.pages):
            have = ids[pages[k] if len(pages) == len(d.pages) else pages[0]]
            for f in page.fields:
                used = [f.id, f.label, f.unit, f.unless, *(o.id for o in f.options)]
                missing = [c for c in used if c is not None and c not in have]
                assert not missing, f"{d.noun}.{f.key}: {missing} not in its template"
        if d.list:
            lc = d.list
            assert {lc.box, lc.name, lc.add, lc.modify, lc.delete} <= ids[pages[0]]


def test_catalogue_is_complete_and_consistent():
    assert catalogue.NOUNS == ("quick", "general", "materials", "section", "long", "trans",
                               "tendons", "loads", "units", "factors")
    for d in catalogue.DIALOGS:
        keys = [f.key for f in d.fields]
        assert len(keys) == len(set(keys)), d.noun
        assert all(f.kind in catalogue.KINDS for f in d.fields)
        assert (d.list is not None) == (d.kind == "list") and (d.item != "") == (d.kind == "list")
        if d.kind == "wizard":
            assert [p.title for p in d.pages] == [f"Quick Define - Step {i} of 4"
                                                   for i in range(1, 5)]
    # the menu commands of docs/dialogs.md
    assert {d.noun: d.menu for d in catalogue.DIALOGS} == {
        "quick": 150, "general": 103, "materials": 117, "section": 153, "long": 156,
        "trans": 154, "tendons": 5098, "loads": 152, "units": 321, "factors": 321}


def test_parse_step():
    s = parse_step(["Long", "ADD", "web"])
    assert (s.noun, s.action, s.name, s.words()) == ("long", "add", "web", ["long", "add", "web"])
    assert parse_step(["trans"]).action is None
    assert parse_step(["quick"]).words() == ["quick"]
    for words, msg in ((["beam"], "no dialog 'beam'"), ([], "define what"),
                       (["quick", "x"], "takes no more words"),
                       (["long", "remove", "x"], "use add, modify or delete"),
                       (["long", "add", "a", "b"], "quote a name")):
        with pytest.raises(CatalogueError, match=msg):
            parse_step(words)


def test_descriptions_say_what_is_set_not_where_in_response():
    """The object is the section or the file: no menu paths (Define > ..., Options > ...)."""
    for d in catalogue.DIALOGS:
        assert ">" not in d.summary and "Define" not in d.summary, d.noun
    for f in (catalogue.DIALOGS[0].fields):
        assert not f.question.startswith(("Top, ", "Bottom, ", "Stirrups, ")), f.key


# -- the wire -----------------------------------------------------------------------------------
def test_messages_are_one_json_object_a_line():
    out = io.StringIO()
    q = Question("fc", "Concrete Cylinder Strength", "number", "35.0", "MPa")
    ask.write(out, **ask.question_message(q))
    ask.write(out, say="Côté")
    first, second = out.getvalue().splitlines()
    assert ask.read_line(first) == {"ask": {"key": "fc", "text": "Concrete Cylinder Strength",
                                            "kind": "number", "value": "35.0", "unit": "MPa",
                                            "choices": [], "keep": True, "frame": ""}}
    assert ask.read_line(second) == {"say": "Côté"} and "Côté" in second     # not escaped
    for bad in ('["ask"]', '{"ask": 1, "say": 2}'):
        with pytest.raises(ValueError, match="not a define message"):
            ask.read_line(bad)


def test_ctrl_c_on_the_command_line_stops_without_a_traceback(monkeypatch, capsys):
    from r2x import cli

    def interrupted(a):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "cmd_health", interrupted)
    assert cli.main(["health"]) == 1
    assert "r2x: stopped (Ctrl+C)" in capsys.readouterr().err

