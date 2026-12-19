from alfred.llm.base import is_substantive


def validate_consultation_response(response: str) -> bool:
    """A consultation is valid only if it is a real answer, not empty or an error marker."""
    return is_substantive(response, min_chars=1)
