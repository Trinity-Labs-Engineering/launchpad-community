"""Small exec helper: acquire a controlling PTY without preexec_fn in the server."""
import fcntl
import os
import termios
import sys


if __name__ == "__main__":
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    if len(sys.argv) > 1:
        os.execv(sys.argv[1], sys.argv[1:])
    if os.environ.get("ARTEMIS_TERMINAL_COMMAND"):
        os.execv(
            "/bin/bash",
            [
                "bash",
                "--noprofile",
                "--norc",
                "-c",
                'bash "$ARTEMIS_TERMINAL_COMMAND"; status=$?; [ "$status" != 130 ] || exit 130; '
                'printf "\\nArtemis exited with status %s. An interactive shell is now available.\\n" "$status"; '
                "exec /bin/bash -i",
            ],
        )
    os.execv("/bin/bash", ["bash", "-i"])
