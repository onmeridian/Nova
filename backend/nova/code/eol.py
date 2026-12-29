"""Line-ending helpers shared by the agent (approval diffs) and the driver (writes)."""


def eol(text: str) -> str:
    """'crlf', 'lf', 'mixed' or 'none' for the line endings in text."""
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    if crlf and lf:
        return "mixed"
    return "crlf" if crlf else "lf" if lf else "none"


def to_crlf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\n", "\r\n")
