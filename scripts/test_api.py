
import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai

# Locate the project's .env file
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# Read API key
api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    raise ValueError("GEMINI_API_KEY not found. Check your .env file.")

# Initialize Gemini client
client = genai.Client(api_key=api_key)

# Send a simple test prompt

response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents="Explain what qualitative data extraction means in one sentence."
)

print("Gemini API connection successful!")
print(response.text)

