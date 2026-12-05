"""Run the official Tailscale CLI with no system or subnet routes."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import sleep
from urllib.request import urlopen

from private_run import IdentityError, main as transfer, tailnet_identity, workflow_identity


VERSION = "1.104.4"
UPSTREAM_SOURCE = "27047635f237d1f3e0b08c0f487674757f30d2f7"
LINUX_SHA256 = "624ea093d47d62cf56f17b8332d74b8decda4a1faa610ebc60a1de334b2b3dc9"
PROXY = "127.0.0.1:1089"


def install(root):
    programs = ("tailscale", "tailscaled")
    if sys.platform == "linux" and os.uname().machine == "x86_64":
        name = f"tailscale_{VERSION}_amd64"
        archive = root / "package.tgz"
        with urlopen(f"https://pkgs.tailscale.com/stable/{name}.tgz", timeout=30) as response, archive.open("wb") as dst:
            shutil.copyfileobj(response, dst)
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != LINUX_SHA256:
                raise ValueError("Official Tailscale archive digest mismatch")
        with tarfile.open(archive, "r:gz") as package:
            for program in programs:
                with package.extractfile(f"{name}/{program}") as source, (root / program).open("wb") as dst:
                    shutil.copyfileobj(source, dst)
                (root / program).chmod(0o700)
        return

    if sys.platform != "darwin" or os.uname().machine != "arm64":
        raise ValueError("Unexpected private runner platform")
    source = root / "upstream"
    source.mkdir()
    env = {k: v for k, v in os.environ.items() if k.startswith(("GITHUB_", "RUNNER_", "PATH", "HOME", "TMP"))}
    env.update(TS_USE_TOOLCHAIN="1")
    with (root / "install.log").open("w") as log:
        for args in (["git", "init", "-q"], ["git", "fetch", "--depth=1", "https://github.com/tailscale/tailscale.git",
                      UPSTREAM_SOURCE], ["git", "checkout", "-q", "--detach", UPSTREAM_SOURCE]):
            subprocess.run(args, cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=50)
        for program in programs:
            subprocess.run(["./build_dist.sh", "-o", str(root / program), f"./cmd/{program}"],
                           cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=180)


def authenticate(client, root, token):
    client_id = os.environ.get("TS_OAUTH_CLIENT_ID", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{5,120}", client_id):
        raise ValueError("Invalid OIDC client identifier")
    token_file = root / "oidc-token"
    token_file.write_text(token)
    try:
        result = subprocess.run([*client, "up", "--advertise-tags=tag:r60j-runner",
                                 "--accept-routes=false", "--accept-dns=false",
                                 "--hostname=r60j-private-runner", "--timeout=35s",
                                 f"--client-id={client_id}?preauthorized=true&ephemeral=true",
                                 f"--id-token=file:{token_file}"],
                                capture_output=True, text=True, timeout=45)
    finally:
        token_file.unlink(missing_ok=True)
    if result.returncode:
        output = result.stderr + result.stdout
        for secret in (token, client_id, os.environ.get("TS_AUDIENCE", "")):
            if secret:
                output = output.replace(secret, "[redacted]")
        output = re.sub(r'https?://\S+|tskey-[A-Za-z0-9_-]+|eyJ[A-Za-z0-9_.-]+', '[redacted]', output)
        for line in output.splitlines():
            if re.search(r"exchange|unauthori[sz]ed|invalid|permission|backend error|http status|denied|failed",
                         line, flags=re.I):
                print("Tailscale:", line[:250], file=sys.stderr)
        raise ValueError("Tailscale workload enrollment failed")


def main():
    os.umask(0o077)
    # Establish repository/branch trust first. Mint the enrollment JWT after
    # fetching the tool so the GitHub token lifetime is available for login.
    workflow_identity()
    with TemporaryDirectory(prefix="r60j-ts-") as folder:
        root = Path(folder)
        install(root)
        control = str(root / "socket")
        client = [str(root / "tailscale"), "--socket", control]
        daemon_environment = {"PATH": os.environ["PATH"], "HOME": str(root)}
        with (root / "daemon.log").open("w") as log:
            daemon = subprocess.Popen([str(root / "tailscaled"), f"--socket={control}", "--state=mem:",
                                       "--tun=userspace-networking", f"--socks5-server={PROXY}"],
                                      env=daemon_environment, stdout=log, stderr=subprocess.STDOUT)
            try:
                for _ in range(30):
                    if Path(control).exists():
                        break
                    if daemon.poll() is not None:
                        raise ValueError("Isolated Tailscale daemon exited during startup")
                    sleep(0.5)
                else:
                    raise ValueError("Isolated Tailscale daemon socket did not become ready")
                _, token = workflow_identity(with_token=True)
                authenticate(client, root, token)
                os.environ["PATH"] = str(root) + os.pathsep + os.environ["PATH"]
                os.environ["R60J_TAILSCALE_SOCKET"] = control
                os.environ["R60J_TAILSCALE_PROXY"] = PROXY
                tailnet_identity()
                if sys.argv[1:] == ["--identity-only"]:
                    print("Tailscale OIDC exchange passed with the exact runner tag. System and subnet routes stayed disabled.")
                    return 0
                return transfer()
            finally:
                try:
                    subprocess.run([*client, "logout"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
                except subprocess.TimeoutExpired:
                    pass
                if daemon.poll() is None:
                    daemon.terminate()
                    try:
                        daemon.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        daemon.kill()
                        daemon.wait()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except IdentityError as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("R60j isolated Tailscale setup or verification failed.", file=sys.stderr)
        raise SystemExit(1)
