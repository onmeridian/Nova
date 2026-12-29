import sys

data = open("settings.py", "rb").read()
lines = data.split(b"\n")[:-1]
ok = b"DEFAULT_TIMEOUT = 60\r\n" in data and all(line.endswith(b"\r") for line in lines) and b"RETRIES = 3\r\n" in data
sys.exit(0 if ok else 1)
