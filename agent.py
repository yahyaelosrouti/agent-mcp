"""L'agent : un LLM (Qwen via Ollama) qui utilise les outils du serveur MCP
pour répondre à une question sur la base Chinook.

Lancer depuis le dossier agent-mcp :
    .venv\\Scripts\\python agent.py "Quel employé a fait le plus de ventes ?"

La boucle d'agent, en résumé :
    1. on envoie au LLM la question + la liste des outils disponibles ;
    2. le LLM répond SOIT par du texte (= sa réponse finale), SOIT par une demande
       d'outil (« appelle run_select avec telle requête ») ;
    3. si c'est une demande d'outil : on l'exécute via le serveur MCP, on ajoute le
       résultat à la conversation, et on revient à l'étape 1 ;
    4. on s'arrête quand le LLM donne sa réponse finale, ou après MAX_ETAPES tours.
"""
import asyncio
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import ollama
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE = Path(__file__).resolve().parent
MODELE = os.getenv("AGENT_MODELE", "qwen2.5:7b")   # on pourra en essayer d'autres sans toucher au code
MAX_ETAPES = 10                                    # garde-fou : un agent peut tourner en rond

# Les corrections de l'étape 6, activables une par une pour mesurer l'effet de chacune
# (mettre la variable d'environnement à 0 pour désactiver) :
SCHEMA_DANS_CONSIGNE = os.getenv("AGENT_SCHEMA", "1") != "0"   # correction 1
RELANCE = os.getenv("AGENT_RELANCE", "1") != "0"               # correction 2
DOCS_DANS_CONSIGNE = os.getenv("AGENT_DOCS", "1") != "0"       # correction 3
MAX_RELANCES = 2

SYSTEME = """Tu es un assistant qui répond aux questions sur un magasin de musique en ligne.
Tu as trois sources, accessibles par des outils :
- sa base de données SQLite (clients, factures, morceaux, employés...) ;
- ses documents (règles du magasin : remboursement, fidélité, prix, service client) ;
- un convertisseur de devises (taux de change du jour).
Une question peut demander de combiner plusieurs sources.
Règles :
- N'invente jamais une donnée : utilise les outils pour la trouver.
- Si tu ne connais pas le nom exact d'une table ou d'une colonne, vérifie-le avec les outils.
- Si un outil renvoie une ERREUR, lis le message, corrige ta demande et réessaie.
- Réponds en français, en une ou deux phrases, avec les chiffres exacts trouvés."""

(BASE / "logs").mkdir(exist_ok=True)
log = logging.getLogger("agent")
log.setLevel(logging.INFO)
if not log.handlers:
    gestionnaire = logging.FileHandler(BASE / "logs" / "agent.log", encoding="utf-8")
    gestionnaire.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(gestionnaire)


def outil_mcp_vers_ollama(outil):
    """Le serveur MCP décrit ses outils dans son format ; Ollama attend un autre format.
    On traduit : même nom, même description (la docstring), mêmes paramètres."""
    return {
        "type": "function",
        "function": {
            "name": outil.name,
            "description": outil.description or "",
            "parameters": outil.input_schema,
        },
    }


@asynccontextmanager
async def connecter():
    """Démarre le serveur MCP, ouvre une session et récupère la liste des outils."""
    params = StdioServerParameters(command=sys.executable, args=[str(BASE / "server.py")])
    async with stdio_client(params) as (lecture, ecriture):
        async with ClientSession(lecture, ecriture) as session:
            await session.initialize()
            liste = await session.list_tools()
            yield session, [outil_mcp_vers_ollama(o) for o in liste.tools]


async def repondre(question, session, outils, afficher=True):
    """La boucle d'agent. Renvoie un dictionnaire : réponse, étapes, durée, terminé ou non."""
    debut = time.perf_counter()
    consigne = SYSTEME
    if SCHEMA_DANS_CONSIGNE:
        # Correction 1 : on donne le schéma dès le départ, pour que le LLM n'ait pas
        # à deviner les noms des tables et des colonnes (ni les liens entre tables).
        schema = await session.call_tool("get_schema", {})
        consigne += "\n\nSchéma de la base de données :\n" + schema.content[0].text
        documents = await session.call_tool("list_documents", {})
        noms = [b.text for b in documents.content]
        if DOCS_DANS_CONSIGNE:
            # Correction 3 : les documents sont courts, on les donne en entier
            # au lieu d'espérer que le LLM pense à les lire.
            for nom in noms:
                texte = await session.call_tool("read_document", {"nom": nom})
                consigne += f"\n\n--- Document {nom} ---\n" + texte.content[0].text
        else:
            consigne += "\n\nDocuments disponibles : " + " ; ".join(noms)
    messages = [
        {"role": "system", "content": consigne},
        {"role": "user", "content": question},
    ]
    etapes = []
    relances = 0
    log.info("QUESTION [%s] %s", MODELE, question)

    for _ in range(MAX_ETAPES):
        # 1. Le LLM lit toute la conversation et décide quoi faire.
        reponse = ollama.chat(model=MODELE, messages=messages, tools=outils,
                              options={"temperature": 0})
        message = reponse.message
        messages.append(message)

        # 2. Pas de demande d'outil : c'est sa réponse finale...
        if not message.tool_calls:
            # Correction 2 : ... sauf s'il s'arrête sans avoir rien vérifié, ou juste après
            # une erreur d'outil (il écrit « nous devons chercher... » au lieu de le faire).
            sans_outil = not etapes
            apres_erreur = bool(etapes) and etapes[-1]["resultat"].startswith("ERREUR")
            if RELANCE and (sans_outil or apres_erreur) and relances < MAX_RELANCES:
                relances += 1
                log.info("RELANCE %d", relances)
                messages.append({"role": "user", "content":
                                 "Tu n'as pas encore la réponse. Utilise les outils pour la trouver "
                                 "(corrige ta requête si elle a échoué), puis réponds avec les chiffres exacts."})
                continue
            return fin(question, message.content, etapes, debut, termine=True)

        # 3. Il demande un ou plusieurs outils : on les exécute via le serveur MCP.
        for appel in message.tool_calls:
            nom, arguments = appel.function.name, appel.function.arguments or {}
            try:
                resultat = await session.call_tool(nom, arguments)
                texte = " | ".join(bloc.text for bloc in resultat.content)
            except Exception as e:                  # le LLM a inventé un outil, etc.
                texte = f"ERREUR : l'outil {nom} a échoué : {e}"
            etapes.append({"outil": nom, "arguments": dict(arguments), "resultat": texte})
            log.info("OUTIL %s %s -> %s", nom, arguments, texte[:300].replace("\n", " "))
            if afficher:
                print(f"  [étape {len(etapes)}] {nom} {dict(arguments)}")
                print(f"      -> {texte[:200]}")
            # 4. Le résultat est ajouté à la conversation : le LLM le lira au tour suivant.
            messages.append({"role": "tool", "tool_name": nom, "content": texte})

    return fin(question, f"Je n'ai pas trouvé de réponse en {MAX_ETAPES} étapes.",
               etapes, debut, termine=False)


def fin(question, texte, etapes, debut, termine):
    duree = round(time.perf_counter() - debut, 1)
    log.info("FIN termine=%s etapes=%d duree=%.1fs reponse=%s", termine, len(etapes), duree, texte)
    return {"question": question, "modele": MODELE, "reponse": texte,
            "etapes": etapes, "secondes": duree, "termine": termine}


async def main():
    question = " ".join(sys.argv[1:]) or "Combien y a-t-il de clients ?"
    print(f"Modèle : {MODELE}\nQuestion : {question}\n")
    async with connecter() as (session, outils):
        r = await repondre(question, session, outils)
    print(f"\nRéponse : {r['reponse']}")
    print(f"({len(r['etapes'])} appels d'outils, {r['secondes']} s)")


if __name__ == "__main__":
    asyncio.run(main())
