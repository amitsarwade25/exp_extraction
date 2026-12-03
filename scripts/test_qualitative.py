
import os
import json
from pathlib import Path
from turtle import pd
from typing import Literal
import pandas as pd

from dotenv import load_dotenv
from google import genai
from pydantic import BaseModel, Field

# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# Gemini setup
api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise ValueError("GEMINI_API_KEY not found in .env")

client = genai.Client(api_key=api_key)

MODEL = "gemini-3.5-flash-lite"


# 1. Define the structure Gemini must return
class Finding(BaseModel):
    category: Literal[
        "business_strategy",
        "risk_management",
        "asset_quality",
        "digital_banking",
        "governance",
        "future_outlook",
        "other"
    ]

    topic: str = Field(description="Specific subject of the finding")
    statement: str = Field(description="Concise factual statement")
    status: str = Field(
        description="Planned, ongoing, completed, risk, opportunity, or not stated"
    )
    source_text: str = Field(
        description="Exact supporting text copied from the input"
    )
    section: str = Field(
        description="Report section or heading, if identifiable"
    )


class ExtractionResult(BaseModel):
    findings: list[Finding]


# 2. Load one actual report
report_path = PROJECT_ROOT / "parsed_reports" / "HDFC_AR_25.md"

if not report_path.exists():
    raise FileNotFoundError(f"Report not found: {report_path}")

report_text = report_path.read_text(encoding="utf-8")

# Small initial test input
sample_text = report_text[:10000]

if not sample_text.strip():
    raise ValueError("The report contains no readable text.")


# 3. Ask Gemini to extract investor-relevant information
prompt = f"""
You are extracting qualitative information from a bank's annual report
for an investor-focused GraphRAG system.

Analyze the supplied report text and identify meaningful information
about:

- Business strategy and growth plans
- Risk management
- Asset quality
- Digital banking and technology
- Corporate governance
- Future outlook and challenges

Rules:
1. Extract only information explicitly supported by the text.
2. Do not invent facts, figures, dates, or interpretations.
3. Do not treat generic statements as meaningful findings.
4. Keep each finding focused on one topic.
5. Copy the exact supporting passage into source_text.
6. If no relevant information exists, return an empty findings list.
7. Use category "other" only for relevant investor information
   that does not fit the other categories.

Company: HDFC Bank
Financial year: FY2025
Source file: HDFC_AR_25.pdf

REPORT TEXT:
{sample_text}
"""

# 4. Call Gemini with structured JSON output
response = client.interactions.create(
    model=MODEL,
    input=prompt,
    response_format={
        "type": "text",
        "mime_type": "application/json",
        "schema": ExtractionResult.model_json_schema()
    }
)

# 5. Validate and display the response
result = ExtractionResult.model_validate_json(response.output_text)

print(f"\nFindings extracted: {len(result.findings)}")

for index, finding in enumerate(result.findings, start=1):
    print(f"\nFinding {index}")
    print(f"Category: {finding.category}")
    print(f"Topic: {finding.topic}")
    print(f"Statement: {finding.statement}")
    print(f"Source: {finding.source_text[:300]}")

# Save test result
output_dir = PROJECT_ROOT / "extracted_data"
output_dir.mkdir(exist_ok=True)

# 1. Save JSON
output_path = output_dir / "qualitative_test.json"

output_path.write_text(
    json.dumps(result.model_dump(), indent=4, ensure_ascii=False),
    encoding="utf-8"
)

# 2. Save CSV
csv_path = output_dir / "qualitative_test.csv"

records = [
    finding.model_dump()
    for finding in result.findings
]

df = pd.DataFrame(records)
df.to_csv(csv_path, index=False, encoding="utf-8-sig")

print(f"\nJSON saved: {output_path}")
print(f"CSV saved: {csv_path}")
