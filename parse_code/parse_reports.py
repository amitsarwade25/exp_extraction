from pathlib import Path
from llama_cloud import LlamaCloud
from dotenv import load_dotenv

load_dotenv()


# Initialize LlamaCloud client
client = LlamaCloud()

# File paths
pdf_path = Path("parsed_reports/IndusIND_AR_24.pdf")
output_path = Path("parsed_reports/IndusIND_AR_24.md")

# Check if PDF exists
if not pdf_path.exists():
    raise FileNotFoundError(f"PDF not found: {pdf_path}")


print("Uploading annual report...")

# Upload PDF
file = client.files.create(
    file=str(pdf_path),
    purpose="parse"
)

print("Upload successful!")
print("Starting parsing...")

# Parse document
result = client.parsing.parse(
    file_id=file.id,
    tier="agentic",
    version="latest",
    expand=["markdown"]
)

# Collect Markdown from all pages
pages = result.markdown.pages

markdown_content = ""

for page in pages:
    markdown_content += page.markdown + "\n\n"

# Save Markdown
output_path.write_text(
    markdown_content,
    encoding="utf-8"
)

print("Parsing completed!")
print(f"Total pages processed: {len(pages)}")
print(f"Output saved to: {output_path}")