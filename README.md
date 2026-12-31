# Agent LLM avec outils MCP : interroger une base de données en français

Un **agent** à qui l'on pose une question en français sur un magasin de musique en ligne, et qui trouve la réponse **tout seul** : il écrit et exécute des requêtes SQL, lit les règles du magasin et appelle une API de taux de change.

- Les outils sont exposés par un **serveur [MCP](https://modelcontextprotocol.io)** (*Model Context Protocol*), le protocole standard pour brancher des outils sur un LLM.
- L'agent utilise un **LLM local** (Qwen 2.5 via [Ollama](https://ollama.com)) : aucune donnée ne sort de la machine, sauf l'appel au taux de change.
- La qualité est **mesurée** sur 27 questions avec un corrigé vérifié, et chaque amélioration est chiffrée.

> Projet personnel d'autoformation. Données : [Chinook](https://github.com/lerocha/chinook-database) (licence MIT), une base de référence d'un magasin de musique en ligne (11 tables : clients, factures, morceaux, artistes, employés...). Les 4 documents du magasin (`data/docs/`) ont été écrits pour le projet.

**Résultat principal** : sur 20 questions SQL, l'agent passe de **5 % à 95 %** de bonnes réponses grâce à deux corrections mesurées une par une et à un modèle plus grand. En ajoutant des documents et une API, j'ai mesuré un **compromis** : plus d'outils rend un petit modèle moins fiable (voir [Ce que j'ai appris](#ce-que-jai-appris)).

## Exemple

Une question qui demande de combiner un document et la base :

```
> python agent.py "Combien de clients ont atteint le statut de fidélité Or ?"

  [étape 1] read_document {'nom': 'fidelite.md'}
      -> ... Statut Or : à partir de 45 dollars d'achats cumulés ...
  [étape 2] run_select {'query': 'SELECT COUNT(*) FROM (SELECT CustomerId FROM Invoice
                                   GROUP BY CustomerId HAVING SUM(Total) >= 45)'}
      -> Lignes : [(5,)]

Réponse : Il y a 5 clients qui ont atteint le statut de fidélité Or.
```

## Comment ça marche

```
 Question en français
        │
        ▼
 ┌────────────────────────────┐   « appelle run_select(SELECT ...) »  ┌───────────────────────────┐
 │ agent.py : CLIENT MCP      │ ─────────────────────────────────────▶ │ server.py : SERVEUR MCP   │
 │ - LLM local (Ollama)       │                                        │ 7 outils (voir plus bas)  │
 │ - boucle d'agent           │ ◀───────────────────────────────────── │                           │
 └────────────────────────────┘        « Lignes : [(5,)] »             └─────┬──────────┬──────────┘
        │                                                                    │          │
        ▼                                                     data/chinook.db   data/docs/   API taux de change
 Réponse finale
```

**La boucle d'agent** : le LLM reçoit la question et la liste des outils. À chaque tour, il répond soit par du texte (sa réponse finale), soit par une demande d'outil. L'agent exécute l'outil via le serveur MCP, ajoute le résultat à la conversation, et recommence (10 tours au maximum).

Le serveur ne contient **aucun LLM** : il expose seulement des outils. Grâce à MCP, il peut être utilisé par n'importe quel client compatible (cet agent, Claude Desktop, des éditeurs de code...) sans être modifié.

### Les outils et leur sécurité

| Outil | Rôle |
|---|---|
| `list_tables`, `get_schema`, `describe_table` | découvrir la base : tables, colonnes, liens entre tables |
| `run_select` | exécuter une requête SQL de lecture |
| `list_documents`, `read_document` | lire les règles du magasin |
| `convertir_devise` | taux de change du jour ([Frankfurter](https://frankfurter.dev), données de la BCE, sans clé) |

Un LLM peut écrire n'importe quoi : les outils sont protégés par **plusieurs barrières indépendantes** (défense en profondeur).

| Risque | Protection |
|---|---|
| le LLM tente de modifier la base (`DELETE`, `DROP`) | seules les requêtes `SELECT` / `WITH` sont acceptées, **et** la base est ouverte en lecture seule |
| plusieurs requêtes collées (`SELECT 1; DROP TABLE ...`) | refusé |
| résultat énorme qui sature le LLM | coupé à 50 lignes, avec un message qui le dit |
| lire un fichier hors du dossier (`../chinook.db`) | refusé |
| erreur SQL, API en panne, devise inconnue | le serveur ne plante pas : il renvoie un message `ERREUR` que le LLM lit pour se corriger |
| l'agent tourne en rond | 10 étapes au maximum |

Exemple testé : `WITH x AS (SELECT 1) DELETE FROM Customer` passe les premiers filtres (commence par `WITH`, pas de `;`), mais la base en lecture seule le refuse.

## Évaluation

- **27 questions** de difficulté croissante : simples comptages, regroupements, jointures multiples, question dont la réponse n'est pas dans la base, documents, document + base, API ([`questions.json`](questions.json)).
- Chaque question a une **requête SQL de référence**, vérifiée par un test automatique.
- **Notation automatique** ([`evaluer.py`](evaluer.py)) : la réponse doit contenir les éléments attendus (nombres à 0,01 près, en lisant « 3 503 » et « 826,65 » ; noms en mots entiers, sans tenir compte des accents) ; pour les questions de devises, l'agent doit **réellement** avoir appelé l'outil de conversion (un taux inventé est compté faux).

### Résultats ([`resultats/historique.csv`](resultats/historique.csv))

| Version | Changement | Modèle | 20 questions SQL | 27 questions |
|---|---|---|---|---|
| v0 | agent de base | Qwen 2.5 3B | 1/20 (5 %) | — |
| v1 | + **schéma** de la base dans la consigne | Qwen 2.5 3B | 14/20 (70 %) | — |
| v2 | + **relance** quand il s'arrête après une erreur | Qwen 2.5 3B | 16/20 (80 %) | — |
| v2 | même agent, modèle plus grand | Qwen 2.5 7B | **19/20 (95 %)** | — |
| v3 | + documents et API (3 outils de plus) | Qwen 2.5 7B | 15/20 | 17/27 (63 %) |
| v4 | + documents donnés dans la consigne | Qwen 2.5 7B | 12/20 | 17/27 (63 %) |
| v5 | + exemples de `describe_table` clairement étiquetés | Qwen 2.5 7B | 14/20 | **19/27 (70 %)** |

Temps moyen par question sur mon PC : ~1 s avec le 3B, ~4-5 s avec le 7B.

## Ce que j'ai appris

- **Mesurer avant de corriger.** L'agent v0 avait l'air de « presque marcher » sur deux questions testées à la main ; l'évaluation a montré 1/20. Il devinait les noms de tables (`clients`, `ventes`) et abandonnait à la première erreur.
- **Le contexte compte plus que tout.** Donner le schéma (avec les liens entre tables) dès le départ : +65 points. Les documents, eux, n'étaient presque jamais lus quand ils n'étaient qu'un outil parmi d'autres ; l'agent inventait (« remboursement sous 30 jours », « prix en euros »).
- **Plus d'outils = plus de confusion pour un petit modèle.** Le même modèle 7B tombe de 19/20 à 14/20 sur les mêmes questions SQL quand on lui donne 3 outils de plus et une consigne plus longue. Piste suivante : un **routage** (choisir d'abord la source utile, puis ne donner que les outils correspondants).
- **La conception des outils compte.** `describe_table` renvoyait 3 lignes d'exemple : l'agent a répondu « 3 morceaux ». Étiqueter clairement ces exemples a corrigé une partie du problème.
- **Qualité contre vitesse.** Le 7B gagne 15 points sur le 3B mais répond 4 fois plus lentement.

## Limites

- 27 questions, c'est peu : les écarts de 1 ou 2 questions entre versions ne sont pas significatifs.
- Les corrections ont été choisies en regardant les erreurs sur ces mêmes questions : le score est probablement **optimiste** pour de nouvelles questions. Il faudrait un second jeu de questions jamais vu pendant le développement.
- La notation par mots-clés est simple : une réponse peut contenir le bon chiffre avec une explication fausse (le cas s'est produit sur la question hors base). Une notation par un autre LLM (*LLM-as-judge*) serait plus fine.
- Une question est ambiguë (le prix moyen d'un morceau : 0,99 $ selon le document, 1,05 $ dans la base, qui compte aussi les vidéos).
- Questions restées difficiles : la jointure en deux temps employé → client → facture, et le calcul « pour de vrai » au lieu d'une estimation.

## Lancer le projet

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt

ollama pull qwen2.5:7b            # modèle par défaut (ou qwen2.5:3b, plus rapide)

python agent.py "Quel genre musical a rapporté le plus d'argent ?"
python evaluer.py ma-version      # évaluation complète (27 questions)
python -m pytest -q               # tests des outils et du corrigé
```

- Changer de modèle : variable d'environnement `AGENT_MODELE` (ex. `qwen2.5:3b`).
- Désactiver une correction pour mesurer son effet : `AGENT_SCHEMA=0`, `AGENT_RELANCE=0`, `AGENT_DOCS=0`.

### Utiliser le serveur avec un autre client MCP

Le serveur fonctionne avec tout client MCP qui lance un serveur local (transport *stdio*). Par exemple, dans la configuration de Claude Desktop (`claude_desktop_config.json`) :

```json
{
  "mcpServers": {
    "chinook": {
      "command": "C:\\chemin\\vers\\agent-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\chemin\\vers\\agent-mcp\\server.py"]
    }
  }
}
```

## Structure

```
explorer.py          exploration de la base à la main (6 requêtes SQL de référence)
server.py            serveur MCP : les 7 outils et leurs protections
agent.py             l'agent : boucle d'outils avec un LLM local (Ollama)
evaluer.py           évaluation automatique et historique des versions
questions.json       les 27 questions, leur requête de référence et les éléments attendus
tester_outils.py     appelle les outils via MCP, comme le fait l'agent
test_server.py       tests des outils (sécurité comprise)
test_evaluation.py   tests du corrigé et de la notation
data/chinook.db      la base de données
data/docs/           les documents du magasin
resultats/           résultats détaillés de chaque version
```
