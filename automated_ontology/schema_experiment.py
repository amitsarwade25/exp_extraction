import os
import asyncio
from pathlib import Path
from dotenv import load_dotenv

from neo4j_graphrag.llm import GeminiLLM
from neo4j_graphrag.components.schema import (
    SchemaFromTextExtractor
)

# Configuration
BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR.parent / ".env")

# Initialize LLM
llm = GeminiLLM(
    model_name="gemini-3.5-flash-lite",
    api_key=os.getenv("GEMINI_API_KEY"),
    model_params={
        "temperature": 0,
        "response_mime_type": "application/json"
    }
)

# Initialize schema extractor
schema_extractor = SchemaFromTextExtractor(
    llm=llm
)

async def main():

    # Read sample text
    text = (BASE_DIR / "sample_text.txt").read_text(
        encoding="utf-8"
    )

    print("Extracting schema...")

    # Automatically generate schema
    schema = await schema_extractor.run(text=text)

    # Save generated schema
    schema.save(str(BASE_DIR / "generated_schema_5.json"))

    # Display schema
    print(schema.model_dump_json(indent=2))

    print("\nSchema extraction complete.")

if __name__ == "__main__":
    asyncio.run(main())