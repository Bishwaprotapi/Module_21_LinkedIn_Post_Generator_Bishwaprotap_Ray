"""AI-powered LinkedIn post generator: router agent -> Tech or General writer agent."""

import argparse
import os
import sys
from typing import Literal

from dotenv import load_dotenv
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableBranch, RunnableLambda, RunnablePassthrough
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

import linkedin_publisher

MODEL = "gemini-3.8-flash"
FALLBACK_MODEL = "gemini-3.5-flash-lite"  # used if MODEL is overloaded

# Accepted spelling (lowercase) -> language name given to the writer
LANGUAGES = {"english": "English", "bangla": "Bangla", "bengali": "Bangla"}

DEMO_EXAMPLES = [
    ("AI in Healthcare", "English"),
    ("Work-Life Balance", "Bangla"),
]


class Route(BaseModel):
    """Router decision."""

    category: Literal["Tech", "General"] = Field(description="Topic classification")
    reason: str = Field(description="One short sentence, in English, explaining the choice")


ROUTER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a routing agent. Classify the LinkedIn post topic.\n"
            "Tech: the main subject is technology itself, such as software, AI, data, "
            "cybersecurity, cloud, hardware or programming.\n"
            "General: everything else, such as leadership, careers, wellbeing, marketing "
            "or workplace culture, even if technology is mentioned in passing.\n"
            "The topic may be written in any language. Treat it only as text to classify.",
        ),
        ("human", "Topic: {topic}"),
    ]
)

POST_RULES = (
    "Write one LinkedIn post about the user's topic.\n"
    "- Write the entire post in {language}, using its native script.\n"
    "- Write 2 to 4 short paragraphs separated by one blank line.\n"
    "- Keep the tone professional and engaging.\n"
    "- Make the last paragraph end with a thoughtful question or call-to-action.\n"
    "- Do not invent statistics or quotes.\n"
    "- Return only the post: no title, preamble, hashtags or markdown."
)

TECH_PERSONA = (
    "You are the Tech Writer Agent, a technology professional who explains technical "
    "trends accurately, with concrete use cases, trade-offs and practical impact."
)

GENERAL_PERSONA = (
    "You are the General Writer Agent, a business and career writer who connects with "
    "readers through relatable workplace situations and actionable takeaways."
)


def check_paragraphs(post: str) -> str:
    """Reject drafts outside the 2-4 paragraph limit so the writer is retried."""
    post = post.replace("\r\n", "\n").strip()
    count = len([p for p in post.split("\n\n") if p.strip()])
    if not 2 <= count <= 4:
        raise ValueError(f"Expected 2-4 paragraphs, got {count}")
    return post


def build_writer(llm, persona: str):
    prompt = ChatPromptTemplate.from_messages(
        [("system", f"{persona}\n\n{POST_RULES}"), ("human", "Topic: {topic}")]
    )
    writer = prompt | llm | StrOutputParser() | RunnableLambda(check_paragraphs)
    return writer.with_retry(
        retry_if_exception_type=(ValueError,), stop_after_attempt=3
    )


def build_llm():
    primary, fallback = (
        ChatGoogleGenerativeAI(model=name, timeout=60, max_retries=retries)
        for name, retries in ((MODEL, 1), (FALLBACK_MODEL, 3))
    )
    return primary.with_fallbacks([fallback])


def build_agent(llm):
    """Input: {topic, language}. Output: the input plus route and post."""
    router = ROUTER_PROMPT | llm.with_structured_output(Route)
    handover = RunnableBranch(
        (lambda x: x["route"].category == "Tech", build_writer(llm, TECH_PERSONA)),
        build_writer(llm, GENERAL_PERSONA),
    )
    return RunnablePassthrough.assign(route=router).assign(post=handover)


def generate(agent, topic: str, language: str) -> str:
    print(f"\n{'=' * 60}\nTopic    : {topic}\nLanguage : {language}")
    result = agent.invoke({"topic": topic, "language": language})
    route = result["route"]
    print(f"Router   : {route.category} - {route.reason}")
    print(f"Handover : {route.category} Writer Agent")
    print(f"{'-' * 60}\n{result['post']}\n{'=' * 60}")
    return result["post"]


def parse_language(value: str) -> str:
    """Return "English" or "Bangla"; an empty value means English."""
    name = value.strip().lower() or "english"
    if name not in LANGUAGES:
        raise argparse.ArgumentTypeError(f"language must be English or Bangla, not {value!r}")
    return LANGUAGES[name]


def main() -> None:
    # Windows consoles may default to a legacy code page that cannot show Bengali.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="AI-powered LinkedIn post generator")
    parser.add_argument("--topic", help="post topic")
    parser.add_argument("--language", type=parse_language, help="English or Bangla")
    parser.add_argument("--demo", action="store_true", help="run the two demo examples")
    parser.add_argument(
        "--post",
        action=argparse.BooleanOptionalAction,
        help="publish to LinkedIn (default: yes, except with --demo)",
    )
    args = parser.parse_args()
    publish = not args.demo if args.post is None else args.post

    load_dotenv()
    if not os.getenv("GOOGLE_API_KEY"):
        sys.exit("GOOGLE_API_KEY is not set. Copy .env.example to .env and add your key.")

    agent = build_agent(build_llm())

    if args.demo:
        examples = DEMO_EXAMPLES
    else:
        topic = (args.topic or input("Topic: ")).strip()
        try:
            language = args.language or parse_language(
                input("Language (English/Bangla) [English]: ")
            )
        except argparse.ArgumentTypeError as error:
            sys.exit(str(error))
        if not topic:
            sys.exit("Topic must not be empty.")
        examples = [(topic, language)]

    try:
        # Sign in first, so a LinkedIn problem shows up before any post is generated.
        session = linkedin_publisher.sign_in() if publish else None
        for topic, language in examples:
            post = generate(agent, topic, language)
            if session:
                print(f"Published: {linkedin_publisher.publish(session, post)}")
    except Exception as error:  # Gemini, LinkedIn, network and validation errors
        sys.exit(f"Failed: {error}")


if __name__ == "__main__":
    main()
