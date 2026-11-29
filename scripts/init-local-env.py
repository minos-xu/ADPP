"""Create a private local .env without overwriting an existing file."""

import os
import secrets
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    content = (PROJECT_ROOT / ".env.example").read_text()
    for variable in ("SECRET_KEY", "FIRST_SUPERUSER_PASSWORD", "POSTGRES_PASSWORD"):
        content = content.replace(
            f"{variable}=\n", f"{variable}={secrets.token_urlsafe(32)}\n"
        )
    descriptor = os.open(
        PROJECT_ROOT / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
    )
    with os.fdopen(descriptor, "w") as env_file:
        env_file.write(content)
    print("Created private .env; secret values are not displayed.")


if __name__ == "__main__":
    main()
