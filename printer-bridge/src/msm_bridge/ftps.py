"""Download the running job's .3mf from the printer (implicit FTPS on port 990, user bblp)."""
from __future__ import annotations

import ftplib
import io
import logging
import ssl
import zipfile

log = logging.getLogger("msm_bridge.ftps")
MAX_FILE = 200 * 1024 * 1024


class ImplicitFTPS(ftplib.FTP_TLS):
    """ftplib speaks explicit TLS only; Bambu printers use implicit TLS (wrap at connect)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value, server_hostname=self.host)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size


def lan_context() -> ssl.SSLContext:
    # the printer's certificate is self-signed: the link is encrypted, the certificate is not checked (LAN only)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def candidate_paths(job_name: str, gcode_file: str) -> list[str]:
    paths = []
    if job_name:
        base = job_name if job_name.endswith(".3mf") else f"{job_name}.3mf"
        paths += [f"/{base}", f"/cache/{base}", f"/model/{base}"]
    if gcode_file.endswith(".3mf"):
        paths.insert(0, gcode_file if gcode_file.startswith("/") else f"/{gcode_file}")
    seen, unique = set(), []
    for p in paths:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    return unique


def fetch_3mf(host: str, access_code: str, paths: list[str], timeout: float = 20, ftp_factory=None) -> bytes | None:
    """The first of `paths` that exists, or None. Never raises for a missing file or a refused login."""
    factory = ftp_factory or (lambda: ImplicitFTPS(context=lan_context(), timeout=timeout))
    try:
        ftp = factory()
        ftp.connect(host, 990, timeout=timeout)
        ftp.login("bblp", access_code)
        ftp.prot_p()
    except ftplib.all_errors as exc:
        log.info("FTPS to %s failed: %s", host, exc.__class__.__name__)
        return None
    try:
        for path in paths:
            buf = io.BytesIO()
            try:
                def write(chunk, buf=buf):
                    if buf.tell() + len(chunk) > MAX_FILE:
                        raise ftplib.Error("file too large")
                    buf.write(chunk)

                ftp.retrbinary(f"RETR {path}", write)
                return buf.getvalue()
            except ftplib.error_perm:
                continue
            except ftplib.all_errors as exc:
                data = buf.getvalue()
                # Bambu printers often break the TLS close after sending the whole file: keep a complete file
                if data and zipfile.is_zipfile(io.BytesIO(data)):
                    return data
                log.info("FTPS download of %s from %s failed: %s", path, host, exc.__class__.__name__)
                return None
        return None
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass
