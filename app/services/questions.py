from typing import Any

CHOICE_TYPES = ("mcq", "multiple-select", "true-false")


def choice_problem(kind: str, option_ids: list[str], correct_ids: list[str]) -> str | None:
    if kind == "true-false" and len(option_ids) != 2:
        return "true/false needs exactly 2 options"
    if len(option_ids) < 2:
        return "needs at least 2 options"
    if not set(correct_ids) <= set(option_ids):
        return "a correct answer isn't one of the options"
    if kind == "multiple-select" and not correct_ids:
        return "mark at least one correct option"
    if kind != "multiple-select" and len(correct_ids) != 1:
        return "mark exactly one correct option"
    return None


def text_problem(kind: str, has_options: bool, correct_ids: list[str]) -> str | None:
    if has_options:
        return f"{kind} questions don't have options"
    if kind == "short-answer" and len(correct_ids) != 1:
        return "add the one expected answer"
    if kind == "descriptive" and correct_ids:
        return "descriptive questions are graded by hand, no answer key"
    return None


def question_problem(question: dict[str, Any]) -> str | None:
    kind = question["type"]
    correct_ids = question["correct_answers"]
    if kind in CHOICE_TYPES:
        option_ids = [option["id"] for option in question["options"]]
        return choice_problem(kind, option_ids, correct_ids)
    return text_problem(kind, bool(question["options"]), correct_ids)


def quiz_problems(questions: list[dict[str, Any]]) -> list[str]:
    if not questions:
        return ["Add at least one question"]
    problems = []
    for number, question in enumerate(questions, start=1):
        problem = question_problem(question)
        if problem:
            problems.append(f"Question {number}: {problem}")
    return problems
