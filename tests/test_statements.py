"""Table cells lined up by row and period: contradicted, confirmed, or about a period the evidence lacks."""

import io
import json

import docx
import pytest
from pptx import Presentation

from onus import claims, cli, documents
from onus import evidence as ev
from onus.engine import check
from onus.report import as_dict, render_text
from onus.settings import Settings
from onus.statements import Period, period

FILING = """\
(In thousands, except per share data)

|  | Three Months Ended June 30, |  | Six Months Ended June 30, |  |
| --- | --- | --- | --- | --- |
|  | 2024 | 2023 | 2024 | 2023 |
| Ride revenue | $55,425 | $53,336 | $100,382 | $99,175 |
| Repair costs | 32,798 | 33,314 | 60,358 | 62,872 |
| Gross profit | 22,627 | 20,022 | 40,024 | 36,303 |
| Staff costs | 16,252 | 14,772 | 31,090 | 28,865 |
| Operating income | 6,375 | 5,250 | 8,934 | 7,438 |
| Interest expense | 578 | 860 | 1,054 | 1,779 |
| Income tax expense | 1,412 | 998 | 1,935 | 1,318 |
| Net income | 4,452 | 3,443 | 6,089 | 4,432 |
| Net income per share: |  |  |  |  |
| Basic | $1.21 | $0.97 | $1.66 | $1.25 |
| Diluted | $1.09 | $0.96 | $1.47 | $1.20 |
| Shares outstanding: |  |  |  |  |
| Basic | 3,679 | 3,555 | 3,664 | 3,548 |
| Diluted | 4,088 | 3,591 | 4,143 | 3,694 |
"""


@pytest.mark.parametrize(("header", "expected"), [
    ("Three Months Ended June 30, 2024", Period("quarter", 2024, 6)),
    ("SECOND QUARTER REPORT 2024 Three Months Ended June 30, 2023", Period("quarter", 2023, 6)),
    ("Nine months ended September 30, 2024", Period("nine", 2024, 9)),
    ("Years Ended December 31, 2021", Period("year", 2021, 12)),
    ("Last Twelve Months Ended March 31, 2026", Period("year", 2026, 3)),
    ("2021 Q3", Period("quarter", 2021, None, 3)),
    ("4Q24", Period("quarter", 2024, None, 4)),
    ("9M24", Period("nine", 2024, None)),
    ("FY 2021", Period("year", 2021, None)),
    ("December 31, 2023", Period("", 2023, 12)),
    ("9/30/2024", Period("", 2024, 9)),
    ("FY2024", Period("year", 2024)),
    ("Q2 FY2024", Period("quarter", 2024, None, 2)),
    ("Third Quarter Fiscal 2025", Period("quarter", 2025, None, 3)),
    ("Fourth Quarter 2024", Period("quarter", 2024, None, 4)),
    ("H2 2024", Period("half", 2024, None, 2)),
    ("Three Months Ended October 1, 2023", Period("quarter", 2023, 9)),
    ("Year Ended January 1, 2023", Period("year", 2022, 12)),
    ("12 Weeks Ended June 15, 2024", Period("quarter", 2024, 6)),
    ("Three Months Ended 30/06/2024", Period("quarter", 2024, 6)),
    ("Amounts may not sum Q2 2024", Period("quarter", 2024, None, 2)),
    ("H1 FY2024", Period("half", 2024, None, 1)),
    ("H1 FY24", Period("half", 2024, None, 1)),
    ("First half of fiscal 2024", Period("half", 2024, None, 1)),
    ("1st Half 2024", Period("half", 2024, None, 1)),
    ("Half-year ended 30 June 2024", Period("half", 2024, 6)),
    ("Half year 2024", Period("half", 2024)),
    ("Nine months ended Q3 2024", Period("nine", 2024)),
    ("9M FY24", Period("nine", 2024)),
    ("LTM Q4 2024", Period("year", 2024)),
    ("Qtr 2 2024", Period("quarter", 2024, None, 2)),
    ("Quarter Total 2023", None),
    ("% Change", None),
    ("Total", None),
])
def test_a_column_header_is_read_as_a_period(header, expected):
    assert period(header) == expected


def run(tmp_path, document, filing=FILING, **settings):
    path = tmp_path / "release.md"
    path.write_text(document)
    evidence = ev.Evidence()
    evidence.add("filing.md", filing)
    return check(path, evidence, Settings(llm=False, **settings))


def flagged(result):
    return [(f.code, f.message.split(":")[0]) for f in result.sorted()]


QUARTER = ("| (In thousands) | Three Months Ended June 30, 2024 | Three Months Ended June 30, 2023 |\n"
           "| --- | --- | --- |\n")


def test_a_cell_that_differs_from_the_evidence_cell_for_its_row_and_period_is_contradicted(tmp_path):
    r = run(tmp_path, QUARTER + "| Ride revenue | $55,425 | $55,336 |\n| Net income | 4,452 | 3,443 |\n")
    assert flagged(r) == [("ONS005", "$55,336")]
    assert "$53,336" in r.findings[0].message
    assert r.findings[0].evidence == "filing.md"


def test_a_number_from_the_wrong_column_is_contradicted_though_the_evidence_has_it_elsewhere(tmp_path):
    r = run(tmp_path, QUARTER + "| Ride revenue | $55,425 | $53,336 |\n| Net income | 4,452 | 6,089 |\n")
    assert flagged(r) == [("ONS005", "6,089")]


def test_a_cell_rounded_or_at_another_scale_agrees(tmp_path):
    r = run(tmp_path, QUARTER.replace("thousands", "millions")
            + "| Ride revenue | $55.4 | $53.3 |\n| Net income | 4.5 | 3.4 |\n")
    assert flagged(r) == []


def test_a_last_digit_that_rounds_the_other_way_is_not_a_contradiction(tmp_path):
    r = run(tmp_path, QUARTER + "| Ride revenue | $55,426 | $53,336 |\n| Net income | 4,452 | 3,443 |\n")
    assert "ONS005" not in {c for c, _ in flagged(r)}


def test_rows_with_one_label_in_two_sections_are_told_apart(tmp_path):
    r = run(tmp_path, QUARTER + "| Net income per share: |  |  |\n"
                                "| Basic | $1.21 | $0.79 |\n| Diluted | $1.09 | $0.96 |\n")
    assert [m for _, m in flagged(r)] == ["$0.79"]


def test_a_column_that_holds_an_adjustment_is_not_lined_up_with_the_plain_one(tmp_path):
    r = run(tmp_path, "|  | Three Months Ended June 30, 2024 |  |\n| --- | --- | --- |\n"
                      "| (In thousands) | GAAP | Non-GAAP |\n| Net income | 4,452 | 5,118 |\n"
                      "| Ride revenue | 55,425 | 55,425 |\n")
    assert flagged(r) == [("ONS001", "5,118")]


FIRST_QUARTER = ("| (In thousands) | Three Months Ended June 30, 2024 | Three Months Ended March 31, 2024 |\n"
                 "| --- | --- | --- |\n| Ride revenue | $55,425 | $44,957 |\n| Net income | 4,452 | 1,637 |\n")


def test_a_table_on_another_basis_is_not_read_as_a_run_of_errors(tmp_path):
    r = run(tmp_path, QUARTER + "| Ride revenue | $54,118 | $51,102 |\n| Repair costs | 32,798 | 30,871 |\n"
                                "| Net income | 4,452 | 3,107 |\n| Staff costs | 15,911 | 14,772 |\n")
    assert {c for c, _ in flagged(r)} == {"ONS001"}


def test_a_period_the_evidence_has_no_column_for_is_not_checked_and_the_result_says_so(tmp_path):
    r = run(tmp_path, FIRST_QUARTER)
    assert flagged(r) == [("ONS002", "March 31")], "the header's date still says the evidence lacks the period"
    assert r.unchecked == 2
    assert any("2 numbers not checked" in n and "ONS006" in n for n in r.notes)
    assert {c.status for c in r.claims if "44,957" in c.text} == {"uncheckable"}


def test_the_uncovered_numbers_can_be_listed(tmp_path):
    assert flagged(run(tmp_path, FIRST_QUARTER, select=("ONS006",))) == [
        ("ONS006", "$44,957"), ("ONS006", "1,637")]


def test_an_uncovered_cell_is_still_flagged_when_its_row_is_contradicted(tmp_path):
    r = run(tmp_path, FIRST_QUARTER.replace("4,452", "4,425"))
    assert flagged(r) == [("ONS002", "March 31"), ("ONS001", "1,637"), ("ONS005", "4,425")]


def test_evidence_without_statements_leaves_every_column_checked(tmp_path):
    r = run(tmp_path, FIRST_QUARTER, "Ride revenue was $55.4 million and net income $4.5 million for June 30, 2024.")
    assert ("ONS001", "$44,957") in flagged(r) and r.unchecked == 0


def test_findings_are_ranked_with_contradictions_first(tmp_path):
    r = run(tmp_path, "Seven depots opened, 71.3% of them new, in 2019.\n\n" + QUARTER
            + "| Ride revenue | $55,425 | $55,336 |\n| Net income | 4,452 | 3,443 |\n")
    assert [f.code for f in r.ranked()][:2] == ["ONS005", "ONS001"]


def test_a_table_does_not_take_the_headers_of_the_one_above_it():
    first = "| Region | Customers | Revenue |\n|---|---|---|\n| North | 410 | $75M |\n| South | 220 | $60M |\n"
    cells = ev.table_cells(first + "\n| Office rent | 35 | $12M |\n| Travel | 18 | $3M |\n")
    assert {c.column for c in cells if c.label in ("Office rent", "Travel")} == {""}


def test_within_a_rule_numbers_in_rows_the_evidence_also_has_rank_higher(tmp_path):
    r = run(tmp_path, QUARTER + "| Ride revenue | $55,425 | $53,336 |\n| Depot goodwill | 7,719 | 3,443 |\n"
                                "| Staff costs | 912 | 14,772 |\n")
    assert [f.message.split(":")[0] for f in r.ranked()] == ["912", "7,719", "3,443"]


def test_a_finding_says_which_of_two_equal_numbers_in_a_row_it_means(tmp_path):
    r = run(tmp_path, QUARTER + "| Ride revenue | $55,425 | $55,425 |\n| Net income | 4,452 | 3,443 |\n")
    [f] = r.findings
    assert (f.code, f.start) == ("ONS005", f.snippet.rindex("$55,425"))
    assert as_dict(r)["findings"][0]["start"] == f.start


ROWS = [["(In thousands)", "Three Months Ended June 30, 2024", "Three Months Ended June 30, 2023"],
        ["Ride revenue", "$55,425", "$55,336"], ["Repair costs", "32,798", "33,314"], ["Net income", "4,452", "3,443"]]


def _docx_table(path):
    d = docx.Document()
    table = d.add_table(len(ROWS), 3)
    for i, row in enumerate(ROWS):
        for j, text in enumerate(row):
            table.cell(i, j).text = text
    d.save(str(path))


def _pptx_table(path):
    deck = Presentation()
    shape = deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_table(len(ROWS), 3, 0, 0, 9000000, 3000000)
    for i, row in enumerate(ROWS):
        for j, text in enumerate(row):
            shape.table.cell(i, j).text = text
    deck.save(str(path))


@pytest.mark.parametrize(("name", "write"), [("memo.docx", _docx_table), ("deck.pptx", _pptx_table)])
def test_a_word_or_powerpoint_table_is_lined_up_too(tmp_path, name, write):
    write(tmp_path / name)
    evidence = ev.Evidence()
    evidence.add("filing.md", FILING)
    r = check(tmp_path / name, evidence, Settings(llm=False))
    assert flagged(r) == [("ONS005", "$55,336")]


def test_the_summary_does_not_call_unchecked_numbers_supported(tmp_path):
    out = io.StringIO()
    render_text([run(tmp_path, FIRST_QUARTER, ignore=("ONS002",))], out)
    assert "supported" not in out.getvalue()
    assert "No findings across 3 claims; 2 numbers not checked (numbers only)." in out.getvalue()
    assert as_dict(run(tmp_path, FIRST_QUARTER))["unchecked"] == 2


def test_top_prints_only_the_strongest_findings_and_says_how_many_there_were(tmp_path, capsys):
    (tmp_path / "filing.md").write_text(FILING)
    (tmp_path / "release.md").write_text("Fares were $71.3 million in 2019.\n\n" + QUARTER
                                         + "| Ride revenue | $55,425 | $55,336 |\n| Net income | 4,452 | 3,443 |\n")
    command = [str(tmp_path / "release.md"), "--evidence", str(tmp_path / "filing.md"), "--no-llm", "--top"]
    assert cli.main([*command, "1"]) == 1
    out = capsys.readouterr().out
    assert "ONS005 $55,336" in out and "ONS001 $71.3" not in out
    assert "the 1 strongest of 3 findings" in out and "\n3 findings across" in out
    assert cli.main([*command, "1", "--format", "json", "--report", str(tmp_path / "report.json")]) == 1
    assert len(json.loads(capsys.readouterr().out)[0]["findings"]) == 1
    assert len(json.loads((tmp_path / "report.json").read_text())[0]["findings"]) == 3
    with pytest.raises(SystemExit):
        cli.main([*command, "0"])


NAMES = ("Ride revenue", "Repair costs", "Net income", "Staff costs", "Interest expense", "Tier 1 rentals",
         "Tier 2 rentals", "Gross profit", "Cost of revenue", "Operating expenses", "Operating income", "Fuel")
VALUES = {n: [(i + 3) * 7919 + j * 611 for j in range(4)] for i, n in enumerate(NAMES)}


def statement(*columns, rows=NAMES, extra=""):
    head = "| (In thousands) | " + " | ".join(columns) + " |\n|" + " --- |" * (len(columns) + 1) + "\n"
    return head + "".join(f"| {n} | " + " | ".join(f"{v:,}" for v in VALUES[n][:len(columns)]) + " |\n"
                          for n in rows) + extra


QUARTERS = statement(*(f"Three Months Ended {d}" for d in ("June 30, 2024", "June 30, 2023")),
                     *(f"Six Months Ended {d}" for d in ("June 30, 2024", "June 30, 2023")))
REVENUE = VALUES["Ride revenue"]


@pytest.mark.parametrize(("row", "bad"), [
    ("| Net income | 40 | 41 |", ["40", "41"]), ("| Net income | 39,595 | 0 |", ["0"]),
    ("| Net income | 39.6 | 40,206 |", ["39.6"]), ("| Net income | 39,595,000 | 40,206 |", ["39,595,000"])])
def test_a_cell_agrees_only_at_its_tables_scale(tmp_path, row, bad):
    document = QUARTER + f"| Ride revenue | {REVENUE[0]:,} | {REVENUE[1]:,} |\n{row}\n"
    assert [m for _, m in flagged(run(tmp_path, document, QUARTERS))] == bad


def test_a_cell_more_precise_than_the_evidence_is_not_supported(tmp_path):
    filing = QUARTERS + "| Occupancy rate | 41% | 39% | 40% | 38% |\n"
    r = run(tmp_path, QUARTER + f"| Ride revenue | {REVENUE[0]:,} | {REVENUE[1]:,} |\n"
                                "| Occupancy rate | 41.4% | 39% |\n", filing)
    assert flagged(r) == [("ONS001", "41.4%")]


@pytest.mark.parametrize("off", [{"select": ("ONS001",)}, {"ignore": ("ONS005",)}])
def test_a_number_the_evidence_lacks_is_reported_without_the_contradiction_rule(tmp_path, off):
    r = run(tmp_path, QUARTER + "| Ride revenue | $55,425 | $55,336 |\n| Net income | 4,452 | 3,443 |\n", **off)
    assert flagged(r) == [("ONS001", "$55,336")]


YEARS = ("2024", "2023", "2022", "2021")
FIFTY_TWO = [f"Three Months Ended {d}" for d in ("October 1, 2023", "October 2, 2022", "July 2, 2023", "July 3, 2022")]


@pytest.mark.parametrize(("header", "columns", "note"), [
    ("FY2024", YEARS, ""), ("Year Ended December 31, 2024", YEARS, ""), ("Q3 2023", FIFTY_TWO, ""),
    ("Q2 FY2024", [f"Three Months Ended June 30, {y}" for y in YEARS], ""),
    ("Q3 FY2025", [f"Three Months Ended March 31, {y}" for y in ("2025", *YEARS[:3])],
     "\nOur fiscal year ends on the last day of June.\n")])
def test_a_period_the_evidence_words_another_way_is_still_checked(tmp_path, header, columns, note):
    document = f"| (In thousands) | {header} |\n| --- | --- |\n| Ride revenue | 99,999 |\n"
    r = run(tmp_path, document, statement(*columns, extra=note))
    assert "99,999" in [m for _, m in flagged(r)] and r.unchecked == 0


@pytest.mark.parametrize("filing", [
    "| 2020: | First Quarter | Second Quarter | Third Quarter | Fourth Quarter |\n",
    "| For the Year Ended December 31, 2020 | First Quarter | Second Quarter | Third Quarter | Fourth Quarter |\n",
    "| | Quarter | | | |\n| --- | --- | --- | --- | --- |\n| | First (1) | Second | Third | Fourth |\n"
    "| 2021 | | | | |\n| Fuel | 1,204 | 1,377 | 1,411 | 1,502 |\n| 2020 | | | | |\n"])
def test_a_filings_quarterly_table_is_dated_by_the_year_beside_or_above_it(tmp_path, filing):
    filing = statement(*(f"Year Ended December 31, {y}" for y in (2020, 2019, 2018, 2017))) + "\n" + filing + (
        "| Ride revenue | 47,488 | 26,106 | 23,409 | 25,337 |\n| Repair costs | 9,104 | 8,220 | 7,313 | 7,911 |\n")
    r = run(tmp_path, "| (In thousands) | Three Months Ended December 31, 2020 | Year Ended December 31, 2020 |\n"
                      f"| --- | --- | --- |\n| Ride revenue | 29,337 | {REVENUE[0]:,} |\n"
                      f"| Repair costs | 7,911 | {VALUES['Repair costs'][0]:,} |\n", filing)
    assert ("ONS005", "29,337") in flagged(r) and r.unchecked == 0


def test_a_table_headed_with_the_wrong_quarter_is_checked(tmp_path):
    document = statement("Three Months Ended March 31, 2024", rows=NAMES[:2]).replace("23,757", "23,999")
    r = run(tmp_path, document, QUARTERS)
    assert ("ONS001", "23,999") in flagged(r) and r.unchecked == 0


@pytest.mark.parametrize(("document", "filing"), [
    (statement("Fourth Quarter 2024", rows=["Fuel"]) + "| Net income | 11,111 |\n",
     statement(*(f"Three Months Ended September 30, {y}" for y in YEARS), extra="\nNet income was 11,111.\n")),
    (statement("H2 2024", rows=["Fuel"]) + "| Net income | 41,111 |\n", QUARTERS + "\nNet income was 41,111.\n"),
    (statement("Three Months Ended June 30, 2024", rows=NAMES[:4]) + "| Tier 2 rentals | 64,002 |\n",
     "\n".join(x for x in QUARTERS.splitlines() if "Tier 2" not in x) + "\n\nTier 2 rentals were 64,002.\n"),
    (statement("September 30, 2024", rows=NAMES[:4]) + "| Net income | 41,111 |\n",
     statement(*YEARS) + "\nNet income was 41,111.\n"),
    (statement("Three Months Ended June 30, 2024", rows=NAMES[:4]) + "| Total | 41,111 |\n",
     QUARTERS + "| Total | 38,000 | 1 | 2 | 3 |\n\nThe total was 41,111.\n"),
    (statement("Three Months Ended June 30, 2024", rows=NAMES[:4]) + "| Fuel | 41,111 |\n",
     QUARTERS + "\n| Fleet | Three Months Ended June 30, 2024 | Three Months Ended June 30, 2023 |\n"
                "| --- | --- | --- |\n| Leased: | | |\n| Fuel | 41,111 | 40,222 |\n"),
], ids=["fourth quarter", "second half", "numbered label", "bare year", "total", "another section"])
def test_a_number_the_evidence_states_is_not_contradicted_by_another_period_or_row(tmp_path, document, filing):
    assert "ONS005" not in {c for c, _ in flagged(run(tmp_path, document, filing))}


def _docx(path, *tables):
    d = docx.Document()
    for rows in tables:
        d.add_paragraph("")
        table = d.add_table(len(rows), len(rows[0]))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                table.cell(i, j).text = text
    d.save(str(path))


def _checked(path):
    evidence = ev.Evidence()
    evidence.add("filing.md", FILING)
    return check(path, evidence, Settings(llm=False))


def test_a_word_tables_repeated_value_is_compared_in_each_column(tmp_path):
    _docx(tmp_path / "memo.docx", [ROWS[0], ["Ride revenue", "$55,425", "$55,425"], *ROWS[2:]])
    assert flagged(_checked(tmp_path / "memo.docx")) == [("ONS005", "$55,425")]


def test_word_tables_are_judged_apart(tmp_path):
    restated = [ROWS[0], ["Staff costs", "15,911", "14,102"], ["Interest expense", "611", "901"]]
    _docx(tmp_path / "memo.docx", [ROWS[0], ["Ride revenue", "$55,425", "$53,336"], *ROWS[2:]], restated)
    assert {c for c, _ in flagged(_checked(tmp_path / "memo.docx"))} == {"ONS001"}


def test_a_word_tables_cells_share_a_row(tmp_path):
    _docx(tmp_path / "memo.docx", [[*ROWS[0], "% Change"], ["Repair costs", "32,798", "33,314", "(1.5)%"]])
    assert flagged(_checked(tmp_path / "memo.docx")) == []


def test_a_listed_uncovered_number_has_its_position(tmp_path):
    r = run(tmp_path, FIRST_QUARTER, extend_select=("ONS006",))
    found = [f for f in r.findings if f.code == "ONS006"]
    assert [f.snippet[f.start:].startswith(m) for f, m in zip(found, ("$44,957", "1,637"), strict=True)] == [True, True]
    assert not any("--extend-select" in n for n in r.notes)


def test_a_number_the_model_missed_is_placed_within_its_sentence(tmp_path):
    (tmp_path / "memo.md").write_text("We grew. Of 9.9% and 9.9% now.\n")
    _, [missed], _ = claims.merge(documents.load(tmp_path / "memo.md"), [])
    assert [missed.text[q.start:q.end] for q in missed.quantities] == ["9.9%", "9.9%"]


@pytest.mark.parametrize("cell", ["$55,425M", "$55,425B", "55,425x"])
def test_a_cells_own_scale_counts(tmp_path, cell):
    r = run(tmp_path, QUARTER + f"| Ride revenue | {cell} | $53,336 |\n| Net income | 4,452 | 3,443 |\n")
    assert flagged(r) == [("ONS001", cell)]


def test_a_cell_in_its_own_scale_agrees(tmp_path):
    document = QUARTER + "| Ride revenue | $55.4M | $53.3M |\n| Net income | $4.5M | $3.4M |\n"
    assert flagged(run(tmp_path, document)) == []


def test_a_table_in_the_wrong_unit_is_not_supported(tmp_path):
    r = run(tmp_path, "Results ($M)\n" + QUARTER.replace("(In thousands)", "") + "| Ride revenue | 55,425 | 53,336 |\n")
    assert flagged(r) == [("ONS001", "55,425"), ("ONS001", "53,336")]


HALVES = statement("Six Months Ended June 30, 2024", "Six Months Ended June 30, 2023", "FY2024", "FY2023")


def test_a_half_of_a_fiscal_year_is_not_compared_with_the_year(tmp_path):
    half, _, year, _ = REVENUE
    document = "| (In thousands) | {} | FY2024 |\n| --- | --- | --- |\n| Ride revenue | {} | {} |\n"
    assert flagged(run(tmp_path, document.format("H1 FY2024", f"{half:,}", f"{year:,}"), HALVES)) == []
    wrong = run(tmp_path, document.format("First half of fiscal 2024", "77,777", f"{year:,}"), HALVES)
    assert [m for _, m in flagged(wrong)] == ["77,777"] and wrong.unchecked == 0


def test_a_percentage_the_evidence_lacks_is_flagged_though_the_table_gives_one(tmp_path):
    r = run(tmp_path, "| (In thousands) | Three Months Ended June 30, 2023 |\n| --- | --- |\n"
                      "| Ride revenue | 53,336 |\n| Operating income | 5,250 |\n| Net income margin | 9.8% |\n")
    assert flagged(r) == [("ONS001", "9.8%")]


def test_prose_repeating_an_uncovered_number_is_still_checked(tmp_path):
    r = run(tmp_path, FIRST_QUARTER + "\nRide revenue was $45 billion.\n")
    assert ("ONS001", "$45 billion") in flagged(r) and r.unchecked == 2


def test_a_numbered_quarter_is_checked_until_the_evidence_shows_a_december_year_end(tmp_path):
    filing = statement(*(f"Three Months Ended {d}, 2024" for d in ("June 30", "March 31")),
                       *(f"Three Months Ended {d}, 2023" for d in ("June 30", "March 31")))
    document = ("| (In thousands) | Three Months Ended June 30, 2024 | Q4 2024 |\n| --- | --- | --- |\n"
                f"| Ride revenue | {REVENUE[0]:,} | 77,777 |\n")
    assert run(tmp_path, document, filing).unchecked == 0
    assert run(tmp_path, document, filing + "\nOur fiscal year ends December 31.\n").unchecked == 1


def test_a_number_repeated_in_a_word_table_is_reported_once(tmp_path):
    _docx(tmp_path / "memo.docx", [ROWS[0], ["Depot goodwill", "7,719", "7,719"]])
    assert flagged(_checked(tmp_path / "memo.docx")) == [("ONS001", "7,719")]
