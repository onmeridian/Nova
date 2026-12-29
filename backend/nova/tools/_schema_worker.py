"""Private JSON-lines worker. Never load application settings or resolve external resources."""
import json
import sys

from jsonschema import Draft7Validator, Draft202012Validator, FormatChecker
from referencing import Registry


def validate(request):
    schema, options = request
    # Registry() has no retrieval callback, including when following local pointers.
    dialect = schema.get("$schema", "") if isinstance(schema, dict) else ""
    validator_type = Draft7Validator if "/draft-07/" in dialect else Draft202012Validator
    validator_type.check_schema(schema)
    if options is None:
        return True
    value, formats, field = options
    validator = validator_type(
        schema, registry=Registry(), format_checker=FormatChecker() if formats else None
    )
    if field is not None:
        validator = validator.evolve(schema=schema["properties"][field])
    return validator.is_valid(value)


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = 256 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (min(soft, limit) if soft >= 0 else limit, hard))
    print("ready", flush=True)
    for line in sys.stdin.buffer:
        try:
            accepted = validate(json.loads(line))
        except Exception:
            accepted = False
        print("1" if accepted else "0", flush=True)
