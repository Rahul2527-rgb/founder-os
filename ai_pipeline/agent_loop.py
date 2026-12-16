import json
import time
from prompts.master_prompt import MASTER_SYSTEM_PROMPT

# Simulated internal tools (In a real LangGraph setup, these would hit the DB/Prophet models)
def get_cash_flow_metrics():
    return json.dumps({"30_day_forecast": "-$450", "status": "critical"})

def get_inventory_alerts():
    return json.dumps({"overstocked": ["Premium Coffee Beans ($600)"], "low_stock": ["Almond Milk (2 days left)"]})

def get_sales_data():
    return json.dumps({"trend": "Down 12% over the last 2 weeks"})

AVAILABLE_TOOLS = {
    "get_cash_flow_metrics": get_cash_flow_metrics,
    "get_inventory_alerts": get_inventory_alerts,
    "get_sales_data": get_sales_data
}

class AgentReActLoop:
    def __init__(self, system_prompt):
        self.system_prompt = system_prompt
        self.memory = []

    def execute_loop(self, user_query):
        print("========================================")
        print(f"USER REQUEST: {user_query}")
        print("========================================\n")
        
        # Step 1: THOUGHT
        print("[THOUGHT]: I need to analyze the business's financial and operational status to generate a daily action plan.")
        print("   -> Deciding to call tools: get_cash_flow_metrics, get_inventory_alerts, get_sales_data")
        time.sleep(1)
        
        # Step 2: ACTION (Tool Calling)
        print("\n[ACTION]: Executing internal tools...")
        observations = {}
        for tool_name, tool_func in AVAILABLE_TOOLS.items():
            print(f"   -> Running {tool_name}()")
            observations[tool_name] = tool_func()
            time.sleep(0.5)
            
        # Step 3: OBSERVATION
        print("\n[OBSERVATION]: Tools returned the following data:")
        for tool, data in observations.items():
            print(f"   - {tool}: {data}")
        time.sleep(1)
        
        # Step 4: FINAL ANSWER
        print("\n[FINAL ANSWER Generation]: Applying Master Prompt constraints to the observations...\n")
        time.sleep(1.5)
        
        # Simulated LLM generation based on the data
        final_output = """
**Today's Action Plan:**

1. **Liquidate Overstocked Inventory:**
   * **Action:** Launch a "Buy 1 Get 1 Half Price" promotion on Premium Coffee drinks today.
   * **Why:** You have $600 tied up in premium beans. Moving this inventory converts idle stock back into liquid cash, helping to offset the projected $450 cash deficit.

2. **Reorder Essential Supplies:**
   * **Action:** Order Almond Milk today.
   * **Why:** You have only 2 days of stock left. Running out will accelerate your current 12% sales drop.
"""
        print(final_output)
        return final_output

if __name__ == "__main__":
    print("Starting FounderOS ReAct Agent Loop...")
    agent = AgentReActLoop(MASTER_SYSTEM_PROMPT)
    agent.execute_loop("What should I do today to grow my business?")
