"""Point d'entrée du conteneur : prépare la connexion Google si elle est configurée, puis lance la commande."""
import os
import sys

import auth

if __name__ == "__main__":
    cmd = sys.argv[1:] or ["streamlit", "run", "app.py"]
    if cmd[0] == "streamlit":
        auth.ecrire_secrets_streamlit(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".streamlit"))
    os.execvp(cmd[0], cmd)
