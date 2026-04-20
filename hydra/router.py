from . import ollama

MODELS = {
    "code": "qwen2.5-coder:14b-instruct-q4_K_M",
    "general": "llama3.1:8b",
    "fast": "llama3.2:latest",
}

ROUTER_MODEL = "qwen2.5-coder:1.5b-instruct"

ROUTER_PROMPT = """
It is your job, to choose the model for the user's prompt:
'''{message}'''
You can choose from the following {lenght} PRIORITIES/CATEGORIES:
{categories}

YOUR ONLY ANSWER SHOULD BE YOUR RESULT!
DONT EXPLAIN ANYTHING.
PICK THE CHOICE THAT MAKES MOST SENSE TO YOU.
"""

from . import ollama

ROUTER_MODEL = "qwen2.5-coder:1.5b-instruct"

ROUTER_PROMPT = """
It is your job, to choose the model for the user's prompt:
'''{message}'''
You can choose from the following {length} PRIORITIES/CATEGORIES:
{categories}

YOUR ONLY ANSWER SHOULD BE YOUR RESULT!
DONT EXPLAIN ANYTHING.
PICK THE CHOICE THAT MAKES MOST SENSE TO YOU.
"""

client = ollama.OllamaClient()

async def route(message: str, models: dict) -> tuple[str, str]:
    categories = "\n".join([f"- {key.upper()}" for key in models.keys()])
    prompt = ROUTER_PROMPT.format(
        message=message,
        length=len(models),
        categories=categories
    )
    result = await client.generate(ROUTER_MODEL, prompt)
    result = result.strip().lower()
    for key in models:
        if key in result:
            model_id, role = models[key]
            return model_id, role
    model_id, role = models["general"]
    return model_id, role