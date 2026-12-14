from __future__ import annotations

import unittest

from splitter_obd_mapping import SplitterObdInput, allocate_obd_mappings, splitter_ratio


class SplitterObdMappingTests(unittest.TestCase):
    def test_ratio_parser_accepts_template_notation(self) -> None:
        self.assertEqual(splitter_ratio("盒式1×8"), 8)
        self.assertEqual(splitter_ratio("插片式1:16"), 16)
        self.assertEqual(splitter_ratio("机架式1比32"), 32)

    def test_two_three_four_core_groups_use_selected_sequence(self) -> None:
        rows = [
            SplitterObdInput("GPQX01", "分光器1", "盒式1×8", 1, "GB01", 2, 1),
            SplitterObdInput("GPQX01", "分光器1", "盒式1×8", 2, "GB02", 3, 1),
            SplitterObdInput("GPQX01", "分光器1", "盒式1×8", 3, "GB03", 4, 1),
        ]
        allocations = allocate_obd_mappings(rows)
        self.assertEqual([(x.gpqx_start_core, x.gpqx_end_core, x.gpqx_used_core) for x in allocations], [(13, 14, 13), (15, 17, 15), (18, 21, 18)])

    def test_one_to_twelve_core_groups_are_supported(self) -> None:
        rows = [
            SplitterObdInput("GPQX144", "分光器1", "盒式1×8", 1, "GB01", 1, 1),
            SplitterObdInput("GPQX144", "分光器1", "盒式1×8", 2, "GB02", 12, 12),
        ]
        allocations = allocate_obd_mappings(rows, maximum_core={"GPQX144": 144})
        self.assertEqual(
            [(x.gpqx_start_core, x.gpqx_end_core, x.gpqx_used_core) for x in allocations],
            [(13, 13, 13), (14, 25, 25)],
        )

        with self.assertRaisesRegex(ValueError, "1至12芯"):
            allocate_obd_mappings([
                SplitterObdInput("GPQX144", "分光器1", "盒式1×8", 1, "GB01", 13)
            ])

    def test_duplicate_out_port_and_capacity_overflow_are_rejected(self) -> None:
        duplicate = SplitterObdInput("GPQX01", "分光器1", "盒式1×8", 1, "GB01", 2)
        with self.assertRaises(ValueError):
            allocate_obd_mappings([duplicate, duplicate])
        rows = [SplitterObdInput("GPQX01", "分光器1", "盒式1×64", index + 1, f"GB{index + 1:02d}", 4) for index in range(16)]
        with self.assertRaises(ValueError):
            allocate_obd_mappings(rows)

    def test_second_splitter_continues_same_gpqx_at_core_45(self) -> None:
        rows = [
            SplitterObdInput("GPQX04", "分光器1", "盒式1×8", port, f"GB{port:02d}", 4)
            for port in range(1, 9)
        ]
        rows.extend(
            SplitterObdInput("GPQX04", "分光器2", "盒式1×8", port, f"GB{port + 8:02d}", 4)
            for port in range(1, 7)
        )
        allocations = allocate_obd_mappings(rows)
        self.assertEqual(allocations[7].gpqx_end_core, 44)
        self.assertEqual(allocations[8].gpqx_start_core, 45)
        self.assertEqual(allocations[-1].gpqx_end_core, 68)

    def test_each_distribution_box_uses_its_selected_capacity(self) -> None:
        rows = [
            SplitterObdInput("GPQX48", "分光器1", "盒式1×16", port, f"GB{port:02d}", 4)
            for port in range(1, 11)
        ]
        with self.assertRaisesRegex(ValueError, "超出48芯容量"):
            allocate_obd_mappings(rows, maximum_core={"GPQX48": 48})

        allocations = allocate_obd_mappings(rows, maximum_core={"GPQX48": 144})
        self.assertEqual(allocations[-1].gpqx_end_core, 52)

        allocations_96 = allocate_obd_mappings(rows, maximum_core={"GPQX48": 96})
        self.assertEqual(allocations_96[-1].gpqx_end_core, 52)

    def test_explicit_start_core_after_72_is_honored_and_checked(self) -> None:
        row = SplitterObdInput(
            "GPQX96",
            "分光器2",
            "盒式1×8",
            1,
            "GB09",
            3,
            requested_start_core=79,
        )
        allocation = allocate_obd_mappings(
            [row],
            maximum_core={"GPQX96": 96},
        )[0]
        self.assertEqual(
            (allocation.gpqx_start_core, allocation.gpqx_end_core, allocation.gpqx_used_core),
            (79, 81, 79),
        )

        overlap = SplitterObdInput(
            "GPQX96",
            "分光器3",
            "盒式1×8",
            1,
            "GB10",
            2,
            requested_start_core=80,
        )
        with self.assertRaisesRegex(ValueError, "重叠"):
            allocate_obd_mappings(
                [row, overlap],
                maximum_core={"GPQX96": 96},
            )


if __name__ == "__main__":
    unittest.main()
