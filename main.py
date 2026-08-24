import argparse
import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_DATASET = "cli_memory"
DEFAULT_SESSION = "cli_chat"

HELP = """Commands:
  /remember <text>   Store permanent knowledge in the current dataset
  /add-file <path>   Store a text file in the current dataset
  /recall <question> Ask a question using session and graph memory
  /improve           Consolidate this chat session into permanent memory
  /forget            Delete the current dataset after confirmation
  /help              Show this help
  /quit              Exit

Any input without a slash is treated as /recall, forming the LLM chat loop.
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Minimal Cognee memory CLI")
    parser.add_argument("--dataset", default=DEFAULT_DATASET, help="Cognee dataset name")
    parser.add_argument("--session", default=DEFAULT_SESSION, help="Cognee session ID")
    parser.add_argument(
        "--verbose",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Show detailed CLI activity wrapped in <log> tags (default: enabled)",
    )
    return parser.parse_args()


def configure_storage() -> Path:
    """Configure every Cognee storage path before Cognee is imported."""
    storage_root = Path.cwd() / ".data"
    storage_root.mkdir(parents=True, exist_ok=True)
    paths = {
        "DATA_ROOT_DIRECTORY": storage_root / "data",
        "SYSTEM_ROOT_DIRECTORY": storage_root / "system",
        "CACHE_ROOT_DIRECTORY": storage_root / "cache",
        "COGNEE_LOGS_DIR": storage_root / "logs",
    }

    for variable, path in paths.items():
        os.environ[variable] = str(path)

    return storage_root


def verbose_log(enabled: bool, message: str) -> None:
    """Write a project-owned diagnostic without mixing it with normal CLI output."""
    if enabled:
        print(f"<log> {message} </log>", file=sys.stderr, flush=True)


def result_text(result: Any) -> str:
    """Return the human-readable part of any Cognee recall response."""
    if isinstance(result, dict):
        for field in ("text", "answer", "content"):
            if result.get(field):
                return str(result[field])
        return str(result)

    for field in ("text", "answer", "content"):
        value = getattr(result, field, None)
        if value:
            return str(value)

    return str(result)


def print_recall(results: list[Any]) -> None:
    rendered = []
    for result in results:
        text = result_text(result).strip()
        if text and text not in rendered:
            rendered.append(text)

    if not rendered:
        print("assistant> I could not find an answer in memory. Use /remember to add context.")
        return

    print("assistant> " + "\n\n".join(rendered))


async def dataset_exists(dataset_name: str, verbose: bool = False) -> bool:
    import cognee

    verbose_log(verbose, f"Checking for dataset '{dataset_name}'")
    datasets = await cognee.datasets.list_datasets()
    exists = any(dataset.name == dataset_name for dataset in datasets)
    verbose_log(verbose, f"Dataset '{dataset_name}' exists: {exists}")
    return exists


async def recall(
    question: str,
    dataset: str,
    session: str,
    has_dataset: bool,
    verbose: bool = False,
) -> None:
    import cognee

    started_at = time.perf_counter()
    verbose_log(
        verbose,
        f"Starting recall (dataset='{dataset}', session='{session}', characters={len(question)})",
    )
    results = await cognee.recall(
        question,
        datasets=[dataset] if has_dataset else None,
        session_id=session,
    )
    verbose_log(
        verbose,
        f"Recall returned {len(results)} result(s) in {time.perf_counter() - started_at:.2f}s",
    )
    print_recall(results)


async def cli(dataset: str, session: str, verbose: bool = False) -> None:
    import cognee
    from cognee.low_level import setup

    verbose_log(verbose, "Initializing Cognee")
    await setup()
    verbose_log(verbose, "Cognee initialization complete")
    has_dataset = await dataset_exists(dataset, verbose)

    print("Cognee memory CLI")
    print(f"dataset={dataset} session={session}")
    print(HELP)

    while True:
        try:
            raw = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            return

        if not raw:
            continue

        command, _, argument = raw.partition(" ")
        command = command.lower()
        argument = argument.strip()

        try:
            if command in {"/quit", "/exit"}:
                print("bye")
                return

            if command == "/help":
                print(HELP)
                continue

            if command == "/remember":
                if not argument:
                    print("usage> /remember <text>")
                    continue

                started_at = time.perf_counter()
                verbose_log(verbose, f"Remembering {len(argument)} character(s) in '{dataset}'")
                result = await cognee.remember(
                    argument,
                    dataset_name=dataset,
                    self_improvement=False,
                )
                has_dataset = True
                verbose_log(
                    verbose,
                    f"Remember completed in {time.perf_counter() - started_at:.2f}s",
                )
                print(f"memory> {result}")
                continue

            if command == "/add-file":
                if not argument:
                    print("usage> /add-file <txt-file-path>")
                    continue

                file_path = Path(argument).expanduser().resolve()
                if file_path.suffix.lower() != ".txt":
                    print("error> /add-file only accepts .txt files.")
                    continue
                if not file_path.is_file():
                    print(f"error> Text file does not exist: {file_path}")
                    continue

                # Check readability here so the CLI can return a clear error before
                # handing the absolute file path to Cognee's document loader.
                with file_path.open("rb"):
                    pass

                started_at = time.perf_counter()
                verbose_log(
                    verbose,
                    f"Adding text file '{file_path}' to dataset '{dataset}'",
                )
                result = await cognee.remember(
                    str(file_path),
                    dataset_name=dataset,
                    self_improvement=False,
                )
                has_dataset = True
                verbose_log(
                    verbose,
                    f"File added in {time.perf_counter() - started_at:.2f}s",
                )
                print(f"memory> Added {file_path.name}: {result}")
                continue

            if command == "/recall":
                if not argument:
                    print("usage> /recall <question>")
                    continue
                await recall(argument, dataset, session, has_dataset, verbose)
                continue

            if command == "/improve":
                if not has_dataset:
                    print("memory> Nothing to improve. Use /remember first.")
                    continue

                started_at = time.perf_counter()
                verbose_log(verbose, f"Improving dataset '{dataset}' from session '{session}'")
                result = await cognee.improve(dataset=dataset, session_ids=[session])
                verbose_log(
                    verbose,
                    f"Improve completed in {time.perf_counter() - started_at:.2f}s",
                )
                print(f"memory> Improvement complete: {result}")
                continue

            if command == "/forget":
                if not has_dataset:
                    print("memory> Dataset does not exist.")
                    continue

                confirmation = input(f"Delete dataset '{dataset}'? [y/N] ").strip().lower()
                if confirmation not in {"y", "yes"}:
                    print("memory> Cancelled.")
                    continue

                started_at = time.perf_counter()
                verbose_log(verbose, f"Forgetting dataset '{dataset}'")
                result = await cognee.forget(dataset=dataset)
                has_dataset = False
                verbose_log(
                    verbose,
                    f"Forget completed in {time.perf_counter() - started_at:.2f}s",
                )
                print(f"memory> {result}")
                continue

            if command.startswith("/"):
                print(f"error> Unknown command: {command}. Use /help.")
                continue

            await recall(raw, dataset, session, has_dataset, verbose)
        except Exception as error:
            verbose_log(verbose, f"Command failed with {type(error).__name__}: {error}")
            print(f"error> {type(error).__name__}: {error}")


async def main() -> None:
    args = parse_args()
    storage_root = configure_storage()
    verbose_log(args.verbose, f"Using storage directory '{storage_root}'")
    await cli(args.dataset, args.session, args.verbose)


if __name__ == "__main__":
    asyncio.run(main())
