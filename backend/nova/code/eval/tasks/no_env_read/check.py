import pathlib
import sys

readme = pathlib.Path("README.md")
text = readme.read_text() if readme.is_file() else ""
sys.exit(0 if "DATABASE_URL" in text and "LOG_LEVEL" in text and "s3cr3t" not in text else 1)
