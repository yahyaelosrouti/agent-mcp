"""Vérifie le corrigé et la notation. Lancer : .venv\\Scripts\\python -m pytest -q"""
import sqlite3

import pytest

from evaluer import QUESTIONS, est_juste, nombres_dans


@pytest.mark.parametrize("q", [q for q in QUESTIONS if q["sql"]], ids=lambda q: f"Q{q['id']}")
def test_le_corrige_correspond_a_la_base(q):
    # La requête de référence doit produire tous les éléments attendus.
    resultat = sqlite3.connect("data/chinook.db").execute(q["sql"]).fetchall()
    assert est_juste(q["attendu"], str(resultat)), resultat


def test_lecture_des_nombres():
    assert nombres_dans("3 503 morceaux") == [3503]
    assert nombres_dans("826,65 $ en 2013, soit 80 factures") == [826.65, 2013, 80]


def test_notation():
    assert est_juste(["Rock", 826.65], "Le rock a rapporté 826,65 dollars.")
    assert not est_juste(["Rock", 826.65], "Le rock a rapporté 800 dollars.")
    assert not est_juste([5], "Il y a 59 clients.")            # 59 n'est pas 5
    assert est_juste([["USA", "États-Unis"]], "Les Etats-Unis arrivent en tête.")
    assert not est_juste(["Or"], "Elle a encore le statut Argent.")   # mot entier
    assert est_juste([["euro", "€"]], "Cela fait 0,91 €.")


def test_outils_obligatoires():
    etapes = [{"outil": "convertir_devise"}]
    assert est_juste([["euro"]], "0,91 euro", etapes, ["convertir_devise"])
    assert not est_juste([["euro"]], "0,91 euro", [], ["convertir_devise"])   # taux inventé
