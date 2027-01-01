"""Ephemeral MySQL integration test. Never targets a user's existing Compose project."""
import os
import secrets
import subprocess


def main():
    env = dict(os.environ, TESTHUB_MYSQL_PASSWORD=secrets.token_hex(20),
               TESTHUB_SECRET=secrets.token_hex(32), TESTHUB_PORT="0")
    command = ["docker", "compose", "-f", "compose.yaml", "-p", "check" + secrets.token_hex(8)]

    def run(*args):
        subprocess.run(command + list(args), env=env, check=True)

    try:
        run("up", "--build", "-d", "--wait", "--wait-timeout", "210")
        run("exec", "-T", "app", "python", "smoke_test.py")
        run("exec", "-T", "app", "python", "-m", "testhub.diagnose")
    except subprocess.CalledProcessError:
        subprocess.run(command + ["logs", "--tail", "60", "app"], env=env)
        raise
    finally:
        run("down", "--volumes")


if __name__ == "__main__":
    main()
