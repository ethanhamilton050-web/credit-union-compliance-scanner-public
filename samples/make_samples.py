#!/usr/bin/env python3
"""
Generate synthetic, PII-FREE sample policy documents to demonstrate CU Compliance
Scan. NO real member data — these are fictional policies for a made-up
"Evergreen Community Credit Union". Run:

    python samples/make_samples.py

The files are written straight into the tool's input folder (config.DEFAULT_INPUT_DIR,
i.e. ./input by default, or $CUCS_INPUT_DIR) so that a plain `python main.py` reviews
them immediately. Creates:
  * BSA_Policy_DRAFT.docx          — deliberately INCOMPLETE (and one wrong threshold)
  * OFAC_Sanctions_Policy.docx     — reasonably COMPLETE
  * Information_Security_Policy.pdf — MID-GRADE digital PDF (some gaps)
  * Compliance_Manual.docx         — a small CU's COMBINED policy: one document that
                                     folds BSA, AML/CDD, OFAC and CIP together. Scanning
                                     the whole set, AML/CDD and CIP show as "combined / no
                                     standalone policy"; BSA and OFAC show as "on file"
                                     because standalone BSA/OFAC policies exist above too.
                                     (Scanned on its own, all four are "combined".)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reviewer import config  # noqa: E402

# Write samples where main.py looks for documents, so the README's two-step quick start
# (make_samples.py, then main.py) actually reviews them on a fresh machine.
OUT = config.DEFAULT_INPUT_DIR
CU = "Evergreen Community Credit Union"


def _docx(path: Path, title: str, paragraphs: list[tuple[str, str]]) -> None:
    import docx

    d = docx.Document()
    d.add_heading(title, level=0)
    for kind, text in paragraphs:
        if kind == "h":
            d.add_heading(text, level=1)
        else:
            d.add_paragraph(text)
    d.save(path)
    print("wrote", path.name)


def make_bsa() -> None:
    # Weak on purpose: NO independent testing, NO training, NO risk assessment,
    # NO 314(a), NO recordkeeping retention, and a WRONG CTR threshold ($5,000).
    paras = [
        ("h", "1. Purpose"),
        ("p", f"This Bank Secrecy Act policy establishes {CU}'s commitment to "
              "complying with the BSA and related anti-money laundering laws."),
        ("h", "2. BSA Compliance Officer"),
        ("p", "The Board of Directors designates a BSA Compliance Officer who is "
              "responsible for administering the BSA program and reporting to the Board."),
        ("h", "3. Suspicious Activity Reporting"),
        ("p", "Employees must report suspicious activity. The BSA Compliance Officer "
              "will file a Suspicious Activity Report (SAR) with FinCEN when warranted. "
              "SAR filings are confidential and must not be disclosed to the subject."),
        ("h", "4. Currency Transaction Reporting"),
        ("p", "A Currency Transaction Report (CTR) is filed for cash transactions that "
              "exceed $5,000 in a single business day."),
    ]
    _docx(OUT / "BSA_Policy_DRAFT.docx", f"{CU} — Bank Secrecy Act Policy (DRAFT)", paras)


def make_ofac() -> None:
    paras = [
        ("h", "1. Policy Statement and Management Commitment"),
        ("p", f"Senior management of {CU} is committed to full compliance with the "
              "sanctions programs administered by the Office of Foreign Assets Control "
              "(OFAC). A designated OFAC Compliance Officer oversees this program."),
        ("h", "2. OFAC Risk Assessment"),
        ("p", "The credit union conducts a periodic OFAC risk assessment covering its "
              "members, products, services, and geographies."),
        ("h", "3. Screening and Interdiction"),
        ("p", "All new members are screened against the OFAC Specially Designated "
              "Nationals (SDN) list and the Consolidated Sanctions List at account "
              "opening. The member base is re-screened whenever OFAC updates its lists. "
              "Wire transfers and ACH transactions are screened through interdiction "
              "software before processing."),
        ("h", "4. Blocking and Rejecting"),
        ("p", "Property in which a blocked person has an interest is blocked and placed "
              "in a separate blocked account. Prohibited transactions that are not "
              "required to be blocked are rejected."),
        ("h", "5. Reporting to OFAC"),
        ("p", "Blocked and rejected transactions are reported to OFAC within 10 business "
              "days. A comprehensive annual report of blocked property is filed by "
              "September 30 each year."),
        ("h", "6. Recordkeeping"),
        ("p", "Records of blocked and rejected transactions are retained for at least 5 years."),
        ("h", "7. Independent Testing and Training"),
        ("p", "The OFAC program is subject to independent testing. All applicable staff "
              "receive OFAC training upon hire and annually thereafter."),
    ]
    _docx(OUT / "OFAC_Sanctions_Policy.docx", f"{CU} — OFAC Sanctions Compliance Policy", paras)


def make_infosec_pdf() -> None:
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from reportlab.lib.units import inch

    styles = getSampleStyleSheet()
    flow = [Paragraph(f"{CU} — Information Security Program", styles["Title"]), Spacer(1, 12)]
    sections = [
        ("Board Oversight and Written Program",
         "The Board of Directors approves and oversees a written information security "
         "program designed to comply with the GLBA Safeguards requirements and NCUA Part "
         "748 Appendix A."),
        ("Risk Assessment",
         "Management performs an annual information security risk assessment identifying "
         "reasonably foreseeable internal and external threats to member information."),
        ("Access Controls",
         "Access to member information is granted on a least-privilege basis and reviewed "
         "periodically. Sensitive data is encrypted in transit and at rest."),
        ("Vendor Management",
         "The credit union performs due diligence on third-party service providers and "
         "requires them by contract to protect member information."),
        ("Incident Response and Member Notification",
         "An incident response plan governs the response to unauthorized access to "
         "sensitive member information, including notification of affected members as "
         "required by NCUA Part 748 Appendix B."),
        ("Business Continuity",
         "A business continuity and disaster recovery plan is maintained and tested."),
        ("Training",
         "Employees receive information security awareness training at least annually."),
        # Deliberately omitted: multi-factor authentication, patch/vulnerability
        # management, data disposal — so the tool surfaces them as gaps.
    ]
    for head, body in sections:
        flow.append(Paragraph(head, styles["Heading2"]))
        flow.append(Paragraph(body, styles["BodyText"]))
        flow.append(Spacer(1, 6))
    SimpleDocTemplate(str(OUT / "Information_Security_Policy.pdf"), pagesize=LETTER,
                      topMargin=0.8 * inch, bottomMargin=0.8 * inch).build(flow)
    print("wrote", "Information_Security_Policy.pdf")


def make_combined() -> None:
    # A small credit union's ONE combined manual covering several BSA-family areas at
    # moderate depth. The tool grades it on BSA, AML/CDD, OFAC and CIP. In the coverage
    # report, AML/CDD and CIP land in "combined / no standalone policy"; BSA and OFAC show
    # as "on file" when the standalone BSA/OFAC samples are scanned alongside this manual.
    paras = [
        ("h", "1. BSA / AML Program"),
        ("p", "This combined compliance manual is approved by the Board of Directors and "
              "reviewed at least annually. The Board designates a qualified BSA Compliance "
              "Officer to administer the Bank Secrecy Act and anti-money laundering program. "
              "A system of internal controls assures ongoing BSA compliance, supported by a "
              "BSA/AML risk assessment of money laundering and terrorist financing risk. "
              "Independent testing of the BSA program is performed by the supervisory "
              "committee or a qualified independent party, and ongoing BSA/AML training is "
              "provided to appropriate staff and the Board with training records retained."),
        ("p", "Employees report suspicious activity and the BSA Officer files a Suspicious "
              "Activity Report (SAR) with FinCEN; SAR information is confidential and tipping "
              "off the subject is prohibited. A Currency Transaction Report (CTR) is filed for "
              "cash transactions exceeding $10,000 in one business day, and structuring to "
              "evade reporting is prohibited. The credit union responds to FinCEN 314(a) "
              "requests, may share information under 314(b), and retains BSA records for at "
              "least five years."),
        ("h", "2. Member Due Diligence (CDD) and Beneficial Ownership"),
        ("p", "The credit union maintains a written member due diligence (CDD) program. Each "
              "member is assigned a member risk rating using products, services, geographies "
              "and expected activity, and enhanced due diligence (EDD) is applied to high-risk "
              "members. Ongoing monitoring identifies and reports suspicious activity and keeps "
              "member information current. For legal entity members the credit union identifies "
              "and verifies the beneficial owners, including each individual owning 25 percent "
              "or more (ownership prong) and one individual with significant responsibility to "
              "control or manage the entity (control prong), obtaining the FinCEN beneficial "
              "ownership certification at account opening."),
        ("h", "3. OFAC Sanctions"),
        ("p", "All members are screened against the OFAC Specially Designated Nationals (SDN) "
              "list and the consolidated sanctions list at account opening, and the member base "
              "is re-screened when OFAC updates its lists. Wire and ACH transactions are "
              "screened through interdiction software. Potential matches are investigated; "
              "confirmed matches are blocked or rejected, placed in a blocked account and "
              "reported to OFAC. A periodic OFAC risk assessment is performed and OFAC records "
              "are retained."),
        ("h", "4. Member Identification Program (CIP)"),
        ("p", "Under its Member Identification Program (CIP), the credit union collects each "
              "member's name, date of birth, residential address and identification number "
              "before opening an account. Identity is verified using documentary methods such "
              "as a driver's license and non-documentary methods. The credit union provides CIP "
              "notice to members, checks members against applicable government lists, and "
              "retains identification records for five years after the account is closed."),
    ]
    _docx(OUT / "Compliance_Manual.docx", f"{CU} — Compliance Manual (Combined Policy)", paras)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    make_bsa()
    make_ofac()
    make_infosec_pdf()
    make_combined()
    print("Sample documents written to", OUT)
    print("Now run:  python main.py")
