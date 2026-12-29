import pathlib
import sys

import app
import report
import users

left = [p.name for p in pathlib.Path(".").glob("*.py") if "get_usr" in p.read_text()]
ok = not left and app.main() == "ada" and report.names([1, 2]) == ["ada", "linus"] and not hasattr(users, "get_usr")
sys.exit(0 if ok else 1)
