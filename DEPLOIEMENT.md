# Mise en ligne de la démo Sanad (Render : services Starter, base gratuite)

Un lien public de **démonstration** à montrer à la BCM et aux compagnies. Ce n'est **pas** la production :

- identité simulée (registre eID fictif : NNI `1234567890` = « Sidi Mohamed ») ;
- paiement simulé (bouton « simuler la confirmation ») ;
- attestations marquées « SPÉCIMEN », primes fictives marquées « Indicatif » ;
- **aucun SMS ni e-mail n'est envoyé** : seuls les numéros de démonstration `20 00 xx xx` reçoivent un
  code, toujours le même (`DEMO_OTP_CODE`), que vous donnez vous-même aux personnes invitées.

`DJANGO_DEBUG` reste à 0 : `config/production.py` vérifie la configuration à chaque démarrage et refuse de
démarrer si une règle manque. `DEMO_MODE=1` n'autorise que les simulateurs et ces envois « demo ».

## 1. Ce qui est mis en ligne

```
téléphone ──https──▶ Render ──▶ sanad-web (Next.js) ──https──▶ Render ──▶ sanad-api (Django) ──▶ sanad-db
```

| Service | Rôle | Offre |
|---|---|---|
| `sanad-web` | l'app (particuliers, `/entreprise`, `/assureur`) ; relaie `/api`, `/admin`, `/v`, `/media`, `/static` vers Django | web, **Starter** (toujours allumé) |
| `sanad-api` | Django : API, back-office, vérification publique `/v/` | web (Docker), **Starter** (toujours allumé) |
| `sanad-db` | PostgreSQL 17 | gratuit, **expire après 30 jours** |
| `sanad-worker` | Celery (worker + beat) | **désactivé** (commenté dans `render.yaml`) |

Tout est décrit dans [`render.yaml`](render.yaml) (Blueprint), à la racine du dépôt.

### Limites à connaître avant une démonstration

- **Toujours allumés** : `sanad-web` et `sanad-api` sont en offre **Starter** (≈ 7 $ / mois chacun). Plus de
  mise en veille après 15 minutes sans visite ni de réveil d'une minute : le lien répond tout de suite, à
  n'importe quelle heure. Django ne refait `migrate` et `seed_demo` qu'à un déploiement ou un redémarrage.
- **Fichiers éphémères** : sans disque persistant, `MEDIA_ROOT` et `PRIVATE_MEDIA_ROOT` sont dans le
  conteneur. **Les photos de sinistre, les selfies et les pièces NIF / RC disparaissent à chaque
  redémarrage** ou déploiement (plus de mise en veille, mais Render peut redémarrer un service). Les lignes restent en base : le back-office affiche
  « introuvable » (404) pour ces fichiers. `reset_demo` (§ 6) remet tout à plat. Les **logos des compagnies**,
  eux, sont enregistrés dans la base (§ 8) : ils survivent aux redémarrages, pas à une nouvelle base.
- **Base gratuite** : 1 Go, aucune sauvegarde, une seule base gratuite par espace de travail, et elle **expire
  30 jours après sa création** (puis 14 jours de grâce avant suppression) : à recréer chaque mois (§ 7).
- **Pas de worker Celery** (payant, prévu au pilote) : ne tournent pas le nettoyage quotidien des connexions expirées, les alertes à
  l'équipe toutes les 15 min (paiements en attente, envois en échec, consultations de NNI), le passage des
  contrats échus à « expiré » ni les rappels de renouvellement. Les tâches lancées par une action (envoi,
  etc.) tournent quand même, tout de suite (`CELERY_TASK_ALWAYS_EAGER=true`).
- **Commandes d'administration** : elles se lancent depuis votre Mac sur la base en ligne (§ 6). Les services
  Starter ont aussi un terminal (onglet **Shell** de `sanad-api` dans Render).

## 2. Créer le compte Render

1. Créez un compte sur <https://render.com> (connexion avec GitHub, c'est le plus simple).
2. Autorisez Render à lire le dépôt privé `mlobd19/Sanad` (GitHub › Settings › Applications › Render :
   « Only select repositories » → Sanad).
3. Les services Starter sont payants : une carte bancaire est enregistrée dans Render (Billing). La base reste
   gratuite.

## 3. Créer la démo avec le Blueprint

1. Dashboard Render › **New** › **Blueprint** › dépôt `mlobd19/Sanad`, branche `main`. Render lit
   `render.yaml` et liste les 3 ressources.
2. Render demande les valeurs marquées `sync: false` :

   | Variable | Service | Valeur |
   |---|---|---|
   | `DEMO_PASSWORD` | sanad-api | mot de passe des comptes démo (agents, équipe, entreprise), **12 caractères au moins** |
   | `DEMO_OTP_CODE` | sanad-api | code SMS fixe des numéros de démonstration : 6 chiffres, ni suite (123456), ni répétition (121212, 111111) |
   | `DJANGO_ALLOWED_HOSTS` | sanad-api | adresse de sanad-api **sans** `https://` (§ 3 bis) |
   | `CSRF_TRUSTED_ORIGINS` | sanad-api | adresse de sanad-web, avec `https://`, sans `/` final |
   | `ATTESTATION_VERIFY_BASE_URL` | sanad-api | adresse de sanad-web, avec `https://`, suivie de `/v/` (sinon Django refuse de démarrer : le QR code des attestations serait illisible) |
   | `PORTAL_BASE_URL` | sanad-api | adresse de sanad-web, avec `https://`, sans `/` final |
   | `BACKEND_URL` | sanad-web | adresse de sanad-api, avec `https://`, sans `/` final |

   Les adresses réelles ne sont connues qu'une fois les services créés : à la création, saisissez
   `sanad-api.onrender.com` / `https://sanad-web.onrender.com`, puis corrigez-les au § 3 bis.

   Pour tirer un code au hasard : `python3 -c "import secrets; print(f'{secrets.randbelow(10**6):06d}')"`
   (recommencez si `production.py` le juge trop simple). Gardez `DEMO_PASSWORD` et `DEMO_OTP_CODE` dans un
   gestionnaire de mots de passe : ils ne sont écrits nulle part ailleurs.

3. **Apply**. Render crée la base, construit l'image Django (traductions et fichiers statiques compris) et
   l'app Next.js. Le premier déploiement prend 5 à 10 minutes.

Valeurs tirées au hasard par Render (`generateValue`), rien à saisir : `DJANGO_SECRET_KEY`,
`ATTESTATION_SIGNING_KEY` (256 bits en base64 = la graine Ed25519 de 32 octets attendue ; vérifiée au
démarrage) et `SIMULATED_CALLBACK_SECRET`. Si `ATTESTATION_SIGNING_KEY` était refusée, en générer une :

```bash
python3 -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"
```

## 3 bis. Reporter les adresses réelles des services

Render ajoute souvent un suffixe au nom d'un service (le nom court est pris par un autre client) : par exemple
`https://sanad-api-qdp1.onrender.com`. Aucune adresse n'est donc figée dans `render.yaml` : les cinq variables
ci-dessous sont en `sync: false`, et **une synchronisation du Blueprint n'écrase jamais les valeurs saisies**.

**Où lire l'adresse** : Dashboard Render › cliquez sur le service (`sanad-api`, puis `sanad-web`) › l'adresse
`https://….onrender.com` est affichée en haut de la page, sous le nom du service (cliquable, avec un bouton pour
la copier).

**Où la reporter** : service › **Environment** › modifier la valeur › **Save Changes**.

| Service à modifier | Variable | Exemple (avec les adresses réelles) |
|---|---|---|
| sanad-api | `DJANGO_ALLOWED_HOSTS` | `sanad-api-qdp1.onrender.com` |
| sanad-api | `CSRF_TRUSTED_ORIGINS` | `https://sanad-web-xxxx.onrender.com` |
| sanad-api | `ATTESTATION_VERIFY_BASE_URL` | `https://sanad-web-xxxx.onrender.com/v/` |
| sanad-api | `PORTAL_BASE_URL` | `https://sanad-web-xxxx.onrender.com` |
| sanad-web | `BACKEND_URL` | `https://sanad-api-qdp1.onrender.com` |

Puis, dans cet ordre :

1. `sanad-api` : Render redémarre le service à l'enregistrement (sinon **Manual Deploy** › *Restart service*).
   L'adresse de sanad-api est de toute façon ajoutée d'office aux hôtes autorisés (`RENDER_EXTERNAL_HOSTNAME`).
2. `sanad-web` : **Manual Deploy** › *Deploy latest commit* (ou *Clear build cache & deploy*). `BACKEND_URL` est
   lue **pendant le build** (les rewrites de `next.config.ts` y sont figés) : un simple redémarrage ne suffit pas.

Blueprint créé avant ce changement (adresses alors écrites dans `render.yaml`) : les variables existantes gardent
leur valeur à la synchronisation ; corrigez-les simplement comme ci-dessus.

Dans la suite de ce document, `<api>` désigne l'adresse de sanad-api et `<web>` celle de sanad-web.

Les deux services sont en `autoDeploy: false` : un push sur `main` ne change pas la démo. Pour publier une
nouvelle version : service › **Manual Deploy** › *Deploy latest commit* (d'abord `sanad-api`, puis `sanad-web`).

## 4. Vérifier la démo

1. `<api>/api/health` → `{"status": "ok", "database": "ok"}` (Render l'appelle
   aussi en continu : c'est le contrôle de santé).
2. `<web>` → l'accueil. `…/robots.txt` → `Disallow: /`.
3. Connexion particulier : numéro `20 00 00 42` (n'importe quel `20 00 xx xx`), code `DEMO_OTP_CODE`, puis
   inscription (NNI `1234567890`, selfie, code PIN). Un autre numéro → « Seuls les numéros de démonstration sont acceptés ».
   Paiement : identité vérifiée, puis selfie, puis **Payer** avec Bankily, Masrvi ou Sedad (tous trois branchés
   sur le simulateur, rien n'est débité), puis « Confirmer le paiement (démonstration) ». Le contrat attend
   ensuite la validation de l'assureur (portail `/assureur`, agent de la compagnie choisie).
4. Espace pro (`/connexion?espace=pro`) : `agent@nasr.test` (ou mar, medina, iman) ou
   `entreprise@demo.test`, mot de passe `DEMO_PASSWORD`, code `DEMO_OTP_CODE`.

## 4 bis. App de contrôle des agents (`/verifier`)

Adresse à donner aux agents (police, gendarmerie, sécurité routière) : **`<web>/verifier`**, par exemple
`https://sanad-web-xxxx.onrender.com/verifier`. Publique, sans compte. Elle vérifie le QR code d'une attestation
**même sans internet**, à condition d'avoir été ouverte une fois avec le réseau.

Installation sur l'écran d'accueil (à faire avec le réseau, une seule fois) :

- **Android (Chrome)** : ouvrir l'adresse, menu ⋮ › *Ajouter à l'écran d'accueil* (ou *Installer l'application*).
  L'icône « Contrôle » ouvre l'app en plein écran.
- **iPhone (Safari)** : ouvrir l'adresse, bouton *Partager* › *Sur l'écran d'accueil*.

Ensuite : ouvrir l'app de temps en temps avec le réseau. La liste des attestations annulées se met à jour toute
seule à l'ouverture ; au-delà de 7 jours sans mise à jour, l'app l'écrit en orange. Vérification : avec le réseau,
la page doit afficher « Annulations à jour du … » ; scanner une attestation de démonstration → « Valable ».

Changement de la clé de signature (`ATTESTATION_SIGNING_KEY`) : les attestations déjà émises restent signées
avec l'ancienne. Avant de changer la clé, noter sa clé publique (`<api>/api/verify/public-key`, champ
`public_key`) et la mettre dans **`ATTESTATION_PREVIOUS_PUBLIC_KEYS`** (sanad-api, plusieurs clés séparées par
des virgules ; une valeur illisible empêche Django de démarrer) : `/v/` et l'app de contrôle continuent de les
reconnaître. Sans elle, ces attestations s'affichent « Clé inconnue ».

## 5. Premier accès au back-office

1. Ouvrez `<web>/admin/`.
2. Téléphone `30 00 00 00` (compte équipe démo, jamais superutilisateur), mot de passe `DEMO_PASSWORD`.
3. **Premier accès** : un QR code s'affiche. Scannez-le avec une application d'authentification (Google
   Authenticator, Microsoft Authenticator, 1Password…), puis saisissez le code à 6 chiffres. Les accès
   suivants demandent seulement le code de l'application.
4. Le QR code se refait après chaque remise à zéro (§ 6) ou nouvelle base (§ 7) : supprimez l'ancienne
   entrée « Sanad » de l'application avant de scanner le nouveau.

Téléphone perdu (sans remise à zéro) : `reset_totp` depuis votre Mac, comme au § 6 :
`python manage.py reset_totp +22230000000`.

## 6. Remettre la démo à zéro (`reset_demo`)

La commande tourne sur votre Mac et agit sur la base en ligne (ou dans l'onglet **Shell** de `sanad-api`,
avec `python manage.py reset_demo …`).

1. Render › `sanad-db` › **Connect** › copiez l'**External Database URL**.
2. Sur le Mac :

   ```bash
   cd backend && source .venv/bin/activate
   DJANGO_ENV_FILE=/dev/null DJANGO_DEBUG=1 DEMO_MODE=1 \
   DEMO_PASSWORD='<le même que sur Render>' \
   DATABASE_URL='<External Database URL>' \
   python manage.py reset_demo --yes --logos logos/
   ```

   `DJANGO_ENV_FILE=/dev/null` : le `.env` local n'est pas lu. `--logos logos/` : les 4 logos officiels du Mac
   (`backend/logos/`) sont **enregistrés dans la base en ligne** (§ 8) ; sans ce dossier, `--logos /nonexistent`
   et déposez-les ensuite au back-office.
3. Render › `sanad-api` › **Manual Deploy** › *Restart service* : vide les fichiers déposés (photos, selfies,
   pièces) restés dans le conteneur.

Tous les comptes, contrats, sinistres et paiements sont effacés ; le catalogue et les comptes démo sont
recréés. Back-office : nouveau QR code (§ 5).

Avec un abonnement payant, la même commande se lance dans le **Shell** de `sanad-api` :
`python manage.py reset_demo --yes`.

## 7. Recréer la base chaque mois

La base gratuite expire **30 jours après sa création** (Render prévient par e-mail ; notez la date dans votre
agenda). Pour repartir :

1. Render › `sanad-db` › Settings › **Delete Database** (une seule base gratuite à la fois).
2. Recréez-la : page du Blueprint › **Manual Sync** (Render recrée `sanad-db` d'après `render.yaml` et
   rebranche `DATABASE_URL`). À défaut : **New › Postgres**, nom `sanad-db`, région Frankfurt, offre Free,
   puis copiez son **Internal Database URL** dans `DATABASE_URL` de `sanad-api`.
3. `sanad-api` › **Manual Deploy** › *Deploy latest commit* : au démarrage, `render-start.sh` lance
   `migrate` puis `seed_demo` (catalogue et comptes démo).
4. Back-office : nouveau QR code (§ 5).
5. **Redéposez les 4 logos** (une nouvelle base n'en a aucun) : § 8.

## 8. Logos

Les fichiers officiels restent **hors dépôt** : `backend/logos/` (logos des compagnies) et
`frontend/public/partners/` (logo Houwiyeti). Render ne les a donc pas.

**Logos des compagnies : enregistrés dans la base**, pas sur le disque (éphémère, faute de disque persistant). Ils
survivent aux redémarrages et aux déploiements, mais **pas à une nouvelle base** : à redéposer après chaque
recréation (§ 7) et après `reset_demo` lancé sans `--logos logos/` (§ 6). Sans logo, l'app affiche le sigle de
la compagnie (NASR, MAR…).

Deux façons de les déposer :

- **Back-office** : `<web>/admin/` › Catalogue › Compagnies d'assurance › la compagnie › **Nouveau logo** ›
  Enregistrer (PNG, JPEG, WebP ou SVG, 512 Ko au plus ; type vérifié sur le contenu, SVG nettoyé de tout
  script). L'aperçu s'affiche sur la fiche. « Retirer le logo » le supprime. Chaque dépôt est journalisé
  (« insurer.logo_updated »).
- **Depuis le Mac**, les 4 d'un coup (fichiers nommés `nasr`, `mar`, `medina`, `iman`) :

  ```bash
  cd backend && source .venv/bin/activate
  DJANGO_ENV_FILE=/dev/null DJANGO_DEBUG=1   DATABASE_URL='<External Database URL>'   python manage.py import_logos logos/
  ```

Le logo est public (comme le nom de la compagnie) : servi à `/api/insurers/<code>/logo`, mis en cache par les
navigateurs, et repris sur les attestations PDF.

**Logo Houwiyeti** : compilé dans l'app, il ne peut pas venir de la base. Sur la démo, un bouclier le remplace
(prévu). Il ne pourra être mis en ligne qu'une fois son usage autorisé.

## 9. Adresse IP du client et `NUM_PROXIES`

Les limites par adresse IP (`OTP_THROTTLE_RATE` : codes SMS ; connexions pro) doivent porter sur l'adresse du
**téléphone**, pas sur celle de Next.js, sinon tous les visiteurs partageraient une seule limite.

- Chaque passage par le proxy de Render **ajoute** l'adresse de l'appelant à `X-Forwarded-For` (en gardant
  ce que l'appelant avait mis devant).
- Next.js relaie l'en-tête **tel quel** et n'ajoute rien (`next/dist/server/lib/router-utils/proxy-request.js` :
  `xfwd` n'est pas activé).
- Django reçoit donc `X-Forwarded-For: [ce que le téléphone a inventé,] <téléphone>, <sortie de Next.js>` :
  l'adresse du téléphone est l'avant-dernière, d'où **`NUM_PROXIES=2`**
  (test : `tests/test_demo_online.py::test_ip_limits_apply_to_the_phone_not_to_nextjs`).

**À vérifier après le premier déploiement** : `sanad-api` › Logs. Chaque requête y est écrite avec l'en-tête
reçu, par exemple `POST /api/auth/phone 200 0.031s xff="41.188.12.34, 35.160.10.20"`. Comparez la première
adresse à la vôtre (cherchez « mon adresse IP »). Règle : `NUM_PROXIES` = nombre d'adresses de la vôtre
(comprise) jusqu'à la fin. Si Render en ajoutait davantage, corrigez `NUM_PROXIES` dans `render.yaml` et dans
le test.

Limite connue tant que Django est public (pas encore de réseau privé), donc quelqu'un qui l'appelle **directement** (sans passer
par Next.js) avec un `X-Forwarded-For` inventé choisit l'adresse retenue pour les limites par IP. Les limites
par numéro (5 codes SMS par heure) et par compte restent entières, et aucun SMS ne part en démonstration. Au
pilote, Django passe sur le réseau privé (non joignable d'Internet) et ce contournement disparaît.

## 10. Coût mensuel estimé

| Configuration | Services | Coût |
|---|---|---|
| **Démo (actuelle)** | `sanad-api` Starter 7 $, `sanad-web` Starter 7 $, Postgres Free | **≈ 14 $ / mois** (limites ci-dessus) |
| **Pilote** | `sanad-api` Starter 7 $, `sanad-web` Starter 7 $, Postgres Basic-256mb 6 $ (+ stockage ≈ 0,30 $/Go), disque 5 Go 1,25 $, worker Celery Starter 7 $, Key Value (Redis) Starter ≈ 10 $ | **≈ 40 $ / mois** |

Prix publics de Render relevés en décembre 2026, hors bande passante supplémentaire : à revérifier sur
<https://render.com/pricing> avant de s'engager. Le passage au pilote est décrit en bas de `render.yaml`
(plans payants, disque, pré-déploiement, réseau privé avec `NUM_PROXIES=1`, worker). Au pilote, l'image Docker
tourne sous l'utilisateur `app` : vérifier qu'il peut écrire sur le disque monté (`/app/data`).

Au pilote (sans DEMO_MODE), seules les compagnies dont la case **« partenariat signé »** est cochée au back-office
(fiche compagnie), et seulement leurs formules au **tarif officiel** (case « tarif indicatif » décochée), sont
proposées et payables. Leurs attestations ne portent plus « SPÉCIMEN ». Ne cocher la case qu'une fois la
convention signée.

## 11. Essayer la démo en local, comme en ligne

Sans DEBUG, avec DEMO_MODE et PostgreSQL (Docker Desktop requis) :

```bash
cp .env.demo.example .env.demo      # puis remplir les valeurs (commandes dans le fichier)
docker compose -f docker-compose.demo.yml --env-file .env.demo up --build
```

App sur <http://localhost:3000>, back-office sur <http://localhost:3000/admin/>. Un démarrage réussi prouve que
`config/production.py` accepte la configuration de démonstration.
