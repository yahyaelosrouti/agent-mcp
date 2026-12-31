"""Évalue l'agent sur les questions de questions.json et enregistre le score.

Lancer depuis le dossier agent-mcp :
    .venv\\Scripts\\python evaluer.py v0          (v0 = nom de la version testée)

Notation : une réponse est juste si elle contient TOUS les éléments attendus :
- un nombre attendu doit apparaître dans la réponse (à 0,01 près ; « 3 503 » et
  « 826,65 » sont bien lus comme 3503 et 826.65) ;
- un texte attendu doit apparaître (sans tenir compte des majuscules et des accents) ;
- une liste de textes = plusieurs formulations acceptées (« USA » ou « États-Unis »).
"""
import asyncio
import csv
import json
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import agent

BASE = Path(__file__).resolve().parent
QUESTIONS = json.loads((BASE / "questions.json").read_text(encoding="utf-8"))

# Un nombre : soit avec des milliers séparés par un espace (3 503 ; 1 234,5), soit simple (826,65).
NOMBRE = re.compile(r"\d{1,3}(?:[   ]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")


def sans_accents(texte):
    texte = unicodedata.normalize("NFD", texte.lower())
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def nombres_dans(texte):
    return [float(re.sub(r"[   ]", "", n).replace(",", ".")) for n in NOMBRE.findall(texte)]


def mot_present(mot, texte):
    """Cherche un mot ENTIER : « or » ne doit pas être trouvé dans « encore »."""
    mot, texte = sans_accents(mot), sans_accents(texte)
    debut = r"\b" if mot[0].isalnum() else ""      # pas de \b devant un symbole comme €
    fin = r"\b" if mot[-1].isalnum() else ""
    return re.search(debut + re.escape(mot) + fin, texte) is not None


def element_present(element, reponse):
    if isinstance(element, (int, float)):
        return any(abs(n - element) < 0.01 for n in nombres_dans(reponse))
    variantes = element if isinstance(element, list) else [element]
    return any(mot_present(v, reponse) for v in variantes)


def est_juste(attendu, reponse, etapes=(), outils=()):
    """Juste si la réponse contient tous les éléments attendus ET si l'agent a bien
    utilisé les outils obligatoires (ex : un vrai taux de change, pas un taux inventé)."""
    outils_utilises = {e["outil"] for e in etapes}
    return (all(element_present(e, reponse or "") for e in attendu)
            and all(o in outils_utilises for o in outils))


async def evaluer(version):
    resultats = []
    async with agent.connecter() as (session, outils):
        for q in QUESTIONS:
            r = await agent.repondre(q["question"], session, outils, afficher=False)
            r["id"], r["niveau"] = q["id"], q["niveau"]
            r["juste"] = est_juste(q["attendu"], r["reponse"], r["etapes"], q.get("outils", ()))
            resultats.append(r)
            print(f"{'✅' if r['juste'] else '❌'} Q{q['id']:>2} [{q['niveau']:<15}] "
                  f"{len(r['etapes'])} étapes, {r['secondes']:>5} s | {r['reponse'][:90]!r}")

    n_justes = sum(r["juste"] for r in resultats)
    score = n_justes / len(resultats)
    etapes = sum(len(r["etapes"]) for r in resultats) / len(resultats)
    secondes = sum(r["secondes"] for r in resultats) / len(resultats)
    print(f"\nVersion {version} ({agent.MODELE}) : {n_justes}/{len(resultats)} = {score:.0%}"
          f" | {etapes:.1f} étapes et {secondes:.1f} s en moyenne")

    print("Par niveau :")
    for niveau in dict.fromkeys(r["niveau"] for r in resultats):
        groupe = [r for r in resultats if r["niveau"] == niveau]
        print(f"  {niveau:<15} {sum(r['juste'] for r in groupe)}/{len(groupe)}")

    # Détail complet (pour analyser les erreurs) + une ligne dans l'historique des versions.
    dossier = BASE / "resultats"
    dossier.mkdir(exist_ok=True)
    (dossier / f"eval_{version}.json").write_text(
        json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    historique = dossier / "historique.csv"
    nouveau = not historique.exists()
    with historique.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nouveau:
            w.writerow(["date", "version", "modele", "justes", "total", "score", "etapes_moy", "secondes_moy"])
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), version, agent.MODELE, n_justes,
                    len(resultats), round(score, 3), round(etapes, 1), round(secondes, 1)])


if __name__ == "__main__":
    asyncio.run(evaluer(sys.argv[1] if len(sys.argv) > 1 else "essai"))
