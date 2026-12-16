"""SWAS WebUI. Spawn children must not initialize the supervisor."""

from alasio.backport.patch import patch_startup

patch_startup()


def web_backend(args):
    """Bind the detached submit button in the pinned Alasio 2.0.8 login component."""
    import gzip
    import hashlib

    from alasio.backend.app.frontend import SITE, FrontendBody
    from alasio.backend.entry import backend_entry

    # Only adapt the known build in this backend process, after the upstream
    # manifest check. Never rewrite the installed wheel or the auth handlers.
    login_sha256 = "fb26efbe0ccaef5eb0185584585a6f68d79d47b2697d0a59c7a879726f5b15b0"
    prepare = SITE._prepare

    def prepare_page(path, record):
        response = prepare(path, record)
        if not isinstance(response, FrontendBody) or not path.startswith("_app/immutable/nodes/"):
            return response
        js = gzip.decompress(response.body) if response.encoding == "gzip" else response.body
        if hashlib.sha256(js).hexdigest() != login_sha256:
            return response
        # Use native HTML form ownership. Click and Enter share the existing
        # submit handler and its in-flight guard, including on invalid passwords.
        js = js.replace(b"<form>", b'<form id="swas-login">', 1)
        js = js.replace(b"type:`submit`", b"type:`submit`,form:`swas-login`", 1)
        return FrontendBody(
            body=js,
            encoding="",
            media_type=response.media_type,
            csp=response.csp,
            digest=hashlib.sha1(js).hexdigest(),
        )

    SITE._prepare = prepare_page
    backend_entry(args)


def check_offline(root):
    import secrets

    import msgspec
    from alasio.backend.auth.password import is_weak_password
    from alasio.deploy.config.model import DeployModel

    file = root / "config/deploy.yaml"
    file.parent.mkdir(exist_ok=True)
    template = root / "deploy.localhost.yaml"
    source = file if file.exists() else template
    # Validate before the host can silently repair missing keys with unsafe defaults.
    cfg = msgspec.yaml.decode(source.read_bytes(), type=DeployModel)
    if (
        cfg.Adb.AutoConnect
        or cfg.Adb.ReplaceAdb
        or cfg.Adb.InstallUiautomator2
        or cfg.Ocr.UseOcrServer
        or cfg.Ocr.StartOcrServer
        or cfg.Misc.DiscordRichPresence
        or cfg.Update.AutoUpdate
        or cfg.Update.AutoRestartTime is not None
        or cfg.RemoteAccess.EnableRemoteAccess
        or cfg.Backend.Host != "127.0.0.1"
    ):
        raise SystemExit("Offline policy rejected config/deploy.yaml. See README.md.")
    if source == template:
        cfg.Backend.Password = secrets.token_urlsafe(24)
        with file.open("xb") as dest:
            dest.write(msgspec.yaml.encode(cfg))
    if is_weak_password(cfg.Backend.Password or ""):
        raise SystemExit("Set Backend.Password in config/deploy.yaml. See README.md.")
    print("SWAS WebUI / Backend.Password in config/deploy.yaml", flush=True)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    from alasio.backend.backend import BackendWithSupervisor

    supervisor = BackendWithSupervisor().multiprocessing_freeze_support()
    supervisor.backend_entry = web_backend
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", type=int, help="Loopback port (default 22267)")
    port = parser.parse_args().port
    if port is not None and not 1 <= port <= 65535:
        parser.error("Port must be in range 1..65535")
    root = Path(__file__).resolve().parent
    check_offline(root)
    supervisor.run_gui(root=str(root), args=["--host", "127.0.0.1"])
