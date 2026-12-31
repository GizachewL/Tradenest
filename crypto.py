"""Encrypts private messages and attachments before they are stored (AES-256-GCM).

This protects a leaked database. It is not end-to-end encryption: the server holds the key.
"""
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class Box:
    def __init__(self, secret):
        self.aes = AESGCM(hashlib.sha256(secret.encode()).digest())

    def seal(self, data):
        raw = data.encode() if isinstance(data, str) else data
        nonce = os.urandom(12)
        return nonce + self.aes.encrypt(nonce, raw, None)

    def open(self, sealed):
        sealed = bytes(sealed)
        return self.aes.decrypt(sealed[:12], sealed[12:], None)

    def text(self, sealed):
        return self.open(sealed).decode()
