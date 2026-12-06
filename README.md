# Vinyles · chezmoy.com

Petit site pour partager ma collection de vinyles et ma liste d'envies avec la famille.

- **Pages publiques** (sans compte, lecture seule) : `/collection` et `/envies`, avec recherche et tri.
- **Admin unique** (`/connexion`) : ajouter, modifier, supprimer, passer un disque des envies à la collection (« Je l'ai ! »).
- **Recherche Discogs** dans le formulaire d'ajout : remplit artiste, album, année, label, genre et récupère la pochette.

Stack : Python 3 + Flask + SQLite, servi par gunicorn dans un conteneur LXC Debian 12, exposé via Cloudflare Tunnel.

## Sécurité

- Mot de passe haché (scrypt), compte admin créé en ligne de commande, jamais stocké dans le dépôt.
- Session signée, cookie `HttpOnly` + `Secure` + `SameSite=Lax`, changer le mot de passe déconnecte toutes les sessions.
- Protection CSRF sur tous les formulaires, toutes les routes d'écriture exigent d'être connecté.
- 5 essais de connexion ratés par IP (30 au total) par quart d'heure.
- En-têtes de sécurité (CSP stricte, anti-iframe, nosniff).
- Les secrets (`.env`) et les données (`data/` : base + pochettes) sont exclus de Git.

## Installation sur Proxmox

1. Créer un conteneur LXC **Debian 12** (non privilégié, 1 cœur, 512 Mo de RAM et 4 Go de disque suffisent), par exemple avec le hostname `vinyles`.
2. Dans la console du conteneur (en root) :

   ```bash
   apt update && apt install -y git
   git clone https://github.com/<ton-compte>/vinyles.git /opt/vinyles
   bash /opt/vinyles/deploy/install.sh
   ```

3. Créer le compte admin (12 caractères minimum) :

   ```bash
   runuser -u vinyles -- /opt/vinyles/venv/bin/flask --app /opt/vinyles/app.py set-password
   ```

   La même commande sert à changer le mot de passe plus tard.

4. *(Optionnel)* Recherche Discogs : générer un jeton sur <https://www.discogs.com/settings/developers>, le mettre dans `/opt/vinyles/.env` (`DISCOGS_TOKEN=...`) puis `systemctl restart vinyles`.

5. Brancher le tunnel : Cloudflare Zero Trust > Networks > Tunnels > `chezmoy` > **Public Hostname** > Add :
   - Subdomain `vinyles`, domain `chezmoy.com`
   - Service : `HTTP` > `<IP du conteneur>:8000`

## Mise à jour

Après un `git push` depuis le PC :

```bash
bash /opt/vinyles/deploy/update.sh
```

## Sauvegarde

Tout ce qui compte est dans `/opt/vinyles/data/` (base SQLite + pochettes) et `/opt/vinyles/.env`.
Le plus simple : une sauvegarde planifiée du conteneur dans Proxmox (Datacenter > Backup).

## Développement local (Windows)

```powershell
python -m venv venv
venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # puis mettre une SECRET_KEY et COOKIE_SECURE=0
venv\Scripts\flask --app app set-password
venv\Scripts\flask --app app run --debug
```

Le site est alors sur <http://127.0.0.1:5000>.
