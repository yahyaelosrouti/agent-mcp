"""Serveur MCP : donne à un LLM des outils pour interroger la base Chinook.

Le serveur ne contient AUCUN LLM : il expose seulement des outils (des fonctions
Python). N'importe quel client MCP (notre agent, Claude Desktop...) peut les utiliser.

On ne le lance pas à la main : c'est le client qui le démarre et lui parle
par stdin/stdout (transport « stdio »).
"""
import logging
import sqlite3
from pathlib import Path

import httpx
from mcp.server.mcpserver import MCPServer

BASE = Path(__file__).resolve().parent      # dossier du projet, d'où qu'on lance le script
DB_PATH = BASE / "data" / "chinook.db"
DOCS_DIR = BASE / "data" / "docs"
MAX_LIGNES = 50                             # un résultat énorme saturerait le LLM
API_DEVISES = "https://api.frankfurter.dev/v1/latest"   # taux de la BCE, gratuit, sans clé

# ⚠️ Jamais de print() dans ce fichier : stdout sert à la communication MCP.
# Pour garder une trace, on écrit dans un fichier de logs.
(BASE / "logs").mkdir(exist_ok=True)
logging.basicConfig(filename=BASE / "logs" / "server.log", level=logging.INFO,
                    format="%(asctime)s %(message)s", encoding="utf-8")

mcp = MCPServer("chinook")


def connexion():
    """Ouvre la base en LECTURE SEULE (mode=ro) : même une requête dangereuse
    qui passerait nos vérifications ne pourrait rien modifier."""
    return sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)


def noms_des_tables():
    with connexion() as con:
        return [t for (t,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


# ---------- Outil 1 : exemple ----------
# Le décorateur @mcp.tool() transforme la fonction en outil MCP.
# Le LLM ne voit pas le code : il voit le NOM, la DOCSTRING (sa description)
# et les PARAMÈTRES avec leurs types. La docstring est donc très importante :
# c'est elle qui explique au LLM quand utiliser l'outil.

@mcp.tool()
def list_tables() -> list[str]:
    """Liste les tables de la base de données du magasin de musique."""
    logging.info("list_tables")
    return noms_des_tables()


@mcp.tool()
def get_schema() -> str:
    """Donne le schéma complet de la base : chaque table avec ses colonnes, et les liens
    entre tables (clés étrangères). À consulter avant d'écrire une requête SQL."""
    logging.info("get_schema")
    lignes = []
    with connexion() as con:
        for table in noms_des_tables():
            colonnes = [c[1] for c in con.execute(f"PRAGMA table_info({table})")]
            # PRAGMA foreign_key_list : (id, seq, table_cible, colonne_source, colonne_cible, ...)
            liens = [f"{table}.{fk[3]} -> {fk[2]}.{fk[4]}"
                     for fk in con.execute(f"PRAGMA foreign_key_list({table})")]
            texte = f"{table}({', '.join(colonnes)})"
            if liens:
                texte += "  liens : " + " ; ".join(liens)
            lignes.append(texte)
    return "\n".join(lignes)


# ---------- Outil 2 : À TOI ----------
@mcp.tool()
def describe_table(table: str) -> str:
    """Donne les colonnes d'une table (nom et type) et 3 lignes d'exemple."""
    logging.info("describe_table %s", table)

    # 1. Table inconnue : on ne plante pas, on aide le LLM à se corriger
    #    en lui donnant la liste des bonnes tables.
    if table not in noms_des_tables():
        return f"ERREUR : la table {table} n'existe pas. Tables disponibles : {noms_des_tables()}"

    # 2. On ouvre la base (le "with" la referme tout seul à la fin du bloc),
    #    puis on EXÉCUTE deux requêtes ; .fetchall() récupère les lignes.
    with connexion() as con:
        colonnes = con.execute(f"PRAGMA table_info({table})").fetchall()
        exemples = con.execute(f"SELECT * FROM {table} LIMIT 3").fetchall()

    # 3. PRAGMA renvoie un tuple par colonne : (position, nom, type, ...).
    #    On garde le nom (indice 1) et le type (indice 2).
    noms_types = [(c[1], c[2]) for c in colonnes]

    # 4. On renvoie un TEXTE lisible par le LLM.
    # L'étiquette compte : sans elle, le LLM a déjà répondu « 3 morceaux » en comptant les exemples.
    return (f"Colonnes (nom, type) : {noms_types}\n"
            f"3 lignes d'exemple seulement (PAS le contenu complet ; pour compter ou "
            f"calculer, utilise run_select) : {exemples}")


# ---------- Outil 3 : À TOI ----------
@mcp.tool()
def run_select(query: str) -> str:
    """Exécute une requête SQL de lecture (SELECT uniquement) sur la base
    et renvoie les colonnes et les lignes (50 lignes maximum)."""
    logging.info("run_select %s", query)

    # On nettoie : enlève les espaces au début/à la fin, puis un éventuel ";" final.
    q = query.strip().rstrip(";").strip()

    # PROTECTION 1 : uniquement de la lecture (SELECT, ou WITH pour les sous-requêtes nommées).
    if not q.lower().startswith(("select", "with")):
        return "ERREUR : seules les requêtes SELECT sont autorisées."

    # PROTECTION 2 : s'il reste un ";", il y a plusieurs requêtes collées
    # (ex. "SELECT 1; DROP TABLE Customer" commence bien par SELECT !).
    if ";" in q:
        return "ERREUR : une seule requête à la fois."

    # PROTECTION 3 : une requête fausse ne fait pas planter le serveur,
    # le message d'erreur est renvoyé au LLM pour qu'il corrige sa requête.
    try:
        with connexion() as con:
            cur = con.execute(q)
            colonnes = [d[0] for d in cur.description]
            lignes = cur.fetchmany(MAX_LIGNES + 1)   # une de plus, pour savoir si c'est coupé
    except sqlite3.Error as e:
        return f"ERREUR SQL : {e}"

    # PROTECTION 4 : pas plus de MAX_LIGNES lignes. On en a demandé une de plus :
    # si elle est arrivée, c'est que le résultat est plus long, donc on coupe et on le dit.
    coupe = len(lignes) > MAX_LIGNES
    lignes = lignes[:MAX_LIGNES]

    texte = f"Colonnes : {colonnes}\nLignes : {lignes}"
    if coupe:
        texte += f"\n(résultat coupé à {MAX_LIGNES} lignes : ajoute un LIMIT ou un GROUP BY)"
    return texte


# ---------- Outils 5 et 6 : les documents du magasin ----------

@mcp.tool()
def list_documents() -> list[str]:
    """Liste les documents du magasin (politique de remboursement, programme de fidélité,
    prix et formats, service client)."""
    logging.info("list_documents")
    return sorted(p.name for p in DOCS_DIR.glob("*.md"))


@mcp.tool()
def read_document(nom: str) -> str:
    """Lit un document du magasin. Donner seulement le nom du fichier (ex : fidelite.md)."""
    logging.info("read_document %s", nom)
    chemin = (DOCS_DIR / nom).resolve()
    # Sécurité : interdit de sortir du dossier des documents (ex : "../chinook.db").
    if chemin.parent != DOCS_DIR.resolve() or not chemin.is_file():
        return f"ERREUR : document '{nom}' introuvable. Documents disponibles : {list_documents()}"
    return chemin.read_text(encoding="utf-8")


# ---------- Outil 7 : une API externe ----------

@mcp.tool()
def convertir_devise(montant: float, de: str, vers: str) -> str:
    """Convertit un montant d'une devise à une autre avec le taux de change du jour
    (Banque centrale européenne). Les devises sont des codes à 3 lettres : USD, EUR, GBP, CAD..."""
    logging.info("convertir_devise %s %s -> %s", montant, de, vers)
    de, vers = de.strip().upper(), vers.strip().upper()
    if de == vers:
        return f"{montant} {de} = {montant} {vers}"
    try:
        r = httpx.get(API_DEVISES, params={"base": de, "symbols": vers}, timeout=10)
        r.raise_for_status()
        donnees = r.json()
        taux = donnees["rates"][vers]
    except httpx.HTTPStatusError:
        return f"ERREUR : devise inconnue ({de} ou {vers}). Utilise des codes comme USD, EUR, GBP."
    except (httpx.HTTPError, KeyError, ValueError) as e:
        # Réseau coupé, API en panne... : on le dit au LLM au lieu de planter.
        return f"ERREUR : le service de taux de change est indisponible ({e})."
    return (f"{montant} {de} = {round(montant * taux, 2)} {vers} "
            f"(taux du {donnees['date']} : 1 {de} = {taux} {vers})")


if __name__ == "__main__":
    mcp.run()   # transport stdio : attend les messages du client sur stdin
