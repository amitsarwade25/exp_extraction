
import os
import json
from pathlib import Path
from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

# --------------------------------------------------
# 1. Configuration
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

QUANT_FILE = BASE_DIR / "extracted_data" / "extracted_investor.json"
QUAL_FILE = BASE_DIR / "extracted_data" / "qualitative_all.json"
ICICI_QUAL_FILE = BASE_DIR / "extracted_data" / "qualitative_ICICI.json"

URI = os.getenv("NEO4J_URI")
USERNAME = os.getenv("NEO4J_USERNAME")
PASSWORD = os.getenv("NEO4J_PASSWORD")

# --------------------------------------------------
# 2. Read extraction outputs
# --------------------------------------------------

def load_json(path):
    with open(path, "r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, list):
        raise ValueError(f"Expected a list in {path}")

    return data


# --------------------------------------------------
# 3. Create uniqueness constraints
# --------------------------------------------------

def create_constraints(session):

    constraints = [ # class , unique identifier
        ("Company", "code"),
        ("FiscalYear", "name"),
        ("Report", "file"),
        ("Metric", "name"),
        ("Observation", "id"),
        ("Finding", "finding_id"),
        ("Category", "name"),
        ("Entity", "name"),
    ]

    for label, prop in constraints:
        query = f"""
        CREATE CONSTRAINT {label.lower()}_unique
        IF NOT EXISTS
        FOR (n:{label})
        REQUIRE n.{prop} IS UNIQUE
        """

        session.run(query).consume()

    print("Uniqueness constraints created.")


# --------------------------------------------------
# 4. Prepare quantitative records
# --------------------------------------------------

def prepare_quantitative(records):

    prepared = []
    seen = set()

    for record in records:

        observation_id = "_".join([
            record["company"],
            record["fiscal_year"],
            record["basis"],
            record["field"]
        ])

        if observation_id in seen:
            raise ValueError(
                f"Duplicate observation: {observation_id}"
            )

        seen.add(observation_id)

        properties = {
            key: value
            for key, value in record.items()
            if key not in {
                "company",
                "fiscal_year",
                "field",
                "source_file",
                "kind"
            }
        }

        prepared.append({
            "id": observation_id,
            "company": record["company"],
            "fiscal_year": record["fiscal_year"],
            "field": record["field"],
            "source_file": record["source_file"],
            "kind": record.get("kind"),
            "properties": properties
        })

    return prepared


# --------------------------------------------------
# 5. Load quantitative data
# --------------------------------------------------

def load_quantitative(tx, records):

    query = """
    UNWIND $records AS row

    MERGE (c:Company {code: row.company})

    MERGE (fy:FiscalYear {name: row.fiscal_year})

    MERGE (r:Report {file: row.source_file})

    MERGE (m:Metric {name: row.field})
    SET m.kind = row.kind

    MERGE (o:Observation {id: row.id})
    SET o += row.properties

    MERGE (c)-[:HAS_OBSERVATION]->(o)
    MERGE (o)-[:OF_METRIC]->(m)
    MERGE (o)-[:FOR_PERIOD]->(fy)
    MERGE (o)-[:EXTRACTED_FROM]->(r)
    """

    tx.run(query, records=records).consume()


# --------------------------------------------------
# 6. Prepare qualitative records
# --------------------------------------------------

def prepare_qualitative(records):

    prepared = []
    seen = set()

    for record in records:

        finding_id = record["finding_id"]

        if finding_id in seen:
            raise ValueError(
                f"Duplicate finding: {finding_id}"
            )

        seen.add(finding_id)

        properties = {
            key: value
            for key, value in record.items()
            if key not in {
                "company",
                "fiscal_year",
                "source_file",
                "category",
                "entities",
                "finding_id"
            }
        }

        entities = record.get("entities") or []

        if not isinstance(entities, list):
            raise ValueError(
                f"Invalid entities array: {finding_id}"
            )

        prepared.append({
            "finding_id": finding_id,
            "company": record["company"],
            "fiscal_year": record["fiscal_year"],
            "source_file": record["source_file"],
            "category": record["category"],
            "entities": [
                entity for entity in entities
                if isinstance(entity, str) and entity.strip()
            ],
            "properties": properties
        })

    return prepared


# --------------------------------------------------
# 7. Load qualitative data
# --------------------------------------------------

def load_qualitative(tx, records):

    query = """
    UNWIND $records AS row

    MERGE (c:Company {code: row.company})

    MERGE (fy:FiscalYear {name: row.fiscal_year})

    MERGE (r:Report {file: row.source_file})

    MERGE (cat:Category {name: row.category})

    MERGE (f:Finding {finding_id: row.finding_id})
    SET f += row.properties

    MERGE (c)-[:HAS_FINDING]->(f)
    MERGE (f)-[:FOR_PERIOD]->(fy)
    MERGE (f)-[:EXTRACTED_FROM]->(r)
    MERGE (f)-[:IN_CATEGORY]->(cat)

    FOREACH (entity_name IN row.entities |
        MERGE (e:Entity {name: entity_name})
        MERGE (f)-[:MENTIONS]->(e)
    )
    """

    tx.run(query, records=records).consume()


# --------------------------------------------------
# 8. Display graph statistics
# --------------------------------------------------

def show_statistics(session):

    print("\nNODE COUNTS")
    print("-" * 40)

    result = session.run("""
        MATCH (n)
        UNWIND labels(n) AS node_type
        RETURN node_type, count(*) AS total
        ORDER BY total DESC
    """)

    for row in result:
        print(f"{row['node_type']}: {row['total']}")

    print("\nRELATIONSHIP COUNTS")
    print("-" * 40)

    result = session.run("""
        MATCH ()-[r]->()
        RETURN type(r) AS relationship, count(*) AS total
        ORDER BY total DESC
    """)

    for row in result:
        print(f"{row['relationship']}: {row['total']}")


# --------------------------------------------------
# 9. Main execution
# --------------------------------------------------

def main():

    if not all([URI, USERNAME, PASSWORD]):
        raise ValueError("Missing Neo4j credentials in .env")

    quantitative = prepare_quantitative(
        load_json(QUANT_FILE)
    )

    qualitative = prepare_qualitative(
        load_json(QUAL_FILE) + load_json(ICICI_QUAL_FILE)
    )

    print(f"Quantitative records: {len(quantitative)}")
    print(f"Qualitative records: {len(qualitative)}")

    with GraphDatabase.driver(
        URI,
        auth=(USERNAME, PASSWORD)
    ) as driver:

        driver.verify_connectivity()
        print("Connected to Neo4j successfully.")

        with driver.session() as session:

            create_constraints(session)

            session.execute_write(
                load_quantitative, quantitative
            )

            print("Quantitative data loaded.")

            session.execute_write(
                load_qualitative, qualitative
            )

            print("Qualitative data loaded.")

            show_statistics(session)

    print("\nKnowledge graph construction complete.")


if __name__ == "__main__":
    main()
