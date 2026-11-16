# ABOUTME: Turns the drafted notes and the author list into the markdown page the human reads
# ABOUTME: at the gate. Pure: state in, text out.


def render_page(notes: dict, authors: list[str]) -> str:
    lines = [f"# {notes['title']}", ""]
    lines += [f"- {b}" for b in notes["bullets"]]
    lines += ["", "Thanks to: " + ", ".join(authors)]
    return "\n".join(lines) + "\n"
