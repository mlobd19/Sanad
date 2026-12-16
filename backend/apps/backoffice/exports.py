"""Exports CSV (relevés de reversement, reporting BCM) : séparateur « ; » et marque UTF-8, pour qu'Excel en
français ouvre le fichier directement, accents et arabe compris."""
import csv
import io

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def cell(value):
    """Texte saisi par un client (raison sociale…) commençant comme une formule : neutralisé (« ' » devant),
    sinon Excel l'exécuterait. Les nombres, négatifs compris, restent des nombres."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def csv_text(columns, rows, footer=()) -> str:
    """columns : [(clé, en-tête)] ; rows : dictionnaires ; footer : lignes libres ajoutées après le tableau."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([label for _, label in columns])
    for row in rows:
        writer.writerow([cell(row.get(key)) for key, _ in columns])
    for line in footer:
        writer.writerow([cell(value) for value in line])
    return "﻿" + buffer.getvalue()
