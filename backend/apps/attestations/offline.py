"""Vérification hors ligne des attestations : ce que l'app de contrôle des agents (/verifier) garde sur le
téléphone, et la règle qu'elle applique sans réseau.

Données publiques, sans aucune donnée personnelle :
- clés publiques valides, par identifiant (« k » du jeton) ;
- liste des attestations annulées (numéro et date d'annulation seulement), signée par Sanad pour qu'une liste
  gardée sur le téléphone ne puisse pas être modifiée ; mise à jour par différence (« since ») ;
- annuaire : compagnies (nom, numéro d'assistance) et leurs formules (code → nom).

`offline_check` est la règle de référence : l'app (frontend/lib/verifyCore.ts) applique exactement la même, et
les vecteurs de test partagés (`test_vectors`, fichier frontend/tests/verify-vectors.json) le prouvent.
"""
import json
from datetime import UTC, date, datetime, timedelta

from django.utils import timezone
from nacl.signing import SigningKey

from apps.catalog.models import Insurer

from . import signing
from .models import Attestation

# Une annulation enregistrée juste avant l'heure de génération peut n'être validée en base qu'après : chaque
# mise à jour par différence repart un peu avant le « since » demandé (les doublons ne gênent pas l'app).
REVOKED_OVERLAP = timedelta(minutes=10)

# Résultats hors ligne (mêmes noms dans l'app).
VALID, EXPIRED, NOT_YET_VALID, REVOKED, FORGED, UNKNOWN_KEY = (
    "valid", "expired", "not_yet_valid", "revoked", "forged", "unknown_key")


def public_keys() -> dict[str, str]:
    return {kid: signing.encode_key(vk) for kid, vk in signing.verification_keys().items()}


def parse_since(raw: str | None) -> datetime | None:
    """« since » : horodatage ISO 8601 (avec fuseau, « Z » accepté). ValueError s'il est illisible."""
    if not raw:
        return None
    value = datetime.fromisoformat(raw.strip().replace("Z", "+00:00").replace(" ", "+"))
    return value if timezone.is_aware(value) else timezone.make_aware(value, UTC)


def revoked_document(since: datetime | None = None, now: datetime | None = None) -> str:
    """Liste signée (même format que les jetons) des attestations annulées depuis `since` (toutes sinon)."""
    now = now or timezone.now()
    qs = Attestation.objects.filter(status=Attestation.Status.REVOKED, revoked_at__isnull=False)
    if since is not None:
        qs = qs.filter(revoked_at__gt=since - REVOKED_OVERLAP)
    revoked = [{"n": number, "at": at.isoformat(timespec="seconds")}
               for number, at in qs.order_by("revoked_at", "number").values_list("number", "revoked_at")]
    return signing.sign({
        "kind": "revoked", "generated_at": now.isoformat(timespec="seconds"),
        "since": since.isoformat(timespec="seconds") if since else None, "revoked": revoked, "k": signing.key_id(),
    })


def directory() -> dict:
    """Noms à afficher hors ligne : compagnies (y compris inactives : leurs attestations restent en circulation)."""
    insurers = {}
    for insurer in Insurer.objects.prefetch_related("products").order_by("slug"):
        insurers[insurer.slug] = {
            "name": insurer.name,
            "assistance_phone": insurer.assistance_phone or "",
            "products": {p.code: p.name for p in sorted(insurer.products.all(), key=lambda p: p.code)},
        }
    return {"insurers": insurers}


def parse_input(text: str) -> str:
    """Contenu scanné ou saisi : adresse …/v/<jeton> ou jeton seul → jeton."""
    text = (text or "").strip()
    if "/v/" in text:
        text = text.rsplit("/v/", 1)[1]
    return text.split("?", 1)[0].split("#", 1)[0].strip("/ ")


def offline_check(text: str, keys: dict[str, str], revoked: set[str], today: date) -> dict:
    """Règle de l'app sans réseau : signature (clé désignée par « k »), annulation, puis dates."""
    token = parse_input(text)
    kid = _kid(token)
    if kid is None:  # illisible, ou sans « k »
        return {"status": FORGED}
    if kid not in keys:
        return {"status": UNKNOWN_KEY}
    try:
        payload = signing.verify(token, signing.decode_public_key(keys[kid]))
    except (signing.InvalidToken, ValueError):
        return {"status": FORGED}
    if (not isinstance(payload, dict) or not {"n", "f", "t", "i", "g", "k"} <= payload.keys()
            or not all(isinstance(payload[key], str) for key in ("n", "f", "t"))):
        return {"status": FORGED}
    if payload["n"] in revoked:
        status = REVOKED
    elif today.isoformat() < payload["f"]:
        status = NOT_YET_VALID
    elif today.isoformat() > payload["t"]:
        status = EXPIRED
    else:
        status = VALID
    result = {"status": status, "number": payload["n"], "insurer": payload["i"], "product": payload["g"],
              "valid_from": payload["f"], "valid_to": payload["t"]}
    if payload.get("b") == "travel":
        result.update(branch="travel", passport_end=payload.get("pp", ""), destinations=payload.get("d", []))
    else:
        result.update(branch="auto", plate=payload.get("p", ""))
    return result


def verify_document(document: str, keys: dict[str, str]) -> dict | None:
    """Liste signée (annulations) : contenu si la signature est bonne avec une clé connue, None sinon."""
    kid = _kid(document)
    if kid is None or kid not in keys:
        return None
    try:
        return signing.verify(document, signing.decode_public_key(keys[kid]))
    except (signing.InvalidToken, ValueError):
        return None


def _kid(token: str) -> str | None:
    """« k » d'un jeton, lu sans vérifier (pour choisir la clé) ; None s'il est illisible."""
    try:
        payload = json.loads(signing._b64d(token.split(".", 1)[0]))
    except (ValueError, IndexError):
        return None
    k = payload.get("k") if isinstance(payload, dict) else None
    return k if isinstance(k, str) and k else None


# --- Vecteurs de test partagés avec l'app -----------------------------------------------------------------

VECTOR_SEED = bytes(range(32))  # clé de TEST, publique dans le dépôt : jamais celle de la production
OTHER_SEED = bytes(range(32, 64))  # clé que Sanad ne connaît pas
VECTOR_TODAY = date(2026, 12, 19)
VECTOR_NOW = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)


def _flip(text: str, index: int) -> str:
    """Change un seul caractère (base64url), à la position donnée."""
    char = text[index]
    return text[:index] + ("B" if char == "A" else "A") + text[index + 1:]


def test_vectors() -> dict:
    """Jetons de test déterministes (Ed25519 est déterministe) et résultats attendus, pour l'app et le backend."""
    key, other = SigningKey(VECTOR_SEED), SigningKey(OTHER_SEED)
    kid, other_kid = signing.key_id(key.verify_key), signing.key_id(other.verify_key)

    def auto(number, plate, start, end, signer=key, k=kid):
        return signing.sign({"v": 1, "n": number, "p": plate, "i": "nasr", "g": "tiers-etendu",
                             "f": start, "t": end, "k": k}, signer)

    valid = auto("SN-2026-000101", "6602BA00", "2026-06-01", "2027-05-31")
    body, sig = valid.split(".")
    tampered_payload = signing.canonical({"v": 1, "n": "SN-2026-000101", "p": "6602BA01", "i": "nasr",
                                          "g": "tiers-etendu", "f": "2026-06-01", "t": "2027-05-31", "k": kid})
    travel = signing.sign({"v": 1, "n": "SN-2026-000107", "b": "travel", "pp": "567", "d": ["ES", "FR"],
                           "i": "mar", "g": "monde-entier", "f": "2026-12-15", "t": "2027-01-10", "k": kid}, key)
    revoked_doc = signing.sign({
        "kind": "revoked", "generated_at": VECTOR_NOW.isoformat(), "since": None,
        "revoked": [{"n": "SN-2026-000104", "at": "2026-12-18T15:30:00+00:00"}], "k": kid}, key)
    keys = {kid: signing.encode_key(key.verify_key)}
    revoked = {"SN-2026-000104"}
    inputs = [
        ("valable", valid),
        ("expirée", auto("SN-2025-000102", "1234AB00", "2025-01-01", "2025-12-31")),
        ("pas encore en vigueur", auto("SN-2026-000103", "4455CD00", "2027-01-01", "2027-12-31")),
        ("annulée", auto("SN-2026-000104", "7788EF00", "2026-06-01", "2027-05-31")),
        ("falsifiée : un caractère de la signature", f"{body}.{_flip(sig, 20)}"),
        ("falsifiée : plaque modifiée", f"{signing._b64e(tampered_payload)}.{sig}"),
        ("clé inconnue", auto("SN-2026-000105", "9900GH00", "2026-06-01", "2027-05-31", other, other_kid)),
        ("voyage valable", travel),
        ("adresse complète du QR code", f"https://sanad-web.onrender.com/v/{valid}"),
        ("illisible", "pas-un-jeton"),
    ]
    rb, rs = revoked_doc.split(".")
    return {
        "_": "Généré par `python manage.py export_verify_vectors` (apps/attestations/offline.py). Ne pas modifier "
             "à la main : tests/test_verify_offline.py vérifie qu'il est à jour.",
        "today": VECTOR_TODAY.isoformat(),
        "keys": keys,
        "revoked_document": revoked_doc,
        "documents": [
            {"name": "liste des annulations signée", "document": revoked_doc, "authentic": True},
            {"name": "liste des annulations modifiée", "document": f"{_flip(rb, 30)}.{rs}", "authentic": False},
        ],
        "cases": [{"name": name, "input": text, "expected": offline_check(text, keys, revoked, VECTOR_TODAY)}
                  for name, text in inputs],
    }
