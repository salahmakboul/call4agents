"""EXPERIMENTAL test stand-in for one approver. Runs as that approver's OS user; only this user can read the key.

    approver.py keygen KEYFILE    makes an Ed25519 key (mode 0600) and prints the public key
    approver.py sign KEYFILE      reads a JSON list of texts on stdin, prints a JSON list of signatures

It signs whatever the test sends, including wrong names and wrong answers: the test is about what the gate accepts.
A real approver tool must show the call to the person and sign only after that person's own action.
"""
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

NAMESPACE = "c4a-two-approvers-test"
SSH_KEYGEN = "/usr/bin/ssh-keygen" if os.path.exists("/usr/bin/ssh-keygen") else shutil.which("ssh-keygen")


def sign(key: Path, text: str) -> str:
    cmd = [SSH_KEYGEN, "-q", "-Y", "sign", "-f", str(key), "-n", NAMESPACE]
    done = subprocess.run(cmd, input=text.encode(), capture_output=True, timeout=20)
    if done.returncode:
        raise RuntimeError(f"ssh-keygen exited {done.returncode}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode("ascii")


def main() -> int:
    action, key = sys.argv[1], Path(sys.argv[2])
    if action == "keygen":
        os.umask(0o077)
        key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.run([SSH_KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(key)], check=True, timeout=20,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        os.chmod(key.parent, 0o700)
        os.chmod(key, 0o600)                # a default ACL on /home replaces the umask, so set both modes explicitly
        print(" ".join(Path(f"{key}.pub").read_text(encoding="ascii").split()[:2]))
        return 0
    texts = json.load(sys.stdin)
    with ThreadPoolExecutor(8) as pool:
        print(json.dumps(list(pool.map(lambda t: sign(key, t), texts))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
