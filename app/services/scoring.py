from typing import Any


def normalize(text: str) -> str:
    return " ".join(text.lower().split())


def is_correct(question: dict[str, Any], answer: list[str]) -> bool | None:
    kind = question["type"]
    if kind == "descriptive":
        return None
    if kind == "short-answer":
        expected = question["correct_answers"][0]
        return len(answer) == 1 and normalize(answer[0]) == normalize(expected)
    return set(answer) == set(question["correct_answers"])


def score_attempt(
    questions: list[dict[str, Any]], answers: dict[str, list[str]], grades: dict[str, float]
) -> dict[str, Any]:
    score = max_score = 0.0
    correct = wrong = pending = 0

    for question in questions:
        max_score += question["points"]
        is_right = is_correct(question, answers.get(question["id"], []))
        if is_right is None:
            if question["id"] in grades:
                score += grades[question["id"]]
            else:
                pending += 1
        elif is_right:
            score += question["points"]
            correct += 1
        else:
            wrong += 1

    percentage = round(score / max_score * 100, 1) if max_score else 0.0
    return {
        "score": score,
        "max_score": max_score,
        "percentage": percentage,
        "correct": correct,
        "wrong": wrong,
        "pending_review": pending,
    }
