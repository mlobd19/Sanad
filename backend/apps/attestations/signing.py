"""Signature Ed25519 des attestations.

Format du jeton porté par le QR code :
    base64url(JSON canonique du contenu) "." base64url(signature)

La vérification hors ligne n'a besoin que de la clé publique : l'app de
contrôle (/verifier) garde en cache toutes les clés valides (GET /api/verify/keys) et choisit celle que
désigne « k » dans le jeton. Changement de clé : la nouvelle signe, les anciennes restent vérifiables tant
que leur clé publique figure dans ATTESTATION_PREVIOUS_PUBLIC_KEYS.
"""
import base64
import binascii
import hashlib
import json
import logging

from django.conf import settings
from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey

logger = logging.getLogger("attestations")


class InvalidToken(Exception):
    pass


class UnknownKey(InvalidToken):
    """Jeton signé par une clé que Sanad ne reconnaît pas (ni l'actuelle ni une ancienne encore valide)."""


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def decode_seed(text: str) -> bytes:
    """Graine Ed25519 d'ATTESTATION_SIGNING_KEY : base64 standard (generate_seed_b64) ou base64url (valeur
    générée par un hébergeur), avec ou sans « = ». ValueError si ce n'est pas exactement 32 octets."""
    text = (text or "").strip()
    padded = text + "=" * (-len(text) % 4)
    try:
        if "-" in text or "_" in text:
            seed = base64.urlsafe_b64decode(padded)
        else:
            seed = base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("ATTESTATION_SIGNING_KEY n'est pas du base64 valide.") from None
    if len(seed) != 32:
        raise ValueError("ATTESTATION_SIGNING_KEY doit encoder exactement 32 octets.")
    return seed


def decode_public_key(text: str) -> VerifyKey:
    """Clé publique Ed25519 en base64 (standard ou base64url, avec ou sans « = ») ; ValueError sinon."""
    text = (text or "").strip()
    padded = text + "=" * (-len(text) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded) if ("-" in text or "_" in text) else base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(f"Clé publique illisible : {text[:12]}…") from None
    if len(raw) != 32:
        raise ValueError(f"Clé publique de {len(raw)} octets (32 attendus) : {text[:12]}…")
    return VerifyKey(raw)


def get_signing_key() -> SigningKey:
    seed_b64 = settings.ATTESTATION_SIGNING_KEY
    if seed_b64:
        return SigningKey(decode_seed(seed_b64))
    if not settings.DEBUG:
        raise RuntimeError("ATTESTATION_SIGNING_KEY manquante.")
    logger.warning("Clé de signature de développement dérivée de SECRET_KEY : ne pas utiliser en production.")
    return SigningKey(hashlib.sha256(b"attestation-dev:" + settings.SECRET_KEY.encode()).digest())


def public_key() -> VerifyKey:
    return get_signing_key().verify_key


def key_id(vk: VerifyKey | None = None) -> str:
    vk = vk or public_key()
    return hashlib.sha256(bytes(vk)).hexdigest()[:8]


def verification_keys() -> dict[str, VerifyKey]:
    """Clés publiques valides, par identifiant (« k » des jetons) : l'actuelle, puis les anciennes."""
    current = public_key()
    keys = {key_id(current): current}
    for text in settings.ATTESTATION_PREVIOUS_PUBLIC_KEYS:
        vk = decode_public_key(text)
        keys.setdefault(key_id(vk), vk)
    return keys


def encode_key(vk: VerifyKey) -> str:
    return base64.b64encode(bytes(vk)).decode()


def sign(payload: dict, key: SigningKey | None = None) -> str:
    body = canonical(payload)
    signature = (key or get_signing_key()).sign(body).signature
    return f"{_b64e(body)}.{_b64e(signature)}"


def verify(token: str, vk: VerifyKey | None = None) -> dict:
    """Vérifie la signature avec la clé que désigne « k » (ou `vk`) et renvoie le contenu. N'interroge pas la base.
    UnknownKey si « k » ne désigne aucune clé valide ; InvalidToken si le jeton est illisible ou falsifié."""
    try:
        body_part, sig_part = token.split(".", 1)
        body, signature = _b64d(body_part), _b64d(sig_part)
        payload = json.loads(body)
    except (ValueError, json.JSONDecodeError) as exc:
        raise InvalidToken("Attestation non authentique.") from exc
    if vk is None:
        vk = verification_keys().get(payload.get("k")) if isinstance(payload, dict) else None
        if vk is None:
            raise UnknownKey("Clé de signature inconnue.")
    try:
        vk.verify(body, signature)
    except (ValueError, BadSignatureError) as exc:
        raise InvalidToken("Attestation non authentique.") from exc
    return payload


def generate_seed_b64() -> str:
    return base64.b64encode(bytes(SigningKey.generate())).decode()
