"""A converted foreign amount in a narration ("USD 3000 @ 83.4025") is a transaction's currency, not the file's.
J-2026-1E06F9 (2026-11-14): one forex receipt in a rupee bank book made intake read the whole book as USD."""

from pg.intake.identify import find_currency


def test_a_forex_receipt_in_a_rupee_book_leaves_the_client_currency():
    assert find_currency("Being L92FOTT232635001 USD 3000 @ 83.4025 //STAR\n1,25,252.00", "IN") == ("INR", "client_default")


def test_a_currency_printed_as_the_files_own_is_still_read():
    assert find_currency("Amounts in USD\nPayment 1,200.00", "IN") == ("USD", "printed")
