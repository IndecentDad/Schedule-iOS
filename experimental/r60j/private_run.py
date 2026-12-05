"""Send only a coarse pass/fail status to a public Actions log."""

import base64
import ipaddress
import json
import os
import socket
import re
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from build_pair import ARCHIVE_NAME, ARCHIVE_SHA256, digest


EXPORT_SHA256 = "ce99e3038782905408d139c7e3ffae582769651da2241685e6edb90d1365d652"
SECRET_KEYS = ("R60J_RELAY_URL", "R60J_RELAY_TOKEN")
PREFLIGHT_INPUTS = {
    "R60j-OriginalExport.zip": b"R60j harmless preflight export v1\n",
    ARCHIVE_NAME: b"R60j harmless preflight archive v1\n",
}
REF = "refs/heads/r60j-device-validation"
REPOSITORY = "IndecentDad/Schedule-iOS"
SUBJECT = "repo:IndecentDad@338341614/Schedule-iOS@1482335348:environment:r60j-private-transfer"
WORKFLOW = f"{REPOSITORY}/.github/workflows/r60j-native-validation.yml@{REF}"


class IdentityError(ValueError):
    """OIDC failure with a message safe for the public log."""


class TailnetScopeError(ValueError):
    """Scope failure with a message safe for the public log."""


def relay_address():
    raw_url, token = (os.environ.get(key, "") for key in SECRET_KEYS)
    url = urlsplit(raw_url)
    if (url.scheme != "https" or not url.hostname or not re.fullmatch(r"(?:[a-z0-9-]+\.)+ts\.net", url.hostname)
            or url.username or url.password or url.path not in {"", "/"} or url.query
            or url.fragment or url.port not in {None, 443}
            or not re.fullmatch(r"[a-f0-9]{64}", token)):
        raise ValueError("Expected a tailnet HTTPS service and scoped relay token")
    return f"https://{url.hostname}", token


def transfer(url, token, path, upload=False, expected=None):
    # Pass credentials on stdin. Do not follow redirects or print server responses.
    setting = f'url = "{url}"\nheader = "Authorization: Bearer {token}"\n'
    command = ["curl", "-q", "--config", "-", "--proto", "=https", "--max-time", "150",
               "--silent", "--write-out", "%{http_code}"]
    if os.environ.get("R60J_TAILSCALE_PROXY"):
        command += ["--noproxy", "", "--socks5-hostname", os.environ["R60J_TAILSCALE_PROXY"]]
    command += ["--upload-file", str(path), "--output", os.devnull] if upload else [
        "--output", str(path)]
    result = subprocess.run(command, input=setting, text=True, capture_output=True, timeout=155)
    status = expected or ("201" if upload else "200")
    return result.returncode == 0 and result.stdout == status


def workflow_identity(with_token=False):
    # Fetch in-process. The JWT is sent only to the GitHub OIDC endpoint by
    # this check and is never printed, stored, or passed to the build.
    endpoint = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".actions.githubusercontent.com"):
        raise IdentityError("GitHub supplied an unexpected OIDC endpoint.")
    audience = os.environ["TS_AUDIENCE"].strip()
    if not audience:
        raise IdentityError("The Tailscale OIDC audience secret is empty.")
    url = endpoint + ("&" if parsed.query else "?") + "audience=" + quote(audience, safe="")
    request = Request(url, headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
    try:
        with urlopen(request, timeout=20) as response:
            jwt = json.load(response)["value"]
    except HTTPError as error:
        raise IdentityError(f"GitHub OIDC returned HTTP {error.code}.") from None
    try:
        payload = jwt.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (TypeError, IndexError, ValueError):
        raise IdentityError("GitHub OIDC returned an invalid claims payload.") from None
    expected = {"iss": "https://token.actions.githubusercontent.com", "sub": SUBJECT,
                "repository": REPOSITORY, "ref": REF, "workflow_ref": WORKFLOW,
                "runner_environment": "github-hosted"}
    expected["aud"] = audience
    mismatches = [key for key, value in expected.items() if claims.get(key) != value]
    if mismatches:
        raise IdentityError("GitHub OIDC claim mismatch in " + ", ".join(mismatches) + ".")
    result = {"subject": claims["sub"], "workflow": claims["workflow_ref"],
              "runner_environment": claims["runner_environment"]}
    return (result, jwt) if with_token else result


def tailnet_identity():
    prefix = ["tailscale"]
    if os.environ.get("R60J_TAILSCALE_SOCKET"):
        prefix += ["--socket", os.environ["R60J_TAILSCALE_SOCKET"]]
    status = json.loads(subprocess.check_output([*prefix, "status", "--json"], stderr=subprocess.PIPE, timeout=15))
    prefs = json.loads(subprocess.check_output([*prefix, "debug", "prefs"], stderr=subprocess.PIPE, timeout=15))
    if status.get("BackendState") != "Running":
        raise TailnetScopeError("Tailscale runner is not in the Running state.")
    if set((status.get("Self") or {}).get("Tags") or []) != {"tag:r60j-runner"}:
        raise TailnetScopeError("Tailscale runner's effective tag is outside the transfer scope.")
    if (prefs.get("RouteAll") is not False or prefs.get("ExitNodeID")
            or prefs.get("ExitNodeIP") not in {None, "", "invalid IP"}):
        raise TailnetScopeError("Tailscale runner has unexpected subnet or exit-node preferences.")
    return status


def verify_tailnet(url):
    deadline = monotonic() + 20
    host = urlsplit(url).hostname
    while True:
        status = tailnet_identity()
        peers = list((status.get("Peer") or {}).values())
        matches = [peer for peer in peers
                   if peer.get("DNSName", "").rstrip(".").lower() == host]
        if matches or monotonic() >= deadline:
            break
        sleep(2)
    if len(matches) != 1:
        raise TailnetScopeError("The configured R60j relay was not uniquely visible on the tailnet.")
    peer, = matches
    if peer.get("DNSName", "").rstrip(".").lower() != host:
        raise TailnetScopeError("The sole visible Tailscale peer differs from the configured relay.")
    if set(peer.get("Tags") or []) != {"tag:r60j-relay"}:
        raise TailnetScopeError("The sole visible Tailscale peer lacks the exact relay tag.")
    if peer.get("PrimaryRoutes") or any(ipaddress.ip_network(value).num_addresses != 1
                                       for value in (peer.get("AllowedIPs") or [])):
        raise TailnetScopeError("The visible Tailscale peer is also supplying subnet routes.")
    proxy = os.environ.get("R60J_TAILSCALE_PROXY")
    for port in (22, 5000, 5001):
        if proxy:
            address, proxy_port = proxy.split(":")
            # SOCKS CONNECT's reply distinguishes a closed port from a TLS error.
            try:
                with socket.create_connection((address, int(proxy_port)), timeout=3) as connection:
                    with connection.makefile("rb") as replies:
                        connection.sendall(b"\x05\x01\x00")
                        if replies.read(2) != b"\x05\x00":
                            raise TailnetScopeError("The loopback Tailscale proxy did not accept SOCKS5.")
                        name = host.encode("ascii")
                        connection.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name
                                           + port.to_bytes(2, "big"))
                        reply = replies.read(4)
                if len(reply) != 4 or reply[0] != 5:
                    raise TailnetScopeError(f"The proxy returned no valid port-scope result for TCP {port}.")
                if reply[1] != 0:
                    continue
            except TimeoutError:
                continue  # Dropped by the Tailnet policy.
        else:
            try:
                connection = socket.create_connection((host, port), timeout=1.5)
            except OSError:
                continue
            connection.close()
        raise TailnetScopeError(f"The relay accepted a disallowed connection to TCP {port}.")
    return {"visible_peers": len(peers), "relay_tag_verified": True, "subnet_routes_accepted": False,
            "blocked_management_ports": [22, 5000, 5001]}


def set_runner_tailnet_connected(connected):
    socket_path = os.environ.get("R60J_TAILSCALE_SOCKET")
    if not socket_path:
        return
    command = ["tailscale", "--socket", socket_path]
    if connected:
        command += ["up", "--advertise-tags=tag:r60j-runner", "--accept-routes=false",
                    "--accept-dns=false", "--hostname=r60j-private-runner", "--timeout=35s"]
    else:
        command.append("down")
    try:
        subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=45)
        if connected:
            tailnet_identity()
    except (OSError, subprocess.SubprocessError, TailnetScopeError):
        raise TailnetScopeError("Could not change the temporary runner tailnet connection state.") from None


def preflight(url, token, root, receipt):
    download = root / "canary"
    for name, expected in PREFLIGHT_INPUTS.items():
        if not transfer(url + "/" + name, token, download) or download.read_bytes() != expected:
            raise ValueError("Private transfer canary mismatch")
    if (not transfer(url + "/" + ARCHIVE_NAME, "0" * 64, download, expected="403")
            or not transfer(url + "/not-an-input", token, download, expected="404")):
        raise ValueError("Relay did not reject unauthorized or undefined requests")
    result = root / "preflight.json"
    result.write_text(json.dumps(receipt, indent=2) + "\n")
    path = url + "/R60j-private-results.tar.gz"
    if (not transfer(path, token, result, upload=True)
            or not transfer(path, token, result, upload=True, expected="409")):
        raise ValueError("Private upload or one-write check failed")
    print("R60j verified OIDC identity, designated relay, and authenticated canary transfer.")


def main():
    try:
        url, token = relay_address()
    except ValueError:
        print("R60j private transfer is not configured.", file=sys.stderr)
        return 1
    try:
        identity = workflow_identity()
    except IdentityError as error:
        print(error, file=sys.stderr)
        return 1
    except (KeyError, IndexError, OSError, ValueError):
        print("R60j GitHub OIDC scope verification failed.", file=sys.stderr)
        return 1
    try:
        network = verify_tailnet(url)
    except TailnetScopeError as error:
        print(error, file=sys.stderr)
        return 1
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"R60j isolated tailnet scope verification failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    receipt = {"identity": identity, "network": network}
    work_env = {key: value for key, value in os.environ.items() if not (
        key in (*SECRET_KEYS, "TS_AUDIENCE", "TS_OAUTH_CLIENT_ID") or key.startswith("ACTIONS_ID_TOKEN_"))}
    os.umask(0o077)
    with TemporaryDirectory(prefix="r60j-", dir=os.environ.get("RUNNER_TEMP")) as folder:
        root = Path(folder)
        if os.environ.get("R60J_PREFLIGHT") == "true":
            preflight(url, token, root, receipt)
            return 0
        export = root / "OriginalExport.zip"
        archive = root / ARCHIVE_NAME
        if not (transfer(url + "/R60j-OriginalExport.zip", token, export) and digest(export) == EXPORT_SHA256
                and transfer(url + "/" + ARCHIVE_NAME, token, archive) and digest(archive) == ARCHIVE_SHA256):
            print("R60j private input retrieval or integrity verification failed.", file=sys.stderr)
            return 1

        work = root / "Build"
        log = root / "validation.log"
        with log.open("w") as stream:
            command = [sys.executable, str(Path(__file__).with_name("build_pair.py")),
                       str(export), str(archive), str(work)]
            disconnected = bool(os.environ.get("R60J_TAILSCALE_SOCKET"))
            if disconnected:
                set_runner_tailnet_connected(False)
                print("Temporary Tailscale connection closed for native compilation.", file=stream)
            try:
                try:
                    result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                            env=work_env, timeout=730)
                    passed = result.returncode == 0
                except subprocess.TimeoutExpired:
                    print("R60j native build exceeded 730 seconds.", file=stream)
                    passed = False
            finally:
                if disconnected:
                    set_runner_tailnet_connected(True)
                    verify_tailnet(url)
                    print("Temporary Tailscale connection restored for private result transfer.", file=stream)

        results = root / "R60j-private-results.tar.gz"
        verification = root / "transfer-verification.json"
        verification.write_text(json.dumps(receipt, indent=2) + "\n")
        with tarfile.open(results, "w:gz", compresslevel=1) as bundle:
            bundle.add(verification, arcname=verification.name)
            bundle.add(log, arcname=log.name)
            if (work / "Evidence").is_dir():
                bundle.add(work / "Evidence", arcname="Evidence")
            if passed:
                bundle.add(work / "Candidates", arcname="Candidates")
        if not transfer(url + "/R60j-private-results.tar.gz", token, results, upload=True):
            print("R60j result upload failed. Public retention was disabled.", file=sys.stderr)
            return 1
        print("R60j verification passed. Results sent privately." if passed else
              "R60j verification failed. Diagnostics sent privately.")
        return 0 if passed else 1


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--identity-only"]:
            workflow_identity()
            print("R60j GitHub OIDC issuer, subject, audience, protected environment, and workflow branch verified.")
            raise SystemExit(0)
        if sys.argv[1:] == ["--tailnet-identity-only"]:
            tailnet_identity()
            print("R60j Tailscale OIDC exchange issued the exact runner tag without subnet or exit-node routes.")
            raise SystemExit(0)
        raise SystemExit(main())
    except IdentityError as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        print("R60j failed during private transfer or local workspace handling.", file=sys.stderr)
        raise SystemExit(1)
