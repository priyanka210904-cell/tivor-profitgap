"""Step 7 names a bank line by the payee an Indian bank prints in its Ref No. column, when the narration only says what
kind of transfer it was ("TO TRANSFER-INB Advance payment to Dealer--"). Before, 38 transfers to a person, the
electricity board and a builder shared the one name "TO TRANSFER-INB"; the votes could not label it and step 7
failed (J-2026-41D95A, 2026-12-02). A value with no digit (" / ") is no check number (A-04). Synthetic values."""

from __future__ import annotations

from pg.checks import layer_a
from pg.labels.names import reference_payee


def test_the_payee_after_transfer_to_an_account():
    assert reference_payee("CT00AB12C3 TRANSFER TO 52208386902 Mr. EXAMPLE PERSON / ") == "Mr. EXAMPLE PERSON"
    assert reference_payee("693124994CHR7720745 TRANSFER TO 30552730897 POWER BOARD / ") == "POWER BOARD"


def test_the_payee_after_a_neft_utr_number_in_the_narration():
    narration = "CHQ TRANSFER-NEFT UTR NO: SBIN226028932361--207217 EXAMPLE BUILDERS COLLECTION A"
    assert reference_payee(" / 207217 EXAMPLE BUILDERS COLLECTION A", narration) == "EXAMPLE BUILDERS COLLECTION A"


def test_no_name_printed_means_the_narration_name_stands():
    assert reference_payee("50715706018202502145CHU0454330 TRANSFER TO 4694614162096 / ") == ""
    assert reference_payee(" / ", "BULK POSTING-CR EXAMPLE TRADERS") == ""
    assert reference_payee(None, "") == ""


def test_a_value_with_no_digit_is_no_check_number():
    recs = [{"record_id": f"R{i}", "check_number": " / "} for i in range(3)]
    recs.append({"record_id": "R9", "check_number": "CT00AB12C3 TRANSFER TO 52208386902 Mr. EXAMPLE PERSON /"})
    check = layer_a._sequence(recs)
    assert check["passed"] is not False and not check["evidence"].get("duplicates")
    dup = recs + [{"record_id": "R10", "check_number": "CT00AB12C3 TRANSFER TO 52208386902 Mr. EXAMPLE PERSON /"}]
    assert layer_a._sequence(dup)["passed"] is False                     # a real repeated number still blocks


def test_the_shop_of_a_debit_card_payment():
    """66 card payments at different shops shared the name "by debit" (7.3 lakh in Other, G7 other_within_share)."""
    assert reference_payee(" / ", "by debit card-OTHPOS425311214970EXAMPLE NOVELTIES CHENNAI--") == \
        "EXAMPLE NOVELTIES CHENNAI"
    assert reference_payee(" / ", "by debit card-SBIPOS005440741868EXAMPLE STORES TEX KANCHIPUR--") == \
        "EXAMPLE STORES TEX KANCHIPUR"
    assert reference_payee(" / ", "BY TRANSFER-UPI/CR/424165710934/EXAMPLE/SBIN/x/UPI--") == ""
