import os
from dotenv import load_dotenv

load_dotenv()

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
DATABASE_URL = os.getenv("DATABASE_URL")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")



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