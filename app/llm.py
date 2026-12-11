import json
import re

from langchain_core.runnables import RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import LLM_PROVIDER, GEMINI_MODEL, HF_MODEL, HF_TOKEN


def get_llm():
    if LLM_PROVIDER == "huggingface":
        from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint

        endpoint = HuggingFaceEndpoint(
            repo_id=HF_MODEL,
            task="text-generation",
            max_new_tokens=1024,
            temperature=0.01,                 # some HF backends reject exactly 0
            huggingfacehub_api_token=HF_TOKEN,
            provider="auto",
        )
        return ChatHuggingFace(llm=endpoint)

    return ChatGoogleGenerativeAI(model=GEMINI_MODEL, temperature=0)


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "") if isinstance(part, dict) else str(part)
        for part in content
    )


def structured(llm, schema):
    """Return a runnable that gives back a validated `schema` object.

    Gemini: uses its native structured output.
    Hugging Face: asks for JSON, validates it with Pydantic, retries once.
    """
    if LLM_PROVIDER != "huggingface":
        return llm.with_structured_output(schema)

    schema_json = json.dumps(schema.model_json_schema(), indent=2)

    def run(prompt):
        full = (
            f"{prompt}\n\n"
            "Return ONLY a JSON object that matches this JSON schema. "
            "No explanation and no markdown fences.\n"
            f"{schema_json}"
        )
        last_error = None
        for _ in range(2):
            text = _text(llm.invoke(full).content)
            match = re.search(r"\{.*\}", text, re.DOTALL)   # pull the JSON out of any extra text
            try:
                return schema.model_validate_json(match.group(0) if match else text)
            except Exception as e:
                last_error = e
                full += (f"\n\nYour previous answer was invalid ({str(e)[:300]}). "
                         "Return valid JSON only.")
        raise ValueError(f"Model did not return valid JSON: {last_error}")

    return RunnableLambda(run)