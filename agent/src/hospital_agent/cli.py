import argparse
import os

from langchain_openai import ChatOpenAI
from langchain.agents import create_agent

from hospital_agent.backend import BackendClient
from hospital_agent.instructions import SYSTEM_INSTRUCTIONS
from hospital_agent.tools import create_agent_tools


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the hospital benchmark agent.")
    parser.add_argument("task", help="Task instruction for the agent.")
    parser.add_argument("--patient-id", help="Synthetic FHIR patient ID to scope the task.")
    parser.add_argument("--allow-write", action="store_true", help="Expose FHIR create tools.")
    code_group = parser.add_mutually_exclusive_group()
    code_group.add_argument(
        "--allow-code",
        action="store_true",
        help="Expose Docker Python sandbox (enabled by default).",
    )
    code_group.add_argument(
        "--no-code", action="store_true", help="Disable the Python sandbox."
    )
    parser.add_argument("--max-actions", type=int, default=5, choices=range(1, 21))
    args = parser.parse_args()

    model_name = os.getenv("OPENAI_MODEL")
    base_url = os.getenv("OPENAI_BASE_URL")
    api_key = os.getenv("OPENAI_API_KEY")
    if not model_name or not base_url or not api_key:
        parser.error("Set OPENAI_MODEL, OPENAI_BASE_URL, and OPENAI_API_KEY.")

    client = BackendClient()
    tools = create_agent_tools(
        client,
        include_writes=args.allow_write,
        include_code=not args.no_code,
    )

    model = ChatOpenAI(
        model=model_name,
        base_url=base_url,
        api_key=api_key,
        temperature=0,
    )
    agent = create_agent(model, tools, system_prompt=SYSTEM_INSTRUCTIONS)
    user_task = args.task
    if args.patient_id:
        user_task = f"Patient ID: {args.patient_id}\n\nTask: {args.task}"
    result = agent.invoke(
        {
            "messages": [
                ("human", user_task),
            ]
        },
        config={"recursion_limit": 2 * args.max_actions + 1},
    )
    print(result["messages"][-1].content)


if __name__ == "__main__":
    main()
