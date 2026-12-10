FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# Traductions arabes du back-office et fichiers statiques (servis par WhiteNoise) : construits dans l'image.
# Sur Render, la commande de pré-déploiement tourne sur une autre machine : des fichiers créés là n'atteindraient
# jamais le service. DJANGO_DEBUG=1 ici seulement (aucun secret n'est nécessaire), avec le manifeste de production.
RUN DJANGO_DEBUG=1 DJANGO_STATIC_MANIFEST=1 DJANGO_ENV_FILE=/nonexistent python manage.py compile_translations \
 && DJANGO_DEBUG=1 DJANGO_STATIC_MANIFEST=1 DJANGO_ENV_FILE=/nonexistent python manage.py collectstatic --noinput -v 0
RUN useradd --create-home app && chown -R app /app && chmod +x /app/render-start.sh
USER app

EXPOSE 8000
# migrate, seed_demo (DEMO_MODE seulement), puis gunicorn sur $PORT (render-start.sh).
CMD ["/app/render-start.sh"]
