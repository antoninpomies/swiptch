@echo off
title Swiptch - Gestionnaire IP
chcp 65001 >nul

:: ══════════════════════════════════════════════════════════════
::  Élévation automatique en Administrateur
::  Méthode VBScript : la plus fiable sur toutes les versions
::  de Windows (7, 8, 10, 11).
:: ══════════════════════════════════════════════════════════════

:: Vérifie si on est déjà administrateur
net session >nul 2>&1
if %errorlevel% == 0 goto :ADMIN

:: Pas admin → crée un script VBScript temporaire qui relaunch ce .bat en admin
echo Preparation de l'elevation administrateur...
echo Set UAC = CreateObject("Shell.Application")  >  "%temp%\swiptch_run.vbs"
echo UAC.ShellExecute "cmd.exe", "/c """"%~s0""""", "", "runas", 1  >>  "%temp%\swiptch_run.vbs"
wscript "%temp%\swiptch_run.vbs"
del /f /q "%temp%\swiptch_run.vbs" 2>nul
exit /b

:ADMIN
:: ══════════════════════════════════════════════════════════════
::  On est administrateur — on peut lancer l'application
:: ══════════════════════════════════════════════════════════════
echo ============================================
echo   Swiptch  -  Mode Administrateur  OK
echo ============================================
echo.

cd /d "%~dp0"

:: Vérification de Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERREUR] Python est introuvable dans le PATH.
    echo.
    echo  Telechargez Python sur : https://www.python.org/downloads/
    echo  Lors de l'installation, cochez "Add Python to PATH"
    echo.
    pause
    exit /b 1
)

:: Vérification / installation de customtkinter
pip show customtkinter >nul 2>&1
if %errorlevel% neq 0 (
    echo [INFO] Installation de customtkinter (premiere utilisation)...
    pip install customtkinter
    if %errorlevel% neq 0 (
        echo [ERREUR] Impossible d'installer customtkinter.
        echo  Essayez manuellement : pip install customtkinter
        pause
        exit /b 1
    )
)

:: Lancement de Swiptch
echo [OK] Lancement de Swiptch...
python "%~dp0swiptch.py"

if %errorlevel% neq 0 (
    echo.
    echo [ERREUR] L'application s'est arretee avec une erreur.
    echo  Consultez swiptch.log dans ce dossier pour les details.
    pause
)
