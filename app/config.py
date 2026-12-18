import os
from dotenv import load_dotenv

load_dotenv()

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini")
HF_TOKEN = os.getenv("HF_TOKEN")
HF_MODEL = os.getenv("HF_MODEL", "meta-llama/Llama-3.3-70B-Instruct")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
DATABASE_URL = os.getenv("DATABASE_URL")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/po-approved")
N8N_WEBHOOK_SECRET = os.getenv("N8N_WEBHOOK_SECRET")
EXECUTION_TIMEOUT = 30   # seconds



# How much each factor matters when ranking suppliers. Must add up to 1.0.
SCORING_WEIGHTS = {
    "price": 0.5,
    "delivery": 0.3,
    "reliability": 0.2,
}

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
CHROMA_PATH = "chroma_db"
POLICY_PATH = "data/policy/procurement_policy.md"

# Approval rules (must match clause P1/P2 of the policy document)
APPROVAL_LIMITS = {"manager": 250_000, "finance_manager": 1_000_000}  # Rs, inclusive
MIN_RELIABILITY = 0.80