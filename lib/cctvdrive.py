"""The Google Drive logins in rclone.conf.

[gdrive] is the login in use. With the owner's own Google key (client_id + client_secret) Google counts
the uploads for the owner alone; without one, rclone's key is used, which everybody shares.
A key sees only the files that were made with it. So when the key changes, the login before it stays as
[gdrive_old]: clips sent with it can still be watched, count for the size limit and are deleted when they
are too old. cctv-drive-clean removes it when no clip is left there."""
import configparser
import os

MAIN, OLD = "gdrive", "gdrive_old"


def read(path):
    c = configparser.RawConfigParser()
    try:
        c.read(path, encoding="utf-8")
    except (OSError, configparser.Error, UnicodeDecodeError):
        return {}
    return {s: dict(c.items(s)) for s in c.sections()}


def write(path, conf):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)      # it holds the login: owner only
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for name, sec in conf.items():
            f.write(f"[{name}]\n" + "".join(f"{k} = {v}\n" for k, v in sec.items()) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def project(client_id):
    """Keys of one Google Cloud project see each other's files; the number in front names the project."""
    return (client_id or "").split("-")[0]


def connected(conf, token, client_id="", client_secret=""):
    """The new rclone.conf after a login; the login before it is kept when its files would be out of sight."""
    new = {"type": "drive", "scope": "drive.file"}
    if client_id:
        new.update(client_id=client_id, client_secret=client_secret)
    new["token"] = token
    res = {k: v for k, v in conf.items() if k != MAIN}
    was = conf.get(MAIN) or {}
    if was.get("token") and project(was.get("client_id")) != project(client_id):
        if OLD in res and project(res[OLD].get("client_id")) == project(client_id):
            del res[OLD]                                  # back to the key before: its files are in sight again
        res.setdefault(OLD, was)
    return {MAIN: new, **res}


def old_path(path, conf):
    """The same Drive folder as seen by the login before, or None."""
    remote, _, rest = path.partition(":")
    return f"{OLD}:{rest}" if remote == MAIN and (conf.get(OLD) or {}).get("token") else None
