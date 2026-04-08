# ⚡ Swiptch — Gestionnaire de configuration IP

Swiptch permet de changer rapidement la configuration réseau d'un PC (IP statique, DHCP, DNS, IPv6) depuis une interface graphique simple et portable.

**Fonctionne sur Windows et macOS. Aucune installation requise.**

---

## Démarrage rapide

### Windows
Double-cliquez sur **`Swiptch.exe`**  
→ La boîte de dialogue Administrateur apparaît, cliquez **Oui**.

*Ou, si vous avez Python installé :*
```
lancer.bat
```

### macOS
```bash
bash lancer.sh
```

---

## Fonctionnalités

| Fonctionnalité | Description |
|---|---|
| **Profils** | Créez autant de configurations nommées que nécessaire (Ethernet bureau, VPN, DMZ…) |
| **DHCP** | Profil DHCP intégré et protégé, activable en un clic |
| **Détecter** | Lit automatiquement la config active de l'interface sélectionnée |
| **Autocomplétion** | Suggestions d'IP (classes A, B, C) et DNS courants |
| **Cache** | Les 8 dernières adresses saisies apparaissent en premier |
| **IPv6** | Active ou désactive IPv6 par interface via un switch |
| **Test ping** | Ping parallèle vers la passerelle et les DNS, avec latence et % de perte |
| **Mode sombre/clair** | Suit automatiquement le thème de l'OS |
| **Portable** | Profils et cache stockés dans le même dossier que l'exécutable |

---

## Prérequis (version Python)

- Python 3.9 ou supérieur
- `customtkinter` :
  ```
  pip install customtkinter
  ```

---

## Structure des fichiers

```
Swiptch.exe              ← Exécutable autonome (Windows)
swiptch.py               ← Code source principal
lancer.bat               ← Lanceur Windows avec élévation admin
lancer.sh                ← Lanceur macOS
requirements.txt         ← Dépendances Python
swiptch_profiles.json    ← Profils sauvegardés (créé automatiquement)
swiptch_cache.json       ← Cache des adresses récentes (créé automatiquement)
swiptch.log              ← Journal de débogage (créé automatiquement)
```

---

## Droits administrateur

La modification des paramètres réseau nécessite des droits administrateur.

- **`Swiptch.exe`** : la boîte UAC s'affiche automatiquement au lancement.
- **`lancer.bat`** : demande l'élévation avant de lancer Python.
- **`swiptch.py` directement** : un bouton « Redémarrer en admin » apparaît dans l'interface si les droits manquent.

---

## Débogage

En cas de problème, ouvrez **`swiptch.log`** avec un éditeur de texte.  
Toutes les actions, commandes exécutées et erreurs y sont enregistrées avec horodatage.

---

## Compiler en .exe (Windows)

```bash
pip install pyinstaller
python -m PyInstaller --onefile --windowed --uac-admin --name Swiptch swiptch.py
```

Le fichier `dist/Swiptch.exe` est autonome (aucun Python requis sur le PC cible).
