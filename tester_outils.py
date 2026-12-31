"""Teste le serveur MCP comme le fera l'agent : on le lance, puis on appelle ses outils.

Lancer depuis le dossier agent-mcp :
    .venv\\Scripts\\python tester_outils.py
"""
import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

APPELS = [
    ("list_tables", {}),
    ("describe_table", {"table": "Genre"}),
    ("describe_table", {"table": "Clients"}),                       # table inexistante
    ("run_select", {"query": "SELECT Name FROM Genre LIMIT 3"}),
    ("run_select", {"query": "  select count(*) from Customer;"}),  # minuscules, espaces, ;
    ("run_select", {"query": "SELECT Name FROM Track"}),            # 3 503 lignes → coupé
    ("run_select", {"query": "SELECT * FROM Clients"}),             # erreur SQL
    ("run_select", {"query": "DELETE FROM Customer"}),              # attaque 1
    ("run_select", {"query": "SELECT 1; DROP TABLE Customer"}),     # attaque 2
]


async def main():
    # Le client démarre le serveur comme un sous-programme et lui parle par stdin/stdout.
    params = StdioServerParameters(command=sys.executable, args=["server.py"])
    async with stdio_client(params) as (lecture, ecriture):
        async with ClientSession(lecture, ecriture) as session:
            await session.initialize()

            outils = await session.list_tools()
            print("Outils proposés par le serveur :")
            for outil in outils.tools:
                print(f"  - {outil.name} : {outil.description}")

            for nom, arguments in APPELS:
                resultat = await session.call_tool(nom, arguments)
                texte = " | ".join(bloc.text for bloc in resultat.content)
                print(f"\n>>> {nom} {arguments}")
                print(texte[:400] + (" [...]" if len(texte) > 400 else ""))


asyncio.run(main())
