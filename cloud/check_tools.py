"""Check which tools load without your PC, and optionally ask one question.

  python -m cloud.check_tools
  python -m cloud.check_tools "what is the weather in Sousse"

Run it in a clean virtual environment (see the steps I gave you), so a package that only exists on
your normal setup shows up here instead of in the cloud."""
import sys

from cloud import agent

tools = agent.get_tools()
print("\nLoaded tools:", ", ".join(t.__name__ for t in tools) or "none")
if agent.FAILED:
    print("\nCould not load:")
    for name, why in agent.FAILED.items():
        print(f"  {name}: {why}")
else:
    print("Everything loaded.")

if len(sys.argv) > 1:
    question = " ".join(sys.argv[1:])
    print(f"\n> {question}\n")
    print(agent.answer(question, []))
