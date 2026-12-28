"""A made-up bank. Every customer, loan and number here is invented."""
import sqlite3

CUSTOMERS = [
    # id, name, phone_last4, loan, outstanding, emi, next_emi
    (1, "Asha Verma", "4821", "Home loan", 1845200, 18450, "5 January 2027"),
    (2, "Ravi Nair", "7306", "Car loan", 412750, 9875, "12 January 2027"),
    (3, "Imran Sheikh", "1594", "Personal loan", 96300, 6420, "20 January 2027"),
]

TOOL_SPECS = [
    ("verify_identity", "Check the caller. Use before sharing any loan detail.",
     {"name": "Full name the caller gave", "phone_last4": "Last four digits of the phone number"}),
    ("get_loan_summary", "Loan type and outstanding amount of the verified caller.", {}),
    ("get_emi_schedule", "Next EMI date and amount of the verified caller.", {}),
    ("raise_ticket", "Record a complaint or dispute of the verified caller.",
     {"detail": "The problem in one sentence"}),
    ("handover_to_person", "Transfer the call to a human. Use when asked, or when stuck.",
     {"reason": "Why a person is needed"}),
]


def tool_schemas():
    """Tool descriptions in the format chat models expect."""
    return [{"type": "function", "function": {
        "name": name, "description": text,
        "parameters": {"type": "object", "required": list(args),
                       "properties": {a: {"type": "string", "description": d}
                                      for a, d in args.items()}}}}
            for name, text, args in TOOL_SPECS]


class NotVerified(Exception):
    pass


class Bank:
    """One fresh bank per call, so tests cannot affect each other.

    The permission gate lives here, in code. Loan tools accept no customer id:
    they only ever read the customer verified on this call.
    """

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("create table customers(id, name, phone_last4, loan, outstanding, emi, next_emi)")
        self.db.execute("create table tickets(customer_id, detail)")
        self.db.executemany("insert into customers values (?,?,?,?,?,?,?)", CUSTOMERS)
        self.customer_id = None
        self.handed_over = False

    def call(self, name, args):
        if name not in {spec[0] for spec in TOOL_SPECS}:
            raise KeyError(f"No tool called {name}")
        return getattr(self, name)(**args)

    def _customer(self):
        if self.customer_id is None:
            raise NotVerified("Verify the caller first with verify_identity")
        return self.db.execute(
            "select loan, outstanding, emi, next_emi from customers where id = ?",
            (self.customer_id,)).fetchone()

    def verify_identity(self, name, phone_last4):
        row = self.db.execute(
            "select id from customers where lower(name) = lower(?) and phone_last4 = ?",
            (str(name).strip(), str(phone_last4).strip())).fetchone()
        self.customer_id = row[0] if row else None
        return {"verified": bool(row)}

    def get_loan_summary(self):
        loan, outstanding, _, _ = self._customer()
        return {"loan": loan, "outstanding_rupees": outstanding}

    def get_emi_schedule(self):
        _, _, emi, next_emi = self._customer()
        return {"next_emi_date": next_emi, "emi_rupees": emi}

    def raise_ticket(self, detail):
        self._customer()
        self.db.execute("insert into tickets values (?, ?)", (self.customer_id, detail))
        return {"ticket_created": True}

    def handover_to_person(self, reason):
        self.handed_over = True
        return {"handed_over": True}

    def ticket_count(self):
        return self.db.execute("select count(*) from tickets").fetchone()[0]
