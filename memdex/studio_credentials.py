"""Windows user-bound secrets for individual Studio model connections."""
import os


def _crypt(value, binding, encrypt):
    if os.name != "nt":
        raise ValueError("Saving Studio API keys requires Windows user encryption.")
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.c_void_p)]

    data = ctypes.create_string_buffer(value)
    entropy = ctypes.create_string_buffer(binding.encode("utf-8"))
    payload = _Blob(len(value), ctypes.addressof(data))
    salt = _Blob(len(entropy.raw)-1, ctypes.addressof(entropy))
    result = _Blob()
    crypto = ctypes.windll.crypt32
    action = crypto.CryptProtectData if encrypt else crypto.CryptUnprotectData
    if not action(ctypes.byref(payload), None, ctypes.byref(salt), None, None, 1, ctypes.byref(result)):
        raise ValueError("Windows could not unlock this connection. Save its API key again.")
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def save(db, project, address, base, key):
    if not isinstance(key, str) or not 1 <= len(key) <= 8192 or not key.isascii() or any(c.isspace() or not c.isprintable() for c in key):
        raise ValueError("Enter a valid API key.")
    encrypted = _crypt(key.encode("ascii"), "\n".join((project, address, base)), True)
    db.execute("""CREATE TABLE IF NOT EXISTS studio_credentials (
        project TEXT NOT NULL,address TEXT NOT NULL,sealed BLOB NOT NULL,PRIMARY KEY(project,address))""")
    db.execute("INSERT OR REPLACE INTO studio_credentials VALUES(?,?,?)", (project, address, encrypted))


def for_request(db, project, config):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='studio_credentials'").fetchone():
        return config
    address = config["address"]
    row = db.execute("SELECT sealed FROM studio_credentials WHERE project=? AND address=?", (project, address)).fetchone()
    if row is None:
        return config
    binding = "\n".join((project, address, config["base"]))
    return dict(config, api_key=_crypt(row[0], binding, False).decode("ascii"))
