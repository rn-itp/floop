# ABOUTME: The TUI's popups: the gate answer form built from the gate's schema, the confirmation
# ABOUTME: used by resume and delete, the overview's filters and the key help.
import subprocess
import tempfile
from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, RadioButton, RadioSet, Select, Static

from floop.file_open import editor_command
from floop.gate_form import FormField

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
    """The answer form: a radio set per choice field, an input per text field. Enter answers,
    esc closes; ctrl+e edits the focused (or first) text field in $EDITOR."""

    BINDINGS = [
        Binding("enter", "answer", "Answer", priority=True),
        Binding("escape", "dismiss(None)", "Close"),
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
    ) -> None:
        super().__init__(id="answer")
        self.title_text = title
        self.fields = fields
        self.footnote = footnote
        self.artifacts = artifacts or []

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog") as dialog:
            dialog.border_title = self.title_text
            for f in self.fields:
                with Horizontal(classes="field"):
                    yield Label(f.name, classes="field-name")
                    if f.kind == "choice":
                        selected = f.default if f.default in f.choices else f.choices[0]
                        with RadioSet(id=f"field-{f.name}"):
                            for choice in f.choices:
                                yield RadioButton(choice, value=choice == selected)
                    else:
                        yield Input(f.default or "", id=f"field-{f.name}")
            yield Static(self.footnote, id="footnote")
            hints = ["Answer: enter", "Next field: tab"]
            if any(f.kind == "text" for f in self.fields):
                hints.append(f"Editor ({Path(editor_command()[0]).name}): ctrl+e")
            if self.artifacts:
                hints.append("Open file: ctrl+o")
            yield Static(" | ".join([*hints, "Close: esc"]), classes="hint")

    def on_mount(self) -> None:
        texts = list(self.query(Input))
        (texts[0] if texts else self.query(RadioSet).first()).focus()

    def values(self) -> dict[str, str]:
        values = {}
        for f in self.fields:
            widget = self.query_one(f"#field-{f.name}")
            if isinstance(widget, RadioSet):
                button = widget.pressed_button
                values[f.name] = str(button.label) if button else ""
            else:
                values[f.name] = widget.value.replace(NEWLINE_MARK, "\n")
        return values

    def action_answer(self) -> None:
        self.dismiss(self.values())

    def action_open_file(self) -> None:
        if self.artifacts:
            self.app.pick_file_to_open(self.artifacts)

    def action_editor(self) -> None:
        focused = self.focused if isinstance(self.focused, Input) else None
        field = focused or self.query(Input).first(None)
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
