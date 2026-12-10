"""Keep an earlier reading of a page that now refuses us.

Some universities start refusing an automated reader after it has visited a
few times: on 9 December 2026, 62 faculty pages that had loaded the day
before answered 403 (Eastern Michigan, American, Penn State, CUNY...). The
lesson is to run the whole field once, not four times in two days. But the
reading from the day before is still the best evidence there is, so it is
kept -- marked with the date it was read -- instead of the person dropping
to "blocked".

Only a page that was actually read before is carried: status "ok" and a
verdict that is not "unreadable" (an empty bot-check page also says "ok").

    python scripts/carry_forward.py OLD.json NEW.json   # writes into NEW.json
"""
import collections
import io
import json
import os
import sys


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    old_path, new_path = sys.argv[1], sys.argv[2]
    old = json.load(io.open(old_path, encoding="utf-8"))
    new = json.load(io.open(new_path, encoding="utf-8"))
    before = {(prog["id"], p["name"]): p for prog in old["programs"] for p in prog["people"]}
    carried = collections.Counter()
    for prog in new["programs"]:
        for i, p in enumerate(prog["people"]):
            if p["verdict"] not in ("blocked", "unreadable", "robots-disallowed"):
                continue
            o = before.get((prog["id"], p["name"]))
            if not (o and o["pages"] and o["pages"][0]["status"] == "ok"
                    and o["verdict"] not in ("unreadable", "blocked")):
                continue
            prog["people"][i] = {**o, "carried_from": old["ran"],
                                 "refused_on": new["ran"],
                                 "refused_status": p["pages"][0]["status"] if p["pages"] else ""}
            carried[o["verdict"]] += 1
        prog["verdicts"] = dict(collections.Counter(x["verdict"] for x in prog["people"]))
    new["carried_forward"] = {"from": os.path.basename(old_path), "people": sum(carried.values()),
                              "by_verdict": dict(carried)}
    with io.open(new_path, "w", encoding="utf-8") as f:
        json.dump(new, f, indent=1, ensure_ascii=False)
    print(f"carried {sum(carried.values())} readings from {old['ran']}: {dict(carried)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
