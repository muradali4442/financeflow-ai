"""A second LangGraph. Each role has a fixed tool set and returns evidence to a reviewer."""

import re
from decimal import Decimal

from langgraph.graph import END, START, StateGraph

import investigation as lab


def invoice_agent(s):
    if not s["invoices"] or len(s["invoices"]) != len(s["refs"]):
        return "review"
    return "pdf" if s["case"].get("receipt") else "bank"


def payment_agent(s):
    if not s["entries"]:
        return "request"
    if len(s["refs"]) > 1:
        return "allocate"
    return "combine" if len(s["entries"]) > 1 else "policy"


def policy(s):
    text = s["case"]["reply"].casefold()
    # Independent veto. A second debit is evidence to investigate, never proof.
    if re.search(
        r"\b(second debit|charged again|another debit|zweite abbuchung|erneut belastet)\b",
        text,
    ):
        return dict(
            route="human", reason="Policy analyst found a possible second debit."
        ), "A debit may have been repeated. Escalate even if the total matches."
    return {}, "No extra hold. Existing restrictions still apply."


def policy_agent(s):
    if (
        s["intent"] == "dispute"
        or s["case"].get("delivery")
        or Decimal(0) < s["received"] < s["balance"]
    ):
        return "delivery"
    return "review"


def team(checkpointer=None):
    g = StateGraph(lab.Investigation)
    for name in (
        "mail",
        "invoice",
        "pdf",
        "bank",
        "combine",
        "allocate",
        "delivery",
        "request",
        "review",
        "policy",
    ):
        fn = policy if name == "policy" else lab.TOOLS[name]
        g.add_node(name, lab.measured(fn))
    g.add_edge(START, "mail")
    g.add_edge("mail", "invoice")
    g.add_conditional_edges("invoice", invoice_agent, ["review", "pdf", "bank"])
    g.add_edge("pdf", "bank")
    g.add_conditional_edges(
        "bank", payment_agent, ["request", "allocate", "combine", "policy"]
    )
    for node in ("request", "allocate", "combine"):
        g.add_edge(node, "policy")
    g.add_conditional_edges("policy", policy_agent, ["delivery", "review"])
    g.add_edge("delivery", "review")
    g.add_edge("review", END)
    return g.compile(checkpointer=checkpointer)


TEAM = team()
