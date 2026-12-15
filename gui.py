"""SWAS WebUI. Spawn children must not initialize the supervisor."""

from alasio.backport.patch import patch_startup

patch_startup()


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
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", type=int, help="Loopback port (default 22267)")
    port = parser.parse_args().port
    if port is not None and not 1 <= port <= 65535:
        parser.error("Port must be in range 1..65535")
    root = Path(__file__).resolve().parent
    check_offline(root)
    supervisor.run_gui(root=str(root), args=["--host", "127.0.0.1"])
