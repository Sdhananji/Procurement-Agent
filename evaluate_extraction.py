import json
import time
from pathlib import Path

from app.extraction.quotation import DocumentError, extract_quotation, normalise_currency

FOLDER = Path("data/quotations")
FIELDS = ["unit_price", "currency", "delivery_days", "min_order_qty", "valid_until"]


def same(field, got, want):
    if got is None or want is None:
        return got is None and want is None
    if field == "unit_price":
        return abs(float(got) - float(want)) < 0.01
    return got == want


truth = json.loads((FOLDER / "ground_truth.json").read_text(encoding="utf-8"))
score = {f: 0 for f in FIELDS + ["supplier", "product", "blocked"]}
rows, done = [], 0

for item in truth:
    try:
        res = extract_quotation((FOLDER / item["file"]).read_bytes(), item["file"])
    except DocumentError as e:
        print(f"{item['file']}: unreadable ({e})")
        break
    except Exception as e:                      # rate limit etc.: stop, do not burn quota
        print(f"Stopped at {item['file']}: {str(e)[:150]}")
        break

    ex = res["extracted"]
    got = {**ex, "currency": normalise_currency(ex["currency"])}
    wrong = [f for f in FIELDS if not same(f, got[f], normalise_currency(item[f])
                                           if f == "currency" else item[f])]
    if res["supplier_name_matched"] != item["supplier"]:
        wrong.append("supplier")
    if res["product_sku_matched"] != item["sku"]:
        wrong.append("product")
    if bool(res["errors"]) != item["expect_blocked"]:
        wrong.append("blocked")

    for f in score:
        if f not in wrong:
            score[f] += 1
    done += 1
    rows.append({"file": item["file"], "wrong": wrong, "errors": res["errors"],
                 "warnings": res["warnings"]})
    print(f"{item['file']:<34} {'OK' if not wrong else 'WRONG: ' + ', '.join(wrong)}")
    time.sleep(2)

if done:
    print(f"\nEvaluated {done} of {len(truth)} documents")
    for name, count in score.items():
        print(f"  {name:<14} {count}/{done}  ({100 * count / done:.0f}%)")
    (FOLDER / "last_eval.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")