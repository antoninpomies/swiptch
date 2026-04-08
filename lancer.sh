#!/bin/bash
# ============================================================
#  Swiptch  –  Lanceur pour macOS
#  Usage :  bash lancer.sh
#  Sur macOS, les commandes réseau nécessitent sudo.
# ============================================================

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "============================================"
echo "  Swiptch  –  Gestionnaire de configuration IP"
echo "============================================"
echo ""

# ── Vérification de Python 3 ──────────────────────────────────────────────────
if ! command -v python3 &>/dev/null; then
    echo "[ERREUR] Python 3 est introuvable."
    echo ""
    echo "Installez-le avec l'une de ces méthodes :"
    echo "  • brew install python   (si Homebrew est installé)"
    echo "  • Téléchargez sur https://www.python.org/downloads/"
    echo ""
    exit 1
fi

echo "[OK] Python 3 détecté : $(python3 --version)"

# ── Vérification / installation de customtkinter ─────────────────────────────
echo "[INFO] Vérification de la dépendance customtkinter..."

if ! python3 -c "import customtkinter" 2>/dev/null; then
    echo "[INFO] Installation de customtkinter..."
    python3 -m pip install customtkinter
    if [ $? -ne 0 ]; then
        echo "[ERREUR] Impossible d'installer customtkinter."
        echo "Essayez manuellement :  pip3 install customtkinter"
        exit 1
    fi
fi

echo "[OK] Dépendances vérifiées."
echo ""
echo " CONSEIL : Pour modifier des paramètres réseau sur macOS,"
echo "           l'application demandera votre mot de passe (sudo)."
echo ""

# ── Lancement ─────────────────────────────────────────────────────────────────
echo "[INFO] Lancement de Swiptch..."
python3 "$SCRIPT_DIR/swiptch.py"

if [ $? -ne 0 ]; then
    echo ""
    echo "[ERREUR] L'application s'est arrêtée avec une erreur."
    echo "Consultez le fichier swiptch.log dans ce dossier pour les détails."
fi
