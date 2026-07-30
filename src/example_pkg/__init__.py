"""Text utilities for the Python template repository.

This module provides simple, commonly-used text processing functions
as an example of well-documented, type-hinted Python code.
No external dependencies are used.
"""

__all__ = [
    "format_greeting",
    "reverse_string",
    "count_vowels",
    "validate_identifier",
]


def format_greeting(name: str, formal: bool = False) -> str:
    """Format a personalized greeting.

    Args:
        name: The person's name. Must be non-empty.
        formal: If True, use "Good day" instead of "Hello". Defaults to False.

    Returns:
        A formatted greeting string.

    Raises:
        ValueError: If name is empty or contains only whitespace.

    Examples:
        >>> format_greeting("Alice")
        'Hello, Alice!'
        >>> format_greeting("Bob", formal=True)
        'Good day, Bob.'
    """
    # Strip whitespace and validate input
    name = name.strip()
    if not name:
        raise ValueError("name cannot be empty")

    # Format based on formality setting
    prefix = "Good day" if formal else "Hello"
    suffix = "." if formal else "!"
    return f"{prefix}, {name}{suffix}"


def reverse_string(text: str) -> str:
    """Reverse the characters in a string.

    Args:
        text: The input string to reverse.

    Returns:
        The reversed string.

    Examples:
        >>> reverse_string("hello")
        'olleh'
        >>> reverse_string("")
        ''
    """
    # Use Python's slice notation to reverse
    return text[::-1]


def count_vowels(text: str) -> int:
    """Count the number of vowels (a, e, i, o, u) in a string.

    The count is case-insensitive; both 'A' and 'a' count as vowels.

    Args:
        text: The input string to analyze.

    Returns:
        The total count of vowels in the string.

    Examples:
        >>> count_vowels("hello")
        2
        >>> count_vowels("AEIOU")
        5
    """
    # Define vowels in both cases
    vowels = "aeiouAEIOU"

    # Count occurrences by iterating and checking each character
    count = 0
    for char in text:
        if char in vowels:
            count += 1
    return count


def validate_identifier(identifier: str) -> bool:
    """Validate that a string is a valid Python-like identifier.

    A valid identifier must:
    - Start with a letter (a-z, A-Z) or underscore (_)
    - Contain only letters, digits (0-9), and underscores
    - Not be empty

    Args:
        identifier: The string to validate.

    Returns:
        True if the identifier is valid, False otherwise.

    Examples:
        >>> validate_identifier("my_var")
        True
        >>> validate_identifier("_private")
        True
        >>> validate_identifier("123var")
        False
        >>> validate_identifier("")
        False
    """
    # Empty strings are invalid
    if not identifier:
        return False

    # First character must be a letter or underscore
    if not (identifier[0].isalpha() or identifier[0] == "_"):
        return False

    # All remaining characters must be alphanumeric or underscore
    for char in identifier[1:]:
        if not (char.isalnum() or char == "_"):
            return False

    return True
