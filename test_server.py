"""Tests automatiques des outils du serveur. Lancer : .venv\\Scripts\\python -m pytest -q"""
import server


def test_list_tables():
    assert "Customer" in server.list_tables()
    assert len(server.list_tables()) == 11


def test_describe_table():
    texte = server.describe_table("Employee")
    assert "FirstName" in texte and "LastName" in texte


def test_describe_table_inconnue_aide_le_llm():
    texte = server.describe_table("Clients")
    assert texte.startswith("ERREUR")
    assert "Customer" in texte          # la liste des vraies tables est donnée


def test_select_simple():
    assert "(59,)" in server.run_select("SELECT COUNT(*) FROM Customer")


def test_select_minuscules_espaces_point_virgule():
    assert "(59,)" in server.run_select("   select count(*) from Customer;  ")


def test_resultat_coupe():
    texte = server.run_select("SELECT TrackId FROM Track")   # 3 503 lignes
    assert "coupé" in texte
    assert texte.count(",)") == server.MAX_LIGNES             # une ligne = un tuple (n,)


def test_erreur_sql_renvoyee_au_llm():
    assert server.run_select("SELECT * FROM Clients").startswith("ERREUR SQL")


def test_refuse_ecriture():
    assert server.run_select("DELETE FROM Customer").startswith("ERREUR")


def test_refuse_plusieurs_requetes():
    assert server.run_select("SELECT 1; DROP TABLE Customer").startswith("ERREUR")


def test_defense_en_profondeur():
    # Cette requête commence par WITH et ne contient pas de ";" : elle passe les
    # protections 1 et 2... mais la base est ouverte en lecture seule, donc SQLite refuse.
    texte = server.run_select("WITH x AS (SELECT 1) DELETE FROM Customer")
    assert "readonly" in texte
    assert "(59,)" in server.run_select("SELECT COUNT(*) FROM Customer")   # rien n'a été supprimé


def test_get_schema_donne_tables_et_liens():
    schema = server.get_schema()
    assert "Customer(" in schema and "SupportRepId" in schema
    assert "Customer.SupportRepId -> Employee.EmployeeId" in schema


def test_documents():
    assert "fidelite.md" in server.list_documents()
    assert "45 dollars" in server.read_document("fidelite.md")


def test_document_hors_dossier_refuse():
    assert server.read_document("../chinook.db").startswith("ERREUR")


def test_convertir_devise_meme_devise():
    # Pas d'appel réseau quand les deux devises sont identiques.
    assert server.convertir_devise(10, "eur", "EUR") == "10 EUR = 10 EUR"
