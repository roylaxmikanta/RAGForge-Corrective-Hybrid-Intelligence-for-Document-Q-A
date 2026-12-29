"""Password accounts stored separately from encrypted chats on the one-worker volume."""
import hashlib
import json
import os
import secrets
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from argon2.low_level import Type
from cryptography.fernet import InvalidToken
from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr, StrictBool

POLICY_VERSION = "2026-12-29"


class Credentials(BaseModel):
    email: str = Field(max_length=320)
    password: SecretStr = Field(max_length=256)
    captcha: str = Field(max_length=12)
    adult: StrictBool = False
    terms: StrictBool = False
    processing: StrictBool = False
    confirm_delete: StrictBool = False
    recovery: SecretStr = SecretStr("")
    setup: SecretStr = SecretStr("")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize(value):
    try:
        return validate_email(value.strip(), check_deliverability=False,
                              allow_smtputf8=False).ascii_email.lower()
    except EmailNotValidError:
        raise HTTPException(400, "Enter a valid email address.") from None


class Accounts:
    def __init__(self, state):
        self.state = state
        self.root = state.root / "credentials"
        self.cipher = state.cipher
        self.lock = threading.Lock()
        self.hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)
        self.dummy = self.hasher.hash(secrets.token_hex(24))
        # Only server-admin grants can reconnect an old provider's private history.
        # The email alone is never a credential or an existing chat identifier.
        self.grants = json.loads(os.getenv("RAGFORGE_ACCOUNT_CLAIMS", "{}"))

    def _read(self, key):
        try:
            raw = (self.root / (key + ".account")).read_bytes()
            record = json.loads(self.cipher.decrypt(raw))
            if record["key"] == key:
                return record
        except FileNotFoundError:
            return None
        except (InvalidToken, ValueError, KeyError, TypeError):
            pass
        raise HTTPException(503, "Cannot open this account. Please contact the administrator.")

    def _save(self, record):
        self.root.mkdir(exist_ok=True)
        path = self.root / (record["key"] + ".account")
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_bytes(self.cipher.encrypt(json.dumps(record).encode()))
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

    @staticmethod
    def _agreement(credentials):
        if not (credentials.adult and credentials.terms and credentials.processing):
            raise HTTPException(428, "Review the terms, age requirement and data notice to continue.")
        return {"version": POLICY_VERSION, "accepted": int(time.time())}

    def _erase(self, record):
        key = record["key"]
        try:
            self.state.delete_owner(record["owner"])
            grant = self.grants.get(key)
            if grant:
                # Disable the old setup link without retaining the user's email or chats.
                self._retired(grant).touch(exist_ok=True)
            (self.root / (key + ".account")).unlink()
        except OSError:
            raise HTTPException(503, "Deletion could not finish. Retry with the same credentials.") from None

    def _retired(self, grant):
        return self.root / (digest("used:" + grant["proof"]) + ".used")

    def authenticate(self, action, email, credentials):
        key = digest("account:" + email)
        password = credentials.password.get_secret_value()
        if action in {"register", "recover"} and (len(password) < 15 or not password.strip() or password.lower() == email):
            raise HTTPException(400, "Choose a password with at least 15 characters.")
        # Serialize lookups and changes to prevent concurrent claims and bound Argon2 RAM.
        with self.lock:
            record = self._read(key)
            if action in {"login", "erase"}:
                try:
                    valid = self.hasher.verify(record["hash"] if record else self.dummy, password)
                except VerificationError:
                    valid = False
                if action == "erase":
                    recovery = credentials.recovery.get_secret_value().strip()
                    if not credentials.confirm_delete:
                        raise HTTPException(400, "Confirm that you want to delete all your data.")
                    if record and recovery and secrets.compare_digest(record["recovery"], digest(recovery)):
                        valid = True
                    if not record or not valid:
                        raise HTTPException(401, "Check your email and password or recovery code.")
                    self._erase(record)
                    return record["owner"], None
                if not record or not valid:
                    raise HTTPException(401, "Incorrect email or password.")
                if record.get("agreement", {}).get("version") != POLICY_VERSION:
                    record["agreement"] = self._agreement(credentials)
                    self._save(record)
                return record["owner"], None
            if action == "register":
                agreement = self._agreement(credentials)
                if record:
                    raise HTTPException(409, "Cannot create this account. Try signing in or recovering it.")
                grant = self.grants.get(key)
                if grant and self._retired(grant).exists():
                    grant = None
                proof = credentials.setup.get_secret_value()
                if grant and not secrets.compare_digest(grant["proof"], digest(proof)):
                    raise HTTPException(403, "Use your private first-login link to restore this account.")
                if proof and not grant:
                    raise HTTPException(400, "Check the email for your private setup link.")
                owner = grant["owner"] if grant else secrets.token_hex(32)
            elif action == "recover":
                code = digest(credentials.recovery.get_secret_value().strip())
                if not record or not secrets.compare_digest(code, record["recovery"]):
                    raise HTTPException(401, "Incorrect email or recovery code.")
                owner = record["owner"]
                agreement = record.get("agreement", {})
                if agreement.get("version") != POLICY_VERSION:
                    agreement = self._agreement(credentials)
            else:
                raise HTTPException(400, "Unknown action.")
            recovery = secrets.token_urlsafe(24)
            self._save(dict(key=key, hash=self.hasher.hash(password), owner=owner, recovery=digest(recovery),
                            agreement=agreement))
            return owner, recovery
