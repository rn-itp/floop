# ABOUTME: Integration test for a union gate schema on the real toy-union flow, real LangGraph and
# ABOUTME: SQLite: the gate interrupts, a resume answers it, and the node reads the variant.
import io

import pytest

from floop import db
from floop.config import load_config
from floop.discovery import find_flow
from floop.engine import continue_run, start_run, waiting_gate
from floop.gate import validate_answer
from floop.gate_form import form_fields

pytestmark = pytest.mark.integration


def test_union_gate_interrupts_and_resumes_with_the_variant(ff_home):
    config = load_config(ff_home)
    spec = find_flow(config, "toy-union")
    run_id, outcome = start_run(config, spec, spec.args_model(), io.StringIO())
    assert outcome.status == "waiting"
    assert outcome.gate["schema"] == "HumanCheck"

    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    _, schema = waiting_gate(config, run)
    assert [f.name for f in form_fields(schema)] == ["decision", "note", "hint", "note"]

    answer = validate_answer(schema, {"decision": "reject", "note": "shorter"})
    outcome = continue_run(config, run_id, io.StringIO(), answer.model_dump(mode="json"))
    assert outcome.status == "waiting"
    assert outcome.gate["message"] == "Toy union flow at round 2."
    artifact = config.home / "runs" / run_id / "artifacts" / "reject-r1.txt"
    assert artifact.read_text() == "note: shorter\nhint: none"

    outcome = continue_run(config, run_id, io.StringIO(), {"decision": "approve"})
    assert outcome.status == "done"


def test_union_gate_abort_with_an_optional_note_ends_the_run(ff_home):
    config = load_config(ff_home)
    spec = find_flow(config, "toy-union")
    run_id, _ = start_run(config, spec, spec.args_model(), io.StringIO())
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    _, schema = waiting_gate(config, run)
    answer = validate_answer(schema, {"decision": "abort"})
    outcome = continue_run(config, run_id, io.StringIO(), answer.model_dump(mode="json"))
    assert outcome.status == "done"
