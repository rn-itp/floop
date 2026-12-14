# ABOUTME: Unit tests for floop-dev's two gate schemas: which fields each decision shows and what
# ABOUTME: `respond --set` accepts, on the real schemas from the flow.
import pytest

from floop.gate import AnswerError, parse_set_args
from floop.gate_form import FormField, form_fields, visible_fields

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

flow = flow_module("flow", "floop_dev")
GATES = [flow.HumanPlan, flow.HumanCheck]


@pytest.mark.parametrize("schema", GATES)
def test_each_decision_shows_a_note_only_where_a_step_reads_it(schema):
    fields = form_fields(schema)
    assert [f.name for f in visible_fields(fields, "approve")] == ["decision"]
    assert visible_fields(fields, "iterate")[1:] == [
        FormField("note", "text", (), None, True, ("iterate",))
    ]
    assert visible_fields(fields, "abort")[1:] == [
        FormField("note", "text", (), "", False, ("abort",))
    ]


@pytest.mark.parametrize("schema", GATES)
def test_set_refuses_a_note_on_approve(schema):
    with pytest.raises(AnswerError, match="field 'note' is not for decision=approve"):
        parse_set_args(["decision=approve", "note=x"], schema)


@pytest.mark.parametrize("schema", GATES)
def test_set_requires_a_note_on_iterate_and_allows_none_on_abort(schema):
    with pytest.raises(AnswerError, match="note is required for decision=iterate"):
        parse_set_args(["decision=iterate", "note="], schema)
    assert parse_set_args(["decision=abort"], schema) == {"decision": "abort"}


def test_the_human_check_no_longer_takes_reject():
    with pytest.raises(AnswerError, match="reject"):
        parse_set_args(["decision=reject", "note=x"], flow.HumanCheck)
