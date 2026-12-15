"""Authenticated encrypted restart snapshot; no plaintext database on disk."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
import time

MAGIC=b"ACADESK-SNAPSHOT-1\n"
MAX_AGE=24*60*60
MAX_BYTES=256*1024*1024

def scope_digest(config, college, username, role, assignment):
    from logic.schema_detector import MAPPING_KEYS
    scope={"college":str(college),"username":str(username),"role":str(role),
           "assignment":str(assignment or ""),"host":str(config.get("host","localhost")),
           "port":str(config.get("port",3306)),"database":str(config.get("database","engineering_college")),
           "db_user":str(config.get("user","root")),
           "mapping":{k:config.get(k) or "" for k in sorted(MAPPING_KEYS)}}
    return hashlib.sha256(json.dumps(scope,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def cache_directory():
    if os.name=="nt":
        base=Path(os.getenv("LOCALAPPDATA",str(Path.home()/"AppData"/"Local")))
    else:
        base=Path(os.getenv("XDG_CACHE_HOME",str(Path.home()/".cache")))
    return base/"AcaDesk"/"academic"

class SnapshotStore:
    def __init__(self, scope, password, directory=None):
        if not password:
            raise ValueError("Account password required for encrypted snapshot")
        self.scope=scope
        self.path=Path(directory or cache_directory())/(scope+".bin")
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.salt=secrets.token_bytes(16)
        try:
            with self.path.open("rb") as stream:
                header=stream.read(len(MAGIC)+16)
            if header.startswith(MAGIC) and len(header)==len(MAGIC)+16:
                self.salt=header[len(MAGIC):]
        except FileNotFoundError:
            pass
        # Derive a per-account/configuration key; never store the password or key on disk.
        self.key=hashlib.scrypt(password.encode("utf-8"),salt=self.salt+bytes.fromhex(scope),
                               n=2**15,r=8,p=1,dklen=32,maxmem=64*1024*1024)

    def load(self, now=None):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        if not self.path.exists():
            return None
        if self.path.stat().st_size>MAX_BYTES:
            raise ValueError("Encrypted snapshot too large")
        data=self.path.read_bytes()
        header=MAGIC+self.salt
        if not data.startswith(header) or len(data)<len(header)+12+16:
            raise ValueError("Invalid encrypted snapshot header")
        offset=len(header)
        plaintext=AESGCM(self.key).decrypt(data[offset:offset+12],data[offset+12:],header+bytes.fromhex(self.scope))
        obj=json.loads(plaintext)
        now=time.time() if now is None else now
        age=now-float(obj["saved_at"])
        if obj.get("scope")!=self.scope or age<0 or age>MAX_AGE:
            raise ValueError("Snapshot expired or invalid for this account")
        return obj

    def save(self, branches, students, records, saved_at):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        payload=json.dumps({"scope":self.scope,"saved_at":saved_at,"branches":branches,"students":students,"records":records},
                           allow_nan=False,separators=(",",":")).encode()
        header=MAGIC+self.salt
        nonce=secrets.token_bytes(12)
        encrypted=header+nonce+AESGCM(self.key).encrypt(nonce,payload,header+bytes.fromhex(self.scope))
        if len(encrypted)>MAX_BYTES:
            raise ValueError("Snapshot exceeds encrypted cache limit")
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent,prefix=".snapshot-",delete=False) as stream:
                tmp=Path(stream.name)
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp,self.path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)

    def delete(self):
        self.path.unlink(missing_ok=True)

    def close(self):
        self.key=None
