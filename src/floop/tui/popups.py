# ABOUTME: The TUI's popups: the gate answer form built from the gate's schema, the confirmation
# ABOUTME: used by resume and delete, the overview's filters and the key help.
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, RadioButton, RadioSet, Select, Static

from floop.file_open import editor_command
from floop.gate_form import FormField, resolve_empty, visible_fields

# A text field shows the newlines an editor wrote as this mark; they become newlines again in
# the answer.
NEWLINE_MARK = "⏎"


class FilePickerScreen(ModalScreen[Path | None]):
    """The files of a tab or a gate: enter picks one, esc closes."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, files: list[tuple[str, Path]]) -> None:
        super().__init__(id="picker")
        self.files = files

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog") as dialog:
            dialog.border_title = "Open file"
            yield OptionList(*[label for label, _ in self.files], id="picker-files")
            yield Static("Open: enter | Close: esc", classes="hint")

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(self.files[event.option_index][1])


class AnswerScreen(ModalScreen[dict[str, str] | None]):
    """The answer form: a radio set per choice field, an input per text field. For a union
    schema only the fields of the chosen decision show. Enter answers, esc closes; ctrl+e edits
    the focused (or first) text field in $EDITOR. `on_close` gets every typed value (hidden
    fields too) when the form closes or answers, so the app can keep a draft."""

    BINDINGS = [
        Binding("enter", "answer", "Answer", priority=True),
        Binding("escape", "close", "Close"),
        # Priority: an Input binds ctrl+e itself (cursor to the end of the line).
        Binding("ctrl+e", "editor", "Editor", priority=True),
        Binding("ctrl+o", "open_file", "Open file", priority=True),
    ]

    def __init__(
        self,
        title: str,
        fields: list[FormField],
        footnote: str,
        artifacts: list[tuple[str, Path]] | None = None,
        initial: dict[str, str] | None = None,
        on_close: Callable[[dict[str, str]], None] | None = None,
    ) -> None:
        super().__init__(id="answer")
        self.title_text = title
        self.fields = fields
        self.footnote = footnote
        self.artifacts = artifacts or []
        self.initial = initial or {}
        self.on_close = on_close
        self._ready = False
        kinds: dict[str, set[str]] = {}
        for f in fields:
            kinds.setdefault(f.name, set()).add(f.kind)
        self._mixed = {name for name, k in kinds.items() if len(k) > 1}

    def _slot(self, f: FormField) -> str:
        """The widget id of a field. A name with two kinds gets one widget per kind; the fields
        of one name and kind share a widget (their label and placeholder follow the decision)."""
        return f"{f.name}-{f.kind}" if f.name in self._mixed else f.name

    def _slots(self) -> dict[str, list[FormField]]:
        slots: dict[str, list[FormField]] = {}
        for f in self.fields:
            slots.setdefault(self._slot(f), []).append(f)
        return slots

    def _shown(self, group: list[FormField], decision: str) -> FormField | None:
        return next(iter(visible_fields(group, decision)), None)

    def _label(self, f: FormField) -> str:
        return f"{f.name} *" if f.required and f.kind == "text" else f.name

    @staticmethod
    def _placeholder(f: FormField) -> str:
        return f"default: {f.default}" if f.default not in (None, "") else ""

    def _selected(self, f: FormField) -> str:
        if self.initial.get(f.name) in f.choices:
            return self.initial[f.name]
        return f.default if f.default in f.choices else f.choices[0]

    def _decision(self) -> str:
        """The chosen decision of a union form; empty for a flat form."""
        if not any(f.when for f in self.fields):
            return ""
        if not self._ready:
            return self._selected(self.fields[0])
        button = self.query_one(f"#field-{self._slot(self.fields[0])}", RadioSet).pressed_button
        return str(button.label) if button else ""

    def compose(self) -> ComposeResult:
        decision = self._decision()
        with Vertical(id="dialog") as dialog:
            dialog.border_title = self.title_text
            for slot, group in self._slots().items():
                shown = self._shown(group, decision)
                f = shown or group[0]
                with Horizontal(classes="field", id=f"row-{slot}") as row:
                    row.display = shown is not None
                    yield Label(self._label(f), id=f"label-{slot}", classes="field-name")
                    if f.kind == "choice":
                        selected = self._selected(f)
                        with RadioSet(id=f"field-{slot}"):
                            for choice in f.choices:
                                yield RadioButton(choice, value=choice == selected)
                    else:
                        initial = self.initial.get(f.name, "")
                        if f.name in self._mixed and any(
                            initial in g.choices for g in self.fields if g.name == f.name
                        ):
                            initial = ""  # a choice value never fills a text field
                        yield Input(initial, placeholder=self._placeholder(f), id=f"field-{slot}")
            yield Static(self.footnote, id="footnote")
            yield Static(self._hint(decision), id="hint", classes="hint")

    def _hint(self, decision: str) -> str:
        shown = visible_fields(self.fields, decision)
        hints = ["Answer: enter", "Next field: tab"]
        if any(f.kind == "text" for f in shown):
            hints.append(f"Editor ({Path(editor_command()[0]).name}): ctrl+e")
        if any(f.required and f.kind == "text" for f in shown):
            hints.append("* required")
        if self.artifacts:
            hints.append("Open file: ctrl+o")
        return " | ".join([*hints, "Close: esc"])

    def _visible_inputs(self) -> list[Input]:
        decision = self._decision()
        shown = {slot for slot, g in self._slots().items() if self._shown(g, decision)}
        return [i for i in self.query(Input) if str(i.id).removeprefix("field-") in shown]

    def on_mount(self) -> None:
        self._ready = True
        texts = self._visible_inputs()
        (texts[0] if texts else self.query(RadioSet).first()).focus()

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        if (
            not any(f.when for f in self.fields)
            or event.radio_set.id != f"field-{self._slot(self.fields[0])}"
        ):
            return
        decision = self._decision()
        for slot, group in self._slots().items():
            f = self._shown(group, decision)
            self.query_one(f"#row-{slot}").display = f is not None
            if f is None:
                continue
            self.query_one(f"#label-{slot}", Label).update(self._label(f))
            if f.kind == "text":
                self.query_one(f"#field-{slot}", Input).placeholder = self._placeholder(f)
        self.query_one("#hint", Static).update(self._hint(decision))

    def all_values(self) -> dict[str, str]:
        """Every field's raw value, hidden fields too."""
        return {f.name: self._value(f) for f in self.fields}

    def _value(self, f: FormField) -> str:
        widget = self.query_one(f"#field-{self._slot(f)}")
        if isinstance(widget, RadioSet):
            button = widget.pressed_button
            return str(button.label) if button else ""
        return widget.value.replace(NEWLINE_MARK, "\n")

    def _resolved(self) -> tuple[dict[str, str], list[str]]:
        fields = visible_fields(self.fields, self._decision())
        return resolve_empty(fields, {f.name: self._value(f) for f in fields})

    def values(self) -> dict[str, str]:
        """The visible fields: an empty optional text field is left out (its default applies)."""
        return self._resolved()[0]

    def action_answer(self) -> None:
        values, missing = self._resolved()
        if missing:
            self.notify(f"{', '.join(missing)} is required", severity="error")
            return
        if self.on_close:
            self.on_close(self.all_values())
        self.dismiss(values)

    def action_close(self) -> None:
        if self.on_close:
            self.on_close(self.all_values())
        self.dismiss(None)

    def action_open_file(self) -> None:
        if self.artifacts:
            self.app.pick_file_to_open(self.artifacts)

    def action_editor(self) -> None:
        focused = self.focused if isinstance(self.focused, Input) else None
        inputs = self._visible_inputs()
        field = focused or (inputs[0] if inputs else None)
        if field is None:
            return
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "answer.md"
            path.write_text(field.value.replace(NEWLINE_MARK, "\n"))
            editor = editor_command()
            failed = None
            with self.app.suspend():
                # Caught inside: an exception leaving `suspend` would not resume the TUI.
                try:
                    subprocess.run([*editor, str(path)])
                except OSError as exc:
                    failed = exc
            if failed is not None:
                self.notify(f"cannot start the editor {editor[0]}: {failed}", severity="error")
                return
            field.value = path.read_text().rstrip("\n").replace("\n", NEWLINE_MARK)


class ConfirmScreen(ModalScreen[bool]):
    """A yes/no popup: enter confirms, esc cancels."""

    BINDINGS = [
        Binding("enter", "dismiss(True)", "Confirm", priority=True),
        Binding("escape", "dismiss(False)", "Cancel"),
    ]

    def __init__(self, title: str, message: str) -> None:
        super().__init__(id="confirm")
        self.title_text = title
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog") as dialog:
            dialog.border_title = self.title_text
            yield Static(self.message, id="message")
            yield Static("Confirm: enter | Cancel: esc", classes="hint")

    def set_message(self, message: str) -> None:
        """Show another message; nothing once the popup is closed."""
        self.message = message
        if self.is_attached:
            self.query_one("#message", Static).update(message)


ALL = "all"


class FilterScreen(ModalScreen[tuple[str, str, str] | None]):
    """Flow, status and age for All runs. Enter applies, esc closes."""

    BINDINGS = [
        Binding("enter", "apply", "Apply", priority=True),
        Binding("escape", "dismiss(None)", "Close"),
    ]

    def __init__(
        self,
        flows: list[str],
        statuses: list[str],
        ages: list[str],
        current: tuple[str, str, str],
    ) -> None:
        super().__init__(id="filter")
        self.options = (flows, statuses, ages)
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog") as dialog:
            dialog.border_title = "Filter all runs"
            for name, options, value in zip(
                ("flow", "status", "age"), self.options, self.current, strict=True
            ):
                with Horizontal(classes="field"):
                    yield Label(name, classes="field-name")
                    yield Select([(o, o) for o in options], value=value, allow_blank=False, id=name)
            yield Static("Apply: enter | Next field: tab | Close: esc", classes="hint")

    def action_apply(self) -> None:
        names = ("flow", "status", "age")
        self.dismiss(tuple(str(self.query_one(f"#{n}", Select).value) for n in names))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # Let an open Select take enter itself.
        if action == "apply" and any(s.expanded for s in self.query(Select)):
            return False
        return True


HELP = """\
←/→          Needs attention / All runs
↑/↓          move
a            answer the gate of a waiting run (ctrl+o in the form: open its files)
r            resume a failed or dead run, wake an asleep one
d            delete a run
w            next waiting run
z            sleep the selected running run
Z / W        sleep every running run / wake every asleep one
/            search (alias, run id, flow, node); esc clears
f            filter all runs by flow, status, age
s / S        sort all runs: next column / reverse
enter        open the run's screen
?            this help
q            quit

On a run's screen
↑/↓          node (◆ run: its log, artifacts and state)
←/→          the node's tabs: gate, trace, commands, state, files
[ / ]        round of the node
enter        expand the commands' output
t            the left pane: graph / timeline (its lines pick node and round)
o            open a file of the files or gate tab (text: editor, read-only; else the opener)
g            the graph in the browser, the node highlighted
w            the next waiting run's screen
z            sleep this run
esc          back to the overview

Answering, resuming, deleting, sleep and wake start a floop
command in the background; the TUI never runs a flow itself."""


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape,question_mark,q", "dismiss(None)", "Close")]

    def __init__(self) -> None:
        super().__init__(id="help")

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog") as dialog:
            dialog.border_title = "Keys"
            yield Static(HELP)
            yield Static("Close: esc", classes="hint")
