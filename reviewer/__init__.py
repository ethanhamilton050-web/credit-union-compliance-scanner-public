"""
CU Compliance Scan — offline NCUA / BSA credit-union policy reviewer.

Reads credit-union compliance documents (BSA, OFAC, AML/CDD, CIP, Identity-Theft
Red Flags, Lending, Funds & Payments, Information Security, Privacy, Truth in
Savings, Member Business Lending, and document governance), checks each against a
deterministic, expert-authored rule checklist, and produces:

  * an annotated COPY of every document with a red review block + scores at the top
  * a per-document score out of 5, overall and per compliance category
  * a roll-up summary workbook for the audit file

DESIGN CONSTRAINT — this package is 100% OFFLINE. It performs NO network calls and
uses NO LLM at runtime. All "intelligence" lives in the JSON rulesets under
``reviewer/rulesets/`` and is applied with plain keyword / regex matching. This is
intentional: the documents contain member PII and the tool is meant to run inside a
financial institution with no data leaving the machine.

NOT LEGAL ADVICE. This is a heuristic completeness aid for a qualified compliance
officer; it does not certify regulatory compliance.
"""

__version__ = "1.0.0"
