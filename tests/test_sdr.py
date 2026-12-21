"""Stdlib unittest for sdr.py. No packages, no network: push's Instantly calls are monkeypatched.

    python3 -m unittest discover -s tests -v
"""
import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sdr


# A clean, grounded fit. Its hook, email and follow-up all pass check with no problems.
LEAD = {
    "id": "L1", "first_name": "Ada", "name": "Ada Obi", "email": "ada@acme.com",
    "email_status": "safe", "email_check": "",
    "title": "VP of Sales", "company": "Acme", "industry": "software",
    "employees": 120.0, "employee_range": "51-200", "company_growth_1y_pct": 40.0,
    "sales_team": 8.0, "months_in_role": 3.0, "new_in_role": True,
    "headline": "VP Sales at Acme scaling the revenue team",
    "summary": "Building outbound pipeline and hiring account executives for growth",
    "company_description": "Acme sells analytics software to mid market teams",
}
BODY = ("hi ada, saw you just stepped into the vp sales seat at acme and are scaling the revenue "
        "team. we help new sales leaders build outbound pipeline fast without adding headcount. worth "
        "a short chat on how teams like yours hit growth targets in the first quarter? open to it?")
FOLLOWUP = ("hi ada, one more thought: most leaders in their first ninety days win by fixing the top "
            "of funnel before anything else. happy to share what has worked for similar software teams.")
ENTRY = {"id": "L1", "score": 5, "reason": "new VP Sales, fast-growing software team",
         "hook": "scaling the revenue team at acme", "subject": "scaling your revenue team",
         "body": BODY, "followup": FOLLOWUP}


def run_check(leads, entries):
    """Write facts and sdr to temp files, run check, return (exit code, printed text)."""
    buf = io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        fp, sp = os.path.join(d, "facts.json"), os.path.join(d, "sdr.json")
        with open(fp, "w") as f:
            json.dump(leads, f)
        with open(sp, "w") as f:
            json.dump(entries, f)
        with contextlib.redirect_stdout(buf):
            code = sdr.check(fp, sp)
    return code, buf.getvalue()


def entry(**over):
    e = dict(ENTRY)
    e.update(over)
    return e


class HookGrounding(unittest.TestCase):
    def test_grounded_hook_passes(self):
        code, out = run_check([LEAD], [entry()])
        self.assertEqual(code, 0, out)
        self.assertIn("0 problems", out)

    def test_clean_fit_has_no_problems(self):
        # A second grounded wording, to show a normal fit sails through untouched.
        code, out = run_check([LEAD], [entry(hook="new sales leader scaling pipeline at acme")])
        self.assertEqual(code, 0, out)

    def test_invented_hook_fails(self):
        code, out = run_check([LEAD], [entry(hook="congrats on the recent series funding")])
        self.assertEqual(code, 1)
        self.assertIn("Ada Obi: hook doesn't come from the lead's facts", out)

    def test_number_not_in_facts_fails(self):
        code, out = run_check([LEAD], [entry(hook="scaling your 500 person sales floor at acme")])
        self.assertEqual(code, 1)
        self.assertIn("Ada Obi: hook says 500, which is not in the lead's facts", out)

    def test_growth_number_passes(self):
        # 40 comes straight from company_growth_1y_pct (40.0); the words are grounded too.
        code, out = run_check([LEAD], [entry(hook="scaling acme sales 40%")])
        self.assertEqual(code, 0, out)

    def test_new_in_role_restatement_passes(self):
        code, out = run_check([LEAD], [entry(hook="just started your new position")])
        self.assertEqual(code, 0, out)

    def test_grounded_prose_hook_passes(self):
        # A grounded hook written as prose: real facts (acme, sales, growth, software) wrapped in
        # filler, with a fact word ending the sentence. A strict ratio and a trailing "." used to
        # flag it; the fix must keep passing it while still catching the invented hooks above.
        hook = "acme sales posted strong headcount growth over the year in software."
        self.assertEqual(sdr.hook_problem(hook, LEAD), "", "grounded prose hook should pass")

    def test_capitalized_and_punctuated_hook_passes(self):
        # normal() must fold case and drop a trailing comma before words are compared, so a hook
        # that writes the company capitalized and a fact word with a comma stays grounded.
        lead = dict(LEAD, company_description="Acme builds developer tools for data teams")
        self.assertEqual(sdr.hook_problem("Acme, and your developer tools,", lead), "")

    def test_thousands_separator_number_passes(self):
        # "1,200" must read as 1200, not as 1 and 200, so it matches the exact employee count.
        lead = dict(LEAD, employees=1200.0, summary="leading a team of 1,200 employees across regions")
        self.assertEqual(sdr.hook_problem("1,200 employees on the team", lead), "")

    def test_number_hidden_in_a_bigger_fact_number_fails(self):
        # the invented 5 (from "$5M") must not pass just because "5" is a substring of 50 or 2015.
        lead = dict(LEAD, employees=50.0, company_growth_1y_pct=None, sales_team=None,
                    months_in_role=None, new_in_role=False,
                    headline="founded in 2015", summary="team of 50", company_description="")
        self.assertEqual(sdr.hook_problem("congrats on the $5M round", lead),
                         "hook says 5, which is not in the lead's facts")


class PushRecheck(unittest.TestCase):
    COLUMNS = ["Name", "Title", "Company", "Fit (1-5)", "Why", "Email", "Email status",
               "Email check", "Hook", "Subject", "Email 1", "Follow-up", "Send (yes/no)"]

    def row(self, **over):
        r = {c: "" for c in self.COLUMNS}
        r.update({"Name": "Ada Obi", "Company": "Acme", "Email": "ada@acme.com",
                  "Email status": "safe", "Subject": "scaling your revenue team",
                  "Email 1": BODY, "Follow-up": FOLLOWUP, "Send (yes/no)": "yes"})
        r.update(over)
        return r

    def test_only_clean_row_is_pushed(self):
        # the edited row broke Email 1 in the sheet after approval: a link was pasted in
        edited = self.row(Name="Ben Ola", Email="ben@acme.com",
                          **{"Email 1": "hi ben, take a look at beta.io for the details and let me know."})
        posted = []

        def fake_instantly(method, path, body=None):
            if path == "/leads/list":
                return {"items": []}
            if path == "/leads":
                posted.append(body["email"])
                return {}
            return {}

        with tempfile.TemporaryDirectory() as d:
            qp = os.path.join(d, "queue.csv")
            with open(qp, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=self.COLUMNS)
                w.writeheader()
                w.writerow(self.row())
                w.writerow(edited)
            orig_inst, orig_ok = sdr.instantly, sdr.campaign_ok
            sdr.instantly, sdr.campaign_ok = fake_instantly, lambda c: True
            try:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    sdr.push(qp, "camp1", True)
            finally:
                sdr.instantly, sdr.campaign_ok = orig_inst, orig_ok

        self.assertEqual(posted, ["ada@acme.com"])
        self.assertIn("skip Ben Ola", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
