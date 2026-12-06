# Projet : site de collection de vinyles (chezmoy.com)

## Objectif
Un petit site web à partager avec ma famille, qui montre :
- **Ma collection** : les vinyles que je possède.
- **Ma liste d'envies** : les vinyles que je veux (pratique pour les idées de cadeaux).

Les visiteurs (la famille) consultent le site **sans compte, en lecture seule**.
Un **bouton de connexion** est réservé à moi seul (un seul compte admin, mes identifiants) : une fois connecté, je peux ajouter, modifier, supprimer des vinyles et les faire passer de la liste d'envies à la collection.

## Ce qui est déjà en place
- **Serveur maison sous Proxmox.**
- **Nom de domaine : `chezmoy.com`** (jeu de mots avec mon nom de famille, Moy), DNS géré par Cloudflare.
- **Cloudflare Tunnel opérationnel** :
  - Tunnel créé depuis le tableau de bord Cloudflare Zero Trust (rubrique Tunnels), type Cloudflared, nommé `chezmoy`.
  - `cloudflared` tourne dans un conteneur LXC Debian 12 (bookworm) dédié sur Proxmox, hostname `CloudFlared`, en root.
  - Installé en tant que service (`cloudflared service install <jeton>`), il redémarre donc avec le conteneur. Le connecteur est connecté.
  - Aucune redirection de port n'est ouverte sur la box : tout passe par le tunnel.

## Choix techniques (décidés le 2026-12-06)
- **Python 3 + Flask + SQLite**, servi par gunicorn (service systemd `vinyles`, port 8000) dans un **conteneur LXC Debian 12 dédié**, code dans `/opt/vinyles`.
- Pochettes : recherche via l'**API Discogs** (jeton `DISCOGS_TOKEN` dans `.env`) + upload manuel, fichiers stockés dans `data/covers/`.
- Compte admin unique en base, créé avec `flask --app app.py set-password` (hash scrypt).
- Code sauvegardé sur **GitHub, dépôt public** : jamais de secret ni de `data/` dans Git (`.gitignore`).
- Installation : `deploy/install.sh` ; mise à jour : `deploy/update.sh`. Détails dans le README.

## Ce qu'il reste à faire
1. ~~Choisir la stack~~ (fait, voir ci-dessus).
2. ~~Développer le site~~ (première version écrite, à tester).
3. **Brancher le site sur le tunnel** : dans Cloudflare Zero Trust > Tunnels > `chezmoy` > Public Hostname, ajouter par exemple `vinyles.chezmoy.com` en le faisant pointer vers `http://<IP locale du conteneur du site>:<port>`.

## Points d'attention
- Les conteneurs LXC Debian de Proxmox sont minimalistes : il n'y a ni `sudo` (on est déjà root) ni `curl` par défaut, à installer avec `apt install curl -y`.
- L'authentification doit être solide, puisque le site est exposé sur Internet : mot de passe haché, session sécurisée, et aucune route d'écriture accessible sans être connecté.
- Préférer une solution simple et légère à maintenir : c'est un projet perso pour quelques visiteurs.
