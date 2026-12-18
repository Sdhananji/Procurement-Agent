import json
import sys

from app.extraction.quotation import extract_quotation

path = sys.argv[1]
with open(path, "rb") as f:
    result = extract_quotation(f.read(), path)
print(json.dumps(result, indent=2, default=str))