import tempfile
import textwrap
import unittest
from pathlib import Path

from cup_racing_insights.parser import (
    ParsedDataset,
    _parse_weighted_scores,
    parse_markdown,
    parse_position_cell,
)


class PositionCellParserTests(unittest.TestCase):
    def test_dns_keeps_parenthesized_flags(self):
        parsed = parse_position_cell("DNS (P)")

        self.assertIsNone(parsed["position"])
        self.assertTrue(parsed["dns"])
        self.assertTrue(parsed["is_pole"])
        self.assertFalse(parsed["is_fastest_lap"])
        self.assertEqual(parsed["penalty"], 0)

    def test_dns_keeps_fastest_lap_and_penalty_flags(self):
        parsed = parse_position_cell("DNS (FL,-3pen)")

        self.assertIsNone(parsed["position"])
        self.assertTrue(parsed["dns"])
        self.assertFalse(parsed["is_pole"])
        self.assertTrue(parsed["is_fastest_lap"])
        self.assertEqual(parsed["penalty"], 3)


    def test_scoreless_finish_is_a_start_not_a_dns(self):
        """The points scale is 20 deep, so P21+ in a big field scores 0. That is
        a race contested -- `dns` must stay False and the cell is not blank."""
        for cell in ("21", "22", "21 (FL)"):
            parsed = parse_position_cell(cell)

            self.assertFalse(parsed["dns"], cell)
            self.assertFalse(parsed["blank"], cell)
            self.assertIsNotNone(parsed["position"], cell)

    def test_ninetynine_is_the_dnf_marker_and_a_start(self):
        """The sheet records a DNF as a Pos of 99 (S21 v3 R4, James). It is a
        position, so it is a start -- it just pays no position points."""
        parsed = parse_position_cell("99")

        self.assertEqual(parsed["position"], 99)
        self.assertFalse(parsed["dns"])
        self.assertFalse(parsed["blank"])

    def test_unclassified_results_are_starts(self):
        """A driver who starts and retires raced. DNF/DSQ/NC/Ret have no
        position but are not absences."""
        for cell in ("DNF", "DSQ", "NC", "Ret", "DNF (FL)"):
            parsed = parse_position_cell(cell)

            self.assertFalse(parsed["dns"], cell)
            self.assertFalse(parsed["blank"], cell)
            self.assertIsNone(parsed["position"], cell)

    def test_blank_cell_is_the_only_no_entry(self):
        parsed = parse_position_cell("")

        self.assertTrue(parsed["blank"])
        self.assertFalse(parsed["dns"])


class ZeroPointFinishTests(unittest.TestCase):
    """A 22-car field pays points only 20 deep, so the last two classified
    finishers score 0. They must still register as starts."""

    _MD = textwrap.dedent("""        # Cup Racing League Index

        ## Season 26a Results

        ### Race Results by Venue

        #### Venue 1: Algarve Portimao

        | Driver | R1 Pos | R1 Pts | Day Total |
        | --- | --- | --- | --- |
        | Josie | 1 (P,FL) | 32 | 32 |
        | Joyce | 20 | 1 | 1 |
        | LudaBubble | 21 | 0 | 0 |
        | Clive | 22 | 0 | 0 |
        | Chris | 99 | 0 | 0 |
        | Techno | DNF | 0 | 0 |
        | Mike | DNS | 0 | 0 |
        | Brie |  |  |  |
        """)

    def _rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.md"
            path.write_text(self._MD, encoding="utf-8")
            ds = parse_markdown(path)
        return {r.driver: r for r in ds.race_results}

    def test_scoreless_classified_finishers_count_as_starts(self):
        rows = self._rows()

        for driver in ("LudaBubble", "Clive"):
            self.assertFalse(rows[driver].dns, driver)
            self.assertEqual(rows[driver].points, 0, driver)
        self.assertEqual(rows["LudaBubble"].position, 21)
        self.assertEqual(rows["Clive"].position, 22)

    def test_retirement_counts_as_a_start(self):
        """99 is the sheet's DNF marker; spelled-out DNF text is tolerated too.
        Both are starts."""
        rows = self._rows()

        self.assertFalse(rows["Chris"].dns)
        self.assertTrue(rows["Chris"].dnf)
        self.assertFalse(rows["Techno"].dns)
        self.assertIsNone(rows["Techno"].position)

    def test_dnf_position_becomes_last_place(self):
        """A 99 left in place wrecks finishing averages, so it is rewritten to
        last place -- six starters in this race, so 6th."""
        rows = self._rows()

        self.assertEqual(rows["Chris"].position, 6)
        # a genuine finish is untouched, and is not flagged as a retirement
        self.assertEqual(rows["Clive"].position, 22)
        self.assertFalse(rows["Clive"].dnf)

    def test_dns_and_blank_rows_are_not_starts(self):
        rows = self._rows()

        self.assertTrue(rows["Mike"].dns)
        self.assertTrue(rows["Brie"].dns)


class WeightedScoreHeaderTests(unittest.TestCase):
    """Columns must be resolved by header name, so inserting extra columns (the data
    file grew 'Field' and 'Pen.') doesn't shift participation/WDC/WCC parsing."""

    def _parse(self, header: str, row: str):
        lines = [
            "## All-Time Weighted Score Rankings",
            "",
            header,
            "| " + " | ".join(["---"] * header.count("|")) + " |",
            row,
        ]
        ds = ParsedDataset()
        _parse_weighted_scores(lines, ds)
        return ds.weighted_scores

    def test_new_layout_with_field_and_penalty_columns(self):
        rows = self._parse(
            "| Rank | Driver | Season | W.Score | Win% | Pod% | Top5% | Pts/Race | "
            "FL% | Pole% | PtsRate | Field | Pen. | Part. | WDC | WCC |",
            "| 1 | Toby | S14 | 1.0265 | 93.8% | 100.0% | 100.0% | 31.7 | 100.0% | "
            "100.0% | 99.0% | 18 | 0 | 100.0% | Yes | Yes |",
        )
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertAlmostEqual(r.weighted_score, 1.0265)
        self.assertAlmostEqual(r.participation, 1.0)  # NOT the field size (18)
        self.assertTrue(r.has_wdc)
        self.assertTrue(r.has_wcc)

    def test_old_layout_still_parses(self):
        rows = self._parse(
            "| Rank | Driver | Season | W.Score | Win% | Pod% | Top5% | Pts/Race | "
            "FL% | Pole% | PtsRate | Part. | WDC | WCC |",
            "| 5 | Lee | S18b | 0.653 | 40% | 60% | 80% | 20.0 | 10% | 5% | 55% | "
            "90.0% | Yes | No |",
        )
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0].participation, 0.9)
        self.assertTrue(rows[0].has_wdc)
        self.assertFalse(rows[0].has_wcc)


if __name__ == "__main__":
    unittest.main()
