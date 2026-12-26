# Sanad — instructions pour Claude Code

Sanad (سند, « appui, soutien ») est une plateforme d'assurance digitale pour la
**Mauritanie** : un portail unique pour souscrire des assurances auprès de
plusieurs compagnies (modèle courtier digital). Le MVP couvre **l'assurance auto**
et **l'assurance voyage** (formule unique « Monde entier ») de bout en bout, pour les
particuliers et les entreprises. Le porteur du projet est Mohamed Lemine OUBEID.

Langue de travail : **français** (code commenté en français, messages de commit
en français). Les utilisateurs finaux lisent **français et arabe**.

## Démarrer

```bash
# Backend (Python 3.13)
cd backend && source .venv/bin/activate
python manage.py migrate && python manage.py seed_demo
python manage.py runserver            # API sur :8000 (ne pas ouvrir directement)
python manage.py reset_demo           # remise à zéro de la démo (DEMO_MODE seulement)

# Application client
cd frontend && npm run dev            # http://localhost:3000 : app, /assureur, /entreprise, /admin, /verifier
```

Dans VS Code : tâche **« Lancer Sanad »** (les deux serveurs).
Adresses : `/` (accueil visiteur ou espace client), `/connexion` (connexion
unique ; `?espace=pro` pour assureurs et entreprises), `/entreprise`,
`/assureur`, `/admin/` (équipe). Les codes SMS
s'affichent dans la console du backend (backend de notification `Console`).

## Vérifier avant de dire « fini »

```bash
cd backend && pytest                  # doit rester 100 % vert
cd frontend && npx next build         # doit compiler sans erreur TypeScript
cd frontend && npm run test:verify    # app de contrôle : vecteurs partagés (aussi lancé par pytest)
```

Ajouter un test pour chaque règle métier nouvelle ou bug corrigé.

Back-office : tout nouveau texte en `_("…")` (français), sa traduction arabe dans
`backend/locale/ar/LC_MESSAGES/django.po`, puis `python manage.py
compile_translations` ; sinon le test des traductions échoue.

## Architecture

- `backend/` : Django 5.2 + DRF, **monolithe modulaire** (pas de microservices).
  Chaque app garde ses tables ; la logique métier vit dans `services.py`, jamais
  dans les vues (`api.py`).
  - `accounts` : utilisateurs, OTP, identité numérique (eID), rôles `customer` / `insurer_agent` /
    `company_member` / `staff`. Particuliers : téléphone + code SMS, puis code PIN (`pin.py`) ; numéro
    inconnu → **inscription** (conditions acceptées avant tout SMS, `terms.py` : `TERMS_VERSION`, identique à
    `frontend/lib/terms.ts`, audit « terms.accepted » ; compte créé au code SMS avec `signup_pending`, puis
    NNI `POST /api/auth/signup/identity` et code PIN ; `services.signup_step`) ; compte créé avant les
    conditions → 403 `terms_required` jusqu'à `POST /api/auth/terms`. **Un NNI vérifié, un seul compte particulier**
    (contrainte `unique_nni_customer_account` sur les comptes vérifiés, NNI non vide ; message neutre `nni_taken`,
    détail `IdentityCheck` « nni_taken » ; voyageurs non concernés). **Un NNI saisi ne réserve rien** (sinon
    n'importe qui bloquerait le vrai titulaire) : celui qui le vérifie le garde, les comptes non vérifiés qui
    l'avaient saisi le perdent (audit « kyc.nni_released ») ; changements de NNI limités (`NNI_CHANGE_RATE`,
    20/h) ; le numéro
    n'est unique que parmi eux. Comptes pro (`User.PRO_ROLES`) : email + mot de
    passe + code SMS ; le SMS seul n'ouvre jamais qu'un compte particulier
    (ni compte pro, ni compte équipe).
    Codes SMS liés à un usage (`OtpCode.purpose`). Invitation / mot de passe
    oublié par email (lien 72 h). Back-office : téléphone + mot de passe
    (`backends.PhonePasswordBackend`, verrouillage après 5 échecs) puis
    application d'authentification (`accounts/totp.py`, `backoffice/site.py`,
    `BACKOFFICE_2FA`). Connexions à l'app : `accounts/tokens.py`.
    Identité : **identité numérique eID Houwiyeti vérifiée auprès de l'ANRPTS
    avec le seul NNI**, plus aucun dépôt de pièce d'identité. `identity.py` :
    `verify_eid(nni)` → valide (nom latin, nom arabe et téléphone lié s'ils sont
    fournis) / NNI introuvable / pas d'eID valide / injoignable (toute panne ou réponse
    inexploitable) ; `simulated` en DEBUG ou DEMO_MODE, interdit en production ;
    adaptateur réel à écrire avec la documentation de l'ANRPTS
    (`IDENTITY_PROVIDER` obligatoire en production). Le profil n'a qu'un champ, le
    NNI : le nom (`full_name`, `full_name_ar`) vient de l'ANRPTS, jamais de la
    saisie ; le nom arabe s'affiche en mode arabe et sur la partie arabe du PDF.
    Téléphone de l'eID ≠ téléphone du compte : rien n'est vérifié, message
    neutre (`not_verified`), détail au journal `IdentityCheck`. Téléphone non renvoyé : la vérification par
    le NNI suffit (décision du porteur, 06/12/2026 : on n'exige pas que le téléphone du compte soit celui de
    l'eID, les applications de mobile money mauritaniennes ne fonctionnent pas ainsi). NNI figé une fois
    l'identité vérifiée (app : champ grisé ; API : `nni_locked` ; back-office : lecture seule). Limite : `IDENTITY_THROTTLE_RATE` par compte.
    **Selfie de contrôle** (`accounts/selfie.py`, modèle `IdentitySelfie`, décision du porteur 07/12/2026) :
    NNI (eID valide) puis selfie (`POST /api/me/selfie`, `components/SelfieCapture.tsx` : appareil photo
    frontal, photo réduite en JPEG) ; le client **paie sans attendre**, il faut seulement un selfie envoyé
    (`selfie_required`). L'équipe compare ensuite le visage à la photo d'identité de l'ANRPTS (`EidResult.photo`,
    demandée à chaque ouverture de la page de contrôle, **jamais enregistrée**, journalisée `IdentityCheck`
    « review ») : Valider ; Nouveau selfie (motif, SMS `selfie_retake`, paiement bloqué jusqu'au suivant) ;
    Identité usurpée (motif : contrats payés refusés et remboursés, actifs résiliés et attestations révoquées
    (`policies.services.cancel_for_identity_fraud`), compte désactivé, NNI, nom et connexions retirés, SMS
    `identity_rejected`). Selfie en stockage privé, chaque consultation journalisée ; `SELFIE_THROTTLE_RATE`
  - `companies` : entreprises (NIF, RC, statut de vérification), pièces,
    membres (administrateur / gestionnaire), flotte, devis groupés, commandes ;
    tout part de `services.member_company(user)`
  - `catalog` : compagnies, produits (branche `auto` ou `travel`), facteurs tarifaires, logos ;
    voyage : plafonds en euros (`Product.limits`, frais médicaux ≥ 30 000 € validés par
    `Product.clean`), assistance 24 h/24 (`Insurer.assistance_phone`), facteurs `trip_days` et `age`
    (`Product.travel_premiums`) ; commandes `seed_demo` et `import_logos`
  - `policies` : véhicules, devis, polices (cycle de vie dans `services.py`),
    sinistres, commissions (taux de la compagnie, démo 10 %), portail assureur (API `/api/insurer/*`, toujours
    filtrée sur la compagnie de l'agent via `services.insurer_*`, filtre `?branch=auto|travel`).
    **Voyage** : un voyage est un bien assuré de type `trip` (`Trip` : destinations ISO,
    départ, retour ; `Traveler` : NNI, nom, passeport, naissance, `verified` / `declared`) ;
    préparation et devis dans `travel.py` (`/api/trips…`, `/api/company/trips…`), même cycle
    de vie que l'auto dans `services.py`. Pays : `countries.json` (FR, AR, EN), identique à
    `frontend/lib/countries.json` (test)
  - `payments` : un adaptateur par opérateur (`providers.py`), callbacks signés
    HMAC et idempotents (point d'entrée public : `PAYMENT_CALLBACK_THROTTLE_RATE` 120/min par IP, 16 Ko au
    plus, opérateur inconnu refusé sans trace, 2 Ko gardés d'un rappel refusé), remboursements ; un paiement porte une police OU une
    commande (`policies.Order`), remboursable ligne par ligne
  - `attestations` : numéro `SN-AAAA-NNNNNN`, signature Ed25519, QR, vérification
    publique `/v/<jeton>` (logo et nom en tête), révocation, données de l'app de contrôle hors ligne
    (`offline.py`, section « Application de contrôle ») ; voyage : une attestation par voyageur
    (`Attestation.traveler`), PDF français, arabe et anglais (`pdf_travel.py` : nom et n° de passeport,
    naissance, destinations, dates, garanties et plafonds, assistance 24 h/24, mention Schengen) ;
    PDF bilingue de l'auto (`pdf.py`, fpdf2 + HarfBuzz
    pour l'arabe ; symbole arche et élan en tête, vectoriel, `logo.py` : fpdf2 ne lit pas
    les masques, la coupure passe par un `clipPath` ; mention « SPÉCIMEN »
    selon `Attestation.specimen`, décidé à l'émission puis figé (voir « Partenariat signé ») ; le ZIP des attestations d'une flotte passe par le même rendu)
  - `notifications` : SMS (et e-mail) derrière une interface, modèles FR + AR.
    **Tous les messages aux clients partent par SMS**, jamais par WhatsApp
    (attestation, refus, sinistres, rappels de renouvellement).
  - `settlements` : **reversement des primes aux compagnies** (convention, articles 6, 7 et 13 ; Sanad
    encaisse, retient sa commission, reverse le solde). `SettlementLine` : une ligne à l'acceptation
    (`record_acceptance`, appelé par `policies.services._activate`) et une ligne négative au remboursement d'un
    contrat **déjà accepté** (`record_refund`, appelé par `payments.services._refund` ; commission réduite dans
    la même proportion) ; un contrat refusé n'a aucune ligne. `Statement` (relevé `RV-AAAA-NNNNNN`) : lignes pas
    encore relevées d'une compagnie jusqu'à une date d'arrêt (au plus tard hier), totaux figés, échéance arrêté +
    `REMITTANCE_DAYS` (7) ; solde ≤ 0 → reporté. `Remittance` : virements faits (plusieurs possibles, jamais plus
    que le solde). Back-office : « Établir les relevés », « Enregistrer un virement… », CSV ; commande
    `issue_statements`. Portail : `/api/insurer/settlements`, `/api/insurer/statements/<id>[/csv]`
  - `complaints` : **registre des réclamations** (article 9, annexe 2), saisi par l'équipe au back-office
    (`REC-AAAA-NNNNNN`) ; partie qui répond déduite de l'objet (souscription, paiement, autre → Sanad ;
    garanties, sinistre → compagnie) ; réponse sous `COMPLAINT_ANSWER_DAYS` (15), texte obligatoire ; jamais
    supprimée. **Dépôt par le client dans l'app** (`services.file_by_customer`, `GET/POST /api/complaints`,
    particuliers seulement, `COMPLAINT_THROTTLE_RATE` 10/jour) : objet, contrat facultatif (le sien, jamais un
    brouillon ; obligatoire pour garanties et sinistre), texte de 10 à 2 000 caractères ; SMS
    `complaint_received` (qui répond, délai), puis `complaint_answered` à la réponse du back-office (texte lu
    dans l'app). Pas encore de réponse de la compagnie dans son portail
  - `audit` : journal append-only (`record(...)` pour toute action sensible)
  - `backoffice` : site d'administration de Sanad (`site.py` : tableau de bord
    « À traiter », menu par métier), thème, gabarits, actions avec motif
    (`actions.reason_page`), pastilles (`ui.py`). Textes en `_()` (français) et
    traduction arabe dans `locale/ar/LC_MESSAGES/django.po`, compilée par
    `python manage.py compile_translations` (pas besoin de gettext).
    **Reporting BCM** (`reporting.py`, page `/admin/reporting/bcm/`, commande `export_bcm`) : ZIP de CSV d'une
    période terminée (synthèse, contrats, encaissements, remboursements, sinistres, réclamations, reversements),
    **sans donnée personnelle** (numéro de contrat Sanad seulement), journalisé ; format provisoire en attendant
    celui de la BCM. CSV : `exports.csv_text` (« ; », marque UTF-8, formules neutralisées)
- `frontend/` : Next.js 16 (App Router), TypeScript, CSS maison
  (`app/globals.css`, pas de Tailwind). Mobile d'abord, max 480 px.
  - Textes : **toujours** dans `lib/i18n.tsx`, en **français ET arabe**
    (l'arabe s'affiche en RTL). Jamais de texte en dur dans les écrans.
  - **Refus de l'API** (audit § 7.1) : **tout refus porte un code** (`ValidationError(..., code=…)`, variables
    éventuelles dans `params=`, `LoginError(message, code)`, `OtpError(message, code)`, `{"detail", "code"}` dans une
    vue) ; conversion unique `config/api_errors.py` (`error_response`, et `EXCEPTION_HANDLER` qui ajoute le code des
    erreurs de DRF : champ manquant, `throttled` avec `params.minutes`, accès refusé…). L'app affiche `errorText` de
    `lib/api.ts` : clé `err_<code>` de `lib/i18n.tsx` (ou `TRANSLATED_CODES`, ou une famille travelErr_ / claimErr_ /
    complaintErr_), variables mises en forme (chiffres, plaque) ; **en arabe, jamais le texte français du serveur**
    (`err_generic` faute de traduction). `tests/test_api_error_codes.py` refuse tout refus sans code et tout code sans
    texte en français et en arabe (back-office, `admin.py`, `forms.py` et `logos.py` exceptés).
  - API : `lib/api.ts` ; `/api`, `/v` et `/media` sont relayés vers Django
    (`next.config.ts`).
  - **Porte d'entrée unique** : `lib/spaces.ts` (`homeFor(rôle)` : customer →
    `/`, company_member → `/entreprise`, insurer_agent → `/assureur`, staff →
    `/admin/` ; `useSpace(rôle)`, garde-fou de chaque espace ; `logout`). Ne
    jamais coder une redirection liée au rôle ailleurs. `/connexion` a deux
    onglets (Particulier : `OtpLogin`, qui demande d'abord `POST /api/auth/phone` : numéro inconnu →
    `/inscription` ; Professionnel : `ProAuth`) ; les
    anciennes `/assureur/connexion` et `/entreprise/connexion` redirigent.
  - **Inscription d'un particulier** (`app/inscription/`, numéro inconnu sur `/connexion`) : 4 étapes avec
    indicateur vertical (`layout.tsx` : en cours en `--green`, à venir grisées, faites cochées ; l'écran de
    l'étape sous son titre ; transitions nav-forward / nav-back, profondeurs dans `lib/screens.ts`) :
    1. `/inscription` téléphone + case « J'accepte les conditions d'utilisation et la politique de
       confidentialité » (pages `/conditions`, `/confidentialite`, FR + AR, texte provisoire « À valider par
       un juriste », `components/LegalPage.tsx`) ; 2. `/inscription/sms` ; 3. `/inscription/identite` (NNI :
       valide → « Bienvenue, <nom> » puis selfie (`signup_step` « selfie », même écran) ; pas d'eID, non vérifié ou ANRPTS injoignable → « Continuer », le
       profil relance la vérification restée sans réponse, `identity_pending` ; introuvable ou NNI déjà
       associé → à corriger) ; 4. `/inscription/code` (code PIN). Retour : 2 → 1, 4 → 3. Reprise : avant
       le SMS, brouillon de l'appareil (`lib/signup.ts`, numéro et conditions, jamais le code) ; après,
       étape donnée par le serveur (`signup_step`). Numéro connu : connexion habituelle, sans étapes.
    Compte créé avant les conditions : `/connexion/conditions` (une case, un bouton), via le 403
    `terms_required` (`gateUrl` de `lib/api.ts`).
  - **Code PIN des particuliers** : `/connexion/code` (après le SMS : compte sans code « Choisissez
    votre code » puis « Confirmez votre code » ; compte qui a déjà un code, nouvel appareil « Entrez
    votre code », et « Code oublié ? » y mène au choix d'un nouveau code ; ensuite « Entrez votre
    code » (titre centré, sans salutation), « Code oublié ? » → `/connexion?oubli=1` → SMS → nouveau code),
    `/profil/code` (« Changer mon code »). Pavé `components/SecurePinPad.tsx` : **disposition fixe**
    d'un clavier de téléphone (1 2 3 / 4 5 6 / 7 8 9 / vide 0 Effacer), identique en français et en
    arabe (chiffres 0-9), plus aucun mélange ; nouvelle `key` du pavé = saisie vidée. **Touches
    illuminées** à l'appui (classe `.is-lit` : fond `--green`, chiffre `--on-green`, `scale(0.96)` ;
    « Effacer » : fond `--line`), retour à l'état normal en fondu de 150 ms ; au doigt, à la souris et
    au clavier physique (0-9, Retour arrière, Entrée / Espace sur la touche) ; `:focus-visible`
    visible ; vibration brève (`navigator.vibrate(10)`) ; « réduire les animations » : couleur sans
    fondu ni réduction. **Jamais d'`<input>`** ni de stockage du code, 4 points, validation au 4e
    chiffre, touches ≥ 56 px. `api()` : 403
    `pin_required` / `pin_setup` → écran du code (`pinUrl`, retour à l'écran demandé) ; 401
    `pin_blocked` → `/connexion?raison=pin_blocked`.
  - Illustration du véhicule : `VehicleIllustration.tsx` (7 silhouettes originales,
    toujours gris métallisé, aucun logo de constructeur) ; contrat voyage dans le carrousel de l'accueil :
    `AircraftIllustration.tsx`, avion de ligne de profil dans le même style (même repère, même métal,
    aucune compagnie ni livrée) ; ailleurs, l'icône au trait `plane` (avion vu de dessus) ; type de carrosserie
    déduit de « marque et modèle » côté backend (`policies/body_types.py`,
    champ `body_type` de l'API), sans aucun champ de plus dans le formulaire.
  - Composants partagés : `components/Shell.tsx` (TopBar, Stepper, BottomNav…),
    `Logo.tsx` (logo arche et élan : `SanadMark`, `Wordmark`, `StackedLogo` ;
    l'élan coupe l'arche par un masque SVG, jamais par un trait couleur du fond), `InsurerLogo.tsx`, `OtpLogin.tsx`, `ProAuth.tsx`,
    `ClaimForm.tsx`.
  - **Navigation et transitions** (app client et espace entreprise ; portail assureur et
    back-office inchangés) : les écrans client sont dans le groupe `app/(client)/`, avec un
    layout partagé (`components/ClientChrome.tsx`) qui rend **une seule fois** la TopBar (titre,
    retour, étape) et la BottomNav, décrites par `lib/screens.ts` (une entrée par écran, avec sa
    profondeur : accueil 0 → véhicule 1 → devis 2 → paiement 3 → contrat 4 → sinistre /
    contrôle 5 ; onglets accueil, contrats, profil au niveau 0) ; le garde-fou du compte y est
    posé une fois (`SpaceProvider` de `lib/spaces.ts`). Transitions de vue React
    (`<ViewTransition>`, types `nav-forward` / `nav-back` / `nav-tab`, `lib/transitions.ts`) :
    avancer → glissement vers la gauche, revenir → vers la droite, entre onglets (et onglets de
    l'espace entreprise, `addTransitionType("nav-tab")`) → fondu ; **sens inversés en arabe** ;
    220 ms, ease-out ; TopBar et BottomNav ne s'animent jamais (`sn-topbar`, `sn-bottomnav`) ;
    en arabe, `<html dir="rtl">` reste posé mais `<html>` et `<body>` sont calculés de gauche à droite
    (leurs enfants repassent de droite à gauche) : sinon Chrome et Safari décalent tout le calque de la
    transition d'une largeur d'écran et rien n'est visible (`globals.css`, à ne pas retirer) ;
    aucune animation avec « réduire les animations ». Toujours `Link` de
    `components/NavLink.tsx` (le sens est calculé) ; `useNav().push` seulement après une action
    (paiement, formulaire). Nouvel écran client : l'ajouter à `lib/screens.ts`. Un écran qui
    remplace la barre du haut (contrat assuré) : `useHideTopBar`.
  - **Retour pendant un changement d'écran** (`components/NavProgress.tsx`, `lib/navProgress.ts`, partout où
    passent `Link` et `useNav().push` de `components/NavLink.tsx`, jamais `next/link` directement) : le lien
    ou le bouton touché reste « appuyé » (`data-pressed`) jusqu'à l'arrivée du nouvel écran, un second toucher
    ne relance rien ; après 150 ms sans nouvel écran, fine barre indéterminée `--green` sous la barre du haut
    (en haut de l'écran sans barre du haut), sens inversé en arabe ; aucune barre avec « réduire les animations ».
  - **Accueil client** (`app/(client)/page.tsx`) : contrats en cours (actifs, payés, brouillons)
    en **carrousel horizontal** pour que « Souscrire une assurance » reste visible sans défiler
    (vérifié à 390 × 844 et 360 × 740). Défilement natif en CSS (`.carousel` : `scroll-snap`,
    barre masquée), aucune bibliothèque ni défilement automatique ; carte ≈ 78 % de l'écran, la
    suivante dépasse au bord (sens inversé en arabe) ; un seul contrat → pleine largeur, sans
    points ni « Tout voir (n) ». Ordre : ce qui demande une action (en validation, brouillon à
    payer, expire dans 30 jours ou moins) puis par date de fin. Liste accessible (`role="list"`,
    « Mes contrats »). Espaces : `--section-gap` (37 px) entre deux sections, réutilisable ;
    24 px au moins entre le texte du bandeau vert et les cartes (la carte chevauche le bandeau,
    jamais son texte). Si un petit écran ne tient pas, on réduit les tuiles (`--tile-height`),
    jamais les espaces entre sections.
  - **Assurance voyage** : `/voyage` (destinations et dates) → `/voyage/[id]/voyageurs` (« M'ajouter »
    pré-rempli avec le NNI du profil, nom affiché dès le NNI vérifié, sinon « nom du passeport » ; client non
    vérifié : bandeau « Vérifier avec Houwiyeti » à la place, retour à l'étape après le profil ; entreprise non
    vérifiée : note, pas d'ajout) →
    `/voyage/[id]/offres` → `/paiement/[id]` (écran commun, étapes du voyage via `useFlow`) →
    contrat (attestation PDF de chaque voyageur, assistance 24 h/24). Composants partagés avec
    l'onglet « Missions » de l'espace entreprise : `components/Travel.tsx` (`base` "" ou
    "company/"). Pays : `lib/countries.ts`. Onglet Contrats : filtre Tous / Auto / Voyage.
  - **Chargement** : jamais d'indicateur plein écran ; squelettes (`components/Skeletons.tsx`,
    blocs `--line`) aux dimensions du contenu, et tout ce qui dépend des données bascule d'un
    coup (rien ne doit être poussé ensuite). Dernières données de chaque écran en mémoire
    (`lib/cache.ts`, `useLoad`, `cachedPolicy`, `prefetch` de l'écran suivant probable),
    vidées à chaque `setToken` (connexion, déconnexion). Erreur de formulaire : `ErrorLine`
    (place réservée). Langue et sens de lecture posés avant l'affichage (`LANG_BOOT_SCRIPT`) ;
    barre du haut et étapes de même hauteur en français et en arabe.
  - Téléphones : **jamais d'indicatif +222 affiché ni saisi** (Sanad n'existe qu'en Mauritanie) ;
    `PhoneInput` (8 chiffres groupés « 36 00 00 01 », un « +222 » tapé ou collé est retiré),
    `formatPhone` ; l'appelant envoie `+222${chiffres}`. Champs écrits de gauche à droite
    (numéros, NNI, e-mails) : `dir="ltr"` sur l'`.input`, alignés à droite en arabe (`globals.css`).
  - Validation des champs : `components/FormValidation.tsx` (monté dans le layout)
    remplace la bulle du navigateur (langue et style du système) par un message
    sous le champ, traduit (`field*` dans `lib/i18n.tsx`). Garder les attributs
    HTML (`required`, `type="email"`, `minLength`, `min`/`max`) dans un `.field`.
  - **Réclamations** : `/reclamations` (liste, statut, réponse ; accès par le Profil) et
    `/reclamations/nouvelle` (objet, contrat, texte ; `?contrat=<id>` depuis le lien « Faire une réclamation »
    d'un contrat). Texte du client et réponse en `dir="auto"`.
  - Portail assureur : `/assureur` (web, bureau d'abord, styles `.portal*`),
    réservé au rôle `insurer_agent`. Onglets : demandes, polices émises, sinistres, **Reversements** (prochain
    relevé, relevés avec CSV par contrat, suivi mensuel), vus du côté de la compagnie (« À recevoir », « Reçu »).

## Application de contrôle (`/verifier`)

App web des agents (police, gendarmerie, sécurité routière) : vérifie une attestation en scannant son QR code,
**même sans internet**. Publique, sans compte ni connexion (comme `/v/`), hors des espaces client, entreprise et
assureur (pas dans `lib/screens.ts`, ni `useSpace`).

- **Principe** : le QR code porte `…/v/<jeton>` ; le jeton (`attestations/signing.py`) est signé en Ed25519, son
  « k » désigne la clé. L'app vérifie la signature dans le navigateur (`@noble/ed25519`, embarqué, règles strictes
  RFC 8032 comme libsodium) avec les clés gardées sur le téléphone, puis annulation et dates.
- **Backend** (`attestations/offline.py`, vues dans `api.py`, limite `VERIFY_SYNC_THROTTLE_RATE` 600/h, cache HTTP,
  aucune donnée personnelle) : `GET /api/verify/keys` (clé actuelle + `ATTESTATION_PREVIOUS_PUBLIC_KEYS`, pour
  survivre à un changement de clé ; `signing.verify` choisit la clé par « k », sinon `UnknownKey`, statut
  `unknown_key` aussi sur `/v/`) ; `GET /api/verify/revoked?since=` (numéro + date d'annulation seulement, liste
  **signée** comme un jeton, `generated_at`, par différence, 10 min de recouvrement) ; `GET /api/verify/directory`
  (compagnies : nom, assistance ; formules : code → nom). `/api/verify/public-key` inchangée.
- **Règle hors ligne** : `offline.offline_check` (référence) = `frontend/lib/verifyCore.ts` (sans aucun import de
  l'app : Node l'exécute tel quel). Ordre : « k » illisible → falsifiée ; clé absente → clé inconnue ; signature ou
  champs `n f t i g k` manquants → falsifiée ; annulée ; pas encore en vigueur ; expirée ; valable. Jour : date de
  Nouakchott (UTC). **Vecteurs partagés** : `python manage.py export_verify_vectors` →
  `frontend/tests/verify-vectors.json` (clé de test = octets 0..31, publique) ; `test_verify_offline.py` vérifie
  qu'il est à jour et lance `npm run test:verify` (`tests/verify.test.ts`, `node --test`) : même résultat exigé.
  Toute modification de la règle : les deux fichiers, puis régénérer les vecteurs.
- **App** (`app/verifier/`, `components/QrScanner.tsx`, `lib/verifyStore.ts`) : caméra arrière, `BarcodeDetector`
  sinon `jsqr` embarqué ; saisie du lien ou du numéro en secours (numéro seul : seulement « non annulé » ou
  « annulée », authenticité non vérifiée, dit à l'écran). Résultats en grand et en couleur : Valable · Expirée · Pas
  encore en vigueur · Annulée · Falsifiée · Clé inconnue, puis plaque (`formatPlate`) ou fin du passeport et
  destinations, compagnie et formule (annuaire), dates, numéro. « Vérifié sans réseau · annulations à jour du
  <date> » (date tirée de la liste signée) ; plus de 7 jours → orange, invitation à se connecter. Avec le réseau :
  mise à jour en arrière-plan à l'ouverture, puis `/api/verify/<jeton>` (4 s au plus) remplace le résultat hors
  ligne (« unknown » : on garde le hors ligne). Listes signées gardées telles quelles (localStorage), signature
  revérifiée à chaque ouverture : une liste modifiée est jetée et redemandée en entier. **Aucun historique**
  des contrôles. FR + AR (textes `ver*`), clair / sombre, boutons ≥ 56 px.
- **Installable** : manifeste propre `public/verifier/manifest.webmanifest` (« Sanad Contrôle », portée
  `/verifier`) ; service worker `public/verifier-sw.js` enregistré avec la portée `/verifier` **en production
  seulement** : écran servi depuis le cache puis rafraîchi, `/_next/static` gardés, nouvelle version = nouveau
  cache ; jamais l'API. Adresse à donner aux agents et installation : `DEPLOIEMENT.md`.
- **Test de bout en bout** : `npm run test:e2e` (Playwright, Chrome du poste ; Django de test signé avec la clé des
  vecteurs, `next build`) : ouverture en ligne, réseau vraiment coupé (relais local fermé), rechargement,
  vérifications FR, AR, sombre, liste ancienne ; captures 390 × 844 dans `audit-captures/verifier/` (hors dépôt).
  Pas dans la CI (la CI lance `test:verify`).

## Configuration et production

- **DEBUG faux par défaut** : le `.env` local porte `DJANGO_DEBUG=1`. Hors DEBUG,
  `config/production.py` refuse de démarrer (clé secrète, PostgreSQL, SMS et
  e-mails réels, paiement opérationnel avec secret, clé de signature,
  application d'authentification du back-office, `ATTESTATION_VERIFY_BASE_URL` en https et finie par `/v/`…). Toute nouvelle variable indispensable y ajoute sa règle et
  son test (`tests/test_production_settings.py`).
- **DEMO_MODE** (distinct de DEBUG) : simulateurs, comptes démo, `reset_demo`.
  Ne lève aucune autre protection. **Démo en ligne** (DEMO_MODE sans DEBUG, `DEMO_PHONES_ONLY`) : envois
  « demo » (`notifications/backends.py` : `DemoBackend` pour les SMS, `DemoEmailBackend` pour les e-mails ; rien
  ne part, ni code ni lien dans les journaux), refusés par `production.py` hors DEMO_MODE ; codes SMS seulement
  pour les numéros `+222` + `DEMO_PHONE_PREFIX` (2000 : agents 20 00 00 01 à 04, entreprise démo 20 00 00 05),
  sinon 400 `demo_phone_only` « Seuls les numéros de démonstration sont acceptés » (FR + AR, traduit par `lib/api.ts`) ; pour
  eux, code fixe `DEMO_OTP_CODE` (6 chiffres, ni suite ni répétition, obligatoire en démo en ligne, **interdit
  hors DEMO_MODE**), jamais affiché : le porteur le donne aux invités. En local (DEBUG), tous les numéros.
- Tests : `config/settings_test.py` (DEBUG, sans démo ni `.env` local).
- **Hébergement de la démo : Render** (`render.yaml`, mode d'emploi dans `DEPLOIEMENT.md`) : `sanad-web`
  (Next.js) et `sanad-api` (Django, Docker) publics, en offre **Starter** (≈ 7 $ / mois chacun) : **toujours
  allumés, plus de mise en veille** ni de réveil d'une minute ; Postgres **gratuit** (expire après 30 jours : à
  recréer chaque mois), pas de worker Celery (bloc commenté), reste du pilote en commentaire (disque, réseau
  privé, base payante, worker).
  `BACKEND_URL` = adresse https de Django, **lue au build** (rewrites figés ; `next.config.ts` refuse un build
  Render sans elle) ; `RENDER_EXTERNAL_HOSTNAME` ajouté à `ALLOWED_HOSTS`. Image : traductions et
  `collectstatic` (WhiteNoise, manifeste) à la construction ; `render-start.sh` : `migrate`, `seed_demo` (DEMO_MODE,
  idempotent, test), gunicorn sur `$PORT`. `/api/health` répondue avant le contrôle du Host
  (`config/middleware.py`). Fichiers déposés éphémères (perdus à chaque redémarrage ou déploiement, faute de disque) : `logo_url` renvoie
  `None` pour un logo disparu, `/media/` servi par Django en démo (logos seulement). Démo jamais référencée
  (`X-Robots-Tag`, `app/robots.ts`, métadonnées). `docker-compose.demo.yml` : la même démo en local.
- Codes SMS : 5 par numéro et par heure, tous parcours confondus
  (`OTP_MAX_SMS_PER_PHONE_PER_HOUR`, dans `accounts.services.send_code`) : la
  protection principale. Par adresse IP : 60 par heure (`OTP_THROTTLE_RATE`), car
  une adresse d'opérateur mobile est partagée. `NUM_PROXIES` = relais de
  confiance devant Django, **obligatoire et explicite en production**. Next.js relaie `X-Forwarded-For` sans rien
  ajouter ; chaque passage par Render ajoute une adresse : démo (téléphone → Render → Next.js → Render
  → Django) **2** (test `test_ip_limits_apply_to_the_phone_not_to_nextjs`), Django sur réseau privé 1.
- **Surveillance** : Sentry si `SENTRY_DSN` (`config/monitoring.py`,
  `data_collection` : aucune donnée personnelle) ; alertes e-mail toutes les
  15 min au groupe « Équipe Sanad » (`backoffice/monitoring.py` : paiement en
  attente > 1 h, montant encaissé incohérent, envois en échec, compte qui consulte plus de `TRAVELER_CHECK_ALERT` (30) NNI de voyageurs
  différents en 24 h, signalé une fois) ; `GET /api/health` (base joignable) pour
  l'hébergeur. Un envoi qui échoue est enregistré (`NotificationFailure`, numéro
  masqué) et ne fait jamais échouer l'opération qui l'a demandé.
- Jamais de code SMS ni de lien de mot de passe dans les journaux hors DEBUG
  (`notifications/backends.redact`).
- **Connexions à l'app** (`accounts/tokens.py`, modèle `AuthToken`) : un jeton
  par appareil, seule son empreinte SHA-256 est enregistrée ; 30 jours pour un
  particulier, **qui repartent à chaque bon code PIN** (un client actif ne refait jamais le SMS, un
  appareil inutilisé 30 jours est déconnecté), 8 h pour un compte pro (`AUTH_TOKEN_TTL_*`). Expiré ou révoqué →
  401 (l'app renvoie vers `/connexion`). `POST /api/auth/logout` (appelé par
  `logout()` de `lib/spaces.ts`), `POST /api/auth/logout-others` (Profil).
  Tout nouveau mot de passe (`User.set_password` puis `save`) ferme toutes les
  connexions du compte. Nettoyage : tâche Celery quotidienne et
  `manage.py purge_expired_tokens`. Ne jamais revenir au `Token` DRF.
- **Code PIN des particuliers** (`accounts/pin.py` ; comptes pro et back-office inchangés) : le
  jeton d'un particulier n'ouvre rien sans le code PIN (403 `pin_required`, ou `pin_setup` juste
  après le SMS pour un compte sans code, 30 min pour l'inscription et le choix du code) ; le bon code ouvre une session de `PIN_SESSION_IDLE`
  minutes d'inactivité (15). Vues sans code : `pin_exempt` (code PIN, déconnexion, SMS) ; vue
  publique (`AllowAny`) : traitée en visiteur. Code haché (hacheur de mots de passe de Django,
  `User.pin`), jamais en clair ni dans les journaux. 3 codes faux de suite (déverrouillage ou
  ancien code au changement) → jeton de l'appareil supprimé, audit `pin.blocked`, retour au SMS ;
  limite `PIN_THROTTLE_RATE` (30/h par compte). Refusés : 4 chiffres identiques, suites (1234,
  4321, 0123), paires répétées (1212, 2020), années 1940 → année en cours, 4 derniers chiffres du
  numéro. **Plusieurs appareils** : après le SMS, un compte qui a déjà un code le saisit (état
  `verify`, mêmes 3 essais) et l'appareil est connecté sans fermer les autres. « Code oublié ? »
  après le SMS : nouveau code, **tous les autres appareils fermés**, SMS `pin_reset` au client
  (FR + AR, audit `pin.reset`) ; premier code : audit `pin.set`, sans SMS ; « Changer mon code »
  (Profil) ferme aussi les autres appareils et envoie le même SMS (audit `pin.changed`). API : `GET /api/auth/pin`
  (`setup`, `verify`, `locked`, `open`), `POST /api/auth/pin/setup|unlock|change`.
- **Back-office** : second facteur par application d'authentification (TOTP,
  `accounts/totp.py`, un code ne sert qu'une fois, 5 essais) ; QR code au premier
  accès. `BACKOFFICE_2FA=totp` obligatoire en production ; `sms` ou `off`
  seulement en DEBUG. Téléphone perdu : `manage.py reset_totp <téléphone>`
  (audit « totp.reset »). Session : 8 h, fermée avec le navigateur.
- CI GitHub (`.github/workflows/ci.yml`) : pytest, build, pip-audit, npm audit.

## Règles métier à respecter

- Cycle de vie d'une police : `draft → paid → active → expired`,
  `paid → refused` (remboursement automatique), `active → cancelled`
  (attestation révoquée). Toute transition passe par `policies/services.py`.
- **Deux usages de véhicule seulement**, particuliers comme flottes : `personal`
  (Personnel : trajets privés, famille) et `commercial` (Commercial : livraisons,
  marchandises, VTC…) — `policies.models.VehicleUsage`. Dans l'app, les boutons
  disent seulement « Personnel » / « Commercial » ; la précision reste au back-office. Plus de « taxi » (refusé
  par l'API ; anciens véhicules et devis passés en commercial, montants inchangés).
- Un véhicule ne peut pas être couvert deux fois sur la même période : vérifié au
  devis **et revérifié à la confirmation du paiement** (sinon paid → refused,
  remboursement automatique).
- Immatriculation : enregistrée sous une seule forme (`normalize_plate` : majuscules,
  sans espaces, ex. `6602BA00`), sinon la règle précédente ne reconnaît pas le
  véhicule ; affichée par groupes « 66 02 BA 00 » (`formatPlate` dans
  `lib/format.ts`, `format_plate` pour le PDF et la vérification publique).
- Sinistre : déclaré par le client (ou, pour un véhicule de flotte, par tout
  membre de l'entreprise, qui reçoit les messages) sur un contrat actif ou échu, date dans la
  période couverte ; `submitted → in_review → closed` (note de clôture
  obligatoire, envoyée au client). Traité par l'assureur dans son portail,
  ou par l'équipe au back-office en renfort. Photos en stockage privé.
- **Voyage « Monde entier »** (valable partout, Schengen compris) : 1 à 92 jours, départ et
  retour compris (aller-retour dans la journée = 1 jour), départ au plus tôt aujourd'hui ;
  contrat du départ au retour ; plusieurs voyageurs (9 au plus pour un particulier, 50 pour
  une entreprise), un paiement, **une attestation par voyageur**. **Demandeur vérifié** : particulier à
  l'identité vérifiée (`kyc_required`) ou entreprise vérifiée (`company_unverified`), sinon le nom officiel
  d'un NNI serait donné à n'importe quel compte. Chaque voyageur :
  `verify_eid(NNI)` → eID valide : nom officiel de l'ANRPTS, jamais modifiable ; pas d'eID
  (souvent un enfant) : nom saisi tel que sur le passeport, marqué « déclaré », visible par
  l'assureur ; NNI introuvable ou injoignable : refusé, mêmes messages que le profil. Résultat
  gardé 30 min par compte ; limite propre `TRAVELER_CHECK_RATE` (150 par jour et par compte). **Un NNI, un seul
  contrat voyage à la fois** : vérifié au devis et à la confirmation du paiement (sinon
  `paid → refused`, remboursement). Voyageurs figés une fois payé. Tarif par voyageur : tranches
  de durée (1-8, 9-15, 16-31, 32-62, 63-92 j) × âge au départ (moins de 16, 16-65, plus de 65
  majoré). Aucune offre sous 30 000 € de frais médicaux. Pas de rappel de renouvellement.
  Sinistre voyage : types frais médicaux, rapatriement, bagages, retard, vol, autre ;
  voyageur concerné ; rappel d'appeler d'abord l'assistance 24 h/24.
- Particulier : **identité vérifiée avant tout paiement** (eID Houwiyeti auprès
  de l'ANRPTS, jamais à la main au back-office), **puis un selfie envoyé** (contrôlé après coup au
  back-office, sans faire attendre le client) ; devis et police brouillon
  restent possibles. NNI introuvable → « Ce NNI est introuvable. Vérifiez les
  chiffres saisis et réessayez » ; pas d'eID → « Créez votre identité numérique dans
  l'application Houwiyeti, puis réessayez » ; injoignable → « Service
  indisponible, réessayez dans quelques minutes » (FR + AR).
- Espace entreprise : une entreprise ne voit jamais les données d'une autre ;
  pas de paiement tant qu'elle n'est pas vérifiée (NIF + RC) ; mobile money
  uniquement, plafond `PAYMENT_MAX_AMOUNT`.
- **RC automobile : tarif homologué par l'État**, donc identique chez tous les
  assureurs. La comparaison joue sur les formules étendues et le service.
- Paiements : ne jamais activer une police sans callback valide (signature,
  montant exact). Le fournisseur `simulated` est interdit en production. **En DEMO_MODE** (simulateur actif),
  l'écran de paiement propose Bankily, Masrvi et Sedad (`providers.DEMO_OPERATORS`, `DemoOperatorProvider` :
  contrat et secret du simulateur, nom de l'opérateur gardé sur le paiement) et le bouton « Confirmer le
  paiement (démonstration) » (API : `simulator` = `demo` ; `dev` en développement → « Simuler la confirmation
  (développement) ») ; hors DEMO_MODE, ces noms renvoient aux vrais adaptateurs (non écrits, refusés).
  Écran de paiement : identité, puis selfie (seul le bandeau de l'étape manquante s'affiche), puis Payer.
- Aucune donnée de compte mobile money stockée ; seules les références.
- **Jamais d'effet rétroactif** (`policies.services.check_not_backdated`, au lancement du paiement et à sa
  confirmation, particuliers et commandes) : un brouillon auto dont la date d'effet est passée repart d'aujourd'hui
  pour la même durée, prime inchangée (audit « policy.redated ») ; voyage dont le départ est passé : refusé au
  paiement (`travel_departed`), ou `paid → refused` et remboursé s'il part avant la confirmation (SMS
  `policy_refused_departed`). Sinon un sinistre survenu avant le paiement serait couvert.
- **Montant encaissé ≠ montant demandé** : contrat non payé, montant reçu remboursé aussitôt (même au-delà du
  montant demandé ; paiement « remboursé », un rappel rejoué ne rembourse pas deux fois), SMS
  `payment_amount_mismatch` au client (ou au membre qui a commandé), alerte à l'équipe.
- **Reversement** : jamais d'écriture à la main sur les lignes ni les relevés (tout passe par
  `settlements/services.py`) ; un remboursement d'un contrat accepté va sur le relevé suivant. Ouvert : commission
  sur la prime **hors taxes** (taxes inconnues de l'app, calcul sur la prime totale) et taux **par produit**
  (annexe 1 ; aujourd'hui par compagnie).
- Pièces justificatives (NIF / RC des entreprises) et selfies d'identité : stockage privé (`PRIVATE_MEDIA_ROOT`,
  `accounts/storage.py`), type vérifié sur le contenu, jamais d'URL publique ;
  ouvertes seulement au back-office, chaque consultation journalisée.
- Vérification publique : données personnelles **masquées**.
- **Partenariat signé** (`Insurer.partnership_signed`, case du back-office, audit « insurer.partnership_changed » ;
  `catalog/services.py`, audit § 9.2) : mention « SPÉCIMEN » décidée **par attestation à l'émission**
  (`Attestation.specimen` = DEMO_MODE ou compagnie non partenaire), figée ensuite (la fin d'un partenariat ne change
  pas une attestation émise pendant celui-ci). **Vraie vente** (`settings.REAL_SALES` : ni DEBUG ni DEMO_MODE, fixé
  au démarrage ; les tests le règlent eux-mêmes) : seules les formules d'une compagnie partenaire **et** au tarif
  officiel (pas `is_indicative`) sont proposées au devis (`sellable`) et payables (`check_sellable`, particuliers et
  commandes ; 400 `product_not_sellable`, traduit par `lib/api.ts`). Développement et démonstration : tout le
  catalogue. Plus de réglage `ATTESTATION_SPECIMEN`.
- Attestation PDF : jamais de prime dessus ; mention « SPÉCIMEN » obligatoire
  tant qu'aucun partenariat n'est signé avec la compagnie.

## Données et marques

- Catalogue démo (`seed_demo`) : **NASR, MAR, MEDINA Assurances, IMAN Assurance** ;
  voyage « Monde entier » chez NASR, MAR et IMAN (MEDINA : auto seulement), plafonds et
  numéros d'assistance fictifs.
  Agents démo `agent@<code>.test` (`+22220000001` à `+22220000004`), mot de
  passe = `DEMO_PASSWORD`, posé **uniquement en DEMO_MODE** (jamais en dur dans
  le code). Compte équipe démo : groupe « Équipe Sanad », jamais superutilisateur (droits métier remis à chaque `migrate`,
  `backoffice/permissions.py` : une nouvelle table est ouverte à l'équipe sans relancer `seed_demo`). Registre eID
  simulé : NNI `1234567890` = « Sidi Mohamed » / « سيدي محمد », `111…` NNI
  introuvable, `000…` pas d'eID valide (voyage : voyageur sans eID, nom déclaré), `999…` injoignable,
  tout autre NNI à 10 chiffres valide avec un nom
  fictif (toujours le même pour un NNI) ; jamais de téléphone renvoyé ; « photo d'identité » : silhouette
  grise marquée « SIMULATION ». **Les primes sont fictives** et
  marquées `is_indicative` (« Indicatif » dans l'app) : ne jamais les présenter
  comme de vrais tarifs.
- **Logos des compagnies** : uniquement les fichiers officiels fournis par les
  compagnies, déposés dans `backend/logos/` (hors dépôt git). Ne jamais
  télécharger, recréer ni dessiner un logo de compagnie. **Enregistrés dans la base** (`catalog/logos.py`,
  `InsurerLogo` à part pour ne pas alourdir les devis ; `Insurer.logo_type` / `logo_version`) : déposés au
  back-office (fiche compagnie, « nouveau logo ») ou par `import_logos` (qui garde aussi la copie fichier en
  local) ; type vérifié sur le contenu (PNG, JPEG, WebP, SVG nettoyé par liste blanche), 512 Ko au plus ; audit
  « insurer.logo_updated » ; servis publiquement et en cache par `/api/insurers/<code>/logo?v=<version>`.
  `logo_url` : la base, puis le fichier, sinon le sigle ; PDF : `logos.logo_bytes`.
- **Logo Houwiyeti** (boutons « Vérifier avec Houwiyeti » : Profil, inscription étape 3, paiement) :
  fichier officiel `frontend/public/partners/houwiyeti.png` (hors dépôt git, `LISEZMOI.md`),
  `components/HouwiyetiMark.tsx`, découpé en cercle ; sans fichier, un bouclier. Même règle : jamais
  téléchargé, recréé ni dessiné.
- Aucun partenariat signé à ce stade : ne pas publier ces noms hors démo.

## Design

Maquettes de référence (V2, contraste renforcé) : toile « Sanad – Maquettes »
dans Claude. Logo : piste A « L'arche et l'élan » (page « Logo · nouvelles pistes ») ;
icône de l'app `public/icon.svg` (+ PNG 192 / 512, `icon-maskable-512.png`, `apple-touch-icon.png`, `favicon-32.png`,
`favicon.ico` 16 + 32 px). **Adresses versionnées** (`?v=2`, les navigateurs gardent l'ancienne icône en
cache) : à changer **à chaque nouveau logo** dans `app/layout.tsx` (`ICON_VERSION`), `public/manifest.webmanifest`
et `backend/apps/backoffice/templates/sanad/icons.html` (fragment inclus par le back-office et la
vérification publique `/v/`), ainsi que l'app de contrôle (`public/verifier/manifest.webmanifest`,
`app/verifier/layout.tsx`, `public/verifier-sw.js`) ; un test vérifie qu'ils concordent. Palette dans `globals.css` (`--green #08603F`,
`--green-deep #062F22`, `--sand #F0A43A`, `--ink #0B1A14`). Contraste élevé,
cibles tactiles ≥ 44 px, vrais `<button>` / `<a>`, libellés accessibles.

**Mode sombre** : suit le réglage de l'appareil ; bouton soleil / lune à côté du
bouton des langues sur chaque écran (bascule clair ↔ sombre), et choix « Automatique /
Clair / Sombre » dans le Profil (`components/ThemeChoice.tsx`, `lib/theme.ts`, posé sur
`<html data-theme>` avant l'affichage). Toutes les couleurs passent par les
variables de `globals.css`, jamais de couleur en dur dans un écran. Texte sur un
aplat : `--on-green`, `--on-ink`, `--on-red`, `--on-sand` (le vert devient clair
en sombre, son texte devient foncé). Exceptions voulues : blanc sur le vert
profond des en-têtes, fond blanc du QR code et des logos des compagnies.

**QR code de l'écran de contrôle** (`/contrats/<id>/controle`) : carrés `--qr-ink` (#062F22, vert très foncé) sur
`--qr-paper` (blanc), mêmes valeurs en clair et en sombre (déclarées une seule fois dans `globals.css`, jamais
redéfinies par un thème), liseré de 2 px `--green` (contraste ≥ 3:1 sur les deux fonds ; `--sand` ne fait qu'environ
2:1 sur le blanc du mode clair), coins arrondis. Jamais de QR inversé, de fond coloré ni de logo au centre. Dessiné
par `components/QrCode.tsx` depuis la grille `GET /api/attestations/<id>/qr` (`attestations.services.qr_matrix` :
même contenu signé et même réglage que l'image, correction d'erreur M, marge de 4 carrés). Lisibilité vérifiée par
`tests/test_qr_readability.py` (OpenCV, détecteur Aruco, et zxing-cpp ; contenu signé figé ; densité 2 et 3, contraste −50 %, photo légèrement floue) : si
un cas échoue avec le vert, revenir au noir. **Noir sur blanc ailleurs** : carte du contrat (`qr.png`), PDF des
attestations (impression) et vérification publique `/v/`.

## Git

- Branche `main`, dépôt `mlobd19/Sanad`.
- Auteur des commits : `Mohamed Lemine OUBEID <ml.oubeid@gmail.com>`.
- Ne jamais committer : `.env`, `db.sqlite3`, `backend/logos/*` (sauf
  `LISEZMOI.md`), `node_modules`, `.venv`, `.next`.

## Pas encore fait (feuille de route)

1. Espace entreprise, suite : **santé de groupe** (l'auto de la flotte et le voyage
   des salariés sont faits ; un plan par produit)
2. Adaptateur ANRPTS réel pour l'eID Houwiyeti (`verify_eid`, dès réception de
   la documentation ; il doit renvoyer la photo d'identité, sans quoi le contrôle des selfies est impossible ;
   déclaration de sinistre et sinistres de flotte faits)
3. Mise en ligne : **démo prête** (Render, services Starter, base gratuite, `render.yaml`, `DEPLOIEMENT.md`) ; reste le pilote
   (offre payante : disque persistant, réseau privé, worker Celery)
4. Vraies intégrations : Bankily / Masrvi / Sedad (API marchandes),
   fournisseur SMS, envoi d'emails (SMTP)
5. Mode hors ligne (service worker) de l'app client (fait pour l'app de contrôle `/verifier`)
6. Réclamations : dépôt depuis l'espace entreprise et réponse de la compagnie dans son portail (dépôt par
   le particulier fait) ; reporting au format défini par la BCM

### Espace entreprise : décisions du porteur (20/11/2026)

1. **Compte entreprise distinct** des comptes particuliers.
2. Pièces à l'ouverture : **NIF et Registre du Commerce**.
3. Paiement : **mobile money uniquement** (pas de virement sur facture).
4. Produits : **Auto, Santé et Voyage** (dans cet ordre : auto et voyage faits).
5. Un gérant peut utiliser le même numéro que son compte particulier.
6. Inscription libre en ligne ; pas de paiement avant vérification NIF + RC.
Connexion : email + mot de passe + code SMS (mécanisme des comptes pro).
