import unittest
from planner import parse_output_to_dict

class TestPlannerParse(unittest.TestCase):
    def test_parse_basic(self):
        sample = \"\"\"ELOs:
- Students will do X
Vocabulary:
- term1, term2
Day 1:
Subtopic: 1.1
Intro: Start
Day 2:
Subtopic: 1.2
Intro: Continue
\"\"\"
        d = parse_output_to_dict(sample)
        self.assertIn("{{ELOs}}", d)
        self.assertIn("{{Vocabulary}}", d)
        self.assertIn("{{Day1Procedure}}", d)
        self.assertIn("{{Day2Procedure}}", d)
        self.assertTrue("Students will do X" in d["{{ELOs}}"])
        self.assertTrue("term1" in d["{{Vocabulary}}"])

if __name__ == '__main__':
    unittest.main()
