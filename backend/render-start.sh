#!/bin/sh
# Démarrage du service Django (Docker, Render). L'offre gratuite de Render n'a pas de commande de
# pré-déploiement : la base est mise à jour ici, à chaque démarrage (y compris au réveil après 15 min sans
# visite). seed_demo est idempotent (deux exécutions = même état) et ne tourne qu'en DEMO_MODE.
set -e

python manage.py migrate --noinput
if [ "${DEMO_MODE:-0}" = "1" ]; then
  python manage.py seed_demo
fi

# Journal d'accès : chemin sans paramètres, et X-Forwarded-For reçu par Django, pour vérifier NUM_PROXIES
# après un déploiement (DEPLOIEMENT.md, « Adresse IP du client »).
exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" \
  --timeout 60 \
  --access-logfile - \
  --access-logformat '%(m)s %(U)s %(s)s %(L)ss xff="%({x-forwarded-for}i)s"'
