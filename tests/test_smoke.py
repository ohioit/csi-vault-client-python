"""Test suite for the text utilities module.

Comprehensive tests covering the four utility functions in example_pkg:
- format_greeting: personalized greeting formatter
- reverse_string: string reversal
- count_vowels: vowel counting (case-insensitive)
- validate_identifier: Python-like identifier validation
"""

import pytest

from example_pkg import (
    count_vowels,
    format_greeting,
    reverse_string,
    validate_identifier,
)


class TestFormatGreeting:
    """Test cases for the format_greeting function."""

    def test_informal_greeting_default(self) -> None:
        """Test informal greeting with default parameters."""
        assert format_greeting("Alice") == "Hello, Alice!"

    def test_informal_greeting_explicit(self) -> None:
        """Test informal greeting with explicit formal=False."""
        assert format_greeting("Bob", formal=False) == "Hello, Bob!"

    def test_formal_greeting(self) -> None:
        """Test formal greeting with formal=True."""
        assert format_greeting("Charlie", formal=True) == "Good day, Charlie."

    def test_whitespace_stripped(self) -> None:
        """Test that leading/trailing whitespace is stripped."""
        assert format_greeting("  Diana  ") == "Hello, Diana!"

    def test_empty_string_raises_error(self) -> None:
        """Test that empty string raises ValueError."""
        with pytest.raises(ValueError, match="name cannot be empty"):
            format_greeting("")

    def test_whitespace_only_raises_error(self) -> None:
        """Test that whitespace-only string raises ValueError."""
        with pytest.raises(ValueError, match="name cannot be empty"):
            format_greeting("   ")


class TestReverseString:
    """Test cases for the reverse_string function."""

    def test_normal_string_reversal(self) -> None:
        """Test reversing a normal string."""
        assert reverse_string("hello") == "olleh"

    def test_empty_string(self) -> None:
        """Test that empty string returns empty string."""
        assert reverse_string("") == ""

    def test_single_character(self) -> None:
        """Test that single character string returns itself."""
        assert reverse_string("a") == "a"

    def test_palindrome_reversal(self) -> None:
        """Test reversing a palindrome."""
        assert reverse_string("racecar") == "racecar"

    def test_case_preservation(self) -> None:
        """Test that case is preserved during reversal."""
        assert reverse_string("Hello") == "olleH"

    def test_special_characters(self) -> None:
        """Test reversing string with special characters."""
        assert reverse_string("a-b-c") == "c-b-a"


class TestCountVowels:
    """Test cases for the count_vowels function."""

    def test_lowercase_vowels(self) -> None:
        """Test counting lowercase vowels."""
        assert count_vowels("hello") == 2

    def test_uppercase_vowels(self) -> None:
        """Test counting uppercase vowels."""
        assert count_vowels("HELLO") == 2

    def test_mixed_case_vowels(self) -> None:
        """Test counting vowels with mixed case."""
        assert count_vowels("HeLLo WoRLd") == 3

    def test_empty_string(self) -> None:
        """Test that empty string has zero vowels."""
        assert count_vowels("") == 0

    def test_no_vowels(self) -> None:
        """Test string with no vowels."""
        assert count_vowels("bcdfg") == 0

    def test_all_vowels(self) -> None:
        """Test string with all vowels."""
        assert count_vowels("aeiouAEIOU") == 10

    def test_with_special_characters(self) -> None:
        """Test counting vowels with special characters present."""
        assert count_vowels("a!@#e") == 2


class TestValidateIdentifier:
    """Test cases for the validate_identifier function."""

    def test_valid_lowercase_identifier(self) -> None:
        """Test that lowercase identifier is valid."""
        assert validate_identifier("my_var") is True

    def test_valid_uppercase_identifier(self) -> None:
        """Test that uppercase identifier is valid."""
        assert validate_identifier("MY_VAR") is True

    def test_valid_with_digits(self) -> None:
        """Test that identifier with digits (not at start) is valid."""
        assert validate_identifier("var123") is True

    def test_valid_underscore_prefix(self) -> None:
        """Test that identifier starting with underscore is valid."""
        assert validate_identifier("_private") is True

    def test_valid_single_character(self) -> None:
        """Test that single letter identifier is valid."""
        assert validate_identifier("x") is True

    def test_valid_single_underscore(self) -> None:
        """Test that single underscore is a valid identifier."""
        assert validate_identifier("_") is True

    def test_invalid_digit_start(self) -> None:
        """Test that identifier starting with digit is invalid."""
        assert validate_identifier("123var") is False

    def test_invalid_hyphen(self) -> None:
        """Test that identifier with hyphen is invalid."""
        assert validate_identifier("my-var") is False

    def test_invalid_space(self) -> None:
        """Test that identifier with space is invalid."""
        assert validate_identifier("my var") is False

    def test_invalid_empty_string(self) -> None:
        """Test that empty string is invalid."""
        assert validate_identifier("") is False

    def test_invalid_special_characters(self) -> None:
        """Test that identifier with special characters is invalid."""
        assert validate_identifier("var@123") is False
