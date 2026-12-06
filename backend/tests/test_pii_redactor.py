from app.utils.pii_redactor import redact, redact_with_map, restore, redact_structure


def test_redacts_email_addresses():
    text = "Reach me at rohan.mehta99@gmail.com regarding order #VN-2841."
    cleaned = redact(text)
    assert "rohan.mehta99@gmail.com" not in cleaned
    assert "[EMAIL]" in cleaned
    assert "#VN-2841" in cleaned


def test_redacts_indian_phone_numbers_with_or_without_country_code():
    text = "Call +91 9876543210 or 9811122233 before 5pm."
    cleaned = redact(text)
    assert "9876543210" not in cleaned
    assert "9811122233" not in cleaned
    assert cleaned.count("[PHONE]") == 2


def test_redacts_upi_ids():
    text = "Refund failed on rohanmehta@okaxis and priya.s@ybl please verify."
    cleaned = redact(text)
    assert "rohanmehta@okaxis" not in cleaned
    assert "priya.s@ybl" not in cleaned
    assert "[UPI]" in cleaned


def test_redacts_16_digit_credit_card_numbers():
    text = "Card charged: 4111 2222 3333 4444 or 5500-1234-5678-9012."
    cleaned = redact(text)
    assert "4111" not in cleaned
    assert "5500" not in cleaned
    assert cleaned.count("[CARD]") == 2


def test_redacts_12_digit_aadhaar_numbers():
    text = "My KYC Aadhaar is 2345 6789 0123 and backup is 987654321098."
    cleaned = redact(text)
    assert "2345 6789 0123" not in cleaned
    assert "987654321098" not in cleaned
    assert cleaned.count("[AADHAAR]") == 2


def test_clean_text_unchanged_and_reversible_mapping():
    clean = "My order #VN-2841 is packed and ships today."
    assert redact(clean) == clean

    raw = "Contact rohan@example.com or +91-9876543210 with UPI rohan@okicici."
    masked, pii_map = redact_with_map(raw)
    assert "rohan@example.com" not in masked
    assert "9876543210" not in masked
    assert "rohan@okicici" not in masked
    assert restore(masked, pii_map) == raw

    nested = redact_structure({"email": "a@b.in", "phone": "9988776655", "amount": 500})
    assert nested["email"] == "[EMAIL]"
    assert nested["phone"] == "[PHONE]"
    assert nested["amount"] == 500
