import sys

from text_utils import shout, slugify

cases = {"  Hello, World!  ": "hello-world", "a--b": "a-b", "Nova Code 2": "nova-code-2", "***": ""}
sys.exit(0 if all(slugify(k) == v for k, v in cases.items()) and shout("hi") == "HI!" else 1)
