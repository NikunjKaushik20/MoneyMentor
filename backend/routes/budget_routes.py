"""
AI Budget Planner — "Fix My Budget in 60 Seconds"
User inputs income & expenses → GPT-4o generates an optimised budget with actionable advice.
"""

from fastapi import APIRouter
from pydantic import BaseModel, Field, FiniteFloat
from typing import Optional, List
import json
from openai import OpenAI
from config.settings import settings

router = APIRouter()


class BudgetRequest(BaseModel):
    monthly_income: FiniteFloat = Field(gt=0)
    rent: FiniteFloat = Field(default=0, ge=0)
    groceries: FiniteFloat = Field(default=0, ge=0)
    utilities: FiniteFloat = Field(default=0, ge=0)          # electricity, water, internet, phone
    emis: FiniteFloat = Field(default=0, ge=0)               # existing loan EMIs
    insurance: FiniteFloat = Field(default=0, ge=0)          # health + life premiums per month
    sip_investments: FiniteFloat = Field(default=0, ge=0)    # SIPs and recurring investments
    transport: FiniteFloat = Field(default=0, ge=0)          # fuel, metro, uber
    dining_out: FiniteFloat = Field(default=0, ge=0)         # restaurants, zomato, swiggy
    shopping: FiniteFloat = Field(default=0, ge=0)           # clothes, gadgets, etc.
    subscriptions: FiniteFloat = Field(default=0, ge=0)      # netflix, spotify, gym, etc.
    education: FiniteFloat = Field(default=0, ge=0)          # courses, tuition, books
    medical: FiniteFloat = Field(default=0, ge=0)            # recurring medical expenses
    other_expenses: FiniteFloat = Field(default=0, ge=0)     # anything else
    dependants: int = Field(default=0, ge=0)
    age: int = Field(default=30, ge=0)
    financial_goal: str = ""      # e.g. "Buy a house in 3 years"


def _build_budget_math(req: BudgetRequest) -> dict:
    """Compute current budget breakdown without AI."""
    expenses = {
        "Rent": req.rent,
        "Groceries": req.groceries,
        "Utilities": req.utilities,
        "EMIs": req.emis,
        "Insurance": req.insurance,
        "Investments (SIP)": req.sip_investments,
        "Transport": req.transport,
        "Dining Out": req.dining_out,
        "Shopping": req.shopping,
        "Subscriptions": req.subscriptions,
        "Education": req.education,
        "Medical": req.medical,
        "Other": req.other_expenses,
    }

    # Filter zero entries
    expenses = {k: v for k, v in expenses.items() if v > 0}
    total_expenses = sum(expenses.values())
    surplus = req.monthly_income - total_expenses

    # Category buckets (50/30/20 framework)
    needs = req.rent + req.groceries + req.utilities + req.emis + req.insurance + req.transport + req.medical
    wants = req.dining_out + req.shopping + req.subscriptions + req.education + req.other_expenses
    savings = req.sip_investments

    needs_pct = round(needs / req.monthly_income * 100, 1) if req.monthly_income > 0 else 0
    wants_pct = round(wants / req.monthly_income * 100, 1) if req.monthly_income > 0 else 0
    savings_pct = round(savings / req.monthly_income * 100, 1) if req.monthly_income > 0 else 0
    unallocated_pct = round(surplus / req.monthly_income * 100, 1) if req.monthly_income > 0 else 0

    return {
        "expenses": expenses,
        "total_expenses": round(total_expenses),
        "monthly_surplus": round(surplus),
        "current_split": {
            "needs": round(needs),
            "needs_pct": needs_pct,
            "wants": round(wants),
            "wants_pct": wants_pct,
            "savings": round(savings),
            "savings_pct": savings_pct,
            "unallocated": round(surplus),
            "unallocated_pct": unallocated_pct,
        },
        "ideal_split": {
            "needs": round(req.monthly_income * 0.50),
            "needs_pct": 50,
            "wants": round(req.monthly_income * 0.30),
            "wants_pct": 30,
            "savings": round(req.monthly_income * 0.20),
            "savings_pct": 20,
        },
    }


def _budget_fallback(req: BudgetRequest, math: dict) -> dict:
    """Build suggestions from the expenses the user entered."""
    split = math["current_split"]
    opportunities = [
        ("Cut dining out by 30%", round(req.dining_out * 0.30)),
        ("Reduce shopping by 20%", round(req.shopping * 0.20)),
        ("Review subscriptions for a 50% cut", round(req.subscriptions * 0.50)),
    ]
    return {
        "optimised_budget": {},
        "quick_wins": [
            {"action": action, "monthly_saving": saving, "difficulty": "easy"}
            for action, saving in opportunities
            if saving > 0
        ],
        "summary": (
            f"Needs account for {split['needs_pct']}% of your income, wants account for "
            f"{split['wants_pct']}%, and recurring investments account for {split['savings_pct']}%. "
            "Compare your spending with the 50/30/20 targets below."
        ),
    }


def _generate_ai_plan(req: BudgetRequest, math: dict) -> dict:
    """Use GPT-4o to generate personalised budget advice when available."""
    if not settings.OPENAI_API_KEY:
        return _budget_fallback(req, math)

    context = {
        "monthly_income": req.monthly_income,
        "age": req.age,
        "dependants": req.dependants,
        "financial_goal": req.financial_goal or "Build emergency fund and start investing",
        "current_expenses": math["expenses"],
        "total_expenses": math["total_expenses"],
        "monthly_surplus": math["monthly_surplus"],
        "current_split": math["current_split"],
        "ideal_50_30_20": math["ideal_split"],
    }

    prompt = f"""You are India's top personal finance coach. A user has shared their monthly budget. Create an optimised budget plan.

USER DATA:
{json.dumps(context, indent=2)}

INSTRUCTIONS:
1. Analyse their current spending pattern
2. Create an optimised monthly budget using the 50/30/20 rule (adjusted for Indian context)
3. Identify 3-5 "quick wins" — specific, actionable cuts/changes with exact ₹ savings
4. Give a budget health grade (A/B/C/D/F)
5. Write a 2-3 sentence personalised summary

IMPORTANT RULES:
- Use Indian context (₹ amounts, Indian expense patterns)
- Be specific with numbers — "Cut Swiggy orders from 15/month to 8" not "reduce dining"
- Don't suggest unrealistic cuts (don't tell someone paying ₹25K rent to move)
- If savings are <20%, prioritise increasing that
- If EMI is >35% of income, flag it as dangerous

Return ONLY a JSON object:
{{
  "optimised_budget": {{
    "Rent": 25000,
    "Groceries": 8000,
    ...
  }},
  "quick_wins": [
    {{
      "action": "Specific action description",
      "monthly_saving": 3000,
      "difficulty": "easy|medium|hard",
      "category": "which expense category"
    }}
  ],
  "summary": "2-3 sentence personalised advice",
  "health_grade": "B",
  "target_savings_rate": 25,
  "monthly_savings_possible": 15000
}}"""

    try:
        client = OpenAI(api_key=settings.OPENAI_API_KEY, timeout=15, max_retries=0)
        resp = client.chat.completions.create(
            model=settings.GPT_MODEL,
            messages=[
                {"role": "system", "content": "You are a personal finance expert for Indian salaried professionals. Return only valid JSON."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            response_format={"type": "json_object"},
        )
        plan = json.loads(resp.choices[0].message.content)
        if isinstance(plan, dict) and isinstance(plan.get("summary"), str) and plan["summary"].strip():
            return plan
    except Exception:
        pass
    return _budget_fallback(req, math)


@router.post("/budget-plan")
def budget_plan(req: BudgetRequest):
    math = _build_budget_math(req)
    ai_plan = _generate_ai_plan(req, math)

    return {
        "income": round(req.monthly_income),
        "current": math,
        "ai_plan": ai_plan,
    }
