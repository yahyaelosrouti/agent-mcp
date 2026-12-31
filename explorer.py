"""Étape 1 : explorer la base Chinook à la main, avant de la confier à un agent.

Lancer depuis le dossier agent-mcp :
    .venv\\Scripts\\python explorer.py
"""
import sqlite3

con = sqlite3.connect("data/chinook.db")


def requete(sql):
    """Exécute une requête SELECT et affiche les colonnes puis les lignes."""
    cur = con.execute(sql)
    print([d[0] for d in cur.description])
    for ligne in cur.fetchall():
        print(ligne)
    print()


# ---------- 1. Le schéma : quelles tables, quelles colonnes ? ----------
tables = [t for (t,) in con.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
for t in tables:
    colonnes = [c[1] for c in con.execute(f"PRAGMA table_info({t})")]
    print(f"{t} : {colonnes}")
print()

# ---------- 2. À TOI : réponds à chaque question avec UNE requête SQL ----------
# Remplace le "..." par ta requête, puis lance le script.
# Les réponses que tu trouves serviront de CORRIGÉ pour évaluer l'agent plus tard.

# Q1. Combien y a-t-il de clients ?
requete("SELECT COUNT(*) from Customer")

# Q2. Combien de clients habitent en France ?
requete("SELECT COUNT(*) from Customer WHERE Country = 'France'")

# Q3. Quels sont les 5 pays qui ont rapporté le plus d'argent (somme des factures) ?
requete("SELECT BillingCountry, sum(Total) FROM Invoice GROUP BY BillingCountry ORDER BY sum(Total) DESC LIMIT 5")

# Q4. Quel artiste a le plus d'albums ?
requete("SELECT Artist.Name,COUNT(*) FROM Artist JOIN Album ON Artist.ArtistId = Album.ArtistId GROUP BY Artist.ArtistId ORDER BY COUNT(*) DESC LIMIT 1")

# Q5. Quel genre musical a rapporté le plus d'argent ?
#     (une ligne de facture = un morceau acheté : prix unitaire × quantité)
requete("SELECT Genre.Name,SUM(InvoiceLine.UnitPrice * InvoiceLine.Quantity) FROM InvoiceLine JOIN Track On InvoiceLine.TrackId=Track.TrackId JOIN Genre ON Genre.GenreId=Track.GenreId GROUP BY Genre.GenreId ORDER BY SUM(InvoiceLine.UnitPrice * InvoiceLine.Quantity)DESC LIMIT 1")

# Q6. Quel employé a généré le plus de chiffre d'affaires ?
#     (chaque client a un employé référent : la colonne SupportRepId)
requete("SELECT Employee.FirstName,sum(Invoice.Total) FROM Employee JOIN Customer ON Employee.EmployeeId=Customer.SupportRepId JOIN Invoice ON Invoice.CustomerId=Customer.CustomerId GROUP BY Employee.EmployeeId ORDER BY sum(Invoice.Total) DESC LIMIT 1")
