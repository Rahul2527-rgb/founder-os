import os
import json
import random
from datetime import datetime, timedelta
from prompts.system_prompt import FOUNDER_OS_SYSTEM_PROMPT

try:
    from openai import OpenAI
    from dotenv import load_dotenv
    load_dotenv()
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    HAS_OPENAI = bool(os.getenv("OPENAI_API_KEY"))
except ImportError:
    HAS_OPENAI = False
    print("Warning: 'openai' or 'python-dotenv' package not installed. Running in mock mode.")
except Exception:
    HAS_OPENAI = False

def generate_dummy_business_data():
    """Simulates the ML Forecasting step by generating realistic data."""
    print("Gathering data and running forecasts...")
    
    # Simulate a business with declining cashflow but idle inventory
    data = {
        "business_name": "Cozy Corner Cafe & Bakery",
        "industry": "Food & Beverage",
        "current_date": datetime.now().strftime("%Y-%m-%d"),
        "forecasts": {
            "cash_flow_30_days": "-$450 (Projected Deficit)",
            "sales_trend": "Down 12% over the last 2 weeks",
        },
        "inventory_alerts": [
            {"item": "Premium Coffee Beans", "status": "Overstocked (+30%)", "capital_tied_up": "$600"},
            {"item": "Almond Milk", "status": "Low Stock (2 days left)", "action_needed": "Reorder soon"}
        ],
        "key_customers": [
            {"name": "Local Tech Office", "status": "Payment Overdue by 15 days", "amount": "$350"}
        ]
    }
    return data

def generate_recommendations(business_data):
    """The core AI Loop: Sends data + System Prompt to LLM."""
    print("\n--- FounderOS AI Brain Processing ---")
    
    data_context = json.dumps(business_data, indent=2)
    
    user_prompt = f"""
    Here is the current operational data and 30-day forecast for the business:
    {data_context}
    
    Based on this data, provide:
    1. A brief Business Health Summary.
    2. Top 3 Actionable Recommendations for TODAY to improve cash flow and operations. Explain WHY.
    """
    
    if HAS_OPENAI:
        try:
            response = client.chat.completions.create(
                model="gpt-4o", # Can be configured to gpt-3.5-turbo for cost
                messages=[
                    {"role": "system", "content": FOUNDER_OS_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.7,
            )
            return response.choices[0].message.content
        except Exception as e:
            return f"OpenAI API Error: {str(e)}"
    else:
        # Mock Response for local testing without API key
        print("[MOCK MODE: No OpenAI API Key found. Returning simulated AI response.]\n")
        return """
**Business Health Summary:**
Your cash flow is trending dangerously towards a $450 deficit within 30 days, primarily driven by a 12% drop in recent sales and capital tied up in idle inventory.

**Today's Action Plan:**

1. **Collect Overdue Payment:**
   * **Action:** Call the 'Local Tech Office' immediately to collect the $350 overdue invoice.
   * **Why:** This instantly closes the majority of your projected $450 cash deficit without needing new sales.

2. **Liquidate Overstocked Coffee Beans:**
   * **Action:** Launch a "Buy 1 Get 1 Half Price" promotion on Premium Coffee drinks today.
   * **Why:** You have $600 tied up in premium beans. Moving this inventory converts idle stock back into liquid cash.

3. **Reorder Almond Milk:**
   * **Action:** Order Almond Milk today.
   * **Why:** You have only 2 days left. Running out will hurt your remaining daily sales and customer retention.
"""

if __name__ == "__main__":
    print("Welcome to FounderOS Engine Test Loop\n")
    data = generate_dummy_business_data()
    print("Data Ingested:")
    print(json.dumps(data, indent=2))
    
    recommendations = generate_recommendations(data)
    print("\n================ AI ACTION PLAN ================\n")
    print(recommendations)
    print("\n================================================\n")
