#!/usr/bin/env python3
"""
Swiptch v1.0  –  Gestionnaire de configuration réseau IP
=========================================================
Change rapidement l'adresse IP sur Windows et macOS.

LANCEMENT     :  python swiptch.py
DÉPENDANCES   :  pip install customtkinter
DÉBOGAGE      :  En cas de problème, ouvrez swiptch.log dans ce dossier.
                 Toutes les actions y sont enregistrées en détail.

Ce programme est portable : les données sont stockées dans son propre dossier.
Aucune installation n'est nécessaire (en dehors de Python et customtkinter).
"""

# ─── Vérification de la dépendance principale ────────────────────────────────
try:
    import customtkinter as ctk
except ImportError:
    try:
        import tkinter.messagebox as _mb
        _mb.showerror(
            "Dépendance manquante",
            "Le module 'customtkinter' est introuvable.\n\n"
            "Installez-le en exécutant cette commande :\n"
            "    pip install customtkinter\n\n"
            "Puis relancez l'application."
        )
    except Exception:
        print("ERREUR : Installez customtkinter avec :  pip install customtkinter")
    raise SystemExit(1)

import tkinter as tk
from tkinter import messagebox
import json
import os
import sys
import subprocess
import platform
import logging
import re
import ctypes
import threading
from pathlib import Path

# ─── Dossier de l'application (toujours à côté du script) ────────────────────
# sys.executable est utilisé si le script est compilé en .exe (PyInstaller)
APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent.resolve()

# ─── Journalisation (LOG) ─────────────────────────────────────────────────────
#  Chaque action importante est horodatée dans swiptch.log.
#  Ouvrez ce fichier avec un éditeur de texte pour diagnostiquer un problème.
_console_handler = logging.StreamHandler(sys.stdout)
# Sur Windows la console utilise cp1252 par défaut ; on force utf-8 pour éviter les erreurs.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass   # Python < 3.7 ou stdout non reconfigurable

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler(APP_DIR / "swiptch.log", encoding="utf-8"),
        _console_handler,
    ]
)
log = logging.getLogger("swiptch")


# ════════════════════════════════════════════════════════════════════════════════
# CONSTANTES
# ════════════════════════════════════════════════════════════════════════════════

APP_VERSION   = "1.1.0"
PROFILES_FILE = APP_DIR / "swiptch_profiles.json"
CACHE_FILE    = APP_DIR / "swiptch_cache.json"
MAX_CACHE     = 8          # nombre maximum d'entrées dans le cache par champ
CURRENT_OS    = platform.system()   # "Windows" ou "Darwin" (macOS)

# Masque CREATE_NO_WINDOW (Windows uniquement) pour ne pas ouvrir de fenêtre cmd
CREATE_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# ── Suggestions d'adresses IP par classe ─────────────────────────────────────
IP_SUGGESTIONS = [
    # Classe A  (10.x.x.x)
    "10.0.0.",    "10.0.1.",    "10.1.0.",
    "10.10.0.",   "10.100.0.",  "10.200.0.",
    # Classe B  (172.16.x.x – 172.31.x.x)
    "172.16.0.",  "172.16.1.",  "172.17.0.",
    "172.20.0.",  "172.25.0.",  "172.31.0.",
    # Classe C  (192.168.x.x)
    "192.168.0.", "192.168.1.", "192.168.2.",
    "192.168.10.","192.168.50.","192.168.100.",
]

# ── Suggestions de masques de sous-réseau ────────────────────────────────────
MASK_SUGGESTIONS = [
    "255.255.255.0",    # /24  – le plus courant (256 hôtes)
    "255.255.0.0",      # /16  – classe B
    "255.0.0.0",        # /8   – classe A
    "255.255.255.128",  # /25  – 128 hôtes
    "255.255.255.192",  # /26  – 64 hôtes
    "255.255.255.224",  # /27  – 32 hôtes
    "255.255.254.0",    # /23  – 512 hôtes
    "255.255.252.0",    # /22  – 1024 hôtes
]

# ── Suggestions de serveurs DNS populaires ───────────────────────────────────
DNS_SUGGESTIONS = [
    "1.1.1.1",          # Cloudflare DNS primaire   (rapide, respect vie privée)
    "1.0.0.1",          # Cloudflare DNS secondaire
    "8.8.8.8",          # Google DNS primaire
    "8.8.4.4",          # Google DNS secondaire
    "9.9.9.9",          # Quad9 DNS                 (filtrage malware)
    "208.67.222.222",   # OpenDNS primaire
    "208.67.220.220",   # OpenDNS secondaire
]

# ── Profil DHCP par défaut (non supprimable) ──────────────────────────────────
DHCP_PROFILE = {
    "name":    "DHCP",
    "is_dhcp": True,
    "ip":      "",
    "mask":    "",
    "gateway": "",
    "dns1":    "",
    "dns2":    "",
    "locked":  True,    # protège ce profil contre la suppression
}


# ════════════════════════════════════════════════════════════════════════════════
# COUCHE SYSTÈME  –  Commandes réseau
# ════════════════════════════════════════════════════════════════════════════════

def check_admin() -> bool:
    """
    Vérifie si le programme s'exécute avec les droits administrateur.
    Retourne True si oui, False sinon.
    """
    try:
        if CURRENT_OS == "Windows":
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        # macOS / Linux
        return os.geteuid() == 0
    except Exception as exc:
        log.warning(f"check_admin() – impossible de vérifier : {exc}")
        return False


def get_interfaces() -> list:
    """
    Récupère la liste des interfaces réseau du système.
    Retourne une liste de chaînes (noms d'interfaces).
    En cas d'erreur, retourne des valeurs par défaut.
    """
    ifaces = []
    try:
        if CURRENT_OS == "Windows":
            # "netsh interface show interface" liste toutes les interfaces
            # On lit les octets bruts et on décode en UTF-8 (netsh moderne) ou cp1252 en fallback
            r = subprocess.run(
                ["netsh", "interface", "show", "interface"],
                capture_output=True, timeout=10,
                creationflags=CREATE_NO_WIN
            )
            try:
                stdout = r.stdout.decode("utf-8")
            except UnicodeDecodeError:
                stdout = r.stdout.decode("cp1252", errors="replace")
            log.debug(f"get_interfaces – netsh output:\n{stdout}")

            lines = stdout.splitlines()
            # On cherche la ligne de tirets "------" qui sépare l'en-tête des données.
            # Cette approche est indépendante de la langue de Windows (FR/EN/etc.)
            data_start = 0
            for i, line in enumerate(lines):
                if line.strip().startswith("---"):
                    data_start = i + 1
                    break

            for line in lines[data_start:]:
                line = line.strip()
                if not line:
                    continue
                # Format : "ColAdmin   ColEtat   ColType   Nom de l'interface"
                # Le nom peut contenir des espaces, on prend tout après les 3 premières colonnes
                parts = line.split(None, 3)
                if len(parts) == 4:
                    ifaces.append(parts[3].strip())

        elif CURRENT_OS == "Darwin":
            # networksetup liste tous les services réseau (= interfaces pour l'utilisateur)
            r = subprocess.run(
                ["networksetup", "-listallnetworkservices"],
                capture_output=True, text=True, timeout=10
            )
            log.debug(f"get_interfaces – networksetup output:\n{r.stdout}")

            for i, line in enumerate(r.stdout.splitlines()):
                if i == 0:
                    continue   # 1ère ligne = avertissement, on la saute
                if line.strip():
                    ifaces.append(line.strip())

        else:
            log.warning(f"get_interfaces – OS non supporté : {CURRENT_OS}")

    except subprocess.TimeoutExpired:
        log.error("get_interfaces – timeout (10 s)")
    except Exception as exc:
        log.error(f"get_interfaces – exception : {exc}")

    if not ifaces:
        log.warning("get_interfaces – aucune interface trouvée, valeurs par défaut")
        ifaces = ["Ethernet", "Wi-Fi"]

    log.info(f"Interfaces détectées : {ifaces}")
    return ifaces


def _run(cmd: list) -> tuple:
    """
    Exécute une commande système et retourne (succès: bool, message: str).
    Tout est journalisé dans swiptch.log.
    """
    log.debug("Commande : " + " ".join(str(c) for c in cmd))
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            timeout=30,
            creationflags=CREATE_NO_WIN
        )
        # Décodage robuste : UTF-8 d'abord, cp1252 en fallback (Windows FR)
        def _decode(b):
            try:
                return b.decode("utf-8")
            except UnicodeDecodeError:
                return b.decode("cp1252", errors="replace")
        stdout = _decode(r.stdout).strip()
        stderr = _decode(r.stderr).strip()

        if r.returncode == 0:
            log.debug(f"  → OK  {stdout[:150]}")
            return True, stdout
        else:
            err = stderr or stdout
            log.error(f"  → ECHEC (code {r.returncode})  {err[:200]}")
            return False, err

    except subprocess.TimeoutExpired:
        log.error("  → TIMEOUT (30 s)")
        return False, "La commande a dépassé le délai maximum (30 secondes)."
    except FileNotFoundError as exc:
        log.error(f"  → COMMANDE INTROUVABLE : {exc}")
        return False, f"Commande système introuvable : {exc}"
    except Exception as exc:
        log.error(f"  → EXCEPTION : {exc}")
        return False, str(exc)


def apply_dhcp(iface: str) -> tuple:
    """
    Active le DHCP sur l'interface spécifiée.
    Retourne (succès: bool, message: str).
    """
    log.info(f"apply_dhcp({iface!r})")

    if CURRENT_OS == "Windows":
        # Étape 1 : IP en DHCP
        ok, msg = _run(["netsh", "interface", "ip", "set", "address",
                        f"name={iface}", "source=dhcp"])
        if not ok:
            return False, f"Impossible de passer l'IP en DHCP :\n{msg}"

        # Étape 2 : DNS en automatique
        ok, msg = _run(["netsh", "interface", "ip", "set", "dns",
                        f"name={iface}", "source=dhcp"])
        if not ok:
            return False, f"Impossible de passer le DNS en automatique :\n{msg}"

        return True, "DHCP activé avec succès."

    if CURRENT_OS == "Darwin":
        ok, msg = _run(["sudo", "networksetup", "-setdhcp", iface])
        return (True, "DHCP activé avec succès.") if ok else (False, msg)

    return False, f"Système d'exploitation non supporté : {CURRENT_OS}"


def apply_static(iface: str, ip: str, mask: str, gw: str,
                 dns1: str, dns2: str) -> tuple:
    """
    Applique une configuration IP statique.
    Retourne (succès: bool, message: str).
    """
    log.info(f"apply_static({iface!r}, ip={ip}, mask={mask}, gw={gw}, dns={dns1}/{dns2})")

    if CURRENT_OS == "Windows":
        # Étape 1 : IP + passerelle
        ok, msg = _run([
            "netsh", "interface", "ip", "set", "address",
            f"name={iface}", "source=static",
            f"addr={ip}", f"mask={mask}", f"gateway={gw}"
        ])
        if not ok:
            return False, f"Erreur lors de la configuration de l'IP :\n{msg}"

        # Étape 2 : DNS primaire
        if dns1:
            ok, msg = _run([
                "netsh", "interface", "ip", "set", "dns",
                f"name={iface}", "source=static",
                f"addr={dns1}", "register=primary"
            ])
            if not ok:
                return False, f"Erreur lors de la configuration du DNS primaire :\n{msg}"

        # Étape 3 : DNS secondaire
        if dns2:
            ok, msg = _run([
                "netsh", "interface", "ip", "add", "dns",
                f"name={iface}", f"addr={dns2}", "index=2"
            ])
            if not ok:
                return False, f"Erreur lors de la configuration du DNS secondaire :\n{msg}"

        return True, "Configuration IP appliquée avec succès."

    if CURRENT_OS == "Darwin":
        # Étape 1 : IP + masque + passerelle
        ok, msg = _run(["sudo", "networksetup", "-setmanualwithrouter",
                        iface, ip, mask, gw])
        if not ok:
            return False, f"Erreur lors de la configuration de l'IP :\n{msg}"

        # Étape 2 : DNS
        dns_list = [d for d in (dns1, dns2) if d]
        if dns_list:
            ok, msg = _run(
                ["sudo", "networksetup", "-setdnsservers", iface] + dns_list
            )
            if not ok:
                return False, f"Erreur lors de la configuration du DNS :\n{msg}"

        return True, "Configuration IP appliquée avec succès."

    return False, f"Système d'exploitation non supporté : {CURRENT_OS}"


def validate_ip(addr: str) -> bool:
    """
    Vérifie qu'une adresse IPv4 est syntaxiquement correcte.
    Exemple valide : "192.168.1.1"
    """
    m = re.fullmatch(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})", addr.strip())
    return bool(m) and all(0 <= int(g) <= 255 for g in m.groups())


# ════════════════════════════════════════════════════════════════════════════════
# NOUVELLES FONCTIONS SYSTÈME  –  Détection, IPv6, Ping
# ════════════════════════════════════════════════════════════════════════════════

def detect_config(iface: str) -> dict:
    """
    Lit la configuration IP actuelle d'une interface réseau.
    Retourne un dict : {dhcp, ip, mask, gateway, dns1, dns2}
    Les champs vides restent "" si non trouvés.
    """
    result = {"dhcp": False, "ip": "", "mask": "", "gateway": "", "dns1": "", "dns2": ""}
    log.info(f"detect_config({iface!r})")

    if CURRENT_OS == "Windows":
        # On appelle netsh sans passer par _run pour contrôler l'encodage directement.
        # Windows FR utilise l'encodage OEM (cp850), pas cp1252.
        try:
            r = subprocess.run(
                ["netsh", "interface", "ip", "show", "config", f"name={iface}"],
                capture_output=True, timeout=15, creationflags=CREATE_NO_WIN
            )
            raw = r.stdout
            output = ""
            for enc in ("utf-8", "cp850", "cp1252", "latin-1"):
                try:
                    output = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            log.debug(f"detect_config netsh output:\n{output[:600]}")
            if r.returncode != 0:
                log.warning(f"detect_config : netsh a retourné {r.returncode}")
                return result
        except Exception as exc:
            log.error(f"detect_config : {exc}")
            return result

        dns_found = []
        for line in output.splitlines():
            s = line.strip()
            lo = s.lower()

            # DHCP : "DHCP activé : Oui" (FR) ou "DHCP enabled : Yes" (EN)
            if "dhcp" in lo and ":" in s and ("oui" in lo or "yes" in lo):
                result["dhcp"] = True

            # Adresse IP — on exclut les lignes mentionnant ipv6
            elif ("adresse ip" in lo or "ip address" in lo) and "ipv6" not in lo:
                ips = re.findall(r'\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b', s)
                if ips and not result["ip"]:
                    result["ip"] = ips[0]

            # Masque : dans "(masque 255.x.x.x)" ou "(mask 255.x.x.x)"
            elif "mask" in lo or "masque" in lo or "subnet" in lo:
                m = re.search(r'(?:mask|masque)[^\d]*(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})',
                              s, re.IGNORECASE)
                if m and not result["mask"]:
                    result["mask"] = m.group(1)
                elif ":" in s and not result["mask"]:
                    ips = re.findall(r'\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b', s)
                    if ips:
                        result["mask"] = ips[0]

            # Passerelle
            elif ("passerelle" in lo or "gateway" in lo) and ":" in s:
                ips = re.findall(r'\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b', s)
                if ips and not result["gateway"]:
                    result["gateway"] = ips[0]

            # DNS — capturés qu'ils soient statiques ou assignés par DHCP
            elif "dns" in lo and ":" in s:
                ips = re.findall(r'\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b', s)
                for ip in ips:
                    if ip not in dns_found:
                        dns_found.append(ip)

        if dns_found:
            result["dns1"] = dns_found[0]
        if len(dns_found) > 1:
            result["dns2"] = dns_found[1]

    elif CURRENT_OS == "Darwin":
        ok, output = _run(["networksetup", "-getinfo", iface])
        if ok:
            for line in output.splitlines():
                s = line.strip()
                lo = s.lower()
                if lo.startswith("dhcp") or lo.startswith("ip address: dhcp"):
                    result["dhcp"] = True
                elif lo.startswith("ip address:") and not lo.startswith("ipv6"):
                    result["ip"] = s.split(":", 1)[1].strip()
                elif lo.startswith("subnet mask:"):
                    result["mask"] = s.split(":", 1)[1].strip()
                elif lo.startswith("router:"):
                    result["gateway"] = s.split(":", 1)[1].strip()

        # DNS sur macOS : commande séparée
        ok2, dns_out = _run(["networksetup", "-getdnsservers", iface])
        if ok2:
            dns_lines = [l.strip() for l in dns_out.splitlines()
                         if re.match(r'\d+\.\d+\.\d+\.\d+', l.strip())]
            if dns_lines:
                result["dns1"] = dns_lines[0]
            if len(dns_lines) > 1:
                result["dns2"] = dns_lines[1]

    log.info(f"detect_config résultat : {result}")
    return result


def get_ipv6_state(iface: str) -> bool:
    """
    Retourne True si IPv6 est activé sur l'interface, False sinon.
    En cas d'erreur, retourne True par défaut (supposé activé).
    """
    log.debug(f"get_ipv6_state({iface!r})")
    try:
        if CURRENT_OS == "Windows":
            # PowerShell : Get-NetAdapterBinding indique si le protocole IPv6 est lié
            ok, output = _run([
                "powershell", "-NoProfile", "-Command",
                f'(Get-NetAdapterBinding -Name "{iface}" -ComponentID ms_tcpip6).Enabled'
            ])
            if ok:
                return "true" in output.lower()
            return True   # commande échouée → on suppose activé

        elif CURRENT_OS == "Darwin":
            ok, output = _run(["networksetup", "-getinfo", iface])
            if ok:
                for line in output.splitlines():
                    if line.strip().lower().startswith("ipv6:"):
                        return "off" not in line.lower()
            return True

    except Exception as exc:
        log.warning(f"get_ipv6_state : {exc}")
    return True


def set_ipv6_state(iface: str, enabled: bool) -> tuple:
    """
    Active (enabled=True) ou désactive (enabled=False) IPv6 sur l'interface.
    Retourne (succès: bool, message: str).
    """
    action = "activer" if enabled else "désactiver"
    log.info(f"set_ipv6_state({iface!r}, {enabled}) – {action} IPv6")

    if CURRENT_OS == "Windows":
        verb = "Enable" if enabled else "Disable"
        return _run([
            "powershell", "-NoProfile", "-Command",
            f'{verb}-NetAdapterBinding -Name "{iface}" -ComponentID ms_tcpip6'
        ])

    elif CURRENT_OS == "Darwin":
        if enabled:
            return _run(["sudo", "networksetup", "-setv6automatic", iface])
        else:
            return _run(["sudo", "networksetup", "-setv6off", iface])

    return False, f"OS non supporté : {CURRENT_OS}"


def ping_host(host: str, count: int = 3) -> dict:
    """
    Envoie `count` pings vers `host`.
    Retourne : {"success": bool, "avg_ms": int|None, "loss_pct": int}

    Cette fonction est bloquante — à appeler dans un thread séparé.
    """
    result = {"success": False, "avg_ms": None, "loss_pct": 100}
    if not host or not host.strip():
        return result

    log.debug(f"ping_host({host!r}, count={count})")

    try:
        if CURRENT_OS == "Windows":
            cmd = ["ping", "-n", str(count), "-w", "1000", host]
        else:
            cmd = ["ping", "-c", str(count), "-W", "1", host]

        r = subprocess.run(cmd, capture_output=True, timeout=count * 3 + 5,
                           creationflags=CREATE_NO_WIN)

        # Le code retour est la source de vérité la plus fiable :
        # 0 = au moins une réponse reçue, 1 = aucune réponse
        result["success"] = (r.returncode == 0)

        # Décodage robuste (Windows utilise l'encodage OEM : cp850 en FR)
        output = ""
        for enc in ("utf-8", "cp850", "cp1252", "latin-1"):
            try:
                output = r.stdout.decode(enc)
                break
            except UnicodeDecodeError:
                continue

        log.debug(f"ping output (returncode={r.returncode}):\n{output[:400]}")

        if CURRENT_OS == "Windows":
            # Temps moyen : "Moyenne = Xms" (FR) ou "Average = Xms" (EN)
            m = re.search(r'(?:Moyenne|Average)\s*=\s*(\d+)', output, re.IGNORECASE)
            if m:
                result["avg_ms"] = int(m.group(1))

            # % de perte : "(0% de perte)" FR ou "(0% loss)" EN ou simplement "(0%)"
            # On cherche juste le nombre avant le "%" dans les parenthèses
            m2 = re.search(r'\((\d+)%', output)
            if m2:
                result["loss_pct"] = int(m2.group(1))

        else:  # macOS / Linux
            # "round-trip min/avg/max/stddev = X/Y/Z/W ms"
            m = re.search(r'round-trip[^=]+=\s*[\d.]+/([\d.]+)/', output)
            if m:
                result["avg_ms"] = int(float(m.group(1)))
            m2 = re.search(r'(\d+)%\s*packet loss', output)
            if m2:
                result["loss_pct"] = int(m2.group(1))

    except subprocess.TimeoutExpired:
        log.warning(f"ping_host({host!r}) – timeout")
    except Exception as exc:
        log.error(f"ping_host({host!r}) – {exc}")

    log.debug(f"ping_host résultat : {result}")
    return result


def _best_interface(interfaces: list) -> str:
    """
    Choisit l'interface la plus pertinente dans la liste.
    Préférence : Ethernet > Wi-Fi > première disponible.
    Fonctionne en français ("Connexion au réseau local") et anglais.
    """
    if not interfaces:
        return ""
    priority = ["ethernet", "wi-fi", "wifi", "local area", "réseau local", "lan", "wlan"]
    for kw in priority:
        for iface in interfaces:
            if kw in iface.lower():
                return iface
    return interfaces[0]


# ════════════════════════════════════════════════════════════════════════════════
# COUCHE DONNÉES  –  Profils et cache
# ════════════════════════════════════════════════════════════════════════════════

def _read_json(path: Path):
    """Lit un fichier JSON. Lève une exception si le fichier est illisible."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data):
    """Écrit des données dans un fichier JSON (formaté, lisible)."""
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as exc:
        log.error(f"_write_json({path.name}) – {exc}")


def load_profiles() -> list:
    """
    Charge les profils depuis le fichier JSON.
    Si le fichier est absent ou corrompu, repart d'un profil DHCP vierge.
    """
    if not PROFILES_FILE.exists():
        log.info("Fichier de profils absent → création du profil DHCP par défaut")
        data = [DHCP_PROFILE.copy()]
        _write_json(PROFILES_FILE, data)
        return data

    try:
        data = _read_json(PROFILES_FILE)
        log.info(f"Profils chargés : {[p['name'] for p in data]}")

        # S'assure que le profil DHCP est toujours présent
        if not any(p.get("name") == "DHCP" for p in data):
            log.warning("Profil DHCP manquant → recréation")
            data.insert(0, DHCP_PROFILE.copy())
            _write_json(PROFILES_FILE, data)

        return data

    except json.JSONDecodeError as exc:
        log.error(f"load_profiles – fichier JSON corrompu : {exc}")
        messagebox.showerror(
            "Fichier corrompu",
            f"Le fichier de profils est illisible.\nRéinitialisation automatique.\n\nDétail : {exc}"
        )
        data = [DHCP_PROFILE.copy()]
        _write_json(PROFILES_FILE, data)
        return data


def load_cache() -> dict:
    """Charge le cache des adresses récemment saisies."""
    empty = {"ip": [], "mask": [], "gateway": [], "dns": []}
    if not CACHE_FILE.exists():
        return empty
    try:
        return _read_json(CACHE_FILE)
    except Exception as exc:
        log.warning(f"load_cache – {exc}")
        return empty


def cache_add(cache: dict, key: str, value: str) -> dict:
    """
    Ajoute une valeur en tête du cache pour la clé donnée.
    Supprime les doublons et limite à MAX_CACHE entrées.
    """
    value = value.strip()
    if not value:
        return cache
    entries = list(cache.get(key, []))
    if value in entries:
        entries.remove(value)
    entries.insert(0, value)
    cache[key] = entries[:MAX_CACHE]
    return cache


# ════════════════════════════════════════════════════════════════════════════════
# INTERFACE GRAPHIQUE  –  Classe principale
# ════════════════════════════════════════════════════════════════════════════════

class SwiptchApp(ctk.CTk):
    """Fenêtre principale de Swiptch."""

    def __init__(self):
        super().__init__()
        log.info(f"=== Swiptch v{APP_VERSION}  –  {CURRENT_OS} ===")

        # ── Configuration de la fenêtre ──────────────────────────────────────
        self.title(f"Swiptch  v{APP_VERSION}  –  Gestionnaire IP")
        self.geometry("780x780")
        self.minsize(700, 680)

        # Thème automatique : suit le mode clair/sombre de l'OS
        ctk.set_appearance_mode("system")
        ctk.set_default_color_theme("blue")

        # ── Chargement des données ───────────────────────────────────────────
        self._profiles    = load_profiles()
        self._cache       = load_cache()
        self._interfaces  = get_interfaces()
        self._active_idx  = 0          # index du profil actuellement affiché
        self._is_admin    = check_admin()

        log.info(f"Droits administrateur : {self._is_admin}")
        log.info(f"Interfaces disponibles : {self._interfaces}")

        # ── Variables tkinter (liées aux champs du formulaire) ───────────────
        self._iface = tk.StringVar(value=_best_interface(self._interfaces))
        self._ip    = tk.StringVar()
        self._mask  = tk.StringVar()
        self._gw    = tk.StringVar()
        self._dns1  = tk.StringVar()
        self._dns2  = tk.StringVar()

        # Liste des ComboBox du formulaire (pour les activer/désactiver selon le mode)
        self._field_combos: list = []

        # ── Nouvelles variables : IPv6 et ping ───────────────────────────────
        self._ipv6_var    = tk.BooleanVar(value=True)
        self._ipv6_switch = None    # widget CTkSwitch
        self._ipv6_label  = None    # label état IPv6
        self._ping_labels: dict = {}  # {"gw": label, "dns1": label, "dns2": label}

        # ── Références aux widgets modifiables ──────────────────────────────
        self._tab_btns: list = []    # boutons d'onglets de profil
        self._tab_scroll = None
        self._mode_lbl   = None
        self._apply_btn  = None
        self._status_lbl = None
        self._iface_combo = None
        self._del_btn    = None

        # ── Construction de l'interface ──────────────────────────────────────
        self._build_ui()
        self._load_profile(0)

        log.info("Interface graphique prête.")

    # ══════════════════════════════════════════════════════════════════════════
    # Construction de l'interface
    # ══════════════════════════════════════════════════════════════════════════

    def _build_ui(self):
        """Assemble tous les composants de l'interface."""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)   # la zone de contenu peut s'étendre

        self._build_header()        # row 0 : titre + badge admin
        self._build_profile_bar()   # row 1 : onglets de profils

        # Ligne séparatrice visuelle
        ctk.CTkFrame(self, height=2, fg_color=("gray70", "gray28")).grid(
            row=2, column=0, sticky="ew"
        )

        self._build_content()       # row 3 : formulaire principal
        self._build_status_bar()    # row 4 : barre de statut

    def _build_header(self):
        """Bandeau titre + indicateur de droits administrateur."""
        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 6))

        ctk.CTkLabel(
            frame, text="⚡ Swiptch",
            font=ctk.CTkFont(size=22, weight="bold")
        ).pack(side="left")

        ctk.CTkLabel(
            frame,
            text="Gestionnaire de configuration réseau",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60")
        ).pack(side="left", padx=(10, 0), pady=(6, 0))

        # Badge + bouton de redémarrage si pas de droits admin
        if not self._is_admin:
            badge = ctk.CTkFrame(frame, fg_color=("#c0392b", "#7b241c"), corner_radius=6)
            badge.pack(side="right")
            ctk.CTkLabel(
                badge,
                text="⚠  Droits admin requis",
                text_color="white",
                font=ctk.CTkFont(size=11, weight="bold")
            ).pack(side="left", padx=(10, 4), pady=5)
            ctk.CTkButton(
                badge,
                text="Redémarrer en admin",
                height=24,
                font=ctk.CTkFont(size=11),
                fg_color=("white", "gray80"),
                text_color=("#c0392b", "#7b241c"),
                hover_color=("gray90", "gray70"),
                command=self._restart_as_admin
            ).pack(side="left", padx=(0, 6), pady=5)

    def _restart_as_admin(self):
        """
        Ferme l'application et la relance avec les droits administrateur.
        Déclenché par le bouton 'Redémarrer en admin' dans le badge rouge.
        """
        log.info("Redémarrage en administrateur demandé par l'utilisateur.")
        if elevate_windows():
            self.destroy()   # ferme la fenêtre actuelle
            sys.exit(0)
        else:
            messagebox.showwarning(
                "Élévation refusée",
                "La demande de droits administrateur a été refusée ou annulée.\n\n"
                "Pour modifier des paramètres réseau, vous devez accepter\n"
                "la boîte de dialogue UAC qui apparaît."
            )

    def _build_profile_bar(self):
        """
        Barre d'onglets de profils.
        Les profils s'affichent sous forme de boutons dans une zone défilante.
        """
        bar = ctk.CTkFrame(self, fg_color=("gray90", "gray16"), corner_radius=0)
        bar.grid(row=1, column=0, sticky="ew")

        inner = ctk.CTkFrame(bar, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=8)

        ctk.CTkLabel(
            inner, text="Profils :",
            font=ctk.CTkFont(size=12, weight="bold")
        ).pack(side="left", padx=(0, 8))

        # Zone défilante horizontalement pour les onglets
        self._tab_scroll = ctk.CTkScrollableFrame(
            inner, orientation="horizontal",
            height=34, fg_color="transparent"
        )
        self._tab_scroll.pack(side="left", fill="x", expand=True)

        # Bouton "+" : ajouter un profil
        ctk.CTkButton(
            inner, text="+", width=32, height=32,
            font=ctk.CTkFont(size=16, weight="bold"),
            command=self._add_profile
        ).pack(side="left", padx=(8, 2))

        # Bouton "−" : supprimer le profil actif
        self._del_btn = ctk.CTkButton(
            inner, text="−", width=32, height=32,
            font=ctk.CTkFont(size=16, weight="bold"),
            fg_color=("#c0392b", "#7b241c"),
            hover_color=("#922b21", "#641a11"),
            command=self._delete_profile
        )
        self._del_btn.pack(side="left")

        self._refresh_tabs()

    def _build_content(self):
        """Zone principale : sélecteur d'interface + formulaire IP."""
        outer = ctk.CTkFrame(self, fg_color="transparent")
        outer.grid(row=3, column=0, sticky="nsew", padx=20, pady=(12, 0))
        outer.columnconfigure(0, weight=1)

        self._build_iface_row(outer)   # row 0
        self._build_mode_label(outer)  # row 1
        self._build_ip_form(outer)     # row 2

    def _build_iface_row(self, parent):
        """Sélecteur d'interface réseau + bouton de détection automatique."""
        frame = ctk.CTkFrame(parent, corner_radius=8)
        frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        frame.columnconfigure(1, weight=1)

        ctk.CTkLabel(
            frame, text="Interface réseau :",
            font=ctk.CTkFont(size=12, weight="bold"),
            width=165, anchor="w"
        ).grid(row=0, column=0, padx=(15, 5), pady=12)

        self._iface_combo = ctk.CTkComboBox(
            frame,
            variable=self._iface,
            values=self._interfaces or ["(aucune interface)"],
            state="readonly",
            height=34
        )
        self._iface_combo.grid(row=0, column=1, sticky="ew", padx=(0, 5), pady=12)

        # Rafraîchit les infos IPv6 quand on change d'interface
        self._iface_combo.bind("<<ComboboxSelected>>",
                               lambda e: self._refresh_ipv6_state())

        # Bouton actualiser liste
        ctk.CTkButton(
            frame, text="↺", width=38, height=34,
            font=ctk.CTkFont(size=16),
            command=self._refresh_ifaces
        ).grid(row=0, column=2, padx=(0, 4), pady=12)

        # Bouton détecter la config actuelle
        ctk.CTkButton(
            frame, text="⬇  Détecter", width=110, height=34,
            font=ctk.CTkFont(size=12),
            fg_color=("#2980b9", "#1a5276"),
            hover_color=("#1a5276", "#154360"),
            command=self._detect_config
        ).grid(row=0, column=3, padx=(0, 15), pady=12)

    def _build_mode_label(self, parent):
        """Indicateur du mode actif : DHCP ou Statique."""
        self._mode_lbl = ctk.CTkLabel(
            parent, text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w"
        )
        self._mode_lbl.grid(row=1, column=0, sticky="w", padx=6, pady=(0, 4))

    def _build_ip_form(self, parent):
        """Formulaire de saisie des paramètres IP."""
        form = ctk.CTkFrame(parent, corner_radius=8)
        form.grid(row=2, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        # Définition des champs :
        # (libellé affiché, variable StringVar, clé cache, suggestions statiques)
        field_defs = [
            ("Adresse IP",             self._ip,   "ip",      IP_SUGGESTIONS),
            ("Masque de sous-réseau",  self._mask, "mask",    MASK_SUGGESTIONS),
            ("Passerelle",             self._gw,   "gateway", IP_SUGGESTIONS),
            ("DNS Primaire",           self._dns1, "dns",     DNS_SUGGESTIONS),
            ("DNS Secondaire",         self._dns2, "dns",     DNS_SUGGESTIONS),
        ]

        self._field_combos.clear()

        for row_idx, (label, var, cache_key, static_list) in enumerate(field_defs):
            # Étiquette
            ctk.CTkLabel(
                form, text=label + " :",
                font=ctk.CTkFont(size=12),
                width=180, anchor="w"
            ).grid(row=row_idx, column=0, padx=(15, 5), pady=7, sticky="w")

            # ComboBox avec suggestions (cache + liste statique)
            suggestions = self._merge_suggestions(cache_key, static_list)
            combo = ctk.CTkComboBox(
                form,
                variable=var,
                values=suggestions,
                height=33,
                font=ctk.CTkFont(size=12)
            )
            combo.grid(row=row_idx, column=1, sticky="ew", padx=(0, 15), pady=7)

            # Mise à jour des suggestions à chaque frappe
            combo.bind(
                "<KeyRelease>",
                lambda e, c=combo, v=var, k=cache_key, s=static_list:
                    self._autocomplete(c, v, k, s)
            )

            self._field_combos.append(combo)

        # ── Ligne IPv6 ───────────────────────────────────────────────────────
        ipv6_row_idx = len(field_defs)
        ctk.CTkLabel(
            form, text="IPv6 :",
            font=ctk.CTkFont(size=12), width=180, anchor="w"
        ).grid(row=ipv6_row_idx, column=0, padx=(15, 5), pady=7, sticky="w")

        ipv6_inner = ctk.CTkFrame(form, fg_color="transparent")
        ipv6_inner.grid(row=ipv6_row_idx, column=1, sticky="w", padx=(0, 15), pady=7)

        self._ipv6_switch = ctk.CTkSwitch(
            ipv6_inner, text="",
            variable=self._ipv6_var,
            onvalue=True, offvalue=False,
            command=self._toggle_ipv6,
            width=46
        )
        self._ipv6_switch.pack(side="left")

        self._ipv6_label = ctk.CTkLabel(
            ipv6_inner, text="Lecture...",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60")
        )
        self._ipv6_label.pack(side="left", padx=(8, 0))

        # ── Ligne de boutons Réinitialiser + Appliquer ──
        btn_row_idx = ipv6_row_idx + 1
        btn_row = ctk.CTkFrame(form, fg_color="transparent")
        btn_row.grid(
            row=btn_row_idx, column=0, columnspan=2,
            sticky="ew", padx=15, pady=(12, 8)
        )
        btn_row.columnconfigure(1, weight=1)

        self._reset_btn = ctk.CTkButton(
            btn_row, text="⟳  Réinitialiser", width=150, height=38,
            fg_color=("gray55", "gray35"),
            hover_color=("gray40", "gray25"),
            command=self._reset_app
        )
        self._reset_btn.grid(row=0, column=0, sticky="w")

        self._apply_btn = ctk.CTkButton(
            btn_row, text="✓  Appliquer", width=150, height=38,
            fg_color=("#27ae60", "#1e8449"),
            hover_color=("#1e8449", "#186a3b"),
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._apply
        )
        self._apply_btn.grid(row=0, column=2, sticky="e")

        # ── Section Test de connectivité ─────────────────────────────────────
        ping_frame = ctk.CTkFrame(form, corner_radius=6,
                                  fg_color=("gray93", "gray17"))
        ping_frame.grid(row=btn_row_idx + 1, column=0, columnspan=2,
                        sticky="ew", padx=15, pady=(0, 15))
        ping_frame.columnconfigure(0, weight=1)

        ping_header = ctk.CTkFrame(ping_frame, fg_color="transparent")
        ping_header.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 4))

        ctk.CTkLabel(
            ping_header, text="Test de connectivité",
            font=ctk.CTkFont(size=12, weight="bold"), anchor="w"
        ).pack(side="left")

        ctk.CTkButton(
            ping_header, text="▶  Tester", width=90, height=26,
            font=ctk.CTkFont(size=11),
            fg_color=("#2980b9", "#1a5276"),
            hover_color=("#1a5276", "#154360"),
            command=self._test_connectivity
        ).pack(side="right")

        # Grille des résultats (passerelle + DNS1 + DNS2)
        results_grid = ctk.CTkFrame(ping_frame, fg_color="transparent")
        results_grid.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))
        results_grid.columnconfigure(1, weight=1)

        ping_targets = [
            ("gw",   "Passerelle    :"),
            ("dns1", "DNS Primaire  :"),
            ("dns2", "DNS Secondaire:"),
        ]
        self._ping_labels.clear()
        for r_idx, (key, lbl_text) in enumerate(ping_targets):
            ctk.CTkLabel(
                results_grid, text=lbl_text,
                font=ctk.CTkFont(size=11), anchor="w", width=125
            ).grid(row=r_idx, column=0, sticky="w", pady=2)

            lbl = ctk.CTkLabel(
                results_grid, text="—",
                font=ctk.CTkFont(size=11),
                text_color=("gray50", "gray55"), anchor="w"
            )
            lbl.grid(row=r_idx, column=1, sticky="w", padx=(6, 0), pady=2)
            self._ping_labels[key] = lbl

    def _build_status_bar(self):
        """Barre de statut en bas de la fenêtre."""
        bar = ctk.CTkFrame(
            self, height=28, corner_radius=0,
            fg_color=("gray85", "gray18")
        )
        bar.grid(row=4, column=0, sticky="ew", pady=(8, 0))

        self._status_lbl = ctk.CTkLabel(
            bar, text="Prêt",
            font=ctk.CTkFont(size=11),
            text_color=("gray35", "gray65"),
            anchor="w"
        )
        self._status_lbl.pack(side="left", padx=12)

        ctk.CTkLabel(
            bar,
            text=f"{CURRENT_OS}  •  Python {sys.version.split()[0]}  •  v{APP_VERSION}",
            font=ctk.CTkFont(size=11),
            text_color=("gray50", "gray50")
        ).pack(side="right", padx=12)

    # ══════════════════════════════════════════════════════════════════════════
    # Gestion des profils
    # ══════════════════════════════════════════════════════════════════════════

    def _refresh_tabs(self):
        """
        Reconstruit les boutons d'onglets dans la barre de profils.
        Appelé à chaque ajout, suppression ou changement de profil actif.
        """
        # Supprime les anciens boutons
        for btn in self._tab_btns:
            btn.destroy()
        self._tab_btns.clear()

        # Crée un bouton par profil
        for i, profile in enumerate(self._profiles):
            is_active = (i == self._active_idx)

            btn = ctk.CTkButton(
                self._tab_scroll,
                text=profile["name"],
                width=max(70, len(profile["name"]) * 9 + 20),
                height=28,
                font=ctk.CTkFont(size=12, weight="bold" if is_active else "normal"),
                fg_color=("blue", "#1a5276") if is_active else ("gray75", "gray30"),
                hover_color=("#2471a3", "#154360"),
                command=lambda idx=i: self._select_profile(idx)
            )
            btn.pack(side="left", padx=3)
            self._tab_btns.append(btn)

    def _select_profile(self, index: int):
        """Sauvegarde le profil courant, puis charge le profil sélectionné."""
        log.info(f"Sélection du profil [{index}] : {self._profiles[index]['name']}")
        self._save_current_values()
        self._active_idx = index
        self._load_profile(index)
        self._refresh_tabs()

    def _load_profile(self, index: int):
        """
        Remplit les champs du formulaire avec les données du profil.
        Désactive les champs si le profil est en mode DHCP.
        """
        if index >= len(self._profiles):
            return

        p = self._profiles[index]
        log.debug(f"Chargement profil : {p}")

        is_dhcp = p.get("is_dhcp", False)

        # Remplit les variables (ce qui met à jour les ComboBox automatiquement)
        self._ip.set(p.get("ip", ""))
        self._mask.set(p.get("mask", ""))
        self._gw.set(p.get("gateway", ""))
        self._dns1.set(p.get("dns1", ""))
        self._dns2.set(p.get("dns2", ""))

        # Indicateur de mode
        if is_dhcp:
            self._mode_lbl.configure(
                text="●  Mode DHCP  —  adresse attribuée automatiquement",
                text_color=("#27ae60", "#2ecc71")
            )
            self._apply_btn.configure(text="✓  Activer le DHCP")
        else:
            self._mode_lbl.configure(
                text="●  Mode Statique  —  adresse configurée manuellement",
                text_color=("#e67e22", "#f39c12")
            )
            self._apply_btn.configure(text="✓  Appliquer")

        # Active ou désactive les champs de saisie
        state = "disabled" if is_dhcp else "normal"
        for combo in self._field_combos:
            combo.configure(state=state)

        # Remet les résultats ping à zéro
        for lbl in self._ping_labels.values():
            lbl.configure(text="—", text_color=("gray50", "gray55"))

        # Lit l'état IPv6 en arrière-plan (pour ne pas bloquer l'UI)
        threading.Thread(target=self._refresh_ipv6_state, daemon=True).start()

        self._set_status(f"Profil chargé : {p['name']}")

    def _save_current_values(self):
        """
        Enregistre les valeurs actuelles des champs dans le profil courant.
        Ignoré pour le profil DHCP (pas de valeurs à sauvegarder).
        """
        if self._active_idx >= len(self._profiles):
            return
        p = self._profiles[self._active_idx]

        if not p.get("is_dhcp", False):
            p["ip"]      = self._ip.get()
            p["mask"]    = self._mask.get()
            p["gateway"] = self._gw.get()
            p["dns1"]    = self._dns1.get()
            p["dns2"]    = self._dns2.get()

        _write_json(PROFILES_FILE, self._profiles)

    def _add_profile(self):
        """Ouvre une fenêtre de saisie et crée un nouveau profil."""
        dlg = ctk.CTkInputDialog(text="Entrez le nom du nouveau profil :", title="Nouveau profil")
        name = dlg.get_input()

        if not name or not name.strip():
            return   # annulé

        name = name.strip()

        # Nom unique ?
        if any(p["name"] == name for p in self._profiles):
            messagebox.showerror("Nom déjà utilisé",
                                 f"Un profil nommé « {name} » existe déjà.\n"
                                 f"Choisissez un autre nom.")
            return

        # Nouveau profil avec des valeurs par défaut raisonnables
        new_profile = {
            "name":    name,
            "is_dhcp": False,
            "ip":      "",
            "mask":    "255.255.255.0",
            "gateway": "",
            "dns1":    "1.1.1.1",
            "dns2":    "1.0.0.1",
            "locked":  False,
        }

        self._save_current_values()
        self._profiles.append(new_profile)
        _write_json(PROFILES_FILE, self._profiles)

        log.info(f"Profil créé : {name}")

        # Sélectionne immédiatement le nouveau profil
        self._active_idx = len(self._profiles) - 1
        self._refresh_tabs()
        self._load_profile(self._active_idx)

    def _delete_profile(self):
        """Supprime le profil actif après confirmation."""
        p = self._profiles[self._active_idx]

        # Le profil DHCP ne peut pas être supprimé
        if p.get("locked", False):
            messagebox.showwarning(
                "Profil protégé",
                "Le profil « DHCP » est protégé et ne peut pas être supprimé."
            )
            return

        # Confirmation
        if not messagebox.askyesno(
            "Supprimer ce profil ?",
            f"Supprimer définitivement le profil « {p['name']} » ?\n\n"
            "Cette action est irréversible."
        ):
            return

        log.info(f"Suppression du profil : {p['name']}")
        self._profiles.pop(self._active_idx)
        _write_json(PROFILES_FILE, self._profiles)

        # Revient au profil DHCP
        self._active_idx = 0
        self._refresh_tabs()
        self._load_profile(0)

    # ══════════════════════════════════════════════════════════════════════════
    # Actions réseau
    # ══════════════════════════════════════════════════════════════════════════

    def _apply(self):
        """
        Bouton Appliquer.
        Active le DHCP ou applique une configuration IP statique
        selon le profil actif.
        """
        iface = self._iface.get().strip()

        if not iface or iface == "(aucune interface)":
            messagebox.showerror("Interface manquante",
                                 "Veuillez sélectionner une interface réseau.")
            return

        p = self._profiles[self._active_idx]

        # ── Mode DHCP ──────────────────────────────────────────────────────────
        if p.get("is_dhcp", False):
            self._set_status("Activation du DHCP en cours…")
            self.update_idletasks()

            ok, msg = apply_dhcp(iface)

            if ok:
                self._set_status(f"✓ DHCP activé sur {iface}")
                messagebox.showinfo("DHCP activé",
                                    f"Le DHCP a été activé avec succès sur :\n{iface}")
            else:
                self._set_status("✗ Échec de l'activation DHCP")
                messagebox.showerror(
                    "Erreur",
                    f"Impossible d'activer le DHCP :\n\n{msg}\n\n"
                    "Conseils :\n"
                    "• Lancez Swiptch en tant qu'Administrateur\n"
                    "• Vérifiez que l'interface est bien sélectionnée\n"
                    "• Consultez swiptch.log pour les détails"
                )
            return

        # ── Mode Statique : récupération et validation des champs ──────────────
        ip   = self._ip.get().strip()
        mask = self._mask.get().strip()
        gw   = self._gw.get().strip()
        dns1 = self._dns1.get().strip()
        dns2 = self._dns2.get().strip()

        errors = []
        if not ip:
            errors.append("• Adresse IP manquante")
        elif not validate_ip(ip):
            errors.append(f"• Adresse IP invalide : {ip!r}")

        if not mask:
            errors.append("• Masque de sous-réseau manquant")
        elif not validate_ip(mask):
            errors.append(f"• Masque invalide : {mask!r}")

        if not gw:
            errors.append("• Passerelle manquante")
        elif not validate_ip(gw):
            errors.append(f"• Passerelle invalide : {gw!r}")

        if dns1 and not validate_ip(dns1):
            errors.append(f"• DNS Primaire invalide : {dns1!r}")

        if dns2 and not validate_ip(dns2):
            errors.append(f"• DNS Secondaire invalide : {dns2!r}")

        if errors:
            messagebox.showerror("Erreurs de saisie", "\n".join(errors))
            return

        # ── Sauvegarde dans le cache ───────────────────────────────────────────
        for key, val in [("ip", ip), ("mask", mask), ("gateway", gw),
                          ("dns", dns1), ("dns", dns2)]:
            if val:
                self._cache = cache_add(self._cache, key, val)
        _write_json(CACHE_FILE, self._cache)

        # Sauvegarde dans le profil
        self._save_current_values()

        # ── Application de la configuration ───────────────────────────────────
        self._set_status("Application de la configuration en cours…")
        self.update_idletasks()

        ok, msg = apply_static(iface, ip, mask, gw, dns1, dns2)

        if ok:
            self._set_status(f"✓ Configuration appliquée sur {iface}")
            messagebox.showinfo(
                "Configuration appliquée",
                f"✓  Succès !\n\n"
                f"Interface  :  {iface}\n"
                f"IP         :  {ip}\n"
                f"Masque     :  {mask}\n"
                f"Passerelle :  {gw}\n"
                f"DNS        :  {dns1 or '—'}   /   {dns2 or '—'}"
            )
        else:
            self._set_status("✗ Échec de la configuration")
            messagebox.showerror(
                "Erreur lors de la configuration",
                f"La configuration n'a pas pu être appliquée.\n\n"
                f"{msg}\n\n"
                f"Conseils :\n"
                f"• Lancez Swiptch en tant qu'Administrateur\n"
                f"• Vérifiez que le nom d'interface est correct\n"
                f"• Consultez swiptch.log pour le détail de l'erreur"
            )

    def _refresh_ifaces(self):
        """Actualise la liste des interfaces réseau."""
        self._set_status("Actualisation des interfaces…")
        self.update_idletasks()

        self._interfaces = get_interfaces()
        self._iface_combo.configure(values=self._interfaces)

        if self._interfaces:
            self._iface.set(self._interfaces[0])

        self._set_status(f"{len(self._interfaces)} interface(s) détectée(s)")

    def _reset_app(self):
        """
        Réinitialise l'application : supprime profils et cache.
        Demande une double confirmation pour éviter les erreurs.
        """
        # Première confirmation
        if not messagebox.askyesno(
            "Réinitialisation",
            "Réinitialiser l'application ?\n\n"
            "Cette action supprimera TOUS les profils personnalisés et le cache des adresses."
        ):
            return

        # Deuxième confirmation (plus explicite)
        if not messagebox.askyesno(
            "⚠  Confirmation finale",
            "ATTENTION – Cette action est IRRÉVERSIBLE.\n\n"
            "Tous vos profils personnalisés seront définitivement perdus.\n\n"
            "Confirmer la réinitialisation complète ?"
        ):
            return

        log.warning("Réinitialisation complète déclenchée par l'utilisateur.")

        for file in (PROFILES_FILE, CACHE_FILE):
            if file.exists():
                file.unlink()
                log.info(f"Fichier supprimé : {file}")

        # Recharge les données depuis zéro
        self._profiles   = load_profiles()
        self._cache      = load_cache()
        self._active_idx = 0

        # Vide les champs
        for var in (self._ip, self._mask, self._gw, self._dns1, self._dns2):
            var.set("")

        # Met à jour l'interface
        self._refresh_tabs()
        self._load_profile(0)

        self._set_status("Application réinitialisée.")
        messagebox.showinfo("Réinitialisation terminée",
                            "L'application a été réinitialisée avec succès.\n"
                            "Seul le profil DHCP est conservé.")

    # ══════════════════════════════════════════════════════════════════════════
    # Détection automatique de la configuration
    # ══════════════════════════════════════════════════════════════════════════

    def _detect_config(self):
        """
        Lit la configuration IP actuelle de l'interface sélectionnée
        et remplit automatiquement les champs du formulaire.
        """
        iface = self._iface.get().strip()
        if not iface or iface == "(aucune interface)":
            messagebox.showerror("Erreur", "Veuillez d'abord sélectionner une interface.")
            return

        self._set_status("Lecture de la configuration en cours…")
        self.update_idletasks()

        cfg = detect_config(iface)

        if not cfg["ip"] and not cfg["dhcp"]:
            self._set_status("Aucune configuration IP trouvée")
            messagebox.showwarning(
                "Aucune configuration",
                f"Impossible de lire la configuration de « {iface} ».\n\n"
                "Vérifiez que l'interface est active et réessayez.\n"
                "Consultez swiptch.log pour les détails."
            )
            return

        if cfg["dhcp"]:
            # Mode DHCP : on charge le profil DHCP et on informe l'utilisateur
            # des adresses actuellement utilisées (IP et DNS assignés par le serveur)
            self._select_profile(0)
            self._set_status("Configuration détectée : DHCP")
            dns_info = cfg["dns1"] or "inconnu"
            if cfg["dns2"]:
                dns_info += f"   /   {cfg['dns2']}"
            messagebox.showinfo(
                "Configuration détectée — DHCP",
                f"L'interface « {iface} » est configurée en DHCP.\n\n"
                f"IP actuelle  :  {cfg['ip'] or 'inconnue'}\n"
                f"Masque       :  {cfg['mask'] or 'inconnu'}\n"
                f"Passerelle   :  {cfg['gateway'] or 'inconnue'}\n"
                f"DNS (DHCP)   :  {dns_info}\n\n"
                "Le profil DHCP a été sélectionné."
            )
            return

        # Mode statique : remplit les champs
        self._ip.set(cfg["ip"])
        self._mask.set(cfg["mask"])
        self._gw.set(cfg["gateway"])
        self._dns1.set(cfg["dns1"])
        self._dns2.set(cfg["dns2"])

        # Si on était sur le profil DHCP, bascule sur le premier profil statique
        p = self._profiles[self._active_idx]
        if p.get("is_dhcp", False):
            non_dhcp = [i for i, pr in enumerate(self._profiles) if not pr.get("is_dhcp")]
            if non_dhcp:
                self._select_profile(non_dhcp[0])
                self._ip.set(cfg["ip"])
                self._mask.set(cfg["mask"])
                self._gw.set(cfg["gateway"])
                self._dns1.set(cfg["dns1"])
                self._dns2.set(cfg["dns2"])

        self._set_status(f"Configuration détectée : {cfg['ip']}")
        messagebox.showinfo(
            "Configuration détectée",
            f"Champs remplis depuis l'interface « {iface} » :\n\n"
            f"IP         :  {cfg['ip']}\n"
            f"Masque     :  {cfg['mask']}\n"
            f"Passerelle :  {cfg['gateway']}\n"
            f"DNS        :  {cfg['dns1'] or '—'}   /   {cfg['dns2'] or '—'}"
        )

    # ══════════════════════════════════════════════════════════════════════════
    # IPv6
    # ══════════════════════════════════════════════════════════════════════════

    def _refresh_ipv6_state(self):
        """
        Lit l'état IPv6 de l'interface active et met à jour le switch.
        Peut être appelée depuis un thread secondaire.
        """
        iface = self._iface.get().strip()
        if not iface or not self._ipv6_switch:
            return

        enabled = get_ipv6_state(iface)

        # Mise à jour de l'UI depuis le thread principal
        def _update():
            if not self._ipv6_switch:
                return
            self._ipv6_var.set(enabled)
            if enabled:
                self._ipv6_label.configure(
                    text="Activé", text_color=("#27ae60", "#2ecc71")
                )
            else:
                self._ipv6_label.configure(
                    text="Désactivé", text_color=("gray50", "gray55")
                )
        self.after(0, _update)

    def _toggle_ipv6(self):
        """Bascule l'état IPv6 de l'interface active."""
        iface = self._iface.get().strip()
        if not iface or iface == "(aucune interface)":
            return

        enabled = self._ipv6_var.get()
        action = "activer" if enabled else "désactiver"
        log.info(f"Toggle IPv6 → {action} sur {iface!r}")

        self._set_status(f"IPv6 : {action} en cours…")
        self.update_idletasks()

        ok, msg = set_ipv6_state(iface, enabled)

        if ok:
            state_txt = "Activé" if enabled else "Désactivé"
            color = ("#27ae60", "#2ecc71") if enabled else ("gray50", "gray55")
            self._ipv6_label.configure(text=state_txt, text_color=color)
            self._set_status(f"IPv6 {state_txt.lower()} sur {iface}")
        else:
            # Annule le toggle visuellement
            self._ipv6_var.set(not enabled)
            self._set_status("Échec du changement IPv6")
            messagebox.showerror(
                "Erreur IPv6",
                f"Impossible de {'activer' if enabled else 'désactiver'} IPv6 :\n\n{msg}\n\n"
                "Vérifiez les droits administrateur."
            )

    # ══════════════════════════════════════════════════════════════════════════
    # Test de connectivité (ping)
    # ══════════════════════════════════════════════════════════════════════════

    def _test_connectivity(self):
        """
        Lance un test de ping vers la passerelle et les serveurs DNS.
        Les pings s'exécutent en parallèle dans des threads séparés
        pour ne pas bloquer l'interface graphique.
        """
        gw   = self._gw.get().strip()
        dns1 = self._dns1.get().strip()
        dns2 = self._dns2.get().strip()

        targets = []
        if gw   and validate_ip(gw):   targets.append(("gw",   gw))
        if dns1 and validate_ip(dns1): targets.append(("dns1", dns1))
        if dns2 and validate_ip(dns2): targets.append(("dns2", dns2))

        if not targets:
            messagebox.showwarning(
                "Aucune cible",
                "Renseignez au moins une passerelle ou un DNS valide avant de tester."
            )
            return

        # Affiche "…" en attendant les résultats
        for key, _ in targets:
            lbl = self._ping_labels.get(key)
            if lbl:
                lbl.configure(text="ping en cours…", text_color=("gray50", "gray55"))
        self._set_status("Test de connectivité en cours…")

        # Lance chaque ping dans un thread séparé
        for key, host in targets:
            threading.Thread(
                target=self._run_ping_thread,
                args=(key, host),
                daemon=True
            ).start()

    def _run_ping_thread(self, key: str, host: str):
        """Exécute le ping et met à jour le label via after()."""
        result = ping_host(host, count=3)

        def _update():
            lbl = self._ping_labels.get(key)
            if not lbl:
                return
            if result["success"]:
                ms = result["avg_ms"]
                # Couleur selon la latence : vert < 50ms, orange < 150ms, rouge > 150ms
                if ms is not None and ms < 50:
                    color = ("#27ae60", "#2ecc71")
                elif ms is not None and ms < 150:
                    color = ("#e67e22", "#f39c12")
                else:
                    color = ("#c0392b", "#e74c3c")
                text = f"● {host}   {ms} ms   (perte {result['loss_pct']}%)"
                lbl.configure(text=text, text_color=color)
            else:
                lbl.configure(
                    text=f"✗ {host}   injoignable",
                    text_color=("#c0392b", "#e74c3c")
                )

        self.after(0, _update)
        # Met à jour le statut quand tous les pings sont terminés
        self.after(0, lambda: self._set_status("Test de connectivité terminé"))

    # ══════════════════════════════════════════════════════════════════════════
    # Autocomplétion et suggestions
    # ══════════════════════════════════════════════════════════════════════════

    def _merge_suggestions(self, cache_key: str, static_list: list) -> list:
        """
        Construit la liste de suggestions pour un champ.
        Les entrées du cache apparaissent en premier (adresses récemment utilisées),
        suivies des suggestions prédéfinies.
        """
        cached = self._cache.get(cache_key, [])
        # dict.fromkeys préserve l'ordre et supprime les doublons
        return list(dict.fromkeys(cached + static_list))

    def _autocomplete(self, combo, var, cache_key: str, static_list: list):
        """
        Met à jour dynamiquement la liste déroulante selon le texte saisi.
        Si le texte commence par un des préfixes connus, seules les
        suggestions correspondantes s'affichent.
        """
        text = var.get()
        all_suggestions = self._merge_suggestions(cache_key, static_list)

        if text:
            filtered = [s for s in all_suggestions if s.startswith(text)]
            combo.configure(values=filtered if filtered else all_suggestions)
        else:
            combo.configure(values=all_suggestions)

    # ══════════════════════════════════════════════════════════════════════════
    # Utilitaire
    # ══════════════════════════════════════════════════════════════════════════

    def _set_status(self, message: str):
        """Affiche un message dans la barre de statut en bas de la fenêtre."""
        log.debug(f"status → {message}")
        if self._status_lbl:
            self._status_lbl.configure(text=message)
            self.update_idletasks()


# ════════════════════════════════════════════════════════════════════════════════
# ÉLÉVATION DES DROITS (Windows uniquement)
# ════════════════════════════════════════════════════════════════════════════════

def elevate_windows() -> bool:
    """
    Sur Windows, relance le programme avec les droits administrateur via UAC.
    Utilise PowerShell Start-Process (plus fiable que ShellExecuteW seul).

    Retourne True  → élévation lancée, le processus actuel doit quitter.
    Retourne False → utilisateur a refusé, on continue sans droits admin.
    """
    if CURRENT_OS != "Windows":
        return False

    script = str(Path(__file__).resolve())
    python = sys.executable

    log.info(f"Tentative d'élévation UAC – python={python!r}, script={script!r}")

    # Commande PowerShell : lance python.exe avec le script en mode élevé
    ps_cmd = (
        f'Start-Process -FilePath "{python}" '
        f'-ArgumentList \'"{script}"\' '
        f'-Verb RunAs'
    )

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True, timeout=20
        )
        log.info(f"PowerShell Start-Process retcode={result.returncode}")
        if result.returncode == 0:
            return True   # élévation lancée avec succès
        # L'utilisateur a refusé (returncode != 0) ou PowerShell a échoué
        err = result.stderr.decode("utf-8", errors="replace").strip()
        log.warning(f"Élévation refusée ou échouée : {err}")
        return False
    except Exception as exc:
        log.error(f"elevate_windows() exception : {exc}")
        return False


# ════════════════════════════════════════════════════════════════════════════════
# POINT D'ENTRÉE
# ════════════════════════════════════════════════════════════════════════════════

def main():
    log.info(f"Démarrage – Python {sys.version.split()[0]} – {CURRENT_OS} – APP_DIR={APP_DIR}")

    # Note : l'élévation admin n'est pas tentée automatiquement ici.
    # Elle est déclenchée par le bouton "Redémarrer en admin" dans l'interface,
    # ou automatiquement par lancer.bat (méthode VBScript).
    try:
        app = SwiptchApp()
        app.mainloop()
    except Exception as exc:
        log.critical(f"Erreur fatale non gérée : {exc}", exc_info=True)
        try:
            messagebox.showerror(
                "Erreur fatale",
                f"L'application a planté de façon inattendue.\n\n"
                f"Erreur : {exc}\n\n"
                f"Consultez swiptch.log pour les détails complets."
            )
        except Exception:
            pass
        raise
    finally:
        log.info("Application fermée.")


if __name__ == "__main__":
    main()
